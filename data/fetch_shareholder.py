#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取全量A股机构持股汇总数据
使用 akshare 的 stock_institute_hold() 接口获取机构持股汇总数据
存储到 stock_institution_hold 表
字段：trade_date (截止日期), symbol (股票代码), inst_count (机构家数), inst_hold_ratio (机构持股比例), inst_hold_nums (机构持股数量)
复合唯一主键：(trade_date, symbol)
按季度滚动抓取，季度格式为 YYYYQ (如 20241 表示2024年Q1)
接口列名：['股票代码', '股票简称', '机构家数', '机构家数变化', '持股总数', '持股总数变化', '持股比例', '持股比例变化']
"""

import akshare as ak
import pymysql
import pandas as pd
import os
import sys
import time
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
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'institution_hold_progress.log')
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'failed_institution_hold.log')

# 频率控制（季度接口调用间隔）
SLEEP_BETWEEN_QUARTERS = 2  # 秒

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class InstitutionHoldFetcher:
    """机构持股汇总数据抓取器（按季度截面抓取）"""

    def __init__(self):
        """初始化抓取器"""
        self.conn = None
        self.start_time = None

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

    def ensure_table_exists(self):
        """确保 stock_institution_hold 表存在"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_institution_hold (
                        trade_date VARCHAR(8) NOT NULL COMMENT '截止日期，格式YYYYMMDD',
                        symbol VARCHAR(20) NOT NULL COMMENT '股票代码，baostock格式',
                        inst_count INT COMMENT '机构家数',
                        inst_hold_ratio DECIMAL(10, 4) COMMENT '机构持股比例(%)',
                        inst_hold_nums BIGINT COMMENT '机构持股数量(股)',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        PRIMARY KEY (trade_date, symbol),
                        INDEX idx_symbol (symbol),
                        INDEX idx_trade_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """)
                self.conn.commit()
                logger.info("stock_institution_hold 表已就绪")
                return True
        except Exception as e:
            logger.error(f"创建表失败: {e}")
            return False

    def normalize_symbol(self, symbol):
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

    def quarter_str_to_date(self, quarter_str):
        """
        将季度字符串 (YYYYQ) 转换为季度末日期 (YYYYMMDD)

        Parameters:
        -----------
        quarter_str : str
            季度字符串，格式如 "20241" (2024年Q1), "20242" (2024年Q2)

        Returns:
        --------
        str
            季度末日期，格式 "YYYYMMDD"
        """
        if not quarter_str or len(quarter_str) != 5:
            raise ValueError(f"无效的季度字符串: {quarter_str}")

        year = int(quarter_str[:4])
        quarter = int(quarter_str[4])

        if quarter == 1:
            return f"{year}0331"
        elif quarter == 2:
            return f"{year}0630"
        elif quarter == 3:
            return f"{year}0930"
        elif quarter == 4:
            return f"{year}1231"
        else:
            raise ValueError(f"无效的季度: {quarter}，应为 1-4")

    def date_to_quarter_str(self, date_str):
        """
        将日期字符串 (YYYYMMDD) 转换为季度字符串 (YYYYQ)

        Parameters:
        -----------
        date_str : str
            日期字符串，格式 "YYYYMMDD"

        Returns:
        --------
        str
            季度字符串，格式 "YYYYQ"
        """
        if not date_str or len(date_str) != 8:
            raise ValueError(f"无效的日期字符串: {date_str}")

        year = int(date_str[:4])
        month = int(date_str[4:6])

        if month <= 3:
            quarter = 1
        elif month <= 6:
            quarter = 2
        elif month <= 9:
            quarter = 3
        else:
            quarter = 4

        return f"{year}{quarter}"

    def get_quarter_dates(self, start_year=2020, start_quarter=1):
        """
        生成从指定年份季度开始的季度字符串列表 (YYYYQ 格式)

        Parameters:
        -----------
        start_year : int
            起始年份
        start_quarter : int
            起始季度 (1-4)

        Returns:
        --------
        list of str
            季度字符串列表，如 ["20241", "20242", ...]
        """
        from datetime import datetime
        quarters = []
        current_year = datetime.now().year
        for year in range(start_year, current_year + 1):
            for quarter in range(1, 5):
                if year == start_year and quarter < start_quarter:
                    continue
                quarter_str = f"{year}{quarter}"
                quarters.append(quarter_str)
        return quarters

    def get_latest_quarter_date(self):
        """
        获取最近一个季度字符串 (YYYYQ 格式)
        如果当前日期离季度末很近（15天内），使用上个季度
        返回格式："20251" (2025年Q1)
        """
        from datetime import datetime
        today = datetime.now()
        year = today.year
        month = today.month
        day = today.day

        # 确定当前季度
        if month <= 3:
            current_quarter = 1
        elif month <= 6:
            current_quarter = 2
        elif month <= 9:
            current_quarter = 3
        else:
            current_quarter = 4

        # 季度末日期映射
        quarter_end_days = {1: 31, 2: 30, 3: 30, 4: 31}
        quarter_end_months = {1: 3, 2: 6, 3: 9, 4: 12}

        # 检查是否已过当前季度末日15天
        quarter_end_month = quarter_end_months[current_quarter]
        quarter_end_day = quarter_end_days[current_quarter]
        quarter_end_date = datetime(year, quarter_end_month, quarter_end_day)

        # 如果当前日期在季度末日之后15天内，使用上一个季度
        if (today - quarter_end_date).days <= 15 and (today - quarter_end_date).days >= 0:
            # 使用上一个季度
            if current_quarter == 1:
                return f"{year-1}4"
            else:
                return f"{year}{current_quarter-1}"
        elif today < quarter_end_date:
            # 还没到季度末，使用上一个季度
            if current_quarter == 1:
                return f"{year-1}4"
            else:
                return f"{year}{current_quarter-1}"
        else:
            # 已过季度末15天，使用当前季度
            return f"{year}{current_quarter}"

    def fetch_quarter_data(self, quarter_str):
        """
        抓取指定季度的机构持股汇总数据
        使用 akshare 的 stock_institute_hold() 接口

        Parameters:
        -----------
        quarter_str : str
            季度字符串，格式 "20241" (2024年Q1)

        Returns:
        --------
        DataFrame or None
            机构持股汇总数据，失败返回None
        """
        try:
            logger.info(f"抓取 {quarter_str} 季度机构持股汇总数据")
            df = ak.stock_institute_hold(symbol=quarter_str)

            if df is None or df.empty:
                logger.warning(f"{quarter_str}: 接口返回空数据")
                return None

            logger.info(f"{quarter_str}: 获取 {len(df)} 条记录")
            # 打印列名用于调试
            logger.info(f"{quarter_str} 列名: {list(df.columns)}")
            logger.debug(f"{quarter_str} 前2行数据:\n{df.head(2)}")

            return df

        except Exception as e:
            logger.error(f"{quarter_str}: 抓取失败: {e}")
            self.save_failed_quarter(quarter_str, str(e))
            return None

    def clean_data_value(self, value, field_name):
        """
        清洗数据值

        Parameters:
        -----------
        value : any
            原始值
        field_name : str
            字段名，用于特殊处理

        Returns:
        --------
        cleaned value or None
        """
        if value is None:
            return None

        if pd.isna(value):
            return None

        # 处理字符串
        if isinstance(value, str):
            value = value.strip()
            if value == '' or value == '-' or value == '--' or value == 'None':
                return None

            # 移除逗号、百分号等
            value = value.replace(',', '').replace('%', '')

        # 尝试转换为数值
        try:
            if field_name == 'inst_count':
                return int(float(value)) if value else None
            elif field_name == 'inst_hold_ratio':
                return float(value) if value else None
            elif field_name == 'inst_hold_nums':
                # 持股数量可能是小数（亿股），暂存为浮点数，如果小于100可能是比例值，返回None
                num = float(value) if value else None
                if num is not None and num < 100:
                    # 可能是比例值（百分比）或小数，不确定单位，暂不存储
                    return None
                return int(num) if num else None
            else:
                return float(value) if value else None
        except (ValueError, TypeError):
            return None

    def process_quarter_data(self, df, quarter_str):
        """
        处理季度数据，清洗并转换为数据库记录

        Parameters:
        -----------
        df : DataFrame
            AKShare 返回的 DataFrame
        quarter_str : str
            季度字符串 "YYYYQ"

        Returns:
        --------
        list of dict
            记录列表，每个元素为字典
        """
        if df is None or df.empty:
            return []

        # 将季度字符串转换为季度末日期
        try:
            quarter_date = self.quarter_str_to_date(quarter_str)
        except Exception as e:
            logger.error(f"{quarter_str}: 季度字符串转换失败: {e}")
            return []

        records = []

        # 新接口的列名（根据 AKShare stock_institute_hold() 接口）
        # 实际列名可能因AKShare版本而异，使用关键词匹配
        column_mapping = {
            'symbol': ['股票代码', '证券代码', '代码', 'symbol'],
            'inst_count': ['机构家数', '机构数', '机构数量', '家数'],
            'inst_hold_nums': ['持股总数', '持股数量', '持股数', '数量', '持股'],
            'inst_hold_ratio': ['占流通股本比例', '流通股', '占流通', '持股比例', '比例']
        }

        # 查找实际列名
        actual_columns = {}
        for field, candidates in column_mapping.items():
            found = None
            for col in df.columns:
                col_str = str(col)
                for cand in candidates:
                    if cand in col_str:
                        found = col
                        break
                if found:
                    break
            actual_columns[field] = found
            if found:
                logger.debug(f"{quarter_str}: 字段 {field} 匹配到列: {found}")
            else:
                logger.warning(f"{quarter_str}: 未找到字段 {field} 的列，候选: {candidates}")

        # 如果没有找到必要的列，尝试使用前几列
        if not actual_columns.get('symbol') and len(df.columns) > 0:
            actual_columns['symbol'] = df.columns[0]
            logger.info(f"{quarter_str}: 使用第一列作为股票代码: {actual_columns['symbol']}")

        if not actual_columns.get('symbol'):
            logger.error(f"{quarter_str}: 无法确定股票代码列，放弃处理")
            return []

        # 如果 inst_hold_nums 和 inst_hold_ratio 匹配到同一列，需要去重
        if (actual_columns.get('inst_hold_nums') and actual_columns.get('inst_hold_ratio') and
            actual_columns['inst_hold_nums'] == actual_columns['inst_hold_ratio']):
            logger.warning(f"{quarter_str}: inst_hold_nums 和 inst_hold_ratio 匹配到同一列，尝试重新分配")
            # 尝试为 inst_hold_ratio 寻找其他包含'流通'或'比例'的列
            ratio_col = None
            for col in df.columns:
                col_str = str(col)
                if col == actual_columns['inst_hold_nums']:
                    continue
                if '流通' in col_str or '比例' in col_str or '占' in col_str:
                    ratio_col = col
                    break
            if ratio_col:
                actual_columns['inst_hold_ratio'] = ratio_col
                logger.info(f"{quarter_str}: 重新分配 inst_hold_ratio 到列: {ratio_col}")
            else:
                # 无法找到其他列，将 inst_hold_nums 设为 None
                logger.warning(f"{quarter_str}: 无法找到独立的持股比例列，inst_hold_nums 将使用持股比例列的值")
                # 保持现状，但后续处理时需要注意

        # 强制使用位置映射确保正确的列
        # 列顺序通常为：0:股票代码, 1:股票简称, 2:机构家数, 3:机构家数变化, 4:持股数量, 5:持股数量变化, 6:持股比例, 7:持股比例变化
        if len(df.columns) > 6:
            # 确保 inst_hold_nums 使用第4列（索引4），inst_hold_ratio 使用第6列（索引6）
            expected_positions = {
                'inst_hold_nums': 4,
                'inst_hold_ratio': 6
            }
            for field, expected_idx in expected_positions.items():
                current_col = actual_columns.get(field)
                expected_col = df.columns[expected_idx]
                if current_col != expected_col:
                    logger.info(f"{quarter_str}: 强制映射 {field}: {current_col} -> {expected_col}")
                    actual_columns[field] = expected_col
        else:
            logger.warning(f"{quarter_str}: 列数不足，无法使用位置映射")

        # 位置映射备用方案（如果某些字段未找到）
        # 列顺序通常为：0:股票代码, 1:股票简称, 2:机构家数, 3:机构家数变化, 4:持股数量, 5:持股数量变化, 6:持股比例, 7:持股比例变化
        if not actual_columns.get('inst_count') and len(df.columns) > 2:
            actual_columns['inst_count'] = df.columns[2]
            logger.info(f"{quarter_str}: 使用位置映射 inst_count -> 列{2}: {actual_columns['inst_count']}")
        if not actual_columns.get('inst_hold_nums') and len(df.columns) > 4:
            actual_columns['inst_hold_nums'] = df.columns[4]
            logger.info(f"{quarter_str}: 使用位置映射 inst_hold_nums -> 列{4}: {actual_columns['inst_hold_nums']}")
        if not actual_columns.get('inst_hold_ratio') and len(df.columns) > 6:
            actual_columns['inst_hold_ratio'] = df.columns[6]
            logger.info(f"{quarter_str}: 使用位置映射 inst_hold_ratio -> 列{6}: {actual_columns['inst_hold_ratio']}")

        # 处理每一行
        for idx, row in df.iterrows():
            try:
                # 获取股票代码
                symbol_raw = row[actual_columns['symbol']]
                if pd.isna(symbol_raw):
                    continue

                # 标准化股票代码
                symbol = self.normalize_symbol(str(symbol_raw))

                # 跳过指数代码
                if symbol.startswith('sh.000') or symbol.startswith('sz.399'):
                    continue

                # 解析机构家数
                inst_count = None
                if actual_columns.get('inst_count'):
                    inst_count = self.clean_data_value(row[actual_columns['inst_count']], 'inst_count')

                # 解析持股数量
                inst_hold_nums = None
                if actual_columns.get('inst_hold_nums'):
                    inst_hold_nums = self.clean_data_value(row[actual_columns['inst_hold_nums']], 'inst_hold_nums')

                # 解析持股比例
                inst_hold_ratio = None
                if actual_columns.get('inst_hold_ratio'):
                    inst_hold_ratio = self.clean_data_value(row[actual_columns['inst_hold_ratio']], 'inst_hold_ratio')

                records.append({
                    'trade_date': quarter_date,  # 存储季度末日期 YYYYMMDD
                    'symbol': symbol,
                    'inst_count': inst_count,
                    'inst_hold_ratio': inst_hold_ratio,
                    'inst_hold_nums': inst_hold_nums
                })

            except Exception as e:
                logger.debug(f"{quarter_str}: 处理第 {idx+1} 行失败: {e}")
                continue

        logger.info(f"{quarter_str}: 处理完成 {len(records)} 条记录")
        return records

    def save_to_database(self, records):
        """保存机构持股汇总数据到数据库"""
        if not records:
            return 0

        try:
            with self.conn.cursor() as cursor:
                sql = """
                INSERT INTO stock_institution_hold (
                    trade_date, symbol, inst_count, inst_hold_ratio, inst_hold_nums
                ) VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    inst_count = VALUES(inst_count),
                    inst_hold_ratio = VALUES(inst_hold_ratio),
                    inst_hold_nums = VALUES(inst_hold_nums)
                """

                values = []
                for data in records:
                    values.append((
                        data['trade_date'],
                        data['symbol'],
                        data['inst_count'],
                        data['inst_hold_ratio'],
                        data['inst_hold_nums']
                    ))

                cursor.executemany(sql, values)
                self.conn.commit()

                affected_rows = cursor.rowcount
                return affected_rows

        except Exception as e:
            logger.error(f"保存机构持股数据失败: {e}")
            if self.conn:
                self.conn.rollback()
            return 0

    def save_progress(self, quarter_date, record_count, status='success'):
        """保存进度记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(PROGRESS_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{quarter_date}|{record_count}|{status}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存进度失败: {e}")

    def save_failed_quarter(self, quarter_date, error_msg):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{quarter_date}|{error_msg}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def load_progress(self):
        """加载进度记录（已处理的季度）"""
        processed_quarters = set()

        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            parts = line.split('|')
                            if len(parts) >= 1:
                                quarter_str = parts[0].strip()
                                # 统一转换为 YYYYMMDD 格式
                                if len(quarter_str) == 5 and quarter_str[-1] in '1234' and quarter_str[:4].isdigit():
                                    # YYYYQ 格式，转换为 YYYYMMDD
                                    try:
                                        quarter_date = self.quarter_str_to_date(quarter_str)
                                        processed_quarters.add(quarter_date)
                                    except Exception:
                                        # 转换失败，原样存储
                                        processed_quarters.add(quarter_str)
                                else:
                                    # 假设是 YYYYMMDD 格式或其他格式，原样存储
                                    processed_quarters.add(quarter_str)

                logger.info(f"从进度文件加载 {len(processed_quarters)} 个已处理季度")
            except Exception as e:
                logger.error(f"加载进度文件失败: {e}")

        return processed_quarters

    def get_db_latest_quarter(self):
        """获取数据库中已有的最新季度"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT MAX(trade_date) as latest FROM stock_institution_hold")
                result = cursor.fetchone()
                return result['latest'] if result and result['latest'] else None
        except Exception as e:
            logger.error(f"获取数据库最新季度失败: {e}")
            return None

    def process_quarters(self, quarter_dates):
        """
        处理多个季度的机构持股数据

        Parameters:
        -----------
        quarter_dates : list of str
            季度字符串列表 (YYYYQ 格式)，如 ["20241", "20242"]

        Returns:
        --------
        tuple (success_count, total_count)
            成功处理的季度数，总季度数
        """
        success_count = 0
        total_count = len(quarter_dates)

        # 加载已处理的季度（从进度文件）
        processed_quarters = self.load_progress()

        for idx, quarter_str in enumerate(quarter_dates):
            logger.info(f"处理季度 {quarter_str} ({idx+1}/{total_count})")

            # 检查是否已处理过（将季度字符串转换为季度末日期进行比较）
            quarter_date_for_db = self.quarter_str_to_date(quarter_str)
            if quarter_date_for_db in processed_quarters:
                logger.info(f"{quarter_str}: 已处理过，跳过")
                continue

            # 抓取数据
            df = self.fetch_quarter_data(quarter_str)
            if df is None:
                logger.warning(f"{quarter_str}: 抓取失败，跳过")
                continue

            # 处理数据
            records = self.process_quarter_data(df, quarter_str)
            if not records:
                logger.warning(f"{quarter_str}: 无有效记录，跳过")
                self.save_failed_quarter(quarter_date_for_db, "无有效记录")
                continue

            # 保存到数据库
            saved = self.save_to_database(records)
            if saved > 0:
                logger.info(f"{quarter_str}: 保存 {saved} 条记录")
                self.save_progress(quarter_date_for_db, len(records), 'success')
                success_count += 1
            else:
                logger.warning(f"{quarter_str}: 保存失败")
                self.save_failed_quarter(quarter_date_for_db, "保存失败")

            # 频率控制
            if idx < total_count - 1:
                time.sleep(SLEEP_BETWEEN_QUARTERS)

        return success_count, total_count

    def run_full(self, start_year=2020, start_quarter=1):
        """
        全量抓取模式：从指定年份季度开始抓取所有历史季度

        Parameters:
        -----------
        start_year : int
            起始年份
        start_quarter : int
            起始季度 (1-4)

        Returns:
        --------
        bool
            是否成功
        """
        logger.info(f"全量抓取模式：从 {start_year}年Q{start_quarter} 开始")

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 确保表存在
            if not self.ensure_table_exists():
                return False

            # 3. 生成季度列表
            quarter_dates = self.get_quarter_dates(start_year, start_quarter)

            # 过滤掉未来季度（如果有）
            current_latest = self.get_latest_quarter_date()
            quarter_dates = [q for q in quarter_dates if q <= current_latest]

            if not quarter_dates:
                logger.info("没有需要处理的季度数据")
                return True

            logger.info(f"需要处理 {len(quarter_dates)} 个季度数据")

            # 4. 处理季度数据
            success_count, total_count = self.process_quarters(quarter_dates)

            # 5. 打印完成信息
            elapsed = time.time() - self.start_time
            logger.info(f"全量抓取完成! 成功 {success_count}/{total_count} 个季度，总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")

            # 6. 打印统计信息
            self.print_statistics()

            return success_count > 0

        finally:
            self.close_db()

    def run_update(self):
        """
        更新模式：自动判断最近财报季并补齐最新数据
        从数据库中已存在的最新季度开始，抓取直到当前最近季度
        """
        logger.info("更新模式：自动补齐最新季度数据")

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 确保表存在
            if not self.ensure_table_exists():
                return False

            # 3. 获取数据库最新季度和当前最近季度
            db_latest_date = self.get_db_latest_quarter()  # YYYYMMDD 格式
            current_latest = self.get_latest_quarter_date()  # YYYYQ 格式

            logger.info(f"数据库最新季度日期: {db_latest_date}, 当前最近季度: {current_latest}")

            if db_latest_date is None:
                # 数据库为空，从2020年第一季度开始
                logger.info("数据库为空，使用全量抓取模式")
                return self.run_full()

            # 4. 计算需要补齐的季度
            # 将数据库中的日期转换为季度字符串
            db_latest_quarter = self.date_to_quarter_str(db_latest_date)
            logger.info(f"数据库最新季度: {db_latest_quarter}")

            # 确定下一季度
            year = int(db_latest_quarter[:4])
            quarter = int(db_latest_quarter[4])

            if quarter == 4:
                next_quarter = 1
                next_year = year + 1
            else:
                next_quarter = quarter + 1
                next_year = year

            # 生成从下一季度开始的季度列表
            quarter_dates = self.get_quarter_dates(start_year=next_year, start_quarter=next_quarter)

            # 过滤掉超过当前最近季度的日期
            quarter_dates = [q for q in quarter_dates if q <= current_latest]

            if not quarter_dates:
                logger.info("已是最新数据，无需更新")
                return True

            logger.info(f"需要补齐 {len(quarter_dates)} 个季度的数据: {quarter_dates}")

            # 5. 处理季度数据
            success_count, total_count = self.process_quarters(quarter_dates)

            # 6. 打印完成信息
            elapsed = time.time() - self.start_time
            logger.info(f"更新完成! 成功 {success_count}/{total_count} 个季度，总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")

            # 7. 打印统计信息
            self.print_statistics()

            return success_count > 0

        finally:
            self.close_db()

    def run_test(self, test_quarter=None):
        """
        测试模式：抓取指定季度或最近季度的数据

        Parameters:
        -----------
        test_quarter : str or None
            测试季度，支持格式:
            - "YYYYQ": 20241 (2024年Q1)
            - "YYYYMMDD": 20240331 (2024年Q1末)
        """
        logger.info("测试模式")

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 确保表存在
            if not self.ensure_table_exists():
                return False

            # 3. 确定测试季度
            if test_quarter:
                # 尝试解析用户输入的格式
                if len(test_quarter) == 8 and test_quarter.isdigit():
                    # YYYYMMDD 格式，转换为 YYYYQ
                    quarter_str = self.date_to_quarter_str(test_quarter)
                elif len(test_quarter) == 5 and test_quarter[-1] in '1234' and test_quarter[:4].isdigit():
                    # YYYYQ 格式，直接使用
                    quarter_str = test_quarter
                else:
                    logger.error(f"无效的季度格式: {test_quarter}，请使用 YYYYQ 或 YYYYMMDD 格式")
                    return False
                quarter_dates = [quarter_str]
            else:
                # 默认测试最近一个季度
                quarter_dates = [self.get_latest_quarter_date()]

            logger.info(f"测试季度: {quarter_dates}")

            # 4. 处理季度数据
            success_count, total_count = self.process_quarters(quarter_dates)

            # 5. 打印完成信息
            elapsed = time.time() - self.start_time
            logger.info(f"测试完成! 成功 {success_count}/{total_count} 个季度，总耗时: {elapsed:.0f}秒")

            # 6. 打印测试数据
            if success_count > 0:
                # 将季度字符串转换为季度末日期用于查询数据库
                quarter_date_for_db = self.quarter_str_to_date(quarter_dates[0])
                self.print_test_data(quarter_date_for_db)

            return success_count > 0

        finally:
            self.close_db()

    def print_test_data(self, quarter_date):
        """打印测试季度的数据样本"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    SELECT symbol, inst_count, inst_hold_ratio, inst_hold_nums
                    FROM stock_institution_hold
                    WHERE trade_date = %s
                    ORDER BY inst_hold_ratio DESC NULLS LAST
                    LIMIT 10
                """, (quarter_date,))
                top_data = cursor.fetchall()

                cursor.execute("""
                    SELECT COUNT(*) as total
                    FROM stock_institution_hold
                    WHERE trade_date = %s
                """, (quarter_date,))
                total_result = cursor.fetchone()

                print(f"\n{'='*60}")
                print(f"测试季度 {quarter_date} 数据统计")
                print(f"{'='*60}")
                print(f"总记录数: {total_result['total']:,} 条")

                if top_data:
                    print(f"\n持股比例最高的10只股票:")
                    for i, row in enumerate(top_data, 1):
                        ratio_str = f"{row['inst_hold_ratio']:.2f}%" if row['inst_hold_ratio'] else 'N/A'
                        count_str = f"{row['inst_count']}家" if row['inst_count'] else 'N/A'
                        nums_str = f"{row['inst_hold_nums']:,}股" if row['inst_hold_nums'] else 'N/A'
                        print(f"  {i}. {row['symbol']}: 机构家数={count_str}, 持股比例={ratio_str}, 持股数量={nums_str}")

        except Exception as e:
            logger.error(f"打印测试数据失败: {e}")

    def print_statistics(self):
        """打印机构持股汇总数据统计"""
        try:
            with self.conn.cursor() as cursor:
                # 1. 总记录数
                cursor.execute("SELECT COUNT(*) as total FROM stock_institution_hold")
                total_records = cursor.fetchone()['total']

                # 2. 覆盖股票数
                cursor.execute("SELECT COUNT(DISTINCT symbol) as stock_count FROM stock_institution_hold")
                stock_count = cursor.fetchone()['stock_count']

                # 3. 报告期范围
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_institution_hold")
                date_range = cursor.fetchone()

                # 4. 季度数
                cursor.execute("SELECT COUNT(DISTINCT trade_date) as quarter_count FROM stock_institution_hold")
                quarter_count = cursor.fetchone()['quarter_count']

                # 5. 贵州茅台最新数据
                moutai_code = 'sh.600519'
                cursor.execute("""
                    SELECT trade_date, inst_count, inst_hold_ratio, inst_hold_nums
                    FROM stock_institution_hold
                    WHERE symbol = %s
                    ORDER BY trade_date DESC
                    LIMIT 1
                """, (moutai_code,))
                moutai_data = cursor.fetchone()

                print(f"\n{'='*60}")
                print(f"机构持股汇总数据统计")
                print(f"{'='*60}")
                print(f"总记录数: {total_records:,} 条")
                print(f"覆盖股票数: {stock_count} 只")
                print(f"季度数: {quarter_count} 个")
                if date_range['min_date'] and date_range['max_date']:
                    print(f"报告期范围: {date_range['min_date']} 至 {date_range['max_date']}")
                else:
                    print(f"报告期范围: 无数据")

                if moutai_data:
                    ratio_str = f"{moutai_data['inst_hold_ratio']:.2f}%" if moutai_data['inst_hold_ratio'] else 'N/A'
                    count_str = f"{moutai_data['inst_count']}家" if moutai_data['inst_count'] else 'N/A'
                    nums_str = f"{moutai_data['inst_hold_nums']:,}股" if moutai_data['inst_hold_nums'] else 'N/A'
                    print(f"\n贵州茅台({moutai_code})最新数据:")
                    print(f"  报告期: {moutai_data['trade_date']}")
                    print(f"  机构家数: {count_str}, 持股比例: {ratio_str}, 持股数量: {nums_str}")
                else:
                    print(f"\n贵州茅台({moutai_code}): 未找到数据")

                return True

        except Exception as e:
            logger.error(f"打印统计信息失败: {e}")
            return False


def main():
    """主函数"""
    import argparse

    parser = argparse.ArgumentParser(description='抓取机构持股汇总数据（按季度截面），使用 AKShare stock_institute_hold() 接口')
    parser.add_argument('command', nargs='?', default='update', choices=['full', 'update', 'test'],
                       help='运行命令: full (全量抓取), update (更新最新季度), test (测试模式)')
    parser.add_argument('--quarter', type=str, help='指定测试的季度，支持格式: YYYYQ (如 20241) 或 YYYYMMDD (如 20240331)')
    parser.add_argument('--start-year', type=int, default=2020, help='全量抓取的起始年份（默认2020）')
    parser.add_argument('--start-quarter', type=int, default=1, choices=[1,2,3,4], help='全量抓取的起始季度（1-4，默认1）')
    parser.add_argument('--force', action='store_true', help='忽略进度文件，重新处理所有季度')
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
    fetcher = InstitutionHoldFetcher()

    if args.command == 'full':
        success = fetcher.run_full(start_year=args.start_year, start_quarter=args.start_quarter)
    elif args.command == 'update':
        success = fetcher.run_update()
    elif args.command == 'test':
        success = fetcher.run_test(test_quarter=args.quarter)
    else:
        print(f"未知命令: {args.command}")
        return 1

    return 0 if success else 1


# 因子计算适配建议
# 在 dynamic_factor_engine.py 中可以利用 stock_institution_hold 表的新字段计算以下因子：
#
# 1. 机构增仓因子 (institution_increase_factor)
#    - 计算逻辑：本期机构家数 - 上期机构家数
#    - SQL 示例：
#        SELECT
#            a.symbol,
#            a.trade_date,
#            a.inst_count - COALESCE(b.inst_count, 0) as inst_count_change
#        FROM stock_institution_hold a
#        LEFT JOIN stock_institution_hold b
#            ON a.symbol = b.symbol
#            AND b.trade_date = (SELECT MAX(trade_date)
#                                FROM stock_institution_hold
#                                WHERE symbol = a.symbol
#                                AND trade_date < a.trade_date)
#
# 2. 机构抱团因子 (institution_concentration_factor)
#    - 计算逻辑：机构持股比例排名（按季度分组，计算百分位）
#    - SQL 示例：
#        SELECT
#            symbol,
#            trade_date,
#            inst_hold_ratio,
#            PERCENT_RANK() OVER (PARTITION BY trade_date ORDER BY inst_hold_ratio DESC) as inst_ratio_rank
#        FROM stock_institution_hold
#        WHERE inst_hold_ratio IS NOT NULL
#
# 3. 机构持股稳定性因子 (institution_stability_factor)
#    - 计算逻辑：连续N个季度机构家数变化的标准差或变异系数
#    - 反映机构持股的稳定性
#
# 4. 机构持股比例变化因子 (institution_ratio_change_factor)
#    - 计算逻辑：本期持股比例 - 上期持股比例
#    - 反映机构增减持力度
#
# 注意事项：
# - 确保在计算因子时处理缺失值（NULL）
# - 考虑使用窗口函数进行跨期计算
# - 因子值建议进行标准化（z-score）或分位化处理
# - 注意季度数据的非连续性，确保时间对齐

if __name__ == '__main__':
    sys.exit(main())