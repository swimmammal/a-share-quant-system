#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
回填stock_daily表的total_share字段（总股本，单位：万股）

功能：
1. 使用baostock接口查询每只股票的历史totalShare数据
2. 更新stock_daily表的total_share字段（ON DUPLICATE KEY UPDATE）
3. 支持断点续传，进度保存到JSON文件
4. 支持日期范围参数（--start/--end）

注意：只更新total_share字段，不修改其他行情数据。
"""

import baostock as bs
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
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'total_share_progress.json')
FAILED_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'total_share_failed.log')

# 频率控制
SLEEP_BETWEEN_STOCKS = 1  # 秒
SLEEP_AFTER_BATCH = 30    # 秒
BATCH_SIZE = 300  # 每300只休息30秒

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class TotalShareBackfiller:
    """total_share字段回填器"""

    def __init__(self):
        """初始化回填器"""
        self.conn = None
        self.baostock_logged_in = False
        self.total_symbols = 0
        self.processed_symbols = 0
        self.success_count = 0
        self.failed_count = 0
        self.start_time = None
        self.completed_symbols = set()  # 已成功处理的股票代码
        self.start_date = None  # 回填开始日期
        self.end_date = None    # 回填结束日期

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
        从 stock_daily_update.py 复制
        """
        if not symbol:
            return symbol

        symbol = str(symbol).upper().strip()

        # 处理聚宽格式: 600519.XSHG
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

    def get_date_range(self):
        """获取stock_daily表的日期范围（用于默认日期范围）"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily")
                result = cursor.fetchone()
                if result and result['min_date'] and result['max_date']:
                    min_date = result['min_date'].strftime('%Y-%m-%d') if hasattr(result['min_date'], 'strftime') else str(result['min_date'])
                    max_date = result['max_date'].strftime('%Y-%m-%d') if hasattr(result['max_date'], 'strftime') else str(result['max_date'])
                    logger.info(f"stock_daily表日期范围: {min_date} 到 {max_date}")
                    return min_date, max_date
                else:
                    logger.warning("无法获取stock_daily表日期范围")
                    return None, None
        except Exception as e:
            logger.error(f"获取日期范围失败: {e}")
            return None, None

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

    def clean_numeric_value(self, value_str):
        """清洗数值"""
        if not value_str or value_str == '':
            return None
        try:
            value = float(value_str)
            # 过滤异常值
            if value <= 0 or value > 1e10:  # 总股本不超过100亿股（1000亿股×10000=1万亿万股）
                return None
            return value
        except (ValueError, TypeError):
            return None

    def fetch_total_share_data(self, symbol, start_date, end_date, max_retries=3):
        """
        抓取单只股票的total_share数据

        使用baostock接口查询历史数据，字段："date,code,close,totalShare"
        注意：totalShare单位是万股
        """
        retry_count = 0
        while retry_count <= max_retries:
            try:
                # 标准化股票代码
                normalized_symbol = self.normalize_symbol(symbol)

                # 查询历史数据（包括totalShare）
                rs = bs.query_history_k_data_plus(
                    normalized_symbol,
                    "date,code,close,totalShare",
                    start_date=start_date,
                    end_date=end_date,
                    frequency="d",
                    adjustflag="3"  # 不复权
                )

                if rs.error_code != '0':
                    error_msg = f"baostock查询失败: {rs.error_msg}"
                    logger.warning(f"{symbol}: {error_msg}")
                    retry_count += 1
                    if retry_count <= max_retries:
                        time.sleep(2)
                        continue
                    else:
                        raise Exception(error_msg)

                # 解析数据
                data_list = []
                while (rs.error_code == '0') & rs.next():
                    data_list.append(rs.get_row_data())

                if not data_list:
                    logger.info(f"{symbol}: 未获取到数据（日期范围: {start_date} 到 {end_date}）")
                    return []

                # 转换为字典列表
                fields = rs.fields
                result_data = []

                for row in data_list:
                    data_dict = dict(zip(fields, row))

                    # 提取字段
                    trade_date = data_dict.get('date', '')
                    close_price = data_dict.get('close', '')
                    total_share = data_dict.get('totalShare', '')

                    # 清洗数据
                    close_cleaned = self.clean_numeric_value(close_price)
                    total_share_cleaned = self.clean_numeric_value(total_share)

                    if not trade_date or total_share_cleaned is None:
                        continue

                    # 确保日期格式为YYYY-MM-DD
                    try:
                        dt = datetime.strptime(trade_date, '%Y-%m-%d')
                        trade_date = dt.strftime('%Y-%m-%d')
                    except ValueError:
                        try:
                            # 尝试其他格式
                            dt = datetime.strptime(trade_date, '%Y/%m/%d')
                            trade_date = dt.strftime('%Y-%m-%d')
                        except ValueError:
                            logger.warning(f"{symbol}: 日期格式异常: {trade_date}")
                            continue

                    result_data.append({
                        'symbol': symbol,  # 使用原始symbol（数据库中的格式）
                        'trade_date': trade_date,
                        'close': close_cleaned,
                        'total_share': total_share_cleaned
                    })

                logger.info(f"{symbol}: 获取到 {len(result_data)} 条total_share数据（{start_date} 到 {end_date}）")
                return result_data

            except Exception as e:
                logger.error(f"{symbol}: 抓取total_share数据异常: {e}")
                retry_count += 1
                if retry_count <= max_retries:
                    logger.info(f"{symbol}: 第 {retry_count} 次重试...")
                    time.sleep(2)
                else:
                    raise

    def update_total_share_in_db(self, total_share_data):
        """
        更新数据库中的total_share字段

        使用ON DUPLICATE KEY UPDATE只更新total_share字段
        """
        if not total_share_data:
            return 0

        try:
            with self.conn.cursor() as cursor:
                sql = """
                INSERT INTO stock_daily (symbol, trade_date, close, total_share)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    total_share = VALUES(total_share)
                """

                records = []
                for data in total_share_data:
                    records.append((
                        data['symbol'],
                        data['trade_date'],
                        data['close'],
                        data['total_share']
                    ))

                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                logger.debug(f"更新 {len(total_share_data)} 条记录，影响 {affected_rows} 行")
                return affected_rows

        except Exception as e:
            logger.error(f"更新数据库失败: {e}")
            self.conn.rollback()
            return 0

    def process_symbol(self, symbol):
        """处理单只股票"""
        try:
            logger.info(f"处理股票: {symbol}")

            # 抓取total_share数据
            total_share_data = self.fetch_total_share_data(
                symbol,
                self.start_date,
                self.end_date
            )

            if not total_share_data:
                logger.info(f"{symbol}: 无有效total_share数据")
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

    def run(self, start_date=None, end_date=None, resume=False, reset=False):
        """
        运行回填任务

        Parameters:
        -----------
        start_date : str or None
            开始日期（YYYY-MM-DD），默认使用stock_daily表的最小日期
        end_date : str or None
            结束日期（YYYY-MM-DD），默认使用stock_daily表的最大日期
        resume : bool
            是否从上次进度继续
        reset : bool
            是否重置进度（删除进度文件）
        """
        logger.info("=" * 60)
        logger.info("total_share字段回填任务开始")
        logger.info("=" * 60)

        self.start_time = time.time()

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
            # 3. 登录baostock
            if not self.login_baostock():
                return False

            try:
                # 4. 获取日期范围
                min_date, max_date = self.get_date_range()
                if not min_date or not max_date:
                    logger.error("无法获取日期范围，任务终止")
                    return False

                # 使用指定的日期范围或默认范围
                self.start_date = start_date if start_date else min_date
                self.end_date = end_date if end_date else max_date

                logger.info(f"回填日期范围: {self.start_date} 到 {self.end_date}")

                # 5. 获取所有股票代码
                all_symbols = self.get_all_symbols()
                if not all_symbols:
                    logger.error("未获取到股票代码列表")
                    return False

                # 6. 加载进度（如果启用断点续传）
                if resume:
                    self.completed_symbols = self.load_progress()
                    logger.info(f"断点续传模式: 跳过 {len(self.completed_symbols)} 只已处理股票")
                else:
                    self.completed_symbols = set()

                # 7. 确定待处理的股票
                symbols_to_process = [s for s in all_symbols if s not in self.completed_symbols]
                logger.info(f"总股票数: {len(all_symbols)}，待处理: {len(symbols_to_process)}")

                if not symbols_to_process:
                    logger.info("所有股票已处理完成")
                    return True

                self.total_symbols = len(symbols_to_process)
                self.processed_symbols = 0
                self.success_count = 0
                self.failed_count = 0

                # 8. 分批处理股票
                for i, symbol in enumerate(symbols_to_process):
                    # 显示进度
                    progress_info = self.format_progress_info()
                    if progress_info:
                        logger.info(progress_info)

                    # 处理股票
                    success, _ = self.process_symbol(symbol)

                    # 频率控制
                    if i < len(symbols_to_process) - 1:  # 不是最后一只
                        time.sleep(SLEEP_BETWEEN_STOCKS)

                        # 每处理一批休息一下
                        if (i + 1) % BATCH_SIZE == 0:
                            logger.info(f"已处理 {i+1} 只股票，休息 {SLEEP_AFTER_BATCH} 秒...")
                            time.sleep(SLEEP_AFTER_BATCH)

                # 9. 保存最终进度
                self.save_progress()

                # 10. 打印统计信息
                elapsed = time.time() - self.start_time
                logger.info(f"回填任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
                logger.info(f"成功: {self.success_count} 只，失败: {self.failed_count} 只")

                # 11. 打印失败统计
                if os.path.exists(FAILED_FILE):
                    with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                        failed_lines = [line.strip() for line in f if line.strip()]

                    if failed_lines:
                        logger.warning(f"有 {len(failed_lines)} 只股票处理失败，请查看 {FAILED_FILE}")
                        logger.warning("失败股票列表:")
                        for line in failed_lines[:10]:  # 只显示前10个
                            logger.warning(f"  {line}")
                        if len(failed_lines) > 10:
                            logger.warning(f"  ... 还有 {len(failed_lines) - 10} 个失败记录")

                # 12. 验证数据完整性
                self.verify_data_integrity()

                return self.failed_count == 0

            finally:
                # 登出 baostock
                self.logout_baostock()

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

        except Exception as e:
            logger.error(f"验证数据完整性失败: {e}")

def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='回填stock_daily表的total_share字段')
    parser.add_argument('--start', type=str, help='开始日期 (YYYY-MM-DD)，默认使用stock_daily表的最小日期')
    parser.add_argument('--end', type=str, help='结束日期 (YYYY-MM-DD)，默认使用stock_daily表的最大日期')
    parser.add_argument('--resume', action='store_true', help='从上次进度继续（断点续传）')
    parser.add_argument('--reset', action='store_true', help='重置进度（删除进度文件，从头开始）')

    args = parser.parse_args()

    # 验证日期格式
    if args.start:
        try:
            datetime.strptime(args.start, '%Y-%m-%d')
        except ValueError:
            logger.error(f"开始日期格式错误，应使用 YYYY-MM-DD 格式: {args.start}")
            return 1

    if args.end:
        try:
            datetime.strptime(args.end, '%Y-%m-%d')
        except ValueError:
            logger.error(f"结束日期格式错误，应使用 YYYY-MM-DD 格式: {args.end}")
            return 1

    # 运行回填器
    backfiller = TotalShareBackfiller()
    success = backfiller.run(
        start_date=args.start,
        end_date=args.end,
        resume=args.resume,
        reset=args.reset
    )

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())