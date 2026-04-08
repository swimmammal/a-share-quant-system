#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验证估值数据
检查 stock_daily 表中的 PE/PB/PS 数据质量
"""

import pymysql
import pandas as pd
import os
import sys
import random
from dotenv import load_dotenv
import numpy as np

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

class ValuationVerifier:
    """估值数据验证器"""

    def __init__(self):
        """初始化验证器"""
        self.conn = None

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
            print(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            print(f"数据库连接失败: {e}")
            return False

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            print("数据库连接已关闭")

    def check_valuation_coverage(self):
        """检查估值数据覆盖情况"""
        try:
            with self.conn.cursor() as cursor:
                # 总记录数
                cursor.execute("SELECT COUNT(*) as total FROM stock_daily")
                total = cursor.fetchone()['total']

                # 有 PE 数据的记录数
                cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE pe_ttm IS NOT NULL")
                pe_count = cursor.fetchone()['count']

                # 有 PB 数据的记录数
                cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE pb_mrq IS NOT NULL")
                pb_count = cursor.fetchone()['count']

                # 有 PS 数据的记录数
                cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE ps_ttm IS NOT NULL")
                ps_count = cursor.fetchone()['count']

                # 三条数据都有的记录数
                cursor.execute("""
                    SELECT COUNT(*) as count FROM stock_daily
                    WHERE pe_ttm IS NOT NULL
                    AND pb_mrq IS NOT NULL
                    AND ps_ttm IS NOT NULL
                """)
                all_count = cursor.fetchone()['count']

                return {
                    'total': total,
                    'pe_count': pe_count,
                    'pb_count': pb_count,
                    'ps_count': ps_count,
                    'all_count': all_count
                }

        except Exception as e:
            print(f"检查估值数据覆盖失败: {e}")
            return None

    def get_random_stocks_with_valuation(self, count=3):
        """随机获取包含估值数据的股票"""
        try:
            with self.conn.cursor() as cursor:
                # 获取有估值数据的股票列表
                cursor.execute("""
                    SELECT DISTINCT symbol
                    FROM stock_daily
                    WHERE pe_ttm IS NOT NULL
                    OR pb_mrq IS NOT NULL
                    OR ps_ttm IS NOT NULL
                """)
                symbols = [row['symbol'] for row in cursor.fetchall()]

                if not symbols:
                    print("未找到包含估值数据的股票")
                    return []

                # 随机选择
                if len(symbols) <= count:
                    selected_symbols = symbols
                else:
                    selected_symbols = random.sample(symbols, count)

                return selected_symbols

        except Exception as e:
            print(f"获取随机股票失败: {e}")
            return []

    def get_stock_valuation_data(self, symbol, limit=5):
        """获取单只股票的估值数据"""
        try:
            with self.conn.cursor() as cursor:
                sql = """
                SELECT trade_date, open, high, low, close, volume,
                       pe_ttm, pb_mrq, ps_ttm
                FROM stock_daily
                WHERE symbol = %s
                AND (pe_ttm IS NOT NULL OR pb_mrq IS NOT NULL OR ps_ttm IS NOT NULL)
                ORDER BY trade_date DESC
                LIMIT %s
                """
                cursor.execute(sql, (symbol, limit))
                return cursor.fetchall()

        except Exception as e:
            print(f"获取股票估值数据失败 {symbol}: {e}")
            return []

    def get_stock_name(self, symbol):
        """获取股票名称"""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT name FROM stock_info WHERE symbol = %s", (symbol,))
                result = cursor.fetchone()
                return result['name'] if result else symbol
        except Exception:
            return symbol

    def calculate_valuation_statistics(self):
        """计算估值数据统计信息"""
        try:
            with self.conn.cursor() as cursor:
                # PE统计
                cursor.execute("""
                    SELECT
                        COUNT(pe_ttm) as count,
                        MIN(pe_ttm) as min_pe,
                        MAX(pe_ttm) as max_pe,
                        AVG(pe_ttm) as avg_pe,
                        STDDEV(pe_ttm) as std_pe
                    FROM stock_daily
                    WHERE pe_ttm IS NOT NULL
                """)
                pe_stats = cursor.fetchone()

                # PB统计
                cursor.execute("""
                    SELECT
                        COUNT(pb_mrq) as count,
                        MIN(pb_mrq) as min_pb,
                        MAX(pb_mrq) as max_pb,
                        AVG(pb_mrq) as avg_pb,
                        STDDEV(pb_mrq) as std_pb
                    FROM stock_daily
                    WHERE pb_mrq IS NOT NULL
                """)
                pb_stats = cursor.fetchone()

                # PS统计
                cursor.execute("""
                    SELECT
                        COUNT(ps_ttm) as count,
                        MIN(ps_ttm) as min_ps,
                        MAX(ps_ttm) as max_ps,
                        AVG(ps_ttm) as avg_ps,
                        STDDEV(ps_ttm) as std_ps
                    FROM stock_daily
                    WHERE ps_ttm IS NOT NULL
                """)
                ps_stats = cursor.fetchone()

                return {
                    'pe': pe_stats,
                    'pb': pb_stats,
                    'ps': ps_stats
                }

        except Exception as e:
            print(f"计算估值统计失败: {e}")
            return None

    def run(self):
        """运行验证"""
        print("估值数据验证工具")
        print("=" * 60)

        if not self.connect_db():
            return False

        try:
            # 1. 检查表结构
            print("\n1. 检查表结构...")
            with self.conn.cursor() as cursor:
                cursor.execute("DESCRIBE stock_daily")
                columns = cursor.fetchall()
                column_names = [col['Field'] for col in columns]

                valuation_columns = ['pe_ttm', 'pb_mrq', 'ps_ttm']
                for col in valuation_columns:
                    if col in column_names:
                        print(f"  [OK] {col}")
                    else:
                        print(f"  [MISSING] {col}")
                        print("请先运行 add_valuation_columns.py 添加列")
                        return False

            # 2. 检查数据覆盖情况
            print("\n2. 估值数据覆盖情况:")
            coverage = self.check_valuation_coverage()
            if coverage:
                total = coverage['total']
                print(f"  总记录数: {total:,}")
                print(f"  PE覆盖: {coverage['pe_count']:,} 条 ({coverage['pe_count']/total*100:.1f}%)")
                print(f"  PB覆盖: {coverage['pb_count']:,} 条 ({coverage['pb_count']/total*100:.1f}%)")
                print(f"  PS覆盖: {coverage['ps_count']:,} 条 ({coverage['ps_count']/total*100:.1f}%)")
                print(f"  三者都有: {coverage['all_count']:,} 条 ({coverage['all_count']/total*100:.1f}%)")

                if coverage['pe_count'] == 0 and coverage['pb_count'] == 0 and coverage['ps_count'] == 0:
                    print("\n警告: 未找到任何估值数据")
                    print("请先运行 fetch_valuation.py 抓取数据")
                    return True  # 不返回False，允许继续查看其他信息

            # 3. 随机抽取股票样本
            print("\n3. 随机股票估值数据样本:")
            random_stocks = self.get_random_stocks_with_valuation(3)
            for symbol in random_stocks:
                stock_name = self.get_stock_name(symbol)
                print(f"\n  {symbol} ({stock_name}):")

                data = self.get_stock_valuation_data(symbol, 5)
                if data:
                    # 打印表头
                    print(f"    {'日期':12} {'收盘':>8} {'PE(TTM)':>10} {'PB(MRQ)':>10} {'PS(TTM)':>10}")
                    print(f"    {'-'*12} {'-'*8} {'-'*10} {'-'*10} {'-'*10}")

                    for row in data:
                        date = row['trade_date'].strftime('%Y-%m-%d') if hasattr(row['trade_date'], 'strftime') else str(row['trade_date'])
                        close = f"{row['close']:.2f}" if row['close'] else "N/A"
                        pe = f"{row['pe_ttm']:.2f}" if row['pe_ttm'] is not None else "NULL"
                        pb = f"{row['pb_mrq']:.2f}" if row['pb_mrq'] is not None else "NULL"
                        ps = f"{row['ps_ttm']:.2f}" if row['ps_ttm'] is not None else "NULL"

                        print(f"    {date:12} {close:>8} {pe:>10} {pb:>10} {ps:>10}")
                else:
                    print("    无估值数据")

            # 4. 估值数据统计
            print("\n4. 估值数据统计:")
            stats = self.calculate_valuation_statistics()
            if stats:
                for metric, data in stats.items():
                    if data['count'] > 0:
                        metric_name = {'pe': 'PE(TTM)', 'pb': 'PB(MRQ)', 'ps': 'PS(TTM)'}[metric]
                        print(f"\n  {metric_name}: {data['count']:,} 条有效数据")
                        print(f"    最小值: {data[f'min_{metric}']:.2f}")
                        print(f"    最大值: {data[f'max_{metric}']:.2f}")
                        print(f"    平均值: {data[f'avg_{metric}']:.2f}")
                        print(f"    标准差: {data[f'std_{metric}']:.2f}")
                    else:
                        metric_name = {'pe': 'PE(TTM)', 'pb': 'PB(MRQ)', 'ps': 'PS(TTM)'}[metric]
                        print(f"\n  {metric_name}: 无有效数据")

            # 5. 异常值检查
            print("\n5. 异常值检查:")
            self.check_anomalies()

            print("\n" + "=" * 60)
            print("验证完成")
            return True

        finally:
            self.close_db()

    def check_anomalies(self):
        """检查异常值"""
        try:
            with self.conn.cursor() as cursor:
                # 检查极端PE值
                cursor.execute("""
                    SELECT COUNT(*) as count FROM stock_daily
                    WHERE pe_ttm IS NOT NULL
                    AND (pe_ttm > 1000 OR pe_ttm < -100)
                """)
                extreme_pe = cursor.fetchone()['count']
                if extreme_pe > 0:
                    print(f"  异常PE值(>1000或<-100): {extreme_pe:,} 条")

                # 检查极端PB值
                cursor.execute("""
                    SELECT COUNT(*) as count FROM stock_daily
                    WHERE pb_mrq IS NOT NULL
                    AND (pb_mrq > 100 OR pb_mrq < -10)
                """)
                extreme_pb = cursor.fetchone()['count']
                if extreme_pb > 0:
                    print(f"  异常PB值(>100或<-10): {extreme_pb:,} 条")

                # 检查极端PS值
                cursor.execute("""
                    SELECT COUNT(*) as count FROM stock_daily
                    WHERE ps_ttm IS NOT NULL
                    AND (ps_ttm > 100 OR ps_ttm < -10)
                """)
                extreme_ps = cursor.fetchone()['count']
                if extreme_ps > 0:
                    print(f"  异常PS值(>100或<-10): {extreme_ps:,} 条")

                # 检查是否有价格为0但估值不为NULL的记录（不合理）
                cursor.execute("""
                    SELECT COUNT(*) as count FROM stock_daily
                    WHERE close = 0
                    AND (pe_ttm IS NOT NULL OR pb_mrq IS NOT NULL OR ps_ttm IS NOT NULL)
                """)
                zero_price = cursor.fetchone()['count']
                if zero_price > 0:
                    print(f"  收盘价为0但有估值数据: {zero_price:,} 条 (可能数据错误)")

        except Exception as e:
            print(f"检查异常值失败: {e}")

def main():
    """主函数"""
    if len(sys.argv) > 1 and sys.argv[1] == '--help':
        print("用法: python verify_valuation.py [选项]")
        print("选项:")
        print("  --help    显示此帮助信息")
        print("\n无参数: 执行完整验证")
        return 0

    verifier = ValuationVerifier()
    success = verifier.run()
    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())