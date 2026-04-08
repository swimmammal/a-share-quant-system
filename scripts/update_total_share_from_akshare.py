#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从akshare接口获取总股本数据，更新stock_daily表的total_share字段

功能：
1. 使用akshare的stock_value_em接口获取每只股票的历史总股本数据
2. 更新stock_daily表的total_share字段（ON DUPLICATE KEY UPDATE）
3. 支持断点续传，进度保存到JSON文件
4. 支持增量更新（只更新缺失total_share的记录）

注意：akshare的stock_value_em接口返回总股本，单位应为万股
"""

import akshare as ak
import pymysql
import pandas as pd
import os
import sys
import time
import json
import logging
import argparse
from datetime import datetime, timedelta
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 进度文件路径
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'total_share_akshare_progress.json')
FAILED_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'total_share_akshare_failed.log')

# 频率控制
SLEEP_BETWEEN_STOCKS = 2  # 秒（akshare接口较慢）
SLEEP_AFTER_BATCH = 30    # 秒
BATCH_SIZE = 100  # 每100只休息30秒（akshare接口较慢）

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class TotalShareAkshareUpdater:
    """使用akshare更新total_share字段"""

    def __init__(self):
        """初始化更新器"""
        self.conn = None
        self.total_symbols = 0
        self.processed_symbols = 0
        self.success_count = 0
        self.failed_count = 0
        self.start_time = None
        self.completed_symbols = set()  # 已成功处理的股票代码
        self.mode = 'missing'  # 更新模式：'missing'只更新缺失数据，'all'更新所有数据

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

    def convert_to_akshare_code(self, baostock_code):
        """将baostock格式代码转换为akshare格式（纯数字）"""
        # baostock格式：sh.600519 → akshare格式：600519
        if not baostock_code:
            return None

        # 去掉市场前缀和点
        if '.' in baostock_code:
            return baostock_code.split('.')[1]
        else:
            # 已经是纯数字或带前缀无点
            if baostock_code.startswith('sh'):
                return baostock_code[2:]
            elif baostock_code.startswith('sz'):
                return baostock_code[2:]
            else:
                return baostock_code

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

    def get_symbols_with_missing_total_share(self):
        """获取缺少total_share数据的股票代码"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("""
                    SELECT DISTINCT sd.symbol
                    FROM stock_daily sd
                    LEFT JOIN (
                        SELECT DISTINCT symbol
                        FROM stock_daily
                        WHERE total_share IS NOT NULL AND total_share > 0
                    ) has_data ON sd.symbol = has_data.symbol
                    WHERE has_data.symbol IS NULL
                    AND sd.symbol NOT LIKE 'sh.000%%'
                    AND sd.symbol NOT LIKE 'sz.399%%'
                    ORDER BY sd.symbol
                """)
                symbols = [row['symbol'] for row in cursor.fetchall()]
                logger.info(f"找到 {len(symbols)} 只股票缺少total_share数据")
                return symbols
        except Exception as e:
            logger.error(f"获取缺少total_share的股票失败: {e}")
            return []

    def load_progress(self):
        """加载进度记录"""
        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    progress = json.load(f)
                    completed = set(progress.get('completed_symbols', []))
                    logger.info(f"从进度文件加载 {len(completed)} 只已处理股票")
                    return completed
            except Exception as e:
                logger.error(f"加载进度文件失败: {e}")
                return set()
        else:
            logger.info("进度文件不存在，从头开始")
            return set()

    def save_progress(self):
        """保存进度记录"""
        try:
            progress_data = {
                'completed_symbols': list(self.completed_symbols),
                'total_symbols': self.total_symbols,
                'processed_symbols': self.processed_symbols,
                'success_count': self.success_count,
                'failed_count': self.failed_count,
                'mode': self.mode,
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
            with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
                json.dump(progress_data, f, indent=2, ensure_ascii=False)
            logger.debug("进度文件已保存")
        except Exception as e:
            logger.error(f"保存进度文件失败: {e}")

    def save_failed_symbol(self, symbol, error_msg):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{symbol}|{error_msg}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def clean_numeric_value(self, value_str, is_total_share=False):
        """清洗数值并处理单位转换

        Parameters:
        -----------
        value_str : any
            原始数值
        is_total_share : bool
            是否是总股本数据，如果是则：
            1. 验证阈值（股数不超过5000亿股）
            2. 转换为万股（除以10000）

        Returns:
        --------
        float or None
            清洗后的数值，总股本返回万股单位，其他返回原单位
        """
        if value_str is None or pd.isna(value_str):
            return None

        try:
            # 处理字符串
            if isinstance(value_str, str):
                # 移除逗号、空格
                value_str = value_str.replace(',', '').replace(' ', '').strip()
                if value_str == '' or value_str == '-' or value_str == 'None' or value_str == 'null':
                    return None

            value = float(value_str)

            # 过滤异常值
            if value <= 0:
                return None

            # 根据数据类型设置不同的阈值
            if is_total_share:
                # 总股本：股数，中国A股最大总股本约5000亿股（如工商银行）
                if value > 5e11:  # 5000亿股
                    return None
                # 转换为万股（除以10000）
                value = value / 10000
            else:
                # 其他数值（如收盘价）
                if value > 1e6:  # 股价不超过100万元
                    return None

            return value
        except (ValueError, TypeError):
            return None

    def fetch_total_share_from_akshare(self, symbol, max_retries=3):
        """
        从akshare获取单只股票的总股本数据

        akshare的stock_value_em接口返回列：
        ['日期', '开盘价', '涨跌幅', '总市值', '流通市值', '总股本', '流通股本', 'PE(TTM)', 'PE(静)', '市现率', 'PEG值', '市销率', '股息率']

        注意：总股本单位应为万股
        """
        retry_count = 0
        while retry_count <= max_retries:
            try:
                # 转换为akshare格式代码
                ak_code = self.convert_to_akshare_code(symbol)
                if not ak_code:
                    logger.error(f"{symbol}: 无法转换为akshare代码格式")
                    return []

                logger.debug(f"{symbol}: 调用akshare接口，代码: {ak_code}")

                # 调用akshare接口
                try:
                    df = ak.stock_value_em(symbol=ak_code)
                except Exception as api_error:
                    logger.error(f"{symbol}: akshare接口调用异常: {api_error}")
                    if retry_count < max_retries:
                        retry_count += 1
                        logger.info(f"{symbol}: 第 {retry_count} 次重试...")
                        time.sleep(3)
                        continue
                    else:
                        raise

                if df is None or df.empty:
                    logger.warning(f"{symbol}: akshare返回空数据")
                    return []

                logger.debug(f"{symbol}: 获取到 {len(df)} 条数据")

                # 检查列名
                columns = list(df.columns)
                logger.debug(f"{symbol}: 列名: {columns}")

                # 查找需要的列
                date_column = None
                total_share_column = None
                close_column = None

                for col in columns:
                    col_str = str(col)
                    if '日期' in col_str:
                        date_column = col
                    elif '总股本' in col_str:
                        total_share_column = col
                    elif '收盘' in col_str or col_str == 'close':
                        close_column = col

                # 尝试其他可能列名
                if not date_column:
                    for col in columns:
                        if 'date' in str(col).lower() or 'time' in str(col).lower():
                            date_column = col
                            break

                if not total_share_column:
                    for col in columns:
                        if 'total' in str(col).lower() and 'share' in str(col).lower():
                            total_share_column = col
                            break

                if not close_column:
                    # 如果没有收盘价列，尝试其他价格列
                    for col in columns:
                        if 'close' in str(col).lower() or '收盘' in str(col) or 'price' in str(col).lower():
                            close_column = col
                            break

                # 检查必要的列
                if not date_column:
                    logger.error(f"{symbol}: 未找到日期列，可用列: {columns}")
                    return []

                if not total_share_column:
                    logger.error(f"{symbol}: 未找到总股本列，可用列: {columns}")
                    return []

                # 处理数据
                result_data = []
                for _, row in df.iterrows():
                    try:
                        # 获取日期
                        trade_date = row[date_column]

                        # 日期格式转换
                        if isinstance(trade_date, str):
                            # 尝试常见日期格式
                            try:
                                dt = datetime.strptime(trade_date, '%Y-%m-%d')
                            except ValueError:
                                try:
                                    dt = datetime.strptime(trade_date, '%Y/%m/%d')
                                except ValueError:
                                    # 尝试中文格式
                                    if '年' in trade_date:
                                        trade_date = trade_date.replace('年', '-').replace('月', '-').replace('日', '')
                                        dt = datetime.strptime(trade_date, '%Y-%m-%d')
                                    else:
                                        logger.warning(f"{symbol}: 无法解析日期: {trade_date}")
                                        continue
                            trade_date = dt.strftime('%Y-%m-%d')
                        elif isinstance(trade_date, pd.Timestamp):
                            trade_date = trade_date.strftime('%Y-%m-%d')
                        elif hasattr(trade_date, 'strftime'):
                            trade_date = trade_date.strftime('%Y-%m-%d')
                        else:
                            logger.warning(f"{symbol}: 未知日期类型: {type(trade_date)}")
                            continue

                        # 获取总股本（单位：股，需要转换为万股）
                        total_share_raw = row[total_share_column]
                        total_share_cleaned = self.clean_numeric_value(total_share_raw, is_total_share=True)

                        if total_share_cleaned is None:
                            continue

                        # 获取收盘价（如果有）
                        close_cleaned = None
                        if close_column and close_column in row:
                            close_raw = row[close_column]
                            close_cleaned = self.clean_numeric_value(close_raw, is_total_share=False)

                        result_data.append({
                            'symbol': symbol,  # 原始symbol（数据库格式）
                            'trade_date': trade_date,
                            'close': close_cleaned,
                            'total_share': total_share_cleaned
                        })

                    except Exception as row_error:
                        logger.debug(f"{symbol}: 处理数据行异常: {row_error}")
                        continue

                logger.info(f"{symbol}: 成功解析 {len(result_data)} 条总股本数据")
                return result_data

            except Exception as e:
                logger.error(f"{symbol}: 从akshare获取总股本数据异常: {e}")
                retry_count += 1
                if retry_count <= max_retries:
                    logger.info(f"{symbol}: 第 {retry_count} 次重试...")
                    time.sleep(3)
                else:
                    raise

    def update_total_share_in_db(self, total_share_data):
        """
        更新数据库中的total_share字段

        使用ON DUPLICATE KEY UPDATE只更新total_share字段
        如果有收盘价数据，也一并更新close字段
        """
        if not total_share_data:
            return 0

        try:
            with self.conn.cursor() as cursor:
                # 如果有收盘价，同时更新close字段
                has_close = any(data['close'] is not None for data in total_share_data)

                if has_close:
                    sql = """
                    INSERT INTO stock_daily (symbol, trade_date, close, total_share)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        close = VALUES(close),
                        total_share = VALUES(total_share)
                    """
                else:
                    sql = """
                    INSERT INTO stock_daily (symbol, trade_date, total_share)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        total_share = VALUES(total_share)
                    """

                records = []
                for data in total_share_data:
                    if has_close:
                        records.append((
                            data['symbol'],
                            data['trade_date'],
                            data['close'],
                            data['total_share']
                        ))
                    else:
                        records.append((
                            data['symbol'],
                            data['trade_date'],
                            data['total_share']
                        ))

                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                logger.debug(f"更新 {len(total_share_data)} 条记录，影响 {affected_rows} 行")
                return affected_rows

        except Exception as e:
            logger.error(f"更新数据库失败: {e}")
            if self.conn:
                self.conn.rollback()
            return 0

    def process_symbol(self, symbol):
        """处理单只股票"""
        try:
            logger.info(f"处理股票: {symbol}")

            # 从akshare获取总股本数据
            total_share_data = self.fetch_total_share_from_akshare(symbol)

            if not total_share_data:
                logger.warning(f"{symbol}: 无有效总股本数据")
                # 仍然标记为成功处理（无数据不是错误）
                self.completed_symbols.add(symbol)
                self.processed_symbols += 1
                self.success_count += 1
                return True, 0

            # 更新数据库
            updated_count = self.update_total_share_in_db(total_share_data)

            if updated_count > 0:
                logger.info(f"{symbol}: 成功更新 {updated_count} 条记录的total_share字段")
            else:
                logger.info(f"{symbol}: 无新记录需要更新")

            # 更新进度
            self.completed_symbols.add(symbol)
            self.processed_symbols += 1
            self.success_count += 1

            # 定期保存进度
            if self.processed_symbols % 10 == 0:
                self.save_progress()

            return True, updated_count

        except Exception as e:
            error_msg = str(e)
            logger.error(f"{symbol}: 处理失败: {error_msg}")
            self.save_failed_symbol(symbol, error_msg)
            self.processed_symbols += 1
            self.failed_count += 1
            return False, 0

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

        return f"[{percentage:.1f}%] {self.processed_symbols}/{self.total_symbols} | 成功: {self.success_count} | 失败: {self.failed_count} | 预计剩余: {remaining_str}"

    def run(self, mode='missing', resume=False, reset=False):
        """
        运行更新任务

        Parameters:
        -----------
        mode : str
            更新模式：'missing'只更新缺失数据，'all'更新所有数据
        resume : bool
            是否从上次进度继续
        reset : bool
            是否重置进度（删除进度文件）
        """
        logger.info("=" * 60)
        logger.info(f"使用akshare更新total_share字段任务开始（模式: {mode}）")
        logger.info("=" * 60)

        self.start_time = time.time()
        self.mode = mode

        # 1. 重置进度（如果指定）
        if reset:
            if os.path.exists(PROGRESS_FILE):
                try:
                    os.remove(PROGRESS_FILE)
                    logger.info("已删除进度文件")
                except Exception as e:
                    logger.error(f"删除进度文件失败: {e}")
            if os.path.exists(FAILED_FILE):
                try:
                    os.remove(FAILED_FILE)
                    logger.info("已删除失败记录文件")
                except Exception as e:
                    logger.error(f"删除失败记录文件失败: {e}")

        # 2. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 3. 获取股票列表（根据模式）
            if mode == 'missing':
                all_symbols = self.get_symbols_with_missing_total_share()
                logger.info(f"模式: missing - 只更新缺少total_share数据的股票")
            else:
                all_symbols = self.get_all_symbols()
                logger.info(f"模式: all - 更新所有股票")

            if not all_symbols:
                logger.info("无股票需要处理")
                return True

            # 4. 加载进度（如果启用断点续传）
            if resume:
                self.completed_symbols = self.load_progress()
                logger.info(f"断点续传模式: 跳过 {len(self.completed_symbols)} 只已处理股票")
            else:
                self.completed_symbols = set()

            # 5. 确定待处理的股票
            symbols_to_process = [s for s in all_symbols if s not in self.completed_symbols]
            logger.info(f"总股票数: {len(all_symbols)}，待处理: {len(symbols_to_process)}")

            if not symbols_to_process:
                logger.info("所有股票已处理完成")
                return True

            self.total_symbols = len(symbols_to_process)
            self.processed_symbols = 0
            self.success_count = 0
            self.failed_count = 0

            # 6. 分批处理股票
            for i, symbol in enumerate(symbols_to_process):
                # 显示进度
                progress_info = self.format_progress_info()
                if progress_info:
                    logger.info(progress_info)

                # 处理股票
                success, _ = self.process_symbol(symbol)

                # 频率控制（akshare接口较慢）
                if i < len(symbols_to_process) - 1:  # 不是最后一只
                    time.sleep(SLEEP_BETWEEN_STOCKS)

                    # 每处理一批休息一下
                    if (i + 1) % BATCH_SIZE == 0:
                        logger.info(f"已处理 {i+1} 只股票，休息 {SLEEP_AFTER_BATCH} 秒...")
                        time.sleep(SLEEP_AFTER_BATCH)

            # 7. 保存最终进度
            self.save_progress()

            # 8. 打印统计信息
            elapsed = time.time() - self.start_time
            logger.info(f"更新任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
            logger.info(f"成功: {self.success_count} 只，失败: {self.failed_count} 只")

            # 9. 打印失败统计
            if os.path.exists(FAILED_FILE):
                with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                    failed_lines = [line.strip() for line in f if line.strip()]

                if failed_lines:
                    logger.warning(f"有 {len(failed_lines)} 只股票处理失败，请查看 {FAILED_FILE}")
                    logger.warning("失败股票列表（前10个）:")
                    for line in failed_lines[:10]:
                        logger.warning(f"  {line}")
                    if len(failed_lines) > 10:
                        logger.warning(f"  ... 还有 {len(failed_lines) - 10} 个失败记录")

            # 10. 验证数据完整性
            self.verify_data_integrity()

            return self.failed_count == 0

        finally:
            # 关闭数据库连接
            self.close_db()

    def verify_data_integrity(self):
        """验证数据完整性"""
        try:
            if not self.conn:
                if not self.connect_db():
                    return

            with self.conn.cursor() as cursor:
                # 1. 统计有total_share数据的记录比例
                cursor.execute("""
                    SELECT
                        COUNT(*) as total_count,
                        COUNT(CASE WHEN total_share IS NOT NULL AND total_share > 0 THEN 1 END) as valid_count
                    FROM stock_daily
                """)
                result = cursor.fetchone()
                total_count = result['total_count'] if result else 0
                valid_count = result['valid_count'] if result else 0

                if total_count > 0:
                    valid_ratio = (valid_count / total_count) * 100
                    logger.info(f"数据完整性: {valid_count}/{total_count} 条记录有有效total_share ({valid_ratio:.1f}%)")
                else:
                    logger.warning("stock_daily表为空")

                # 2. 统计有total_share的股票数
                cursor.execute("""
                    SELECT COUNT(DISTINCT symbol) as stock_count
                    FROM stock_daily
                    WHERE total_share IS NOT NULL AND total_share > 0
                """)
                result = cursor.fetchone()
                stock_count = result['stock_count'] if result else 0
                logger.info(f"有total_share数据的股票数: {stock_count}")

                # 3. 显示最近几条数据示例
                cursor.execute("""
                    SELECT symbol, trade_date, close, total_share
                    FROM stock_daily
                    WHERE total_share IS NOT NULL AND total_share > 0
                    ORDER BY trade_date DESC, symbol
                    LIMIT 5
                """)
                samples = cursor.fetchall()
                if samples:
                    logger.info("最近5条有total_share数据的记录:")
                    for sample in samples:
                        logger.info(f"  {sample['symbol']} {sample['trade_date']}: close={sample['close']}, total_share={sample['total_share']}")
                else:
                    logger.warning("暂无有效的total_share数据")

        except Exception as e:
            logger.error(f"验证数据完整性失败: {e}")

def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='使用akshare更新stock_daily表的total_share字段')
    parser.add_argument('--mode', type=str, choices=['missing', 'all'], default='missing',
                       help='更新模式：missing只更新缺失数据，all更新所有数据（默认: missing）')
    parser.add_argument('--resume', action='store_true', help='从上次进度继续（断点续传）')
    parser.add_argument('--reset', action='store_true', help='重置进度（删除进度文件，从头开始）')
    parser.add_argument('--test', type=str, help='测试单个股票代码（如 sh.600519）')

    args = parser.parse_args()

    # 测试单个股票
    if args.test:
        logger.info(f"测试模式: {args.test}")
        updater = TotalShareAkshareUpdater()
        if not updater.connect_db():
            return 1

        try:
            # 获取数据
            data = updater.fetch_total_share_from_akshare(args.test)
            if data:
                logger.info(f"获取到 {len(data)} 条数据")
                for i, d in enumerate(data[:3]):
                    logger.info(f"  数据{i+1}: {d['trade_date']}, total_share={d['total_share']}")
            else:
                logger.warning("无数据返回")

            # 尝试更新数据库
            if data:
                count = updater.update_total_share_in_db(data)
                logger.info(f"更新了 {count} 条记录")

        finally:
            updater.close_db()

        return 0

    # 运行更新器
    updater = TotalShareAkshareUpdater()
    success = updater.run(
        mode=args.mode,
        resume=args.resume,
        reset=args.reset
    )

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())