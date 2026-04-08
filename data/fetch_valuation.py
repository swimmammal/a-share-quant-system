#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取股票估值数据（PE/PB/PS）
使用 baostock 补抓估值数据并更新到 stock_daily 表
"""

import baostock as bs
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
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), 'valuation_progress.log')
FAILED_FILE = os.path.join(os.path.dirname(__file__), 'failed_valuation.log')

# 估值参数阈值
PE_MAX = 10000
PE_MIN = -10000
PB_MAX = 1000
PB_MIN = -1000
PS_MAX = 1000
PS_MIN = -1000

# 频率控制
SLEEP_BETWEEN_STOCKS = 1  # 秒
SLEEP_AFTER_BATCH = 30    # 秒
BATCH_SIZE = 500

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class ValuationFetcher:
    """估值数据抓取器"""

    def __init__(self):
        """初始化抓取器"""
        self.conn = None
        self.baostock_logged_in = False
        self.total_symbols = 0
        self.processed_symbols = 0
        self.start_time = None
        self.symbols_to_process = []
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
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            return False

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")

    def login_baostock(self):
        """登录 baostock"""
        try:
            lg = bs.login()
            if lg.error_code != '0':
                logger.error(f"baostock登录失败: {lg.error_msg}")
                return False

            self.baostock_logged_in = True
            logger.info("baostock登录成功")
            return True
        except Exception as e:
            logger.error(f"baostock登录异常: {e}")
            return False

    def logout_baostock(self):
        """登出 baostock"""
        if self.baostock_logged_in:
            try:
                bs.logout()
                logger.info("baostock登出成功")
            except Exception as e:
                logger.error(f"baostock登出异常: {e}")
            self.baostock_logged_in = False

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

        # 处理聚宽格式: 600519.XSHG
        if '.XSHG' in symbol:
            code = symbol.split('.')[0]
            return f"sh.{code}"
        elif '.XSHE' in symbol:
            code = symbol.split('.')[0]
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

    def check_columns_exist(self):
        """检查估值列是否存在"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("DESCRIBE stock_daily")
                columns = cursor.fetchall()
                column_names = [col['Field'] for col in columns]

                required_columns = ['pe_ttm', 'pb_mrq', 'ps_ttm']
                missing_columns = [col for col in required_columns if col not in column_names]

                if missing_columns:
                    logger.error(f"缺失估值列: {missing_columns}")
                    logger.error("请先运行 add_valuation_columns.py 添加列")
                    return False

                logger.info("所有估值列已存在")
                return True
        except Exception as e:
            logger.error(f"检查表结构失败: {e}")
            return False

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

    def save_progress(self, symbol, updated_count, status='success'):
        """保存进度记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(PROGRESS_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{symbol}|{updated_count}|{status}|{timestamp}\n")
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
                remaining_str = f"{remaining_seconds:.0f}s"
            elif remaining_seconds < 3600:
                remaining_str = f"{remaining_seconds/60:.0f}m"
            else:
                hours = remaining_seconds // 3600
                minutes = (remaining_seconds % 3600) // 60
                remaining_str = f"{hours}h{minutes}m"
        else:
            remaining_str = "计算中..."

        return f"[{percentage:.1f}%] {self.processed_symbols}/{self.total_symbols} | 预计剩余: {remaining_str}"

    def clean_valuation_value(self, value_str):
        """清洗估值数据值"""
        if not value_str or value_str == '' or value_str == 'None' or value_str == 'null':
            return None

        try:
            value = float(value_str)

            # 检查是否为异常值
            if abs(value) > 1e10:  # 过大值
                return None

            return value
        except (ValueError, TypeError):
            return None

    def fetch_valuation_data(self, symbol, retry_count=0, max_retries=3):
        """抓取单只股票的估值数据"""
        try:
            # 标准化股票代码为 baostock 格式
            original_symbol = symbol
            normalized_symbol = self.normalize_symbol(symbol)

            if original_symbol != normalized_symbol:
                logger.info(f"股票代码标准化: {original_symbol} -> {normalized_symbol}")

            # 查询估值数据
            start_date = "2015-01-01"
            end_date = datetime.now().strftime('%Y-%m-%d')

            rs = bs.query_history_k_data_plus(
                normalized_symbol,
                "date,peTTM,pbMRQ,psTTM",
                start_date=start_date,
                end_date=end_date,
                frequency="d",
                adjustflag="3"
            )

            if rs.error_code != '0':
                error_msg = f"查询失败: {rs.error_msg}"
                logger.error(f"{symbol}: {error_msg}")

                if retry_count < max_retries:
                    logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                    time.sleep(2)  # 重试前等待
                    return self.fetch_valuation_data(symbol, retry_count + 1, max_retries)
                else:
                    self.save_failed_symbol(symbol, error_msg, retry_count)
                    return None

            # 处理数据
            data_list = []
            while (rs.error_code == '0') & rs.next():
                data_list.append(rs.get_row_data())

            if not data_list:
                logger.warning(f"{symbol}: 未获取到估值数据")
                return []

            # 转换为DataFrame
            df = pd.DataFrame(data_list, columns=rs.fields)

            # 数据清洗
            cleaned_data = []
            for _, row in df.iterrows():
                date_str = row['date']
                pe_ttm = self.clean_valuation_value(row['peTTM'])
                pb_mrq = self.clean_valuation_value(row['pbMRQ'])
                ps_ttm = self.clean_valuation_value(row['psTTM'])

                # 应用阈值过滤
                if pe_ttm is not None:
                    if pe_ttm > PE_MAX or pe_ttm < PE_MIN:
                        pe_ttm = None

                if pb_mrq is not None:
                    if pb_mrq > PB_MAX or pb_mrq < PB_MIN:
                        pb_mrq = None

                if ps_ttm is not None:
                    if ps_ttm > PS_MAX or ps_ttm < PS_MIN:
                        ps_ttm = None

                cleaned_data.append({
                    'symbol': symbol,
                    'trade_date': date_str,
                    'pe_ttm': pe_ttm,
                    'pb_mrq': pb_mrq,
                    'ps_ttm': ps_ttm
                })

            return cleaned_data

        except Exception as e:
            error_msg = f"抓取异常: {str(e)}"
            logger.error(f"{symbol}: {error_msg}")

            if retry_count < max_retries:
                logger.info(f"{symbol}: 第 {retry_count+1} 次重试...")
                time.sleep(2)
                return self.fetch_valuation_data(symbol, retry_count + 1, max_retries)
            else:
                self.save_failed_symbol(symbol, error_msg, retry_count)
                return None

    def update_database(self, valuation_data):
        """更新数据库中的估值数据"""
        if not valuation_data:
            return 0

        updated_count = 0
        try:
            with self.conn.cursor() as cursor:
                sql = """
                UPDATE stock_daily
                SET pe_ttm = %s, pb_mrq = %s, ps_ttm = %s
                WHERE symbol = %s AND trade_date = %s
                """

                for data in valuation_data:
                    cursor.execute(sql, (
                        data['pe_ttm'],
                        data['pb_mrq'],
                        data['ps_ttm'],
                        data['symbol'],
                        data['trade_date']
                    ))
                    updated_count += cursor.rowcount

            self.conn.commit()
            return updated_count

        except Exception as e:
            logger.error(f"更新数据库失败: {e}")
            self.conn.rollback()
            return 0

    def process_symbol(self, symbol):
        """处理单只股票"""
        try:
            stock_name = self.get_stock_name(symbol)

            # 抓取估值数据
            valuation_data = self.fetch_valuation_data(symbol)
            if valuation_data is None:  # 抓取失败
                return False, 0

            # 更新数据库
            updated_count = self.update_database(valuation_data)

            # 保存进度
            self.save_progress(symbol, updated_count, 'success')

            # 显示进度
            self.processed_symbols += 1
            progress_info = self.format_progress_info()

            logger.info(f"{progress_info} | {symbol} {stock_name} | 更新{updated_count}条")

            return True, updated_count

        except Exception as e:
            logger.error(f"{symbol}: 处理异常: {e}")
            self.save_failed_symbol(symbol, str(e), 0)
            return False, 0

    def run(self, test_mode=False, test_symbol=None):
        """运行抓取任务"""
        logger.info("股票估值数据抓取工具")
        logger.info("=" * 50)

        self.start_time = time.time()

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 检查表结构
            if not self.check_columns_exist():
                return False

            # 3. 登录 baostock
            if not self.login_baostock():
                return False

            try:
                # 4. 获取所有股票代码
                all_symbols = self.get_all_symbols()
                if not all_symbols:
                    logger.error("未获取到股票代码列表")
                    return False

                # 5. 加载进度
                processed_symbols = self.load_progress()

                # 6. 确定待处理的股票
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
                        test_symbols = ['sh.600519']  # 默认测试贵州茅台

                    symbols_to_process = [s for s in symbols_to_process if s in test_symbols]
                    if not symbols_to_process:
                        symbols_to_process = test_symbols

                    logger.info(f"测试模式: 只处理 {len(symbols_to_process)} 只股票")

                self.total_symbols = len(symbols_to_process)
                self.processed_symbols = 0

                if not symbols_to_process:
                    logger.info("所有股票已处理完成")
                    return True

                # 7. 分批处理股票
                for i, symbol in enumerate(symbols_to_process):
                    # 处理股票
                    success, updated_count = self.process_symbol(symbol)

                    # 频率控制
                    if i < len(symbols_to_process) - 1:  # 不是最后一只
                        time.sleep(SLEEP_BETWEEN_STOCKS)

                        # 每处理一批休息一下
                        if (i + 1) % BATCH_SIZE == 0:
                            logger.info(f"已处理 {i+1} 只股票，休息 {SLEEP_AFTER_BATCH} 秒...")
                            time.sleep(SLEEP_AFTER_BATCH)

                # 8. 打印完成信息
                elapsed = time.time() - self.start_time
                logger.info(f"任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")

                # 9. 打印失败统计
                if os.path.exists(FAILED_FILE):
                    with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                        failed_count = sum(1 for line in f if line.strip() and not line.startswith('#'))

                    if failed_count > 0:
                        logger.warning(f"有 {failed_count} 只股票处理失败，请查看 {FAILED_FILE}")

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

    parser = argparse.ArgumentParser(description='抓取股票估值数据（PE/PB/PS）')
    parser.add_argument('--test', action='store_true', help='测试模式，只处理一只股票')
    parser.add_argument('--symbol', type=str, help='指定测试的股票代码（如 sh.600519）')
    parser.add_argument('--force', action='store_true', help='忽略进度文件，重新处理所有股票')
    parser.add_argument('--resume', action='store_true', help='从上次进度继续（默认行为）')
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
    fetcher = ValuationFetcher()

    # 设置测试模式
    test_mode = args.test or args.symbol is not None
    test_symbol = args.symbol

    success = fetcher.run(test_mode=test_mode, test_symbol=test_symbol)

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())