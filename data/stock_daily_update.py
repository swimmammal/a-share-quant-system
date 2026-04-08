#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日收盘后增量更新 stock_daily 数据

功能：
1. 判断目标日期（默认今天，非交易日自动跳过，支持命令行指定）
2. 检查是否为交易日，非交易日直接跳过
3. 增量抓取 stock_daily 日线数据
4. 增量更新 PE/PB/PS 估值数据
5. 汇总统计更新结果

使用方式：
python data/stock_daily_update.py                  # 更新今天（自动跳过非交易日）
python data/stock_daily_update.py --date 2026-03-24  # 更新指定日期
python data/stock_daily_update.py --backfill        # 补全近30天历史缺失数据
"""

import baostock as bs
import pymysql
import pandas as pd
import os
import sys
import time
import argparse
import json
import threading
from datetime import datetime, timedelta
from dotenv import load_dotenv
import logging

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 文件路径
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'daily_update_failed.log')
FAILED_LOCK = threading.Lock()

# 频率控制（单日数据量小，可以稍快）
SLEEP_BETWEEN_STOCKS = 0.3  # 秒（从0.5秒优化到0.3秒，提高速度）

# 估值参数阈值（参考fetch_valuation.py）
PE_MAX = 10000
PE_MIN = -10000
PB_MAX = 1000
PB_MIN = -1000
PS_MAX = 1000
PS_MIN = -1000
TURN_MAX = 100  # 换手率最大100%

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class DailyUpdater:
    """每日数据更新器"""
    # baostock登录锁，避免多线程同时登录冲突
    _baostock_lock = threading.Lock()

    def __init__(self):
        """初始化更新器"""
        self.conn = None
        self.baostock_logged_in = False
        self.target_date = None
        self.total_symbols = 0
        self.processed_symbols = 0
        self.success_count = 0
        self.failed_count = 0
        self.start_time = None
        # 断点续传相关属性
        self.completed_symbols = set()  # 已成功处理的股票代码
        self.progress_file = None  # 进度文件路径
        self.resume_enabled = False  # 是否启用断点续传
        self.reset_flag = False  # 是否重置进度
        # 多线程同步锁
        self.progress_lock = threading.Lock()  # 进度文件读写锁

    def connect_db(self):
        """连接数据库"""
        try:
            self.conn = pymysql.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            logger.info(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            return False

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")

    def get_trading_dates_in_range(self, start_date, end_date):
        """
        获取指定日期范围内的所有交易日列表

        Parameters:
        -----------
        start_date : str
            开始日期，格式: YYYY-MM-DD
        end_date : str
            结束日期，格式: YYYY-MM-DD

        Returns:
        --------
        list
            交易日日期字符串列表，格式: YYYY-MM-DD
        """
        try:
            rs = bs.query_trade_dates(start_date=start_date, end_date=end_date)
            if rs.error_code != '0':
                logger.error(f"查询交易日历失败: {rs.error_msg}")
                return []

            trade_dates = []
            while (rs.error_code == '0') & rs.next():
                row = rs.get_row_data()
                date_str, is_trading_day = row[0], int(row[1])
                if is_trading_day == 1:
                    trade_dates.append(date_str)

            return sorted(trade_dates)
        except Exception as e:
            logger.error(f"获取交易日列表失败: {e}")
            return []

    def backfill_recent_gaps(self, days=30):
        """
        自动检测并补全近N天内的历史缺失数据

        逻辑：
        1. 查询过去days个自然日内的所有交易日列表
        2. 查询 stock_daily 表里这段时间内每天的记录数
        3. 找出记录数 < 历史基准×0.7 的日期（即缺失日期）
        4. 按日期从旧到新逐一补全，每天调用现有的 run() 方法
        5. 打印补全报告

        Parameters:
        -----------
        days : int
            检测天数，默认30天
        """
        logger.info(f"开始检测并补全近{days}天内的历史缺失数据")

        # 1. 获取日期范围
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=days-1)
        start_str = start_date.strftime('%Y-%m-%d')
        end_str = end_date.strftime('%Y-%m-%d')

        # 2. 获取交易日列表
        trade_dates = self.get_trading_dates_in_range(start_str, end_str)
        if not trade_dates:
            logger.warning(f"未找到{start_str}到{end_str}之间的交易日")
            return

        logger.info(f"共找到 {len(trade_dates)} 个交易日: {trade_dates[0]} 到 {trade_dates[-1]}")

        # 3. 查询每日记录数
        daily_counts = {}
        try:
            with self.conn.cursor() as cursor:
                for date in trade_dates:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_daily WHERE trade_date = %s",
                        (date,)
                    )
                    result = cursor.fetchone()
                    daily_counts[date] = result['cnt'] if result else 0
        except Exception as e:
            logger.error(f"查询每日记录数失败: {e}")
            return

        # 4. 计算历史基准（过去5天平均记录数，至少取有数据的日期）
        recent_counts = [cnt for cnt in daily_counts.values() if cnt > 0]
        if len(recent_counts) >= 3:
            baseline = sum(recent_counts[-5:]) / len(recent_counts[-5:])
        else:
            # 如果数据不足，使用股票总数作为基准（需要先获取总数）
            try:
                with self.conn.cursor() as cursor:
                    cursor.execute("SELECT COUNT(DISTINCT symbol) as total FROM stock_daily")
                    result = cursor.fetchone()
                    baseline = result['total'] if result else 0
            except Exception as e:
                logger.error(f"获取股票总数失败: {e}")
                baseline = 0

        if baseline <= 0:
            logger.warning("无法确定历史基准，跳过缺口检测")
            return

        threshold = baseline * 0.7
        logger.info(f"历史基准: {baseline:.0f} 条/天，阈值: {threshold:.0f} 条/天")

        # 5. 找出缺失日期（记录数 < 阈值）
        missing_dates = [date for date in trade_dates if daily_counts[date] < threshold]
        if not missing_dates:
            logger.info("未发现数据缺失日期")
            return

        logger.info(f"发现 {len(missing_dates)} 个缺失日期: {missing_dates}")

        # 6. 按日期从旧到新逐一补全
        success_count = 0
        fail_count = 0
        skip_count = 0

        for i, date in enumerate(missing_dates):
            logger.info(f"[{i+1}/{len(missing_dates)}] 补全日期: {date}")

            # 检查日期是否为未来日期
            target_date = datetime.strptime(date, '%Y-%m-%d').date()
            if target_date > datetime.now().date():
                logger.warning(f"日期 {date} 是未来日期，跳过")
                skip_count += 1
                continue

            # 调用现有的单日更新逻辑
            # 注意：这里会创建新的 DailyUpdater 实例，避免状态干扰
            try:
                updater = DailyUpdater()
                # 直接调用 run 方法，传入目标日期
                # 禁用断点续传，强制重新处理
                success = updater.run(target_date_str=date, resume=False, reset=True)
                if success:
                    success_count += 1
                    logger.info(f"日期 {date} 补全成功")
                else:
                    fail_count += 1
                    logger.error(f"日期 {date} 补全失败")
            except Exception as e:
                fail_count += 1
                logger.error(f"日期 {date} 补全异常: {e}")

        # 7. 打印补全报告
        logger.info(f"补全完成: 共检查{len(trade_dates)}天，补全{len(missing_dates)}天")
        logger.info(f"成功: {success_count}, 失败: {fail_count}, 跳过: {skip_count}")

    def login_baostock(self):
        """登录 baostock"""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                with self._baostock_lock:
                    lg = bs.login()
                if lg.error_code != '0':
                    error_msg = lg.error_msg
                    # 如果是连接断开错误，重试
                    if "连接已断开" in error_msg and attempt < max_retries - 1:
                        logger.warning(f"baostock登录失败（尝试 {attempt+1}/{max_retries}）: {error_msg}")
                        time.sleep(1)
                        continue
                    logger.error(f"baostock登录失败: {error_msg}")
                    return False

                self.baostock_logged_in = True
                logger.info("baostock登录成功")
                return True
            except Exception as e:
                if attempt < max_retries - 1:
                    logger.warning(f"baostock登录异常（尝试 {attempt+1}/{max_retries}）: {e}")
                    time.sleep(1)
                else:
                    logger.error(f"baostock登录异常: {e}")
                    return False
        return False

    def logout_baostock(self):
        """登出 baostock"""
        if self.baostock_logged_in:
            try:
                with self._baostock_lock:
                    bs.logout()
                logger.info("baostock登出成功")
            except Exception as e:
                logger.error(f"baostock登出异常: {e}")
            self.baostock_logged_in = False

    @staticmethod
    def normalize_symbol(symbol):
        """
        标准化股票代码为 baostock 格式

        Parameters:
        -----------
        symbol : str
            原始股票代码，可能格式:
            - 纯数字: 600519
            - 带前缀无点: sh600519, sz000001
            - baostock格式: sh.600519, sz.000001
            - 聚宽格式: 600519.XSHG, 000001.XSHE

        Returns:
        --------
        str
            标准化后的 baostock 格式: sh.600519 或 sz.000001
        """
        if not symbol:
            return symbol

        symbol = str(symbol).upper().strip()

        # 首先处理聚宽格式: 600519.XSHG
        if symbol.endswith('.XSHG') or '.XSHG.' in symbol:
            code = symbol.split('.')[0]
            return f"sh.{code}"
        elif symbol.endswith('.XSHE') or '.XSHE.' in symbol:
            code = symbol.split('.')[0]
            return f"sz.{code}"

        # 已经是 baostock 格式 (包含点)
        if '.' in symbol:
            # 确保格式正确，如 sh.600519
            parts = symbol.split('.')
            if len(parts) == 2:
                market = parts[0].lower()
                code = parts[1]
                # 验证市场代码
                if market in ['sh', 'sz', 'bj']:
                    return f"{market}.{code}"
                else:
                    # 未知市场代码，默认上海
                    if code.startswith('6') or code.startswith('9'):
                        return f"sh.{code}"
                    else:
                        return f"sz.{code}"

        # 处理带前缀无点: sh600519, sz000001
        if symbol.startswith('SH'):
            return f"sh.{symbol[2:]}"
        elif symbol.startswith('SZ'):
            return f"sz.{symbol[2:]}"

        # 纯数字: 根据开头判断市场
        if symbol.isdigit() or (symbol[0].isdigit() and symbol[1:].isdigit()):
            if symbol.startswith('6') or symbol.startswith('9') or symbol.startswith('5'):
                return f"sh.{symbol}"
            else:
                return f"sz.{symbol}"

        # 其他情况，原样返回
        return symbol

    def get_target_date(self, date_str=None):
        """
        获取目标交易日

        Parameters:
        -----------
        date_str : str, optional
            指定日期字符串，格式: YYYY-MM-DD

        Returns:
        --------
        str or None
            交易日日期字符串，格式: YYYY-MM-DD
            如果是非交易日，返回None
        """
        try:
            # 获取今天日期用于验证
            today = datetime.now().date()

            # 如果指定了日期
            if date_str:
                target_date = datetime.strptime(date_str, '%Y-%m-%d').date()

                # 日期验证
                if target_date > today:
                    logger.warning(f"指定日期 {date_str} 是未来日期，已自动调整为今天")
                    target_date = today
                elif target_date == today:
                    logger.info(f"指定日期为今天 {date_str}，请注意数据可能未收盘")
            else:
                # 默认取今天
                target_date = today

                # 收盘时间提醒（不阻止运行）
                now = datetime.now()
                market_close = now.replace(hour=15, minute=30, second=0)
                if now < market_close:
                    diff_minutes = int((market_close - now).total_seconds() / 60)
                    logger.warning(f"当前时间 {now.strftime('%H:%M')}，距收盘还有约 {diff_minutes} 分钟，数据可能不完整")

            # 检查是否为交易日
            date_str_check = target_date.strftime('%Y-%m-%d')
            rs = bs.query_trade_dates(
                start_date=date_str_check,
                end_date=date_str_check
            )

            if rs.error_code != '0':
                logger.error(f"查询交易日失败: {rs.error_msg}")
                return None

            rs.next()
            row = rs.get_row_data()
            is_trading_day = int(row[1])

            if is_trading_day != 1:
                logger.info(f"{date_str_check} 不是交易日，跳过更新")
                # 查询最近的上一个交易日供参考
                try:
                    # 向前查询30天
                    start_date = target_date - timedelta(days=30)
                    rs2 = bs.query_trade_dates(
                        start_date=start_date.strftime('%Y-%m-%d'),
                        end_date=target_date.strftime('%Y-%m-%d')
                    )
                    if rs2.error_code == '0':
                        prev_trade_dates = []
                        while (rs2.error_code == '0') & rs2.next():
                            row2 = rs2.get_row_data()
                            date_str2, is_trading_day2 = row2[0], int(row2[1])
                            if is_trading_day2 == 1 and date_str2 < date_str_check:
                                prev_trade_dates.append(date_str2)
                        if prev_trade_dates:
                            prev_trade_dates.sort(reverse=True)
                            logger.info(f"如需更新上一交易日数据，请使用 --date {prev_trade_dates[0]} 指定")
                except Exception as e:
                    logger.debug(f"查询上一个交易日失败: {e}")
                return None

            self.target_date = target_date.strftime('%Y-%m-%d')
            logger.info(f"目标交易日: {self.target_date}")
            return self.target_date

        except Exception as e:
            logger.error(f"获取目标日期失败: {e}")
            return None

    def get_all_symbols(self):
        """从 stock_daily 表获取所有不重复的股票代码"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT DISTINCT symbol FROM stock_daily ORDER BY symbol")
                symbols = [row['symbol'] for row in cursor.fetchall()]
                self.total_symbols = len(symbols)
                logger.info(f"从数据库获取到 {self.total_symbols} 只股票")
                return symbols
        except Exception as e:
            logger.error(f"获取股票列表失败: {e}")
            return []

    def get_symbols_without_date(self, target_date):
        """查询指定日期没有数据的股票代码

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        list
            股票代码列表
        """
        try:
            with self.conn.cursor() as cursor:
                # 查询在指定日期没有数据的股票
                sql = """
                SELECT DISTINCT s1.symbol
                FROM stock_daily s1
                WHERE NOT EXISTS (
                    SELECT 1 FROM stock_daily s2
                    WHERE s2.symbol = s1.symbol AND s2.trade_date = %s
                )
                ORDER BY s1.symbol
                """
                cursor.execute(sql, (target_date,))
                symbols = [row['symbol'] for row in cursor.fetchall()]
                logger.info(f"查询到 {len(symbols)} 只股票在日期 {target_date} 没有数据")
                return symbols
        except Exception as e:
            logger.error(f"查询未下载股票失败: {e}")
            return []

    def save_failed_symbol(self, symbol, error_msg):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with FAILED_LOCK:
                with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                    f.write(f"{symbol}|{self.target_date}|{error_msg}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def _load_progress(self, date):
        """
        加载当日进度文件

        Parameters:
        -----------
        date : str
            当前处理日期，格式: YYYY-MM-DD

        Returns:
        --------
        set
            已成功处理的股票代码集合
        """
        # 构建进度文件路径
        progress_file = os.path.join(os.path.dirname(FAILED_FILE), 'daily_update_progress.json')
        self.progress_file = progress_file

        if not os.path.exists(progress_file):
            logger.debug(f"进度文件不存在: {progress_file}")
            return set()

        try:
            with open(progress_file, 'r', encoding='utf-8') as f:
                progress_data = json.load(f)

            # 检查日期是否匹配
            file_date = progress_data.get('date', '')
            if file_date != date:
                logger.warning(f"进度文件日期不匹配: 文件日期={file_date}, 当前日期={date}，忽略旧进度")
                return set()

            completed = set(progress_data.get('completed', []))
            logger.info(f"从进度文件加载了 {len(completed)} 个已完成的股票记录")
            return completed

        except Exception as e:
            logger.error(f"加载进度文件失败: {e}")
            return set()

    def _save_progress(self, symbol):
        """
        将成功处理的股票代码追加保存到进度文件

        Parameters:
        -----------
        symbol : str
            成功处理的股票代码
        """
        with self.progress_lock:
            if not self.progress_file:
                # 构建进度文件路径
                self.progress_file = os.path.join(os.path.dirname(FAILED_FILE), 'daily_update_progress.json')

            try:
                # 读取现有进度（如果文件存在）
                progress_data = {}
                if os.path.exists(self.progress_file):
                    try:
                        with open(self.progress_file, 'r', encoding='utf-8') as f:
                            progress_data = json.load(f)
                    except:
                        progress_data = {}

                # 确保数据结构正确
                if 'date' not in progress_data:
                    progress_data['date'] = self.target_date
                if 'completed' not in progress_data:
                    progress_data['completed'] = []

                # 检查日期是否匹配，不匹配则重置
                if progress_data['date'] != self.target_date:
                    logger.warning(f"进度文件日期不匹配: 文件日期={progress_data['date']}, 当前日期={self.target_date}，重置进度")
                    progress_data = {
                        'date': self.target_date,
                        'completed': []
                    }

                # 添加新完成的股票（去重）
                if symbol not in progress_data['completed']:
                    progress_data['completed'].append(symbol)

                # 写回文件
                with open(self.progress_file, 'w', encoding='utf-8') as f:
                    json.dump(progress_data, f, indent=2, ensure_ascii=False)

                # 更新内存中的完成集合
                self.completed_symbols.add(symbol)

            except Exception as e:
                logger.error(f"保存进度文件失败: {e}")

    def fetch_single_day_data(self, symbol):
        """
        抓取单只股票的单日完整数据（价格+估值）

        Returns:
        --------
        dict or None
            数据字典，包含字段:
            - symbol: 股票代码
            - trade_date: 交易日
            - open: 开盘价
            - high: 最高价
            - low: 最低价
            - close: 收盘价
            - volume: 成交量
            - turn: 换手率
            - pe_ttm: 市盈率(TTM)
            - pb_mrq: 市净率(MRQ)
            - ps_ttm: 市销率(TTM)
            抓取失败返回None
        """
        try:
            # 标准化股票代码
            normalized_symbol = DailyUpdater.normalize_symbol(symbol)

            # 一次性抓取所有字段（价格+估值+换手率）
            rs = bs.query_history_k_data_plus(
                normalized_symbol,
                "date,open,high,low,close,volume,turn,peTTM,pbMRQ,psTTM",
                start_date=self.target_date,
                end_date=self.target_date,
                frequency="d",
                adjustflag="2"  # 前复权
            )

            if rs.error_code != '0':
                error_msg = f"数据查询失败: {rs.error_msg}"
                logger.debug(f"{symbol}: {error_msg}")
                return None

            # 解析数据
            data_list = []
            while (rs.error_code == '0') & rs.next():
                data_list.append(rs.get_row_data())

            if not data_list:
                logger.debug(f"{symbol}: 未获取到数据")
                return None

            # 转换为字典
            fields = rs.fields
            row_data = data_list[0]
            # 安全检查：确保字段和行数据长度匹配
            if len(fields) != len(row_data):
                logger.warning(f"{symbol}: 字段数({len(fields)})与数据数({len(row_data)})不匹配")
                return None
            data_dict = dict(zip(fields, row_data))

            # 清洗数值函数（带字段特定阈值）
            def clean_numeric(value_str, field_name=None, is_int=False):
                if not value_str or value_str == '':
                    return None
                try:
                    value = float(value_str)

                    # 通用异常值过滤
                    if abs(value) > 1e10:
                        return None

                    # 字段特定阈值检查
                    if field_name == 'pe_ttm' and (value > PE_MAX or value < PE_MIN):
                        return None
                    elif field_name == 'pb_mrq' and (value > PB_MAX or value < PB_MIN):
                        return None
                    elif field_name == 'ps_ttm' and (value > PS_MAX or value < PS_MIN):
                        return None
                    elif field_name == 'turn' and (value > TURN_MAX or value < 0):
                        return None

                    # 价格字段合理性检查
                    if field_name in ['open', 'high', 'low', 'close'] and value <= 0:
                        return None

                    if is_int:
                        return int(value)
                    return value
                except (ValueError, TypeError):
                    return None

            # 数据类型转换
            result = {
                'symbol': symbol,
                'trade_date': self.target_date,
                'open': clean_numeric(data_dict.get('open'), 'open'),
                'high': clean_numeric(data_dict.get('high'), 'high'),
                'low': clean_numeric(data_dict.get('low'), 'low'),
                'close': clean_numeric(data_dict.get('close'), 'close'),
                'volume': clean_numeric(data_dict.get('volume'), 'volume', is_int=True),
                'turn': clean_numeric(data_dict.get('turn'), 'turn'),
                'pe_ttm': clean_numeric(data_dict.get('peTTM'), 'pe_ttm'),
                'pb_mrq': clean_numeric(data_dict.get('pbMRQ'), 'pb_mrq'),
                'ps_ttm': clean_numeric(data_dict.get('psTTM'), 'ps_ttm')
            }

            logger.debug(f"{symbol}: 成功获取数据")
            return result

        except Exception as e:
            logger.error(f"{symbol}: 抓取数据异常: {e}")
            return None


    def update_daily_data(self, stock_data):
        """
        更新日线数据到数据库（包含估值字段）

        Returns:
        --------
        bool
            更新成功返回True，失败返回False
        """
        if not stock_data:
            return False

        try:
            with self.conn.cursor() as cursor:
                # 一次性更新所有字段
                sql = """
                INSERT INTO stock_daily (
                    symbol, trade_date, open, high, low, close, volume,
                    turn, pe_ttm, pb_mrq, ps_ttm
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    open = VALUES(open),
                    high = VALUES(high),
                    low = VALUES(low),
                    close = VALUES(close),
                    volume = VALUES(volume),
                    turn = VALUES(turn),
                    pe_ttm = VALUES(pe_ttm),
                    pb_mrq = VALUES(pb_mrq),
                    ps_ttm = VALUES(ps_ttm)
                """

                cursor.execute(sql, (
                    stock_data['symbol'],
                    stock_data['trade_date'],
                    stock_data['open'],
                    stock_data['high'],
                    stock_data['low'],
                    stock_data['close'],
                    stock_data['volume'],
                    stock_data['turn'],
                    stock_data['pe_ttm'],
                    stock_data['pb_mrq'],
                    stock_data['ps_ttm']
                ))

                self.conn.commit()

                logger.debug(f"{stock_data['symbol']}: 数据库更新成功")
                return True

        except Exception as e:
            logger.error(f"{stock_data['symbol'] if stock_data else '未知'}: 数据库更新失败: {e}")
            self.conn.rollback()
            return False

    def process_symbol(self, symbol):
        """处理单只股票"""
        try:
            # 抓取完整数据（价格+估值）
            stock_data = self.fetch_single_day_data(symbol)

            # 更新到数据库
            success = self.update_daily_data(stock_data)

            if success:
                self.success_count += 1
                # 保存进度（断点续传）
                self._save_progress(symbol)
                logger.info(f"[{self.processed_symbols}/{self.total_symbols}] {symbol}: 更新成功")
                return True
            else:
                self.failed_count += 1
                error_msg = "数据抓取或更新失败"
                self.save_failed_symbol(symbol, error_msg)
                logger.warning(f"[{self.processed_symbols}/{self.total_symbols}] {symbol}: 更新失败")
                return False

        except Exception as e:
            self.failed_count += 1
            error_msg = f"处理异常: {str(e)[:100]}"
            self.save_failed_symbol(symbol, error_msg)
            logger.error(f"{symbol}: 处理异常: {e}")
            return False

    def print_summary(self):
        """打印更新汇总信息"""
        elapsed = time.time() - self.start_time

        print(f"\n{'='*60}")
        print(f"每日数据更新汇总")
        print(f"{'='*60}")
        print(f"目标日期: {self.target_date}")
        print(f"总股票数: {self.total_symbols}")
        print(f"成功更新: {self.success_count}")
        print(f"失败数量: {self.failed_count}")
        print(f"总耗时: {elapsed:.1f}秒 ({elapsed/60:.1f}分钟)")

        if self.failed_count > 0:
            print(f"失败记录已保存到: {FAILED_FILE}")

        # 打印速度统计
        if self.processed_symbols > 0:
            avg_time = elapsed / self.processed_symbols
            print(f"平均每只股票: {avg_time:.2f}秒")
            print(f"预计30分钟内可处理: {int(30*60/avg_time)}只股票")

        print(f"{'='*60}")

    def run(self, target_date_str=None, resume=False, reset=False):
        """运行每日更新任务"""
        logger.info("每日数据更新工具")
        logger.info("=" * 60)

        self.start_time = time.time()

        # 设置断点续传标志
        self.resume_enabled = resume
        self.reset_flag = reset

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 登录 baostock
            if not self.login_baostock():
                return False

            try:
                # 3. 获取目标交易日
                target_date = self.get_target_date(target_date_str)
                if not target_date:
                    logger.info("未找到有效的交易日，任务结束")
                    return True  # 非交易日不是错误

                # 4. 获取股票代码列表
                # 首先获取总股票数（用于统计）
                total_symbols_list = self.get_all_symbols()
                if not total_symbols_list:
                    logger.error("未获取到股票代码列表")
                    return False
                original_total = len(total_symbols_list)

                # 根据模式决定初始股票列表
                if self.resume_enabled and not self.reset_flag:
                    # 断点续传模式：直接查询未下载的股票，提高效率
                    initial_symbols = self.get_symbols_without_date(self.target_date)
                    logger.info(f"断点续传优化：直接查询到 {len(initial_symbols)} 只未下载股票")
                else:
                    # 其他模式：使用所有股票
                    initial_symbols = total_symbols_list.copy()

                symbols_to_process = initial_symbols.copy()

                if self.resume_enabled and not self.reset_flag:
                    # 断点续传模式：加载进度文件
                    self.completed_symbols = self._load_progress(self.target_date)

                    # 如果有已完成的股票，过滤掉它们
                    if self.completed_symbols:
                        symbols_to_process = [s for s in initial_symbols if s not in self.completed_symbols]

                        completed_count = len(self.completed_symbols)
                        remaining_count = len(symbols_to_process)

                        # 打印提示信息
                        logger.info(f"断点续传模式：检测到当日进度文件，将从第 {completed_count + 1} 只继续（已完成 {completed_count} 只，剩余 {remaining_count} 只）")

                        # 如果启用了 resume 但所有股票都已处理完成
                        if remaining_count == 0:
                            logger.info("所有股票已在进度文件中标记为完成，无需处理")
                            self.total_symbols = original_total
                            self.processed_symbols = original_total
                            self.success_count = completed_count
                            self.failed_count = 0
                            self.print_summary()
                            return True
                    else:
                        logger.info("断点续传模式：未检测到有效进度文件，将从头开始处理所有股票")
                elif self.reset_flag:
                    logger.info("重置模式：忽略进度文件，从头开始处理所有股票")
                    self.completed_symbols = set()
                else:
                    # 非断点续传模式：忽略进度文件，从头开始
                    logger.info("标准模式：忽略进度文件，从头开始处理所有股票")
                    self.completed_symbols = set()

                self.total_symbols = len(symbols_to_process)
                self.processed_symbols = 0
                self.success_count = len(self.completed_symbols)  # 已完成的计入成功
                self.failed_count = 0

                logger.info(f"开始更新 {self.total_symbols} 只股票的 {self.target_date} 数据（总股票数: {original_total}）")

                # 5. 处理股票（单线程）
                logger.info("开始处理股票")
                for i, symbol in enumerate(symbols_to_process):
                    self.processed_symbols += 1

                    # 处理股票
                    self.process_symbol(symbol)

                    # 频率控制（不是最后一只股票时休眠）
                    if i < len(symbols_to_process) - 1:
                        time.sleep(SLEEP_BETWEEN_STOCKS)

                    # 每100只打印一次进度
                    if (i + 1) % 100 == 0:
                        elapsed = time.time() - self.start_time
                        remaining = (self.total_symbols - (i + 1)) * SLEEP_BETWEEN_STOCKS
                        logger.info(f"进度: {i+1}/{self.total_symbols} | 耗时: {elapsed:.1f}s | 预计剩余: {remaining:.1f}s")

                # 6. 打印汇总信息
                self.print_summary()

                # 7. 任务完成后清理进度文件
                if self.progress_file and os.path.exists(self.progress_file):
                    try:
                        os.remove(self.progress_file)
                        logger.info(f"任务完成，已清理进度文件: {self.progress_file}")
                    except Exception as e:
                        logger.warning(f"清理进度文件失败: {e}")

                return True

            finally:
                # 登出 baostock
                self.logout_baostock()

        finally:
            # 关闭数据库连接
            self.close_db()

def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='每日收盘后增量更新 stock_daily 数据')
    parser.add_argument('--date', type=str, help='指定更新日期，格式: YYYY-MM-DD（默认今天，非交易日自动跳过）')
    parser.add_argument('--backfill', action='store_true', help='自动检测并补全近30天内的历史缺失数据')

    args = parser.parse_args()

    # 如果启用了补全模式
    if args.backfill:
        logger.info("启动历史数据补全模式，检测最近30天")
        updater = DailyUpdater()

        # 1. 连接数据库
        if not updater.connect_db():
            return 1

        try:
            # 2. 登录 baostock
            if not updater.login_baostock():
                return 1

            try:
                # 3. 执行补全
                updater.backfill_recent_gaps(days=30)
                return 0
            finally:
                # 登出 baostock
                updater.logout_baostock()
        finally:
            # 关闭数据库连接
            updater.close_db()
    else:
        # 运行日常更新器
        updater = DailyUpdater()
        success = updater.run(args.date, resume=True, reset=False)
        return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())