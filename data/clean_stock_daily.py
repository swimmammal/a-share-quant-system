#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票日线数据清洗脚本
对 stock_daily 表进行数据清洗，包括：
1. 删除明显错误数据
2. 处理异常涨跌幅（记录可疑记录）
3. 处理重复数据
4. 处理缺失值

执行流程：
- 先进行 dry run 模式，打印预计影响的行数
- 询问用户确认后再实际执行
- 执行完打印清洗报告

MySQL连接配置从 .env 读取
"""

import pymysql
import pandas as pd
import os
import sys
from datetime import datetime
from dotenv import load_dotenv
import csv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 涨跌幅阈值（±25%）
PRICE_CHANGE_THRESHOLD = 0.25
# 可疑记录输出文件
SUSPICIOUS_RECORDS_FILE = os.path.join(os.path.dirname(__file__), 'suspicious_records.csv')

class StockDailyCleaner:
    """股票日线数据清洗器"""

    def __init__(self, dry_run=True):
        """
        初始化清洗器

        Parameters:
        -----------
        dry_run : bool
            是否干运行（只统计，不实际修改）
        """
        self.dry_run = dry_run
        self.connection = None
        self.stats = {
            'total_before': 0,
            'errors_deleted': 0,
            'duplicates_deleted': 0,
            'nulls_filled': 0,
            'nulls_deleted': 0,
            'suspicious_found': 0,
            'total_after': 0
        }
        self.start_time = None

    def connect(self):
        """建立数据库连接"""
        try:
            self.connection = pymysql.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            print(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            print(f"数据库连接失败: {e}")
            return False

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("数据库连接已关闭")

    def get_table_info(self):
        """获取表信息，检查是否存在 turn 字段"""
        try:
            with self.connection.cursor() as cursor:
                # 获取表结构
                cursor.execute(f"DESCRIBE stock_daily")
                columns = cursor.fetchall()
                column_names = [col['Field'] for col in columns]

                has_turn = 'turn' in column_names
                print(f"表字段: {', '.join(column_names)}")
                if not has_turn:
                    print("警告: stock_daily 表中没有 'turn' 字段，跳过换手率空值填充")

                return has_turn
        except Exception as e:
            print(f"获取表结构失败: {e}")
            return False

    def get_total_count(self):
        """获取清洗前总记录数"""
        try:
            with self.connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) as cnt FROM stock_daily")
                result = cursor.fetchone()
                self.stats['total_before'] = result['cnt']
                return result['cnt']
        except Exception as e:
            print(f"获取总记录数失败: {e}")
            return 0

    def count_error_records(self):
        """
        统计错误数据数量

        错误数据包括:
        1. open/high/low/close/volume <= 0
        2. high < low
        3. open > high 或 close > high
        4. open < low 或 close < low
        """
        try:
            with self.connection.cursor() as cursor:
                sql = """
                SELECT COUNT(*) as cnt FROM stock_daily
                WHERE
                    (open <= 0 OR high <= 0 OR low <= 0 OR close <= 0 OR volume <= 0)
                    OR (high < low)
                    OR (open > high OR close > high)
                    OR (open < low OR close < low)
                """
                cursor.execute(sql)
                result = cursor.fetchone()
                return result['cnt']
        except Exception as e:
            print(f"统计错误数据失败: {e}")
            return 0

    def count_duplicate_records(self):
        """统计重复数据数量（(symbol, trade_date) 重复）"""
        try:
            with self.connection.cursor() as cursor:
                sql = """
                SELECT COUNT(*) as cnt FROM (
                    SELECT symbol, trade_date, COUNT(*) as dup_count
                    FROM stock_daily
                    GROUP BY symbol, trade_date
                    HAVING dup_count > 1
                ) as duplicates
                """
                cursor.execute(sql)
                result = cursor.fetchone()
                return result['cnt']
        except Exception as e:
            print(f"统计重复数据失败: {e}")
            return 0

    def count_null_turn(self, has_turn):
        """统计 turn 为 NULL 的记录数量"""
        if not has_turn:
            return 0

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) as cnt FROM stock_daily WHERE turn IS NULL")
                result = cursor.fetchone()
                return result['cnt']
        except Exception as e:
            print(f"统计 turn 空值失败: {e}")
            return 0

    def count_null_price_volume(self):
        """统计 open/high/low/close/volume 为 NULL 的记录数量"""
        try:
            with self.connection.cursor() as cursor:
                sql = """
                SELECT COUNT(*) as cnt FROM stock_daily
                WHERE open IS NULL OR high IS NULL OR low IS NULL
                    OR close IS NULL OR volume IS NULL
                """
                cursor.execute(sql)
                result = cursor.fetchone()
                return result['cnt']
        except Exception as e:
            print(f"统计价格成交量空值失败: {e}")
            return 0

    def find_suspicious_price_changes(self):
        """
        查找异常涨跌幅记录（涨跌幅超过 ±25%）
        返回可疑记录的数量

        使用 MySQL 窗口函数 LAG 高效计算涨跌幅，如果失败则回退到分组计算
        """
        try:
            suspicious_count = 0

            # 尝试使用窗口函数（MySQL 8.0+）
            try:
                with self.connection.cursor() as cursor:
                    sql = """
                    WITH price_changes AS (
                        SELECT
                            id,
                            symbol,
                            trade_date,
                            close,
                            LAG(close) OVER (PARTITION BY symbol ORDER BY trade_date) AS prev_close
                        FROM stock_daily
                    )
                    SELECT id, symbol, trade_date, close,
                           (close - prev_close) / prev_close AS price_change
                    FROM price_changes
                    WHERE prev_close IS NOT NULL
                        AND prev_close > 0
                        AND ABS((close - prev_close) / prev_close) > %s
                    """
                    cursor.execute(sql, (PRICE_CHANGE_THRESHOLD,))
                    results = cursor.fetchall()

                    suspicious_count = len(results)

                    # 如果不是 dry run 模式，保存可疑记录
                    if not self.dry_run and suspicious_count > 0:
                        for record in results:
                            self.save_suspicious_record(record, record['price_change'])

                    print(f"  使用窗口函数检测到 {suspicious_count} 条异常涨跌幅记录")
                    return suspicious_count

            except Exception as window_error:
                # 窗口函数可能不被支持，回退到分组计算
                print(f"  窗口函数检测失败，回退到分组计算: {window_error}")

                # 按股票分组，计算每日涨跌幅（原方法）
                with self.connection.cursor() as cursor:
                    # 获取所有股票代码
                    cursor.execute("SELECT DISTINCT symbol FROM stock_daily ORDER BY symbol")
                    symbols = [row['symbol'] for row in cursor.fetchall()]

                # 为每个股票计算涨跌幅
                for i, symbol in enumerate(symbols):
                    if i % 500 == 0:
                        print(f"  处理涨跌幅检测: {i}/{len(symbols)} 只股票...")

                    # 获取该股票的所有记录，按日期排序
                    with self.connection.cursor() as cursor:
                        sql = """
                        SELECT id, symbol, trade_date, close
                        FROM stock_daily
                        WHERE symbol = %s
                        ORDER BY trade_date
                        """
                        cursor.execute(sql, (symbol,))
                        records = cursor.fetchall()

                    if len(records) < 2:
                        continue

                    # 计算涨跌幅
                    for j in range(1, len(records)):
                        prev_close = records[j-1]['close']
                        curr_close = records[j]['close']

                        if prev_close is None or curr_close is None or prev_close == 0:
                            continue

                        price_change = (curr_close - prev_close) / prev_close

                        if abs(price_change) > PRICE_CHANGE_THRESHOLD:
                            suspicious_count += 1
                            # 在 dry run 模式下只计数，不保存
                            if not self.dry_run:
                                self.save_suspicious_record(records[j], price_change)

                return suspicious_count

        except Exception as e:
            print(f"查找异常涨跌幅失败: {e}")
            return 0

    def save_suspicious_record(self, record, price_change):
        """保存可疑记录到CSV文件"""
        try:
            file_exists = os.path.exists(SUSPICIOUS_RECORDS_FILE)

            with open(SUSPICIOUS_RECORDS_FILE, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)

                if not file_exists:
                    # 写入表头
                    writer.writerow(['id', 'symbol', 'trade_date', 'close', 'price_change', 'detected_at'])

                writer.writerow([
                    record['id'],
                    record['symbol'],
                    record['trade_date'],
                    record['close'],
                    f"{price_change:.4f}",
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                ])

        except Exception as e:
            print(f"保存可疑记录失败: {e}")

    def dry_run_report(self, has_turn, skip_interaction=False):
        """干运行模式：统计并打印预计影响

        Parameters:
        -----------
        skip_interaction : bool
            是否跳过用户交互，直接返回统计信息
        """
        print("=" * 60)
        print("股票日线数据清洗 - 干运行模式")
        print("=" * 60)

        # 获取统计信息
        total = self.get_total_count()
        error_count = self.count_error_records()
        duplicate_count = self.count_duplicate_records()
        null_turn_count = self.count_null_turn(has_turn)
        null_price_volume_count = self.count_null_price_volume()

        print(f"清洗前总记录数: {total:,} 条")
        print(f"\n预计删除错误数据: {error_count:,} 条")
        print(f"预计删除重复数据: {duplicate_count:,} 条")
        if has_turn:
            print(f"预计填充换手率空值: {null_turn_count:,} 条")
        else:
            print(f"预计填充换手率空值: 0 条（表中无 turn 字段）")
        print(f"预计删除价格/成交量空值: {null_price_volume_count:,} 条")

        suspicious_count = 0

        if skip_interaction:
            # 跳过交互模式，不检测涨跌幅
            print("\n跳过异常涨跌幅检测（skip_interaction模式）")
        else:
            # 计算异常涨跌幅（这步可能较慢，询问用户是否执行）
            print("\n检测异常涨跌幅记录可能较慢（需要处理所有股票数据）。")
            print("是否进行异常涨跌幅检测？(y/n, 默认y): ", end='')
            check_price_change = input().strip().lower()

            if check_price_change == '' or check_price_change == 'y':
                print("正在检测异常涨跌幅记录...")
                suspicious_count = self.find_suspicious_price_changes()
                print(f"异常涨跌幅记录: {suspicious_count:,} 条（将写入 {SUSPICIOUS_RECORDS_FILE}）")
            else:
                suspicious_count = 0
                print("跳过异常涨跌幅检测，可疑记录数记为 0。")

        if not skip_interaction:
            print("\n" + "=" * 60)
            print("请确认是否执行清洗操作 (y/n): ", end='')
        else:
            print("\n" + "=" * 60)
            print("测试模式完成，只显示统计信息。")

        return {
            'total': total,
            'errors': error_count,
            'duplicates': duplicate_count,
            'null_turn': null_turn_count,
            'null_price_volume': null_price_volume_count,
            'suspicious': suspicious_count
        }

    def clean_error_records(self):
        """删除错误数据"""
        try:
            with self.connection.cursor() as cursor:
                sql = """
                DELETE FROM stock_daily
                WHERE
                    (open <= 0 OR high <= 0 OR low <= 0 OR close <= 0 OR volume <= 0)
                    OR (high < low)
                    OR (open > high OR close > high)
                    OR (open < low OR close < low)
                """
                cursor.execute(sql)
                deleted = cursor.rowcount
                self.connection.commit()
                self.stats['errors_deleted'] = deleted
                print(f"删除错误数据: {deleted:,} 条")
                return deleted
        except Exception as e:
            print(f"删除错误数据失败: {e}")
            self.connection.rollback()
            return 0

    def clean_duplicate_records(self):
        """删除重复数据，保留 id 最大的一条"""
        try:
            with self.connection.cursor() as cursor:
                # 删除重复记录，保留id最大的
                sql = """
                DELETE t1 FROM stock_daily t1
                INNER JOIN (
                    SELECT symbol, trade_date, MAX(id) as max_id
                    FROM stock_daily
                    GROUP BY symbol, trade_date
                    HAVING COUNT(*) > 1
                ) t2 ON t1.symbol = t2.symbol AND t1.trade_date = t2.trade_date
                WHERE t1.id != t2.max_id
                """
                cursor.execute(sql)
                deleted = cursor.rowcount
                self.connection.commit()
                self.stats['duplicates_deleted'] = deleted
                print(f"删除重复数据: {deleted:,} 条")
                return deleted
        except Exception as e:
            print(f"删除重复数据失败: {e}")
            self.connection.rollback()
            return 0

    def fill_null_turn(self, has_turn):
        """填充 turn 空值为 0"""
        if not has_turn:
            print("跳过换手率空值填充（表中无 turn 字段）")
            return 0

        try:
            with self.connection.cursor() as cursor:
                sql = "UPDATE stock_daily SET turn = 0 WHERE turn IS NULL"
                cursor.execute(sql)
                updated = cursor.rowcount
                self.connection.commit()
                self.stats['nulls_filled'] = updated
                print(f"填充换手率空值: {updated:,} 条")
                return updated
        except Exception as e:
            print(f"填充换手率空值失败: {e}")
            self.connection.rollback()
            return 0

    def delete_null_price_volume(self):
        """删除 open/high/low/close/volume 为 NULL 的记录"""
        try:
            with self.connection.cursor() as cursor:
                sql = """
                DELETE FROM stock_daily
                WHERE open IS NULL OR high IS NULL OR low IS NULL
                    OR close IS NULL OR volume IS NULL
                """
                cursor.execute(sql)
                deleted = cursor.rowcount
                self.connection.commit()
                self.stats['nulls_deleted'] = deleted
                print(f"删除价格/成交量空值: {deleted:,} 条")
                return deleted
        except Exception as e:
            print(f"删除价格/成交量空值失败: {e}")
            self.connection.rollback()
            return 0

    def perform_cleaning(self, has_turn):
        """执行清洗操作"""
        print("\n" + "=" * 60)
        print("开始执行清洗操作...")
        print("=" * 60)

        self.start_time = datetime.now()

        # 1. 删除错误数据
        self.clean_error_records()

        # 2. 删除重复数据
        self.clean_duplicate_records()

        # 3. 填充换手率空值
        self.fill_null_turn(has_turn)

        # 4. 删除价格/成交量空值
        self.delete_null_price_volume()

        # 5. 检测并记录异常涨跌幅
        print("\n检测异常涨跌幅记录...")
        suspicious_count = self.find_suspicious_price_changes()
        self.stats['suspicious_found'] = suspicious_count
        print(f"发现异常涨跌幅记录: {suspicious_count:,} 条")

        # 6. 获取清洗后总记录数
        self.stats['total_after'] = self.get_total_count()

        # 计算耗时
        elapsed = (datetime.now() - self.start_time).total_seconds()

        # 打印清洗报告
        self.print_cleaning_report(elapsed)

    def print_cleaning_report(self, elapsed_time):
        """打印清洗报告"""
        print("\n" + "=" * 60)
        print("清洗完成报告")
        print("=" * 60)

        print(f"清洗前总记录数: {self.stats['total_before']:,} 条")
        print(f"清洗后总记录数: {self.stats['total_after']:,} 条")
        print(f"净删除记录数: {self.stats['total_before'] - self.stats['total_after']:,} 条")

        print("\n详细统计:")
        print(f"  删除错误数据: {self.stats['errors_deleted']:,} 条")
        print(f"  删除重复数据: {self.stats['duplicates_deleted']:,} 条")
        print(f"  填充换手率空值: {self.stats['nulls_filled']:,} 条")
        print(f"  删除价格/成交量空值: {self.stats['nulls_deleted']:,} 条")
        print(f"  异常涨跌幅记录: {self.stats['suspicious_found']:,} 条")

        print(f"\n总耗时: {elapsed_time:.2f} 秒")

        if self.stats['suspicious_found'] > 0:
            print(f"\n可疑记录已保存至: {SUSPICIOUS_RECORDS_FILE}")
            print("请人工审查这些记录，判断是否需要进行进一步处理。")

        print("=" * 60)

def main():
    """主函数"""
    print("股票日线数据清洗工具")
    print("=" * 50)

    # 检查命令行参数
    skip_confirmation = False
    test_mode = False

    if len(sys.argv) > 1:
        if sys.argv[1] == '--force':
            skip_confirmation = True
            print("警告: 使用 --force 参数，跳过确认直接执行！")
        elif sys.argv[1] == '--test':
            test_mode = True
            print("测试模式: 只显示统计信息，不执行清洗")
        elif sys.argv[1] == '--help':
            print("用法: python clean_stock_daily.py [选项]")
            print("选项:")
            print("  --force   跳过确认直接执行清洗")
            print("  --test    测试模式，只显示统计信息")
            print("  --help    显示此帮助信息")
            print("\n无参数: 交互式运行，先显示统计信息，确认后执行清洗")
            return 0

    # 初始化清洗器（先以 dry run 模式）
    cleaner = StockDailyCleaner(dry_run=True)

    if not cleaner.connect():
        print("数据库连接失败，程序退出")
        return 1

    try:
        # 检查表结构
        has_turn = cleaner.get_table_info()

        # 干运行模式，获取统计信息
        stats = cleaner.dry_run_report(has_turn, skip_interaction=test_mode)

        # 如果没有需要清洗的数据，直接退出
        total_changes = (stats['errors'] + stats['duplicates'] + stats['null_turn'] +
                        stats['null_price_volume'])

        if total_changes == 0 and stats['suspicious'] == 0:
            print("\n没有需要清洗的数据，程序退出")
            return 0

        # 测试模式：只显示统计信息，不执行清洗
        if test_mode:
            print("\n测试模式完成，未执行实际清洗操作。")
            return 0

        # 询问用户确认
        if not skip_confirmation:
            response = input().strip().lower()
            if response != 'y':
                print("用户取消操作，程序退出")
                return 0

        # 关闭当前连接，重新以非 dry run 模式连接
        cleaner.close()

        # 重新连接，关闭 dry run 模式
        cleaner.dry_run = False
        cleaner.connect()

        # 再次检查表结构
        has_turn = cleaner.get_table_info()

        # 执行清洗
        cleaner.perform_cleaning(has_turn)

        return 0

    except KeyboardInterrupt:
        print("\n用户中断操作，程序退出")
        return 1
    except Exception as e:
        print(f"清洗过程中发生错误: {e}")
        import traceback
        traceback.print_exc()
        return 1
    finally:
        cleaner.close()

if __name__ == '__main__':
    sys.exit(main())