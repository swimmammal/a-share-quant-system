#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取全量A股融资融券（两融）交易数据
使用 akshare 抓取个股融资融券数据，存储到 stock_margin_trading 表
历史数据从2010-03-31开始（融资融券试点启动日）
"""

import akshare as ak
import pymysql
import pandas as pd
import os
import sys
import time
import re
from datetime import datetime, timedelta
from dotenv import load_dotenv
import logging
import random
import argparse

# 设置代理环境变量（避免akshare连接问题）
os.environ['NO_PROXY'] = 'eastmoney.com,push2his.eastmoney.com,gtimg.cn,qq.com'

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 文件路径
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'margin_trading_progress.log')
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'failed_margin_trading.log')

# 频率控制（提高抓取速度）
SLEEP_BETWEEN_DATES = 1.0   # 秒（从3.0秒减少，进一步提高速度）
SLEEP_AFTER_BATCH = 5       # 秒（每抓取100个休息5秒）
BATCH_SIZE = 100

# 融资融券试点开始日期
MARGIN_START_DATE = "2010-03-31"

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class MarginTradingFetcher:
    """融资融券数据抓取器"""

    def __init__(self):
        """初始化抓取器"""
        self.conn = None
        self.total_dates = 0
        self.processed_dates = 0
        self.start_time = None
        self.failed_dates = {}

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
        """创建融资融券表（如果不存在）"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_margin_trading (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        -- 融资数据（借钱买股票）
                        margin_balance DECIMAL(20,2),           -- 融资余额（元）
                        margin_buy_amount DECIMAL(20,2),       -- 融资买入额（元）
                        margin_repay_amount DECIMAL(20,2),     -- 融资偿还额（元）
                        margin_net_buy DECIMAL(20,2),          -- 融资净买入（融资买入额-偿还额）
                        -- 融券数据（借股票卖出）
                        short_balance DECIMAL(20,2),           -- 融券余量（股）
                        short_sell_amount DECIMAL(20,2),       -- 融券卖出量（股）
                        short_repay_amount DECIMAL(20,2),      -- 融券偿还量（股）
                        short_net_sell DECIMAL(20,2),          -- 融券净卖出（卖出量-偿还量）
                        -- 汇总数据
                        total_balance DECIMAL(20,2),          -- 融资融券余额（元）
                        UNIQUE KEY uk_code_date (code, trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """)
                self.conn.commit()
                logger.info("stock_margin_trading 表已创建或已存在")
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
        从 fetch_fund_flow.py 复制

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
                    if code.startswith('6') or code.startswith('9') or code.startswith('5'):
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

    def load_progress(self):
        """加载进度记录"""
        processed_dates = set()

        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            parts = line.split('|')
                            if len(parts) >= 1:
                                date_str = parts[0].strip()
                                processed_dates.add(date_str)

                logger.info(f"从进度文件加载 {len(processed_dates)} 个已处理日期")
            except Exception as e:
                logger.error(f"加载进度文件失败: {e}")

        return processed_dates

    def save_progress(self, date, record_count, status='success'):
        """保存进度记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(PROGRESS_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{date}|{record_count}|{status}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存进度失败: {e}")

    def save_failed_date(self, date, error_msg, retry_count):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{date}|{error_msg}|{retry_count}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def get_trading_dates(self):
        """从stock_daily获取有量价数据的交易日期"""
        try:
            with self.conn.cursor() as cursor:
                # 获取stock_daily表中所有不重复的交易日，从2010-03-31开始
                cursor.execute("""
                    SELECT DISTINCT trade_date FROM stock_daily
                    WHERE trade_date >= %s
                    ORDER BY trade_date
                """, (MARGIN_START_DATE,))
                dates = [row['trade_date'].strftime('%Y-%m-%d') for row in cursor.fetchall()]
                self.total_dates = len(dates)
                logger.info(f"从数据库获取到 {self.total_dates} 个交易日（从 {MARGIN_START_DATE} 开始）")
                return dates
        except Exception as e:
            logger.error(f"获取交易日期失败: {e}")
            return []

    def clean_data_value(self, value, field_name):
        """清洗数据值"""
        import pandas as pd

        # 检查是否为NaN或None
        if value is None:
            return None

        if isinstance(value, float) and pd.isna(value):
            return None

        if isinstance(value, str) and (value == '' or value == 'None' or value == 'null' or value == '-' or value == '--'):
            return None

        try:
            # 如果是字符串，清理并转换
            if isinstance(value, str):
                # 处理中文单位：亿、万
                if '亿' in value:
                    # 例如："1.2亿" -> 120000000
                    value = value.replace('亿', '')
                    try:
                        num_value = float(value) * 1e8
                        return num_value
                    except:
                        pass
                elif '万' in value:
                    # 例如："12000万" -> 120000000
                    value = value.replace('万', '')
                    try:
                        num_value = float(value) * 1e4
                        return num_value
                    except:
                        pass

                # 移除逗号、空格和其他符号
                value = value.replace(',', '').replace(' ', '').strip()

                # 空字符串检查
                if value == '' or value == '-':
                    return None

            # 转换为数值
            try:
                num_value = float(value)
            except:
                # 如果不是数字，返回None
                return None

            # 检查异常值
            if field_name.endswith('_balance') and abs(num_value) > 1e12:  # 超过1万亿
                return None

            if field_name.endswith('_amount') and abs(num_value) > 1e12:  # 超过1万亿
                return None

            return num_value

        except (ValueError, TypeError):
            return None

    def format_progress_info(self):
        """格式化进度信息"""
        if self.total_dates == 0 or self.processed_dates == 0:
            return ""

        percentage = (self.processed_dates / self.total_dates) * 100

        # 计算预计剩余时间
        if self.start_time and self.processed_dates > 0:
            elapsed = time.time() - self.start_time
            time_per_date = elapsed / self.processed_dates
            remaining_dates = self.total_dates - self.processed_dates
            remaining_seconds = time_per_date * remaining_dates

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

        return f"[{percentage:.1f}%] {self.processed_dates}/{self.total_dates} | 预计剩余: {remaining_str}"

    def fetch_margin_detail(self, date, market, retry_count=0, max_retries=3):
        """抓取指定日期和市场的融资融券明细数据"""
        try:
            # 转换日期格式：YYYY-MM-DD → YYYYMMDD
            date_ak = date.replace('-', '')

            if market == 'sz':
                # 深交所
                df = ak.stock_margin_detail_szse(date=date_ak)
            elif market == 'sh':
                # 上交所
                df = ak.stock_margin_detail_sse(date=date_ak)
            else:
                logger.error(f"未知市场: {market}")
                return []

            if df is None or df.empty:
                logger.debug(f"{date} {market}: 未获取到融资融券明细数据")
                return []

            logger.debug(f"{date} {market}: 获取 {len(df)} 条记录，列名: {list(df.columns)}")

            # 解析DataFrame
            margin_data = self._parse_margin_df(df, date, market)
            return margin_data

        except Exception as e:
            error_msg = f"抓取异常: {str(e)}"
            logger.error(f"{date} {market}: {error_msg}")

            if retry_count < max_retries:
                logger.info(f"{date} {market}: 第 {retry_count+1} 次重试...")
                time.sleep(random.uniform(5, 10) * (retry_count + 1))
                return self.fetch_margin_detail(date, market, retry_count + 1, max_retries)
            else:
                self.save_failed_date(date, error_msg, retry_count)
                return []

    def _parse_margin_df(self, df, date, market):
        """解析融资融券DataFrame"""
        margin_data = []

        # 定义字段映射（关键词模糊匹配）
        field_keywords = {
            'code': ['证券代码', '股票代码', '代码', 'symbol'],
            'margin_balance': ['融资余额', '融资余额（元）', '融资余额(元)', '融资余额元'],
            'margin_buy_amount': ['融资买入额', '融资买入', '融资买入（元）', '融资买入(元)'],
            'margin_repay_amount': ['融资偿还额', '融资偿还', '融资偿还（元）', '融资偿还(元)'],
            'margin_net_buy': ['融资净买入', '融资净买', '净买入'],
            'short_balance': ['融券余量', '融券余额量', '融券余量（股）', '融券余量(股)'],
            'short_sell_amount': ['融券卖出量', '融券卖出', '融券卖出（股）', '融券卖出(股)'],
            'short_repay_amount': ['融券偿还量', '融券偿还', '融券偿还（股）', '融券偿还(股)'],
            'short_net_sell': ['融券净卖出', '融券净卖', '净卖出'],
            'total_balance': ['融资融券余额', '合计余额', '余额合计', '融资融券余额（元）']
        }

        # 构建列名映射
        column_mapping = {}
        for field, keywords in field_keywords.items():
            column_mapping[field] = None
            for col in df.columns:
                col_str = str(col).lower()
                for keyword in keywords:
                    if keyword.lower() in col_str:
                        column_mapping[field] = col
                        break
                if column_mapping[field]:
                    break

        logger.debug(f"{date} {market}: 列名映射: {column_mapping}")

        # 检查必要字段
        if column_mapping['code'] is None:
            logger.warning(f"{date} {market}: 未找到股票代码字段，列名: {list(df.columns)}")
            # 尝试使用第一列作为代码
            if len(df.columns) > 0:
                column_mapping['code'] = df.columns[0]
                logger.info(f"{date} {market}: 使用第一列作为代码字段: {column_mapping['code']}")
            else:
                logger.error(f"{date} {market}: 数据框没有列")
                return []

        for _, row in df.iterrows():
            # 获取股票代码
            raw_code = row[column_mapping['code']] if column_mapping['code'] else None

            if raw_code is None:
                continue

            # 标准化股票代码
            code_str = str(raw_code).strip()
            # akshare返回的代码是纯数字，如 600519
            normalized_code = self.normalize_symbol(code_str)

            # 提取字段值
            data_record = {
                'code': normalized_code,
                'trade_date': date
            }

            for field, col_name in column_mapping.items():
                if field == 'code':
                    continue  # 已经处理过

                value = None
                if col_name and col_name in df.columns:
                    value = row[col_name]

                # 清洗数据
                cleaned_value = self.clean_data_value(value, field)
                data_record[field] = cleaned_value

            margin_data.append(data_record)

        return margin_data

    def save_to_database(self, margin_data):
        """保存融资融券数据到数据库"""
        if not margin_data:
            return 0

        try:
            with self.conn.cursor() as cursor:
                sql = """
                INSERT INTO stock_margin_trading (
                    code, trade_date,
                    margin_balance, margin_buy_amount, margin_repay_amount, margin_net_buy,
                    short_balance, short_sell_amount, short_repay_amount, short_net_sell,
                    total_balance
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    margin_balance = VALUES(margin_balance),
                    margin_buy_amount = VALUES(margin_buy_amount),
                    margin_repay_amount = VALUES(margin_repay_amount),
                    margin_net_buy = VALUES(margin_net_buy),
                    short_balance = VALUES(short_balance),
                    short_sell_amount = VALUES(short_sell_amount),
                    short_repay_amount = VALUES(short_repay_amount),
                    short_net_sell = VALUES(short_net_sell),
                    total_balance = VALUES(total_balance)
                """

                records = []
                for data in margin_data:
                    records.append((
                        data['code'],
                        data['trade_date'],
                        data.get('margin_balance'),
                        data.get('margin_buy_amount'),
                        data.get('margin_repay_amount'),
                        data.get('margin_net_buy'),
                        data.get('short_balance'),
                        data.get('short_sell_amount'),
                        data.get('short_repay_amount'),
                        data.get('short_net_sell'),
                        data.get('total_balance')
                    ))

                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                return affected_rows

        except Exception as e:
            logger.error(f"保存数据到数据库失败: {e}")
            self.conn.rollback()
            return 0

    def process_date(self, date):
        """处理单个日期"""
        try:
            logger.info(f"处理日期: {date}")

            # 分别获取深交所和上交所数据
            sz_data = self.fetch_margin_detail(date, 'sz')
            sh_data = self.fetch_margin_detail(date, 'sh')

            # 合并数据
            all_data = sz_data + sh_data

            if not all_data:
                logger.warning(f"{date}: 未获取到任何数据")
                self.save_progress(date, 0, 'no_data')
                return True, 0

            # 保存到数据库
            saved_count = self.save_to_database(all_data)

            # 保存进度
            self.save_progress(date, len(all_data), 'success')

            # 显示进度
            self.processed_dates += 1
            progress_info = self.format_progress_info()

            logger.info(f"{progress_info} | {date} | 获取{len(all_data)}条记录")

            return True, len(all_data)

        except Exception as e:
            logger.error(f"{date}: 处理异常: {e}")
            self.save_failed_date(date, str(e), 0)
            return False, 0

    def run(self, test_mode=False):
        """运行抓取任务"""
        logger.info("融资融券数据抓取工具")
        logger.info("=" * 60)

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 登录 baostock (检查akshare可用性)
            if not self.login_baostock():
                return False

            try:
                # 3. 获取所有交易日期
                all_dates = self.get_trading_dates()
                if not all_dates:
                    logger.error("未获取到交易日期列表")
                    return False

                # 4. 加载进度
                processed_dates = self.load_progress()

                # 5. 确定待处理的日期
                dates_to_process = []
                for date in all_dates:
                    if date not in processed_dates:
                        dates_to_process.append(date)

                logger.info(f"需要处理 {len(dates_to_process)} 个日期 (已处理 {len(processed_dates)} 个)")

                # 测试模式：只处理最近5天
                if test_mode:
                    recent_dates = dates_to_process[-5:] if len(dates_to_process) >= 5 else dates_to_process
                    dates_to_process = recent_dates
                    logger.info(f"测试模式: 只处理最近 {len(dates_to_process)} 个日期")

                self.total_dates = len(dates_to_process)
                self.processed_dates = 0

                if not dates_to_process:
                    logger.info("所有日期已处理完成")
                    return True

                # 6. 分批处理日期
                for i, date in enumerate(dates_to_process):
                    # 处理日期
                    success, record_count = self.process_date(date)

                    # 频率控制
                    if i < len(dates_to_process) - 1:  # 不是最后一天
                        time.sleep(random.uniform(SLEEP_BETWEEN_DATES, SLEEP_BETWEEN_DATES * 1.5))

                        # 每处理一批休息一下
                        if (i + 1) % BATCH_SIZE == 0:
                            logger.info(f"已处理 {i+1} 个日期，休息 {SLEEP_AFTER_BATCH} 秒...")
                            time.sleep(SLEEP_AFTER_BATCH)

                # 7. 打印完成信息
                elapsed = time.time() - self.start_time
                logger.info(f"任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")

                # 8. 打印失败统计
                if os.path.exists(FAILED_FILE):
                    with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                        failed_count = sum(1 for line in f if line.strip() and not line.startswith('#'))

                    if failed_count > 0:
                        logger.warning(f"有 {failed_count} 个日期处理失败，请查看 {FAILED_FILE}")

                # 9. 打印详细统计信息
                self.print_statistics()

                return True

            finally:
                # 登出 baostock
                self.logout_baostock()

        finally:
            # 关闭数据库连接
            self.close_db()

    def print_statistics(self):
        """打印统计信息"""
        try:
            with self.conn.cursor() as cursor:
                # 1. 总记录数
                cursor.execute("SELECT COUNT(*) as total FROM stock_margin_trading")
                total_records = cursor.fetchone()['total']

                # 2. 覆盖股票数
                cursor.execute("SELECT COUNT(DISTINCT code) as stock_count FROM stock_margin_trading")
                stock_count = cursor.fetchone()['stock_count']

                # 3. 数据日期范围
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_margin_trading")
                date_range = cursor.fetchone()

                # 4. 深交所vs上交所数据量统计
                cursor.execute("""
                    SELECT
                        SUM(CASE WHEN code LIKE 'sh.%' THEN 1 ELSE 0 END) as sh_count,
                        SUM(CASE WHEN code LIKE 'sz.%' THEN 1 ELSE 0 END) as sz_count,
                        COUNT(*) as total
                    FROM stock_margin_trading
                """)
                market_stats = cursor.fetchone()

                # 5. 随机抽取 sh.600519 和 sz.000001 最近3条数据
                sample_codes = ['sh.600519', 'sz.000001']

                print(f"\n{'='*60}")
                print(f"融资融券数据统计")
                print(f"{'='*60}")
                print(f"总记录数: {total_records:,} 条")
                print(f"覆盖股票数: {stock_count} 只")
                print(f"数据日期范围: {date_range['min_date']} 至 {date_range['max_date']}")
                print(f"市场分布: 上交所 {market_stats['sh_count']:,} 条，深交所 {market_stats['sz_count']:,} 条")

                for code in sample_codes:
                    cursor.execute("""
                        SELECT code, trade_date,
                               margin_balance, margin_buy_amount, margin_net_buy,
                               short_balance, short_sell_amount, short_net_sell,
                               total_balance
                        FROM stock_margin_trading
                        WHERE code = %s
                        ORDER BY trade_date DESC
                        LIMIT 3
                    """, (code,))
                    sample_data = cursor.fetchall()

                    if sample_data:
                        print(f"\n{code} 最近3条融资融券数据:")
                        for i, row in enumerate(sample_data):
                            print(f"  {row['trade_date']}:")
                            if row['margin_balance']:
                                print(f"    融资余额: {row['margin_balance']:,.2f}元")
                            if row['margin_buy_amount']:
                                print(f"    融资买入: {row['margin_buy_amount']:,.2f}元")
                            if row['margin_net_buy']:
                                print(f"    融资净买: {row['margin_net_buy']:,.2f}元")
                            if row['short_balance']:
                                print(f"    融券余量: {row['short_balance']:,.2f}股")
                            if row['short_sell_amount']:
                                print(f"    融券卖出: {row['short_sell_amount']:,.2f}股")
                            if row['short_net_sell']:
                                print(f"    融券净卖: {row['short_net_sell']:,.2f}股")
                            if row['total_balance']:
                                print(f"    合计余额: {row['total_balance']:,.2f}元")
                    else:
                        print(f"\n{code}: 未找到数据")

                return True

        except Exception as e:
            logger.error(f"打印统计信息失败: {e}")
            return False


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='抓取股票融资融券数据')
    parser.add_argument('command', nargs='?', default='fetch', choices=['test', 'fetch'],
                       help='运行命令: test (测试模式) 或 fetch (全量抓取)')
    parser.add_argument('--force', action='store_true', help='忽略进度文件，重新处理所有日期')
    parser.add_argument('--clean', action='store_true', help='清空进度和失败记录文件')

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
    fetcher = MarginTradingFetcher()
    logger.info("开始融资融券数据抓取")

    # 设置模式
    test_mode = args.command == 'test'

    success = fetcher.run(test_mode=test_mode)

    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())