#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取A股市值数据（支持增量更新和横截面模式）

主要功能：
1. 个股增量更新模式（默认）：基于数据库最新日期，只抓取每只股票的新数据
2. 横截面快速抓取模式（--date参数）：使用ak.stock_zh_a_spot_em()接口快速抓取全市场单日市值

接口：
- 个股历史数据：ak.stock_value_em(symbol='000001')
  返回列：['日期', '开盘价', '涨跌幅', '总市值', '流通市值', '总股本', '流通股本', 'PE(TTM)', 'PE(静)', '市现率', 'PEG值', '市销率', '股息率']
- 横截面实时数据：ak.stock_zh_a_spot_em()
  返回实时全市场行情数据，包含总市值和流通市值

总市值单位：元
数据范围：
- 个股历史数据：约2018年至今
- 横截面数据：仅限实时数据（历史日期可能不可用）

注意事项：
- 过滤掉指数代码（sh.000 和 sz.399 开头）
- 增量更新机制：每只股票只插入日期 > 数据库最新日期的记录
- 横截面模式：快速抓取当日全市场数据，适合每日更新
"""

# 设置 NO_PROXY 环境变量，防止东方财富域名被代理拦截
import os
os.environ['NO_PROXY'] = 'baidu.com,gushitong.baidu.com,eastmoney.com,push2his.eastmoney.com,82.push2delay.eastmoney.com'

import akshare as ak
import pymysql
import pandas as pd
import sys
import time
import re
import threading
import queue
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
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'market_cap_progress.log')
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'failed_market_cap.log')
BACKFILL_PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'market_cap_backfill_progress.json')

# 频率控制
SLEEP_BETWEEN_STOCKS = 1  # 秒
SLEEP_AFTER_BATCH = 30    # 秒
BATCH_SIZE = 300  # 每300只休息30秒

# 设置日志：同时输出到文件和屏幕
log_file = os.path.join(os.path.dirname(__file__), 'market_cap.log')
handlers = [
    logging.FileHandler(log_file, encoding='utf-8'),
    logging.StreamHandler()
]
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=handlers
)
logger = logging.getLogger(__name__)
logger.info(f"日志文件: {log_file}")

class MarketCapFetcher:
    """市值数据抓取器"""

    def __init__(self):
        """初始化抓取器"""
        self.conn = None
        self.total_symbols = 0
        self.processed_symbols = 0
        self.start_time = None
        self.failed_symbols = {}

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

            # 检查并创建表
            self.create_table_if_not_exists()
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            return False

    def create_table_if_not_exists(self):
        """创建市值数据表（如果不存在）"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_market_cap (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        total_market_cap DECIMAL(20,2),     -- 总市值（元）
                        float_market_cap DECIMAL(20,2),     -- 流通市值（元）
                        UNIQUE KEY uk_code_date (code, trade_date),
                        INDEX idx_trade_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """)
                self.conn.commit()
                logger.info("stock_market_cap 表已创建或已存在")
        except Exception as e:
            logger.error(f"创建表失败: {e}")

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")

    def login_baostock(self):
        """检查 akshare 可用性（兼容原接口名）"""
        try:
            # 简单测试 akshare 是否可用，尝试一个轻量级接口
            test_df = ak.stock_zh_a_spot()
            if test_df is not None:
                logger.info("akshare 数据源可用")
                return True
            else:
                logger.warning("akshare 返回空数据，但接口可用")
                return True
        except Exception as e:
            logger.warning(f"akshare 检查有异常但继续: {e}")
            # 仍然返回 True，因为后续调用可能会成功
            return True

    def logout_baostock(self):
        """清理操作（兼容原接口名）"""
        logger.info("数据抓取完成")
        # 无实际登出操作

    def normalize_symbol(self, symbol):
        """
        标准化股票代码为 baostock 格式
        从 fetch_valuation.py 复制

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

    def convert_code(self, code):
        """
        代码格式转换：sh.600519 → 600519（akshare只要纯数字代码）
        """
        return code.replace('sh.', '').replace('sz.', '').replace('bj.', '')

    def get_market(self, code):
        """
        判断股票市场
        - code 以 sh. 开头 → market='sh'
        - code 以 sz. 开头 → market='sz'
        """
        if code.startswith('sh.'):
            return 'sh'
        elif code.startswith('sz.'):
            return 'sz'
        else:
            # 默认返回 'sh'
            return 'sh'

    def get_all_symbols(self):
        """从 stock_daily 表获取所有不重复的股票代码，过滤掉指数"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT DISTINCT symbol FROM stock_daily ORDER BY symbol")
                symbols = [row['symbol'] for row in cursor.fetchall()]

                # 过滤掉指数代码（sh.000 和 sz.399 开头）
                filtered_symbols = []
                for symbol in symbols:
                    # 排除 sh.000 开头的（上证指数）
                    if symbol.startswith('sh.000'):
                        continue
                    # 排除 sz.399 开头的（深证指数）
                    if symbol.startswith('sz.399'):
                        continue
                    filtered_symbols.append(symbol)

                self.total_symbols = len(filtered_symbols)
                logger.info(f"从数据库获取到 {len(symbols)} 只股票，过滤后 {self.total_symbols} 只（排除指数）")
                return filtered_symbols
        except Exception as e:
            logger.error(f"获取股票列表失败: {e}")
            return []

    def get_latest_trade_date_for_symbol(self, symbol):
        """
        获取指定股票在数据库中的最新日期

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        str or None
            最新日期字符串 (YYYY-MM-DD)，如果没有记录则返回None
        """
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    SELECT MAX(trade_date) as latest_date
                    FROM stock_market_cap
                    WHERE code = %s
                """, (symbol,))
                result = cursor.fetchone()
                if result and result['latest_date']:
                    # 确保返回字符串格式
                    latest_date = result['latest_date']
                    if hasattr(latest_date, 'strftime'):
                        return latest_date.strftime('%Y-%m-%d')
                    else:
                        return str(latest_date)
                return None
        except Exception as e:
            logger.error(f"获取股票 {symbol} 最新日期失败: {e}")
            return None

    def load_progress(self):
        """加载进度记录"""
        processed_symbols = set()

        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            parts = line.split('|')
                            if len(parts) >= 1:
                                symbol = parts[0].strip()
                                processed_symbols.add(symbol)

                logger.info(f"从进度文件加载 {len(processed_symbols)} 只已处理股票")
            except Exception as e:
                logger.error(f"加载进度文件失败: {e}")

        return processed_symbols

    def load_no_new_data_symbols(self):
        """加载无新数据的股票记录（状态为'no_new_data'）"""
        no_new_data_symbols = set()

        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            parts = line.split('|')
                            if len(parts) >= 3:  # symbol|record_count|status|timestamp
                                symbol = parts[0].strip()
                                status = parts[2].strip() if len(parts) > 2 else 'success'
                                if status == 'no_new_data':
                                    no_new_data_symbols.add(symbol)

                logger.info(f"从进度文件加载 {len(no_new_data_symbols)} 只无新数据股票")
            except Exception as e:
                logger.error(f"加载无新数据股票记录失败: {e}")

        return no_new_data_symbols

    def save_progress(self, symbol, record_count, status='success'):
        """保存进度记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(PROGRESS_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{symbol}|{record_count}|{status}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存进度失败: {e}")

    def save_failed_symbol(self, symbol, error_msg, retry_count):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{symbol}|{error_msg}|{retry_count}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def load_backfill_progress(self):
        """加载回填进度"""
        progress = {
            "start": None,
            "end": None,
            "completed_codes": [],
            "failed_codes": []
        }
        if os.path.exists(BACKFILL_PROGRESS_FILE):
            try:
                with open(BACKFILL_PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    import json
                    progress = json.load(f)
                logger.info(f"从进度文件加载回填进度: {len(progress.get('completed_codes', []))} 只已完成股票")
            except Exception as e:
                logger.error(f"加载回填进度文件失败: {e}")
        return progress

    def save_backfill_progress(self, progress):
        """保存回填进度"""
        try:
            with open(BACKFILL_PROGRESS_FILE, 'w', encoding='utf-8') as f:
                import json
                json.dump(progress, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"保存回填进度失败: {e}")

    def get_stock_name(self, symbol):
        """获取股票名称（从 stock_info 表）"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT name FROM stock_info WHERE symbol = %s", (symbol,))
                result = cursor.fetchone()
                return result['name'] if result else symbol
        except Exception:
            return symbol  # 如果获取失败，返回代码本身

    def format_progress_info(self):
        """格式化进度信息"""
        if self.total_symbols == 0 or self.processed_symbols == 0:
            return ""

        percentage = (self.processed_symbols / self.total_symbols) * 100

        # 计算预计剩余时间
        if self.start_time and self.processed_symbols > 0:
            elapsed = time.time() - self.start_time
            time_per_symbol = elapsed / self.processed_symbols
            remaining_symbols = self.total_symbols - self.processed_symbols
            remaining_seconds = time_per_symbol * remaining_symbols

            # 转换为可读格式
            if remaining_seconds < 60:
                remaining_str = f"{remaining_seconds:.0f}秒"
            elif remaining_seconds < 3600:
                remaining_str = f"{remaining_seconds/60:.0f}分"
            else:
                hours = remaining_seconds // 3600
                minutes = (remaining_seconds % 3600) // 60
                remaining_str = f"{hours}时{minutes}分"
        else:
            remaining_str = "计算中..."

        return f"[{percentage:.1f}%] {self.processed_symbols}/{self.total_symbols} | 预计剩余: {remaining_str}"

    def clean_market_cap_value(self, value):
        """清洗市值数据值（单位：元），使用 pd.to_numeric 强制转换"""
        import pandas as pd

        # 检查是否为NaN或None
        if value is None:
            return None

        # 处理 pandas NaN
        if pd.isna(value):
            return None

        # 处理字符串：移除逗号、空格和其他符号
        if isinstance(value, str):
            value = value.replace(',', '').replace(' ', '').strip()
            # 空字符串检查
            if value == '' or value == 'None' or value == 'null' or value == '-' or value == '--':
                return None

        # 使用 pd.to_numeric 强制转换，错误转为 NaN
        try:
            # pd.to_numeric 可以处理字符串和数字类型
            num_value = pd.to_numeric(value, errors='coerce')
        except Exception:
            return None

        # 检查转换后是否为 NaN
        if pd.isna(num_value):
            return None

        # 检查异常值（市值单位：元）
        # A股最大市值约3万亿 = 3e12元，设置阈值为1e14（100万亿）
        if abs(num_value) > 1e14:  # 超过100万亿
            return None

        # 检查负值
        if num_value < 0:
            return None

        return num_value

    def fetch_market_cap_data(self, symbol, retry_count=0, max_retries=3, test_mode=False):
        """抓取单只股票的市值数据（总市值和流通市值）"""
        try:
            # 标准化股票代码为 baostock 格式
            original_symbol = symbol
            normalized_symbol = self.normalize_symbol(symbol)

            if original_symbol != normalized_symbol:
                logger.debug(f"股票代码标准化: {original_symbol} -> {normalized_symbol}")

            # 转换股票代码为 akshare 需要的格式（纯数字）
            ak_symbol = self.convert_code(normalized_symbol)
            logger.debug(f"股票代码转换: {symbol} -> {ak_symbol}")

            # 使用 akshare 的市值指标接口
            try:
                df = ak.stock_value_em(symbol=ak_symbol)
            except Exception as e:
                logger.error(f"{symbol}: akshare 接口调用失败: {e}")
                if retry_count < max_retries:
                    logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                    time.sleep(2)
                    return self.fetch_market_cap_data(symbol, retry_count + 1, max_retries, test_mode)
                else:
                    error_msg = f"akshare 接口调用失败: {str(e)[:100]}"
                    self.save_failed_symbol(symbol, error_msg, retry_count)
                    return None

            if df is None or df.empty:
                logger.warning(f"{symbol}: 未获取到市值数据")
                return []

            # 打印排查日志：检查字段名是否变更（无论test_mode）
            logger.info(f"[排查日志] {symbol} 接口返回 DataFrame 形状: {df.shape}")
            logger.info(f"[排查日志] 列名: {list(df.columns)}")
            if len(df) > 0:
                logger.info(f"[排查日志] 前两行数据:")
                logger.info(f"{df.head(2).to_string()}")
            else:
                logger.warning("[排查日志] 数据为空")

            # 测试模式：打印原始数据前5行
            if test_mode:
                print(f"\n[测试模式] {symbol} 原始数据前5行:")
                print(df.head())
                print(f"列名: {list(df.columns)}")

            logger.info(f"{symbol}: 获取 {len(df)} 条市值记录")
            logger.debug(f"{symbol}: DataFrame列名: {list(df.columns)}")

            # 数据清洗
            cleaned_data = []

            # 检查列名是否符合预期
            actual_columns = list(df.columns)

            # 尝试找到正确的列映射
            date_column = None
            total_market_cap_column = None
            float_market_cap_column = None

            for col in actual_columns:
                col_str = str(col)
                if col == '日期':
                    date_column = col
                elif col == '总市值':
                    total_market_cap_column = col
                elif col == '流通市值':
                    float_market_cap_column = col

            # 如果没找到标准列名，尝试模糊匹配
            if date_column is None:
                for col in actual_columns:
                    if '日期' in col:
                        date_column = col
                        break

            if total_market_cap_column is None:
                for col in actual_columns:
                    if '总市值' in col:
                        total_market_cap_column = col
                        break

            if float_market_cap_column is None:
                for col in actual_columns:
                    if '流通市值' in col:
                        float_market_cap_column = col
                        break

            # 检查必要的列是否存在
            if date_column is None:
                logger.error(f"{symbol}: 未找到日期字段，列名: {actual_columns}")
                return []

            if total_market_cap_column is None:
                logger.error(f"{symbol}: 未找到总市值字段，列名: {actual_columns}")
                return []

            # 流通市值列可能不存在（有些股票可能没有）
            has_float_market_cap = float_market_cap_column is not None

            # 处理数据
            for _, row in df.iterrows():
                # 获取日期
                trade_date = row[date_column]
                # 日期格式转换，确保为 YYYY-MM-DD
                if isinstance(trade_date, str):
                    # 尝试解析常见日期格式
                    try:
                        # 处理中文日期格式，如 "2023-01-01" 或 "2023年1月1日"
                        if '年' in trade_date:
                            trade_date = trade_date.replace('年', '-').replace('月', '-').replace('日', '')
                        # 标准化为 YYYY-MM-DD
                        dt = datetime.strptime(trade_date, '%Y-%m-%d')
                        trade_date = dt.strftime('%Y-%m-%d')
                    except Exception as date_err:
                        logger.warning(f"{symbol}: 日期格式解析失败 '{trade_date}': {date_err}")
                        continue
                elif isinstance(trade_date, pd.Timestamp):
                    trade_date = trade_date.strftime('%Y-%m-%d')
                elif hasattr(trade_date, 'strftime'):
                    # 其他日期类型
                    trade_date = trade_date.strftime('%Y-%m-%d')
                else:
                    logger.warning(f"{symbol}: 未知日期类型: {type(trade_date)}")
                    continue

                # 获取总市值（元）
                total_market_cap_raw = row[total_market_cap_column]

                # 获取流通市值（元，如果存在）
                float_market_cap_raw = None
                if has_float_market_cap:
                    float_market_cap_raw = row[float_market_cap_column]

                # 清洗数据
                total_market_cap_cleaned = self.clean_market_cap_value(total_market_cap_raw)
                float_market_cap_cleaned = self.clean_market_cap_value(float_market_cap_raw) if has_float_market_cap else None

                # 如果总市值为空，跳过该记录
                if total_market_cap_cleaned is None:
                    continue

                cleaned_data.append({
                    'code': normalized_symbol,
                    'trade_date': trade_date,
                    'total_market_cap': total_market_cap_cleaned,
                    'float_market_cap': float_market_cap_cleaned
                })

            # 测试模式：打印转换后数据前5行
            if test_mode and cleaned_data:
                print(f"\n[测试模式] {symbol} 转换后数据前5行:")
                for i, data in enumerate(cleaned_data[:5]):
                    float_cap_str = f", 流通市值={data['float_market_cap']:,.2f}元" if data['float_market_cap'] is not None else ""
                    print(f"  行{i+1}: {data['trade_date']}, 总市值={data['total_market_cap']:,.2f}元{float_cap_str}")

            return cleaned_data

        except Exception as e:
            error_msg = f"抓取异常: {str(e)}"
            logger.error(f"{symbol}: {error_msg}")

            if retry_count < max_retries:
                logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                time.sleep(2)
                return self.fetch_market_cap_data(symbol, retry_count + 1, max_retries, test_mode)
            else:
                self.save_failed_symbol(symbol, error_msg, retry_count)
                return None

    def fetch_historical_market_cap_from_baidu(self, symbol, period="全部"):
        """
        使用akshare的百度市值接口获取历史市值数据

        Parameters:
        -----------
        symbol : str
            股票代码（baostock格式，如 sh.600000）
        period : str
            时间周期：'近一年', '近三年', '近五年', '全部'，默认'全部'

        Returns:
        --------
        list of dict
            市值数据列表，格式：[{'trade_date': '2023-01-01', 'total_market_cap': 1000000000.0}]
        """
        try:
            # 转换股票代码为 akshare 需要的格式（纯数字）
            ak_symbol = self.convert_code(symbol)
            logger.debug(f"百度市值接口：{symbol} -> {ak_symbol}, period={period}")

            # 调用百度市值接口
            # 注意：ak.stock_zh_valuation_baidu 返回单位为亿元，需要转换为元
            df = ak.stock_zh_valuation_baidu(
                symbol=ak_symbol,
                indicator="总市值",
                period=period
            )

            if df is None or df.empty:
                logger.warning(f"{symbol}: 百度市值接口返回空数据")
                return []

            # 检查列名
            actual_columns = list(df.columns)
            logger.debug(f"{symbol}: 百度市值接口列名: {actual_columns}")

            # 预期列：date, value
            # 可能列名：'date', 'value' 或 '日期', '总市值'
            date_column = None
            value_column = None

            for col in actual_columns:
                col_str = str(col).lower()
                if 'date' in col_str or '日期' in col_str:
                    date_column = col
                elif 'value' in col_str or '总市值' in col_str:
                    value_column = col

            if date_column is None or value_column is None:
                logger.error(f"{symbol}: 百度市值接口列名异常，期望 'date' 和 'value' 列，实际: {actual_columns}")
                return []

            # 处理数据
            cleaned_data = []
            for _, row in df.iterrows():
                # 获取日期
                trade_date = row[date_column]
                if isinstance(trade_date, str):
                    try:
                        # 标准化日期格式
                        if '年' in trade_date:
                            trade_date = trade_date.replace('年', '-').replace('月', '-').replace('日', '')
                        dt = datetime.strptime(trade_date, '%Y-%m-%d')
                        trade_date = dt.strftime('%Y-%m-%d')
                    except Exception as date_err:
                        logger.warning(f"{symbol}: 日期格式解析失败 '{trade_date}': {date_err}")
                        continue
                elif isinstance(trade_date, pd.Timestamp):
                    trade_date = trade_date.strftime('%Y-%m-%d')
                elif hasattr(trade_date, 'strftime'):
                    trade_date = trade_date.strftime('%Y-%m-%d')
                else:
                    continue

                # 获取市值（单位：亿元）
                value = row[value_column]
                # 转换为元：乘以 1_0000_0000
                try:
                    # 清理数值
                    if pd.isna(value):
                        continue
                    if isinstance(value, str):
                        value = value.replace(',', '').strip()
                    total_market_cap = float(value) * 1_0000_0000  # 亿元转元
                except Exception as e:
                    logger.warning(f"{symbol}: 市值值转换失败 '{value}': {e}")
                    continue

                # 清洗市值值
                total_market_cap_cleaned = self.clean_market_cap_value(total_market_cap)
                if total_market_cap_cleaned is None:
                    continue

                cleaned_data.append({
                    'code': symbol,
                    'trade_date': trade_date,
                    'total_market_cap': total_market_cap_cleaned,
                    'float_market_cap': None  # 百度接口不提供流通市值
                })

            logger.info(f"{symbol}: 百度市值接口获取 {len(cleaned_data)} 条历史记录")
            return cleaned_data

        except Exception as e:
            logger.error(f"{symbol}: 百度市值接口调用失败: {e}")
            return []

    def backfill_market_cap(self, start_date=None, end_date=None, days=None, limit=None):
        """
        历史回填市值数据

        Parameters:
        -----------
        start_date : str or None
            开始日期 (YYYY-MM-DD)，如果为None，则使用 end_date - days
        end_date : str or None
            结束日期 (YYYY-MM-DD)，如果为None，则使用今天
        days : int or None
            回填天数，如果指定，则覆盖 start_date
        limit : int or None
            限制处理的股票数量（用于测试），如果为None则处理所有股票
        """
        logger.info("开始历史回填市值数据")

        # 1. 确定日期范围
        today = datetime.now().date()
        if end_date:
            try:
                end_dt = datetime.strptime(end_date, '%Y-%m-%d').date()
            except ValueError:
                logger.error(f"结束日期格式错误: {end_date}，应使用 YYYY-MM-DD 格式")
                return False
        else:
            end_dt = today

        if days:
            start_dt = end_dt - timedelta(days=days)
        elif start_date:
            try:
                start_dt = datetime.strptime(start_date, '%Y-%m-%d').date()
            except ValueError:
                logger.error(f"开始日期格式错误: {start_date}，应使用 YYYY-MM-DD 格式")
                return False
        else:
            # 默认回填最近30天
            start_dt = end_dt - timedelta(days=30)

        if start_dt >= end_dt:
            logger.error(f"开始日期 {start_dt} 必须早于结束日期 {end_dt}")
            return False

        logger.info(f"回填日期范围: {start_dt} 至 {end_dt}")

        # 2. 加载回填进度
        progress = self.load_backfill_progress()
        # 如果进度文件的日期范围不同，则重置进度
        if progress.get('start') != start_date or progress.get('end') != end_date:
            logger.info("日期范围变化，重置回填进度")
            progress = {
                "start": start_date,
                "end": end_date,
                "completed_codes": [],
                "failed_codes": []
            }
            self.save_backfill_progress(progress)

        # 3. 获取所有股票代码
        all_symbols = self.get_all_symbols()
        if not all_symbols:
            logger.error("未获取到股票代码列表")
            return False

        logger.info(f"总股票数: {len(all_symbols)}")

        # 4. 过滤已完成的代码（使用标准化代码比较）
        # 标准化已完成代码
        completed_set = set()
        for code in progress.get('completed_codes', []):
            normalized = self.normalize_symbol(code)
            completed_set.add(normalized)

        # 创建（原始代码，标准化代码）对列表
        symbol_pairs = []
        for orig_code in all_symbols:
            norm_code = self.normalize_symbol(orig_code)
            symbol_pairs.append((orig_code, norm_code))

        # 过滤已完成
        symbols_to_process = []
        for orig_code, norm_code in symbol_pairs:
            if norm_code not in completed_set:
                symbols_to_process.append(orig_code)

        logger.info(f"待处理股票数: {len(symbols_to_process)} (已完成: {len(completed_set)})")

        # 5. 限制股票数量（如果指定）
        if limit is not None and limit > 0:
            symbols_to_process = symbols_to_process[:limit]
            logger.info(f"限制处理前 {limit} 只股票")

        if not symbols_to_process:
            logger.info("所有股票已完成回填")
            return True

        # 6. 处理每只股票
        self.total_symbols = len(symbols_to_process)
        self.processed_symbols = 0
        self.start_time = time.time()

        for i, symbol in enumerate(symbols_to_process):
            stock_name = self.get_stock_name(symbol)
            display_code = self.convert_code(symbol)

            # 进度信息
            self.processed_symbols += 1
            progress_info = self.format_progress_info()

            logger.info(f"{progress_info} | {display_code} {stock_name}")

            # 尝试获取历史数据
            max_retries = 3
            success = False
            for retry in range(max_retries):
                try:
                    # 使用百度市值接口获取全部历史数据
                    historical_data = self.fetch_historical_market_cap_from_baidu(symbol, period="全部")
                    if historical_data is None:
                        logger.warning(f"{symbol}: 获取历史数据失败，重试 {retry+1}/{max_retries}")
                        time.sleep(2)
                        continue

                    # 筛选日期范围内的数据
                    filtered_data = []
                    for data in historical_data:
                        trade_date = data['trade_date']
                        try:
                            trade_dt = datetime.strptime(trade_date, '%Y-%m-%d').date()
                            if start_dt <= trade_dt <= end_dt:
                                filtered_data.append(data)
                        except ValueError:
                            continue

                    if not filtered_data:
                        logger.warning(f"{symbol}: 日期范围内无数据")
                        success = True  # 视为成功（无数据）
                        break

                    # 保存到数据库
                    saved_count = self.save_to_database(filtered_data)
                    logger.debug(f"{symbol}: 保存 {saved_count} 条记录")

                    success = True
                    break

                except Exception as e:
                    logger.warning(f"{symbol}: 第 {retry+1} 次尝试失败: {e}")
                    time.sleep(2)

            # 更新进度（存储标准化代码）
            norm_symbol = self.normalize_symbol(symbol)
            if success:
                progress['completed_codes'].append(norm_symbol)
            else:
                progress['failed_codes'].append(norm_symbol)
                logger.error(f"{symbol}: 重试 {max_retries} 次后仍失败")

            # 每处理完一只股票保存一次进度
            self.save_backfill_progress(progress)

            # 频率控制：每次请求后 sleep 0.3 秒
            time.sleep(0.3)

            # 每处理一批休息一下
            if (i + 1) % 100 == 0:
                logger.info(f"已处理 {i+1} 只股票，休息 30 秒...")
                time.sleep(30)

        # 6. 打印完成信息
        elapsed = time.time() - self.start_time
        logger.info(f"回填完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
        logger.info(f"成功: {len(progress['completed_codes'])}, 失败: {len(progress['failed_codes'])}")

        return True

    def save_to_database(self, market_cap_data):
        """保存市值数据到数据库"""
        if not market_cap_data:
            return 0

        try:
            with self.conn.cursor() as cursor:
                sql = """
                INSERT INTO stock_market_cap (
                    code, trade_date, total_market_cap, float_market_cap
                ) VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    total_market_cap = VALUES(total_market_cap),
                    float_market_cap = VALUES(float_market_cap)
                """

                records = []
                for data in market_cap_data:
                    records.append((
                        data['code'],
                        data['trade_date'],
                        data['total_market_cap'],
                        data['float_market_cap']
                    ))

                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                total_records = len(records)
                unchanged_count = total_records - affected_rows

                if affected_rows == 0:
                    logger.warning(f"数据库保存: 0 条记录受影响（所有 {total_records} 条记录数据与现有数据一致，无需更新）")
                else:
                    logger.info(f"数据库保存: 总记录 {total_records} 条，受影响 {affected_rows} 条（插入或更新），{unchanged_count} 条无变化")

                return affected_rows

        except Exception as e:
            logger.error(f"保存数据到数据库失败: {e}")
            self.conn.rollback()
            return 0

    def process_symbol(self, symbol):
        """处理单只股票（增量更新）"""
        try:
            stock_name = self.get_stock_name(symbol)

            # 1. 获取该股票在数据库中的最新日期
            latest_date = self.get_latest_trade_date_for_symbol(symbol)
            if latest_date:
                logger.debug(f"{symbol}: 数据库中最新的市值数据日期为 {latest_date}")
            else:
                logger.debug(f"{symbol}: 数据库中无市值数据，将全量插入")

            # 2. 抓取市值数据
            market_cap_data = self.fetch_market_cap_data(symbol)
            if market_cap_data is None:  # 抓取失败
                return False, 0

            # 3. 过滤数据：只保留日期 > latest_date 的记录
            if latest_date:
                original_count = len(market_cap_data)
                market_cap_data = [data for data in market_cap_data
                                 if data['trade_date'] > latest_date]
                filtered_count = len(market_cap_data)
                logger.debug(f"{symbol}: 过滤后保留 {filtered_count}/{original_count} 条新数据")
            else:
                filtered_count = len(market_cap_data)
                logger.debug(f"{symbol}: 全量数据 {filtered_count} 条")

            # 如果没有新数据，跳过保存
            if not market_cap_data:
                logger.info(f"{symbol}: 无新数据需要更新")
                self.save_progress(symbol, 0, 'no_new_data')
                return True, 0

            # 4. 保存到数据库
            saved_count = self.save_to_database(market_cap_data)

            # 5. 保存进度（可选，记录实际插入条数）
            self.save_progress(symbol, len(market_cap_data), 'success')

            # 6. 显示进度
            self.processed_symbols += 1
            progress_info = self.format_progress_info()

            # 显示纯数字代码（如 600519 而不是 sh.600519）
            display_code = self.convert_code(symbol)
            logger.info(f"{progress_info} | {display_code} {stock_name} | 新增{len(market_cap_data)}条")

            return True, len(market_cap_data)

        except Exception as e:
            logger.error(f"{symbol}: 处理异常: {e}")
            self.save_failed_symbol(symbol, str(e), 0)
            return False, 0

    def fetch_cross_section_via_baidu(self, target_date=None):
        """
        用百度接口逐只股票抓取当日市值，替代东方财富横截面接口。
        target_date: 目标日期 YYYY-MM-DD，默认今天
        """
        if target_date is None:
            target_date = datetime.now().strftime('%Y-%m-%d')

        logger.info(f"开始百度接口横截面抓取，目标日期: {target_date}")

        # 获取所有股票代码（过滤指数）
        all_symbols = self.get_all_symbols()
        if not all_symbols:
            logger.error("未获取到股票代码列表")
            return False

        self.total_symbols = len(all_symbols)
        self.processed_symbols = 0
        self.start_time = time.time()

        success_count = 0
        fail_count = 0
        total_saved = 0

        for i, symbol in enumerate(all_symbols):
            self.processed_symbols += 1

            try:
                # 复用已有的百度接口方法，取近一年数据
                data = self.fetch_historical_market_cap_from_baidu(symbol, period="近一年")

                if not data:
                    fail_count += 1
                    continue

                # 只保留 target_date 当天或之前最近一条记录
                target_dt = datetime.strptime(target_date, '%Y-%m-%d').date()
                matched = [
                    d for d in data
                    if datetime.strptime(d['trade_date'], '%Y-%m-%d').date() <= target_dt
                ]

                if not matched:
                    fail_count += 1
                    continue

                # 取最近一条，日期改为 target_date
                latest = max(matched, key=lambda x: x['trade_date'])
                latest['trade_date'] = target_date  # 统一写入目标日期

                saved = self.save_to_database([latest])
                total_saved += saved
                success_count += 1

            except Exception as e:
                logger.warning(f"{symbol}: 抓取失败: {e}")
                fail_count += 1

            # 进度日志（每100只打印一次）
            if (i + 1) % 100 == 0:
                progress_info = self.format_progress_info()
                logger.info(f"{progress_info} | 成功:{success_count} 失败:{fail_count}")

            # 频率控制
            time.sleep(0.3)
            if (i + 1) % 300 == 0:
                logger.info("已处理300只，休息30秒...")
                time.sleep(30)

        elapsed = time.time() - self.start_time
        logger.info(f"百度横截面抓取完成: 成功{success_count}只，失败{fail_count}只，"
                    f"保存{total_saved}条，耗时{elapsed:.0f}秒")
        return success_count > 0

    def fetch_cross_section_market_cap(self, target_date=None):
        """
        使用横截面接口抓取全市场单日市值数据

        Parameters:
        -----------
        target_date : str or None
            目标日期，格式: YYYY-MM-DD。如果为None或为今日，使用实时接口。
            如果是历史日期，尝试获取该日期的横截面数据（可能不可用）。

        Returns:
        --------
        bool
            是否成功
        """
        try:
            logger.info(f"开始横截面市值数据抓取，目标日期: {target_date or '今日'}")
            if target_date is None or target_date == datetime.now().strftime('%Y-%m-%d'):
                logger.info("横截面优先策略：抓取当日全市场数据，强制使用 ak.stock_zh_a_spot_em() 接口")

            # 检查目标日期是否为历史日期（横截面接口通常只提供实时数据）
            if target_date:
                try:
                    target_dt = datetime.strptime(target_date, '%Y-%m-%d').date()
                    today = datetime.now().date()
                    if target_dt < today:
                        logger.warning(f"目标日期 {target_date} 是历史日期，横截面接口可能无法获取历史数据，将尝试使用实时接口")
                except ValueError:
                    logger.error(f"日期格式错误: {target_date}，应使用 YYYY-MM-DD 格式")
                    return False

            # 检查akshare是否支持横截面接口
            try:
                # 直接调用横截面接口
                df = ak.stock_zh_a_spot_em()

                if df is None or df.empty:
                    logger.error("横截面接口返回空数据")
                    logger.info("尝试使用stock_daily计算市值作为备用方案...")
                    try:
                        return self.calculate_market_cap_from_stock_daily(target_date)
                    except Exception as fallback_error:
                        logger.error(f"备用方案也失败: {fallback_error}")
                        return False

                logger.info(f"横截面接口获取到 {len(df)} 条股票数据")

                # 检查必要的列是否存在
                required_columns = ['代码', '总市值', '流通市值']
                missing_columns = [col for col in required_columns if col not in df.columns]
                if missing_columns:
                    logger.warning(f"横截面接口缺少列: {missing_columns}，可用列: {list(df.columns)}")
                    # 尝试模糊匹配列名
                    code_column = None
                    total_cap_column = None
                    float_cap_column = None

                    for col in df.columns:
                        col_str = str(col)
                        if '代码' in col_str:
                            code_column = col
                        elif '总市值' in col_str:
                            total_cap_column = col
                        elif '流通市值' in col_str:
                            float_cap_column = col

                    if not code_column or not total_cap_column:
                        logger.error("无法找到必要的代码和总市值列")
                        return False
                else:
                    code_column = '代码'
                    total_cap_column = '总市值'
                    float_cap_column = '流通市值'

                # 准备数据
                market_cap_data = []
                success_count = 0
                failed_count = 0

                for _, row in df.iterrows():
                    try:
                        # 获取股票代码
                        raw_code = row[code_column]
                        # 标准化代码
                        normalized_symbol = self.normalize_symbol(raw_code)

                        # 过滤指数代码：sh.000 (上证指数) 和 sz.399 (深证指数)
                        if normalized_symbol.startswith(('sh.000', 'sz.399')):
                            logger.debug(f"跳过指数代码: {normalized_symbol}")
                            failed_count += 1
                            continue

                        # 获取总市值
                        total_cap_raw = row[total_cap_column]
                        total_cap_cleaned = self.clean_market_cap_value(total_cap_raw)

                        if total_cap_cleaned is None:
                            logger.debug(f"{normalized_symbol}: 总市值数据无效")
                            failed_count += 1
                            continue

                        # 获取流通市值（如果有）
                        float_cap_cleaned = None
                        if float_cap_column:
                            float_cap_raw = row[float_cap_column] if float_cap_column in row else None
                            float_cap_cleaned = self.clean_market_cap_value(float_cap_raw)

                        # 确定交易日期
                        trade_date = target_date
                        if not trade_date:
                            # 使用今天日期
                            trade_date = datetime.now().strftime('%Y-%m-%d')

                        market_cap_data.append({
                            'code': normalized_symbol,
                            'trade_date': trade_date,
                            'total_market_cap': total_cap_cleaned,
                            'float_market_cap': float_cap_cleaned
                        })
                        success_count += 1

                    except Exception as e:
                        logger.debug(f"处理股票数据失败: {e}")
                        failed_count += 1
                        continue

                logger.info(f"横截面数据准备完成: 成功 {success_count} 条，失败 {failed_count} 条")

                if not market_cap_data:
                    logger.error("无有效市值数据可保存")
                    logger.info("尝试使用stock_daily计算市值作为备用方案...")
                    try:
                        return self.calculate_market_cap_from_stock_daily(target_date)
                    except Exception as fallback_error:
                        logger.error(f"备用方案也失败: {fallback_error}")
                        return False

                # 保存到数据库
                saved_count = self.save_to_database(market_cap_data)
                logger.info(f"横截面市值数据保存完成，受影响 {saved_count} 条记录（插入或更新）")

                return True

            except Exception as e:
                logger.error(f"横截面接口调用失败: {e}")
                logger.info("尝试使用stock_daily计算市值作为备用方案...")
                try:
                    return self.calculate_market_cap_from_stock_daily(target_date)
                except Exception as fallback_error:
                    logger.error(f"备用方案也失败: {fallback_error}")
                    return False

        except Exception as e:
            logger.error(f"横截面市值抓取异常: {e}")
            logger.info("尝试使用stock_daily计算市值作为备用方案...")
            try:
                return self.calculate_market_cap_from_stock_daily(target_date)
            except Exception as fallback_error:
                logger.error(f"备用方案也失败: {fallback_error}")
                return False

    def calculate_market_cap_from_stock_daily(self, target_date):
        """
        从 stock_daily 的 close × total_share 计算市值，写入 stock_market_cap 表

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否成功
        """
        try:
            logger.info(f"开始从stock_daily计算市值，日期: {target_date}")

            if not self.conn:
                logger.error("数据库未连接")
                return False

            with self.conn.cursor() as cursor:
                # 读取stock_daily数据：symbol, close, total_share
                # 过滤条件：非指数、close>0、total_share>0
                sql_read = """
                    SELECT symbol, close, total_share
                    FROM stock_daily
                    WHERE trade_date = %s
                      AND total_share IS NOT NULL
                      AND total_share > 0
                      AND close IS NOT NULL
                      AND close > 0
                      AND symbol NOT LIKE 'sh.000%%'
                      AND symbol NOT LIKE 'sz.399%%'
                """
                cursor.execute(sql_read, (target_date,))
                rows = cursor.fetchall()

                if not rows:
                    logger.warning(f"日期 {target_date} 无有效stock_daily数据（需有close和total_share）")
                    return False

                logger.info(f"找到 {len(rows)} 条有效记录用于计算市值")

                # 准备插入数据
                market_cap_data = []
                for row in rows:
                    symbol = row['symbol']
                    close = row['close']
                    total_share = row['total_share']

                    # 计算总市值：close × total_share × 10000
                    # total_share单位：万股，乘以10000转换为股
                    total_market_cap = close * total_share * 10000

                    market_cap_data.append({
                        'code': symbol,
                        'trade_date': target_date,
                        'total_market_cap': total_market_cap,
                        'float_market_cap': None  # 流通市值暂不计算
                    })

                # 批量插入stock_market_cap表
                if market_cap_data:
                    sql_insert = """
                    INSERT INTO stock_market_cap (
                        code, trade_date, total_market_cap, float_market_cap
                    ) VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        total_market_cap = VALUES(total_market_cap),
                        float_market_cap = VALUES(float_market_cap)
                    """

                    records = []
                    for data in market_cap_data:
                        records.append((
                            data['code'],
                            data['trade_date'],
                            data['total_market_cap'],
                            data['float_market_cap']
                        ))

                    cursor.executemany(sql_insert, records)
                    self.conn.commit()

                    affected_rows = cursor.rowcount
                    total_records = len(market_cap_data)
                    unchanged_count = total_records - affected_rows
                    logger.info(f"从stock_daily计算市值完成: 总记录 {total_records} 条，受影响 {affected_rows} 条（插入或更新），{unchanged_count} 条无变化")
                    return True
                else:
                    logger.warning("无有效市值数据可插入")
                    return False

        except Exception as e:
            logger.error(f"从stock_daily计算市值失败: {e}")
            if self.conn:
                self.conn.rollback()
            return False

    def print_statistics(self):
        """打印统计信息"""
        try:
            with self.conn.cursor() as cursor:
                # 1. 总记录数
                cursor.execute("SELECT COUNT(*) as total FROM stock_market_cap")
                total_records = cursor.fetchone()['total']

                # 2. 覆盖股票数
                cursor.execute("SELECT COUNT(DISTINCT code) as stock_count FROM stock_market_cap")
                stock_count = cursor.fetchone()['stock_count']

                # 3. 数据日期范围
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_market_cap")
                date_range = cursor.fetchone()

                # 4. 贵州茅台最近5条数据
                moutai_code = 'sh.600519'
                cursor.execute("""
                    SELECT code, trade_date, total_market_cap, float_market_cap
                    FROM stock_market_cap
                    WHERE code = %s
                    ORDER BY trade_date DESC
                    LIMIT 5
                """, (moutai_code,))
                moutai_data = cursor.fetchall()

                print(f"\n{'='*60}")
                print(f"市值数据统计")
                print(f"{'='*60}")
                print(f"总记录数: {total_records:,} 条")
                print(f"覆盖股票数: {stock_count} 只")
                if date_range['min_date'] and date_range['max_date']:
                    print(f"数据日期范围: {date_range['min_date']} 至 {date_range['max_date']}")
                else:
                    print(f"数据日期范围: 无数据")

                if moutai_data:
                    print(f"\n{moutai_code} 最近5条市值数据:")
                    for i, row in enumerate(moutai_data, 1):
                        total_cap_formatted = f"{row['total_market_cap']:,.2f}" if row['total_market_cap'] else "NULL"
                        float_cap_formatted = f"{row['float_market_cap']:,.2f}" if row['float_market_cap'] else "NULL"
                        print(f"  {i}. {row['trade_date']}: 总市值={total_cap_formatted}元, 流通市值={float_cap_formatted}元")
                else:
                    print(f"\n{moutai_code}: 未找到数据")

                return True

        except Exception as e:
            logger.error(f"打印统计信息失败: {e}")
            return False

    def run(self, test_mode=False, test_symbol=None, cross_section_date=None):
        """
        运行抓取任务

        Parameters:
        -----------
        test_mode : bool
            测试模式
        test_symbol : str or None
            测试股票代码
        cross_section_date : str or None
            横截面模式日期（YYYY-MM-DD），如果提供则使用横截面接口
        """
        logger.info("市值数据抓取工具")
        logger.info("=" * 60)

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 登录 baostock
            if not self.login_baostock():
                return False

            try:
                # 横截面模式
                if cross_section_date:
                    logger.info(f"横截面模式启动，目标日期: {cross_section_date}")
                    success = self.fetch_cross_section_via_baidu(cross_section_date)

                    # 打印统计信息
                    if success:
                        self.print_statistics()

                    return success

                # 3. 获取所有股票代码（个股增量模式）
                all_symbols = self.get_all_symbols()
                if not all_symbols:
                    logger.error("未获取到股票代码列表")
                    return False

                # 加载无新数据的股票记录，用于跳过（仅非测试模式）
                no_new_data_symbols = set()
                if not test_mode and os.path.exists(PROGRESS_FILE):
                    no_new_data_symbols = self.load_no_new_data_symbols()
                    if no_new_data_symbols:
                        logger.info(f"跳过 {len(no_new_data_symbols)} 只无新数据股票")

                # 4. 加载进度（仅用于记录，不用于跳过）
                processed_symbols = self.load_progress()
                logger.info(f"已处理过 {len(processed_symbols)} 只股票（进度文件）")

                # 5. 确定待处理的股票（增量更新模式下处理所有股票）
                symbols_to_process = all_symbols.copy()
                if not test_mode:
                    symbols_to_process = [s for s in symbols_to_process if s not in no_new_data_symbols]
                logger.info(f"将处理 {len(symbols_to_process)} 只股票（增量更新模式）")

                # 测试模式：只处理测试股票
                if test_mode:
                    if test_symbol:
                        test_symbols = [test_symbol]
                    else:
                        # 默认测试贵州茅台
                        test_symbols = ['sh.600519']

                    symbols_to_process = [s for s in symbols_to_process if s in test_symbols]
                    if not symbols_to_process:
                        symbols_to_process = test_symbols

                    logger.info(f"测试模式: 只处理 {len(symbols_to_process)} 只股票")

                self.total_symbols = len(symbols_to_process)
                self.processed_symbols = 0

                if not symbols_to_process:
                    logger.info("所有股票已处理完成")
                    return True

                # 6. 分批处理股票
                for i, symbol in enumerate(symbols_to_process):
                    # 处理股票
                    success, record_count = self.process_symbol(symbol)

                    # 频率控制
                    if i < len(symbols_to_process) - 1:  # 不是最后一只
                        time.sleep(SLEEP_BETWEEN_STOCKS)

                        # 每处理一批休息一下
                        if (i + 1) % BATCH_SIZE == 0:
                            logger.info(f"已处理 {i+1} 只股票，休息 {SLEEP_AFTER_BATCH} 秒...")
                            time.sleep(SLEEP_AFTER_BATCH)

                # 7. 打印完成信息
                elapsed = time.time() - self.start_time
                logger.info(f"任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")

                # 8. 打印失败统计
                if os.path.exists(FAILED_FILE):
                    with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                        failed_count = sum(1 for line in f if line.strip() and not line.startswith('#'))

                    if failed_count > 0:
                        logger.warning(f"有 {failed_count} 只股票处理失败，请查看 {FAILED_FILE}")

                # 9. 打印详细统计信息
                self.print_statistics()

                return True

            finally:
                # 登出 baostock
                self.logout_baostock()

        finally:
            # 关闭数据库连接
            self.close_db()

def main():
    """主函数"""
    import argparse
    logger = logging.getLogger(__name__)

    parser = argparse.ArgumentParser(description='抓取股票市值数据（总市值、流通市值）')
    parser.add_argument('command', nargs='?', default='fetch', choices=['test', 'fetch'],
                       help='运行命令: test (测试模式) 或 fetch (全量抓取)')
    parser.add_argument('--symbol', type=str, help='指定测试的股票代码（如 sh.600519）')
    parser.add_argument('--force', action='store_true', help='忽略进度文件，重新处理所有股票')
    parser.add_argument('--clean', action='store_true', help='清空进度和失败记录文件')
    parser.add_argument('--date', type=str, help='横截面模式日期 (YYYY-MM-DD)，如 2026-03-30，使用横截面接口快速抓取')
    parser.add_argument('--backfill', action='store_true', help='历史回填模式')
    parser.add_argument('--start', type=str, help='回填开始日期 (YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='回填结束日期 (YYYY-MM-DD)')
    parser.add_argument('--days', type=int, help='回填天数（从结束日期往前推）')
    parser.add_argument('--test', type=str, nargs='?', const='sh.600519', help='测试百度市值接口（可选股票代码，如 600000）')
    parser.add_argument('--limit', type=int, help='限制回填的股票数量（用于测试）')

    args = parser.parse_args()

    # 清空文件（如果指定）
    if args.clean:
        for file_path in [PROGRESS_FILE, FAILED_FILE]:
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                    print(f"已删除: {file_path}")
                except Exception as e:
                    print(f"删除文件失败 {file_path}: {e}")
        return 0

    # 强制模式：删除进度文件
    if args.force:
        if os.path.exists(PROGRESS_FILE):
            try:
                os.remove(PROGRESS_FILE)
                print(f"已删除进度文件: {PROGRESS_FILE}")
            except Exception as e:
                print(f"删除进度文件失败: {e}")

    # 运行抓取器
    fetcher = MarketCapFetcher()

    # 设置模式
    test_mode = args.command == 'test'
    test_symbol = args.symbol
    cross_section_date = args.date

    # 1. 测试百度接口模式（--test 参数）
    if args.test is not None:
        logger.info("测试百度市值接口模式")
        # 标准化股票代码
        if args.test == 'sh.600519':  # 默认值
            test_code = 'sh.600519'
        else:
            # 用户提供的代码，可能没有市场前缀
            test_code = fetcher.normalize_symbol(args.test)
        logger.info(f"测试股票代码: {test_code}")

        # 连接数据库
        if not fetcher.connect_db():
            return 1

        try:
            # 测试百度接口
            data = fetcher.fetch_historical_market_cap_from_baidu(test_code, period="近一年")
            if data:
                print(f"\n[百度接口测试] 获取到 {len(data)} 条记录:")
                for i, record in enumerate(data[:10]):  # 显示前10条
                    print(f"  {i+1}. {record['trade_date']}: 总市值={record['total_market_cap']:,.2f}元")
            else:
                print(f"[百度接口测试] 未获取到数据")
            return 0
        finally:
            fetcher.close_db()

    # 2. 历史回填模式（--backfill 参数）
    if args.backfill:
        logger.info("历史回填模式")
        # 连接数据库
        if not fetcher.connect_db():
            return 1

        try:
            success = fetcher.backfill_market_cap(
                start_date=args.start,
                end_date=args.end,
                days=args.days,
                limit=args.limit
            )
            return 0 if success else 1
        finally:
            fetcher.close_db()

    # 3. 横截面模式（--date 参数）
    if cross_section_date:
        logger.info(f"使用百度接口横截面模式，日期: {cross_section_date}")
        # 验证日期格式
        try:
            datetime.strptime(cross_section_date, '%Y-%m-%d')
        except ValueError:
            logger.error(f"日期格式错误，应使用 YYYY-MM-DD 格式: {cross_section_date}")
            return 1
        success = fetcher.run(cross_section_date=cross_section_date)
    else:
        # 4. 默认模式
        if args.command == 'test':
            # 旧的测试模式（使用 stock_value_em 接口）
            logger.info("使用旧的测试模式（stock_value_em 接口）")
            success = fetcher.run(test_mode=True, test_symbol=test_symbol)
        else:
            # 默认：横截面模式（今日）
            logger.info("使用百度接口横截面模式（今日）")
            today = datetime.now().strftime('%Y-%m-%d')
            success = fetcher.run(cross_section_date=today)

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())