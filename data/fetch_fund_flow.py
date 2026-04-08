#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取全量A股资金流向数据
使用 akshare 抓取个股资金流向数据，存储到 stock_fund_flow 表
注意：baostock 不提供资金流向数据，改用 akshare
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
import os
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
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'fund_flow_progress.log')
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'failed_fund_flow.log')

# 频率控制（akshare 限速比 baostock 严）
SLEEP_BETWEEN_STOCKS = 3.0   # 秒
SLEEP_AFTER_BATCH = 120      # 秒
BATCH_SIZE = 100

# 数据源配置
# 可选值: 'eastmoney'（东方财富）| 'ths'（同花顺）| 'tencent'（腾讯财经）
DEFAULT_SOURCE = 'eastmoney'

# 各数据源限速（秒）
SLEEP_CONFIG = {
    'eastmoney': {'between': 3.0, 'batch': 120, 'batch_size': 100},
    'ths':       {'between': 2.0, 'batch': 60,  'batch_size': 150},
    'tencent':   {'between': 1.5, 'batch': 30,  'batch_size': 200},
}

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class FundFlowFetcher:
    """资金流向数据抓取器"""

    def __init__(self, source='eastmoney'):
        """初始化抓取器"""
        self.source = source
        cfg = SLEEP_CONFIG.get(source, SLEEP_CONFIG['eastmoney'])
        self.sleep_between = cfg['between']
        self.sleep_batch = cfg['batch']
        self.batch_size = cfg['batch_size']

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
        """创建资金流向表（如果不存在）"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_fund_flow (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        main_net_inflow DECIMAL(20,2),        -- 主力净流入（元）
                        main_net_inflow_rate DECIMAL(10,4),   -- 主力净流入占比%
                        super_large_net_inflow DECIMAL(20,2), -- 超大单净流入
                        super_large_net_inflow_rate DECIMAL(10,4),
                        large_net_inflow DECIMAL(20,2),       -- 大单净流入
                        large_net_inflow_rate DECIMAL(10,4),
                        medium_net_inflow DECIMAL(20,2),      -- 中单净流入
                        medium_net_inflow_rate DECIMAL(10,4),
                        small_net_inflow DECIMAL(20,2),       -- 小单净流入
                        small_net_inflow_rate DECIMAL(10,4),
                        UNIQUE KEY uk_code_date (code, trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """)
                self.conn.commit()
                logger.info("stock_fund_flow 表已创建或已存在")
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

    def format_symbol_for_akshare(self, symbol):
        """
        转换股票代码格式为 akshare 格式
        sh.600519 -> SH600519
        sz.000001 -> SZ000001
        600519 -> SH600519 (根据开头猜测)
        """
        if symbol.startswith('sh.'):
            return symbol.replace('sh.', 'SH')
        elif symbol.startswith('sz.'):
            return symbol.replace('sz.', 'SZ')
        elif symbol.startswith('bj.'):
            return symbol.replace('bj.', 'BJ')
        else:
            # 如果不是标准格式，尝试猜测
            if symbol.startswith('6') or symbol.startswith('9') or symbol.startswith('5'):
                return 'SH' + symbol
            else:
                return 'SZ' + symbol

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
                # 处理百分号
                if field_name.endswith('_rate') and '%' in value:
                    value = value.replace('%', '')

                # 处理中文单位：亿、万
                if field_name.endswith('_net_inflow'):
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

            # 检查异常值（金额单位：元）
            if field_name.endswith('_net_inflow') and abs(num_value) > 1e12:  # 超过1万亿
                return None

            if field_name.endswith('_rate') and abs(num_value) > 100:  # 百分比超过100%
                return None

            return num_value

        except (ValueError, TypeError):
            return None

    def fetch_fund_flow_ths(self, symbol):
        """同花顺资金流向，约60个交易日历史"""
        try:
            ak_symbol = self.convert_code(self.normalize_symbol(symbol))
            df = ak.stock_individual_fund_flow_ths(stock=ak_symbol)
            if df is None or df.empty:
                return []

            # 同花顺列名映射（实际列名以运行时为准，用关键词模糊匹配）
            # 预期列：日期、主力净流入、主力净占比、超大单净流入、超大单净占比
            #         大单净流入、大单净占比、中单净流入、中单净占比、小单净流入、小单净占比
            return self._parse_fund_flow_df(df, symbol)
        except Exception as e:
            logger.error(f"{symbol}: 同花顺接口失败: {e}")
            return None

    def fetch_fund_flow_tencent(self, symbol):
        """腾讯财经资金流向，通过直接请求接口获取"""
        import requests
        try:
            normalized = self.normalize_symbol(symbol)
            # 腾讯财经使用 sh600519 / sz000001 格式
            code = normalized.replace('.', '')  # sh.600519 -> sh600519

            url = (
                f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
                f"?param={code},day&_var=kline_dayqfq&req=1"
            )
            headers = {
                'Referer': 'https://gu.qq.com/',
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }

            # 尝试腾讯资金流向专用接口
            fund_url = (
                f"https://data.gtimg.cn/flashdata/hushen/latest/daily/"
                f"{code}.js"
            )

            # 腾讯主力资金接口
            money_url = (
                f"https://proxy.finance.qq.com/ifzqgtimg/stock/fund/capitalFlowDetail"
                f"?code={code}&type=day&count=100"
            )

            resp = requests.get(money_url, headers=headers, timeout=10)
            if resp.status_code != 200:
                logger.warning(f"{symbol}: 腾讯接口返回 {resp.status_code}")
                return None

            data = resp.json()
            # 腾讯返回结构因版本而异，尝试解析
            if not data or data.get('code') != 0:
                logger.warning(f"{symbol}: 腾讯接口无数据")
                return []

            records = []
            items = data.get('data', {}).get('list', [])
            for item in items:
                try:
                    record = {
                        'code': self.normalize_symbol(symbol),
                        'trade_date': item.get('date', ''),
                        'main_net_inflow': float(item.get('mainNetInflow', 0)) * 10000,  # 万元→元
                        'main_net_inflow_rate': float(item.get('mainNetInflowRate', 0)),
                        'super_large_net_inflow': float(item.get('superLargeNetInflow', 0)) * 10000,
                        'super_large_net_inflow_rate': float(item.get('superLargeNetInflowRate', 0)),
                        'large_net_inflow': float(item.get('largeNetInflow', 0)) * 10000,
                        'large_net_inflow_rate': float(item.get('largeNetInflowRate', 0)),
                        'medium_net_inflow': float(item.get('mediumNetInflow', 0)) * 10000,
                        'medium_net_inflow_rate': float(item.get('mediumNetInflowRate', 0)),
                        'small_net_inflow': float(item.get('smallNetInflow', 0)) * 10000,
                        'small_net_inflow_rate': float(item.get('smallNetInflowRate', 0)),
                    }
                    if record['trade_date']:
                        records.append(record)
                except (ValueError, TypeError):
                    continue

            logger.info(f"{symbol}: 腾讯财经获取 {len(records)} 条")
            return records

        except Exception as e:
            logger.error(f"{symbol}: 腾讯财经接口失败: {e}")
            return None

    def _parse_fund_flow_df(self, df, symbol):
        """
        通用 DataFrame 解析方法，复用现有的列名模糊匹配逻辑。
        将 fetch_fund_flow_data 中 424行之后的 cleaned_data 构建逻辑
        提取为此方法，供多数据源复用。
        逻辑与现有 fetch_fund_flow_data 中数据清洗部分完全一致，
        直接复制那段代码放到这里，入参改为 df 和 symbol，返回 cleaned_data。
        """
        # 标准化股票代码为 baostock 格式
        normalized_symbol = self.normalize_symbol(symbol)

        # 数据清洗
        cleaned_data = []

        # 定义字段映射（关键词模糊匹配）
        field_keywords = {
            'main_net_inflow': ['主力净流入', '主力', 'main'],
            'main_net_inflow_rate': ['主力净流入占比', '主力占比', 'main_rate'],
            'super_large_net_inflow': ['超大单净流入', '超大单', 'super'],
            'super_large_net_inflow_rate': ['超大单净流入占比', '超大单占比', 'super_rate'],
            'large_net_inflow': ['大单净流入', '大单', 'large'],
            'large_net_inflow_rate': ['大单净流入占比', '大单占比', 'large_rate'],
            'medium_net_inflow': ['中单净流入', '中单', 'medium'],
            'medium_net_inflow_rate': ['中单净流入占比', '中单占比', 'medium_rate'],
            'small_net_inflow': ['小单净流入', '小单', 'small'],
            'small_net_inflow_rate': ['小单净流入占比', '小单占比', 'small_rate']
        }

        # 日期字段关键词
        date_keywords = ['日期', 'date', '交易日期', '时间']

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

        # 查找日期列
        date_column = None
        for col in df.columns:
            col_str = str(col).lower()
            for keyword in date_keywords:
                if keyword in col_str:
                    date_column = col
                    break
            if date_column:
                break

        if date_column is None:
            logger.warning(f"{symbol}: 未找到日期字段，列名: {list(df.columns)}")
            # 尝试使用第一列作为日期
            if len(df.columns) > 0:
                date_column = df.columns[0]
                logger.info(f"{symbol}: 使用第一列作为日期字段: {date_column}")
            else:
                logger.error(f"{symbol}: 数据框没有列")
                return []

        logger.debug(f"{symbol}: 列名映射: {column_mapping}")
        logger.debug(f"{symbol}: 日期列: {date_column}")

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

            # 提取字段值
            data_record = {'code': normalized_symbol, 'trade_date': trade_date}

            for field, col_name in column_mapping.items():
                value = None
                if col_name and col_name in df.columns:
                    value = row[col_name]

                # 清洗数据
                cleaned_value = self.clean_data_value(value, field)
                data_record[field] = cleaned_value

            cleaned_data.append(data_record)

        return cleaned_data

    def fetch_fund_flow_data(self, symbol, retry_count=0, max_retries=3):
        """根据 self.source 路由到对应数据源"""
        if self.source == 'ths':
            result = self.fetch_fund_flow_ths(symbol)
            if result is None and retry_count < max_retries:
                time.sleep(random.uniform(self.sleep_between, self.sleep_between * 2))
                return self.fetch_fund_flow_data(symbol, retry_count + 1, max_retries)
            return result if result is not None else []

        elif self.source == 'tencent':
            result = self.fetch_fund_flow_tencent(symbol)
            if result is None and retry_count < max_retries:
                time.sleep(random.uniform(self.sleep_between, self.sleep_between * 2))
                return self.fetch_fund_flow_data(symbol, retry_count + 1, max_retries)
            return result if result is not None else []

        else:  # eastmoney（保留原有完整逻辑不变）
            # 原有东方财富逻辑原封不动保留在这里
            try:
                # 标准化股票代码为 baostock 格式
                original_symbol = symbol
                normalized_symbol = self.normalize_symbol(symbol)

                if original_symbol != normalized_symbol:
                    logger.debug(f"股票代码标准化: {original_symbol} -> {normalized_symbol}")

                # 转换股票代码为 akshare 需要的格式
                ak_symbol = self.convert_code(normalized_symbol)
                market = self.get_market(normalized_symbol)
                logger.debug(f"股票代码转换: {symbol} -> {ak_symbol} (market={market})")

                # 使用 akshare 的资金流向接口
                try:
                    df = ak.stock_individual_fund_flow(
                        stock=ak_symbol,
                        market=market
                    )
                except Exception as e:
                    logger.error(f"{symbol}: akshare 接口调用失败: {e}")
                    if retry_count < max_retries:
                        logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                        time.sleep(random.uniform(5, 10) * (retry_count + 1))
                        return self.fetch_fund_flow_data(symbol, retry_count + 1, max_retries)
                    else:
                        error_msg = f"akshare 接口调用失败: {str(e)[:100]}"
                        self.save_failed_symbol(symbol, error_msg, retry_count)
                        return None

                if df is None or df.empty:
                    logger.warning(f"{symbol}: 未获取到资金流向数据")
                    return []

                logger.info(f"{symbol}: 获取 {len(df)} 条资金流向记录")
                logger.debug(f"{symbol}: DataFrame列名: {list(df.columns)}")

                # 数据清洗
                cleaned_data = []

                # 定义字段映射（关键词模糊匹配）
                field_keywords = {
                    'main_net_inflow': ['主力净流入', '主力', 'main'],
                    'main_net_inflow_rate': ['主力净流入占比', '主力占比', 'main_rate'],
                    'super_large_net_inflow': ['超大单净流入', '超大单', 'super'],
                    'super_large_net_inflow_rate': ['超大单净流入占比', '超大单占比', 'super_rate'],
                    'large_net_inflow': ['大单净流入', '大单', 'large'],
                    'large_net_inflow_rate': ['大单净流入占比', '大单占比', 'large_rate'],
                    'medium_net_inflow': ['中单净流入', '中单', 'medium'],
                    'medium_net_inflow_rate': ['中单净流入占比', '中单占比', 'medium_rate'],
                    'small_net_inflow': ['小单净流入', '小单', 'small'],
                    'small_net_inflow_rate': ['小单净流入占比', '小单占比', 'small_rate']
                }

                # 日期字段关键词
                date_keywords = ['日期', 'date', '交易日期', '时间']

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

                # 查找日期列
                date_column = None
                for col in df.columns:
                    col_str = str(col).lower()
                    for keyword in date_keywords:
                        if keyword in col_str:
                            date_column = col
                            break
                    if date_column:
                        break

                if date_column is None:
                    logger.warning(f"{symbol}: 未找到日期字段，列名: {list(df.columns)}")
                    # 尝试使用第一列作为日期
                    if len(df.columns) > 0:
                        date_column = df.columns[0]
                        logger.info(f"{symbol}: 使用第一列作为日期字段: {date_column}")
                    else:
                        logger.error(f"{symbol}: 数据框没有列")
                        return []

                logger.debug(f"{symbol}: 列名映射: {column_mapping}")
                logger.debug(f"{symbol}: 日期列: {date_column}")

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

                    # 提取字段值
                    data_record = {'code': normalized_symbol, 'trade_date': trade_date}

                    for field, col_name in column_mapping.items():
                        value = None
                        if col_name and col_name in df.columns:
                            value = row[col_name]

                        # 清洗数据
                        cleaned_value = self.clean_data_value(value, field)
                        data_record[field] = cleaned_value

                    cleaned_data.append(data_record)

                return cleaned_data

            except Exception as e:
                error_msg = f"抓取异常: {str(e)}"
                logger.error(f"{symbol}: {error_msg}")

                if retry_count < max_retries:
                    logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                    time.sleep(random.uniform(5, 10) * (retry_count + 1))
                    return self.fetch_fund_flow_data(symbol, retry_count + 1, max_retries)
                else:
                    self.save_failed_symbol(symbol, error_msg, retry_count)
                    return None

    def save_to_database(self, fund_flow_data):
        """保存资金流向数据到数据库"""
        if not fund_flow_data:
            return 0

        try:
            with self.conn.cursor() as cursor:
                sql = """
                INSERT INTO stock_fund_flow (
                    code, trade_date,
                    main_net_inflow, main_net_inflow_rate,
                    super_large_net_inflow, super_large_net_inflow_rate,
                    large_net_inflow, large_net_inflow_rate,
                    medium_net_inflow, medium_net_inflow_rate,
                    small_net_inflow, small_net_inflow_rate
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    main_net_inflow = VALUES(main_net_inflow),
                    main_net_inflow_rate = VALUES(main_net_inflow_rate),
                    super_large_net_inflow = VALUES(super_large_net_inflow),
                    super_large_net_inflow_rate = VALUES(super_large_net_inflow_rate),
                    large_net_inflow = VALUES(large_net_inflow),
                    large_net_inflow_rate = VALUES(large_net_inflow_rate),
                    medium_net_inflow = VALUES(medium_net_inflow),
                    medium_net_inflow_rate = VALUES(medium_net_inflow_rate),
                    small_net_inflow = VALUES(small_net_inflow),
                    small_net_inflow_rate = VALUES(small_net_inflow_rate)
                """

                records = []
                for data in fund_flow_data:
                    records.append((
                        data['code'],
                        data['trade_date'],
                        data['main_net_inflow'],
                        data['main_net_inflow_rate'],
                        data['super_large_net_inflow'],
                        data['super_large_net_inflow_rate'],
                        data['large_net_inflow'],
                        data['large_net_inflow_rate'],
                        data['medium_net_inflow'],
                        data['medium_net_inflow_rate'],
                        data['small_net_inflow'],
                        data['small_net_inflow_rate']
                    ))

                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                return affected_rows

        except Exception as e:
            logger.error(f"保存数据到数据库失败: {e}")
            self.conn.rollback()
            return 0

    def process_symbol(self, symbol):
        """处理单只股票"""
        try:
            stock_name = self.get_stock_name(symbol)

            # 抓取资金流向数据
            fund_flow_data = self.fetch_fund_flow_data(symbol)
            if fund_flow_data is None:  # 抓取失败
                return False, 0

            # 保存到数据库
            saved_count = self.save_to_database(fund_flow_data)

            # 保存进度
            self.save_progress(symbol, len(fund_flow_data), 'success')

            # 显示进度
            self.processed_symbols += 1
            progress_info = self.format_progress_info()

            logger.info(f"{progress_info} | {symbol} {stock_name} | 获取{len(fund_flow_data)}条")

            return True, len(fund_flow_data)

        except Exception as e:
            logger.error(f"{symbol}: 处理异常: {e}")
            self.save_failed_symbol(symbol, str(e), 0)
            return False, 0

    def print_statistics(self):
        """打印统计信息"""
        try:
            with self.conn.cursor() as cursor:
                # 1. 总记录数
                cursor.execute("SELECT COUNT(*) as total FROM stock_fund_flow")
                total_records = cursor.fetchone()['total']

                # 2. 覆盖股票数
                cursor.execute("SELECT COUNT(DISTINCT code) as stock_count FROM stock_fund_flow")
                stock_count = cursor.fetchone()['stock_count']

                # 3. 数据日期范围
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_fund_flow")
                date_range = cursor.fetchone()

                # 4. 随机抽取 sh.600519 和 sz.000001 最近3条数据
                sample_codes = ['sh.600519', 'sz.000001']

                print(f"\n{'='*60}")
                print(f"资金流向数据统计")
                print(f"{'='*60}")
                print(f"总记录数: {total_records:,} 条")
                print(f"覆盖股票数: {stock_count} 只")
                print(f"数据日期范围: {date_range['min_date']} 至 {date_range['max_date']}")

                for code in sample_codes:
                    cursor.execute("""
                        SELECT code, trade_date,
                               main_net_inflow, main_net_inflow_rate,
                               super_large_net_inflow, super_large_net_inflow_rate,
                               large_net_inflow, large_net_inflow_rate
                        FROM stock_fund_flow
                        WHERE code = %s
                        ORDER BY trade_date DESC
                        LIMIT 3
                    """, (code,))
                    sample_data = cursor.fetchall()

                    if sample_data:
                        print(f"\n{code} 最近3条资金流向数据:")
                        for i, row in enumerate(sample_data):
                            print(f"  {row['trade_date']}: 主力净流入 {row['main_net_inflow']:,.2f}元 ({row['main_net_inflow_rate']:.2f}%)")
                            print(f"     超大单: {row['super_large_net_inflow']:,.2f}元 ({row['super_large_net_inflow_rate']:.2f}%)")
                            print(f"     大单: {row['large_net_inflow']:,.2f}元 ({row['large_net_inflow_rate']:.2f}%)")
                    else:
                        print(f"\n{code}: 未找到数据")

                return True

        except Exception as e:
            logger.error(f"打印统计信息失败: {e}")
            return False

    def run(self, test_mode=False, test_symbol=None):
        """运行抓取任务"""
        logger.info("资金流向数据抓取工具")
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
                # 3. 获取所有股票代码
                all_symbols = self.get_all_symbols()
                if not all_symbols:
                    logger.error("未获取到股票代码列表")
                    return False

                # 4. 加载进度
                processed_symbols = self.load_progress()

                # 5. 确定待处理的股票
                symbols_to_process = []
                for symbol in all_symbols:
                    if symbol not in processed_symbols:
                        symbols_to_process.append(symbol)

                logger.info(f"需要处理 {len(symbols_to_process)} 只股票 (已处理 {len(processed_symbols)} 只)")

                # 测试模式：只处理测试股票
                if test_mode:
                    if test_symbol:
                        test_symbols = [test_symbol]
                    else:
                        # 默认测试两只股票：贵州茅台（沪市）和深发展（深市）
                        test_symbols = ['sh.600519', 'sz.000001']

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
                        time.sleep(random.uniform(self.sleep_between, self.sleep_between * 1.5))

                        # 每处理一批休息一下
                        if (i + 1) % self.batch_size == 0:
                            logger.info(f"已处理 {i+1} 只股票，休息 {self.sleep_batch} 秒...")
                            time.sleep(self.sleep_batch)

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

    parser = argparse.ArgumentParser(description='抓取股票资金流向数据')
    parser.add_argument('command', nargs='?', default='fetch', choices=['test', 'fetch'],
                       help='运行命令: test (测试模式) 或 fetch (全量抓取)')
    parser.add_argument('--symbol', type=str, help='指定测试的股票代码（如 sh.600519）')
    parser.add_argument('--force', action='store_true', help='忽略进度文件，重新处理所有股票')
    parser.add_argument('--clean', action='store_true', help='清空进度和失败记录文件')
    parser.add_argument('--source', type=str, default='eastmoney',
                       choices=['eastmoney', 'ths', 'tencent'],
                       help='数据源: eastmoney（东方财富）| ths（同花顺）| tencent（腾讯财经）')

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
    fetcher = FundFlowFetcher(source=args.source)
    logger.info(f"使用数据源: {args.source}")

    # 设置模式
    test_mode = args.command == 'test'
    test_symbol = args.symbol

    success = fetcher.run(test_mode=test_mode, test_symbol=test_symbol)

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())