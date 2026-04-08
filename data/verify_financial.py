#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财务报表数据验证脚本

功能：
1. 打印三张表的基本情况：
   - 总记录数、覆盖股票数、报告期范围
   - 年报和半年报各多少条

2. 检查关键字段的空值率：
   - financial_income：revenue/net_profit 空值率
   - financial_balance：total_assets/net_assets 空值率
   - financial_cashflow：operating_cashflow 空值率

3. 抽查 sh.600519（贵州茅台）近5年数据，
   打印每个报告期的营收、净利润、经营性现金流
   和公开数据目测是否大致吻合

4. 找出异常数据：
   - 净利润为正但经营性现金流为极大负值的股票数量
   - 总资产小于净资产的记录数（不合逻辑）
"""

import pymysql
import pandas as pd
import os
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()


class FinancialDataVerifier:
    """财务报表数据验证器"""

    def __init__(self):
        """初始化数据库连接"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

    def connect(self):
        """建立数据库连接"""
        try:
            self.connection = pymysql.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            print(f"[成功] 数据库连接成功: {self.database}")
        except Exception as e:
            print(f"[错误] 数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("[成功] 数据库连接已关闭")

    def get_table_stats(self, table_name: str):
        """
        获取单张表的基本统计信息
        返回：总记录数、覆盖股票数、报告期范围
        """
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                # 总记录数
                cursor.execute(f"SELECT COUNT(*) as cnt FROM {table_name}")
                total_records = cursor.fetchone()['cnt']

                # 覆盖股票数（去重）
                cursor.execute(f"SELECT COUNT(DISTINCT code) as cnt FROM {table_name}")
                stock_count = cursor.fetchone()['cnt']

                # 报告期范围
                cursor.execute(f"SELECT MIN(report_date) as min_date, MAX(report_date) as max_date FROM {table_name}")
                date_range = cursor.fetchone()
                min_date = date_range['min_date']
                max_date = date_range['max_date']

                # 年报和半年报数量
                cursor.execute(f"""
                    SELECT report_type, COUNT(*) as cnt
                    FROM {table_name}
                    GROUP BY report_type
                    ORDER BY report_type
                """)
                report_type_counts = cursor.fetchall()

                return {
                    'table_name': table_name,
                    'total_records': total_records,
                    'stock_count': stock_count,
                    'min_date': min_date,
                    'max_date': max_date,
                    'report_type_counts': report_type_counts
                }

        except Exception as e:
            print(f"[错误] 获取表 {table_name} 统计信息失败: {e}")
            return None

    def print_basic_stats(self):
        """打印三张表的基本情况"""
        print("=" * 80)
        print("=== 财务报表基本情况 ===")
        print("=" * 80)

        tables = ['financial_income', 'financial_balance', 'financial_cashflow']

        for table in tables:
            stats = self.get_table_stats(table)
            if not stats:
                print(f"[错误] 无法获取 {table} 的统计信息")
                continue

            print(f"\n[表名] {stats['table_name']}")
            print(f"  总记录数: {stats['total_records']:,}")
            print(f"  覆盖股票数: {stats['stock_count']:,}")

            if stats['min_date'] and stats['max_date']:
                print(f"  报告期范围: {stats['min_date']} ~ {stats['max_date']}")
            else:
                print(f"  报告期范围: 无数据")

            print(f"  报告类型分布:")
            for rt in stats['report_type_counts']:
                print(f"    {rt['report_type']}: {rt['cnt']:,} 条")

        print("\n" + "=" * 80)

    def check_null_rates(self):
        """检查关键字段的空值率"""
        print("=" * 80)
        print("=== 关键字段空值率检查 ===")
        print("=" * 80)

        # 定义各表需要检查的字段
        table_fields = {
            'financial_income': ['revenue', 'net_profit'],
            'financial_balance': ['total_assets', 'net_assets'],
            'financial_cashflow': ['operating_cashflow']
        }

        if not self.connection:
            print("[错误] 数据库连接失败")
            return

        try:
            with self.connection.cursor() as cursor:
                for table, fields in table_fields.items():
                    print(f"\n[表名] {table}")

                    for field in fields:
                        # 查询总记录数和非空记录数
                        cursor.execute(f"""
                            SELECT
                                COUNT(*) as total_count,
                                COUNT({field}) as non_null_count
                            FROM {table}
                        """)
                        result = cursor.fetchone()

                        total = result['total_count']
                        non_null = result['non_null_count']

                        if total > 0:
                            null_rate = ((total - non_null) / total) * 100
                            print(f"  {field}: 空值率 = {null_rate:.2f}% ({non_null}/{total})")
                        else:
                            print(f"  {field}: 无数据")

        except Exception as e:
            print(f"[错误] 检查空值率失败: {e}")

        print("\n" + "=" * 80)

    def check_moutai_data(self):
        """抽查贵州茅台近5年数据"""
        print("=" * 80)
        print("=== 贵州茅台近5年财务数据抽查 ===")
        print("=" * 80)

        if not self.connection:
            print("[错误] 数据库连接失败")
            return

        # 计算5年前的时间
        five_years_ago = datetime.now() - timedelta(days=5*365)
        five_years_ago_str = five_years_ago.strftime('%Y-%m-%d')

        try:
            with self.connection.cursor() as cursor:
                print(f"\n贵州茅台代码: sh.600519")
                print(f"抽查时间范围: {five_years_ago_str} ~ 至今")

                # 查询三张表的关联数据
                sql = """
                SELECT
                    i.report_date,
                    i.report_type,
                    i.revenue as 营收_万元,
                    i.net_profit as 净利润_万元,
                    c.operating_cashflow as 经营现金流_万元,
                    b.total_assets as 总资产_万元,
                    b.net_assets as 净资产_万元
                FROM financial_income i
                INNER JOIN financial_balance b ON i.code = b.code AND i.report_date = b.report_date
                INNER JOIN financial_cashflow c ON i.code = c.code AND i.report_date = c.report_date
                WHERE i.code = 'sh.600519'
                    AND i.report_date >= %s
                    AND i.report_type IN ('年报', '半年报')
                ORDER BY i.report_date DESC
                """

                cursor.execute(sql, (five_years_ago_str,))
                results = cursor.fetchall()

                if not results:
                    print("  未找到贵州茅台近5年数据")
                    return

                print(f"\n找到 {len(results)} 条记录:")
                print("-" * 100)
                print(f"{'报告日期':<12} {'报告类型':<6} {'营收(万元)':>15} {'净利润(万元)':>15} {'经营现金流(万元)':>15} {'总资产(万元)':>15} {'净资产(万元)':>15}")
                print("-" * 100)

                for row in results:
                    print(f"{row['report_date']:<12} {row['report_type']:<6} "
                          f"{row['营收_万元']:>15,.0f} {row['净利润_万元']:>15,.0f} "
                          f"{row['经营现金流_万元']:>15,.0f} {row['总资产_万元']:>15,.0f} "
                          f"{row['净资产_万元']:>15,.0f}")

                print("-" * 100)

                # 打印数据质量说明
                print(f"\n[数据质量说明]")
                print("1. 贵州茅台公开数据参考（2023年报）：")
                print("   - 营收：1,475.77亿元 ≈ 1,475,7700万元")
                print("   - 净利润：747.34亿元 ≈ 747,3400万元")
                print("   - 经营现金流：665.93亿元 ≈ 665,9300万元")
                print("2. 对比数据库数据，检查数量级是否匹配")

        except Exception as e:
            print(f"[错误] 抽查茅台数据失败: {e}")

        print("\n" + "=" * 80)

    def find_anomalies(self):
        """找出异常数据"""
        print("=" * 80)
        print("=== 异常数据检查 ===")
        print("=" * 80)

        if not self.connection:
            print("[错误] 数据库连接失败")
            return

        try:
            with self.connection.cursor() as cursor:
                print("\n1. 净利润为正但经营性现金流为极大负值")
                sql1 = """
                SELECT COUNT(DISTINCT i.code) as stock_count,
                       COUNT(*) as record_count
                FROM financial_income i
                JOIN financial_cashflow c ON i.code = c.code AND i.report_date = c.report_date
                WHERE i.net_profit > 0
                    AND c.operating_cashflow < -10000000  -- 现金流负值超过1000万
                    AND i.report_type IN ('年报', '半年报')
                """
                cursor.execute(sql1)
                result1 = cursor.fetchone()
                print(f"  股票数量: {result1['stock_count']:,} 只")
                print(f"  记录数量: {result1['record_count']:,} 条")

                # 获取前10条异常记录详情
                sql1_detail = """
                SELECT i.code, i.report_date, i.report_type,
                       i.net_profit as 净利润,
                       c.operating_cashflow as 经营现金流
                FROM financial_income i
                JOIN financial_cashflow c ON i.code = c.code AND i.report_date = c.report_date
                WHERE i.net_profit > 0
                    AND c.operating_cashflow < -10000000
                    AND i.report_type IN ('年报', '半年报')
                ORDER BY c.operating_cashflow ASC
                LIMIT 10
                """
                cursor.execute(sql1_detail)
                details1 = cursor.fetchall()

                if details1:
                    print(f"  前10条异常记录:")
                    for idx, row in enumerate(details1, 1):
                        print(f"    {idx}. {row['code']} {row['report_date']} {row['report_type']}: "
                              f"净利润={row['净利润']:,.0f}, 经营现金流={row['经营现金流']:,.0f}")

                print("\n2. 总资产小于净资产（不合逻辑）")
                sql2 = """
                SELECT COUNT(*) as record_count
                FROM financial_balance
                WHERE total_assets < net_assets
                    AND total_assets IS NOT NULL
                    AND net_assets IS NOT NULL
                    AND report_type IN ('年报', '半年报')
                """
                cursor.execute(sql2)
                result2 = cursor.fetchone()
                print(f"  异常记录数: {result2['record_count']:,} 条")

                # 获取前10条异常记录详情
                sql2_detail = """
                SELECT code, report_date, report_type,
                       total_assets as 总资产,
                       net_assets as 净资产,
                       (net_assets - total_assets) as 差额
                FROM financial_balance
                WHERE total_assets < net_assets
                    AND total_assets IS NOT NULL
                    AND net_assets IS NOT NULL
                    AND report_type IN ('年报', '半年报')
                ORDER BY 差额 ASC
                LIMIT 10
                """
                cursor.execute(sql2_detail)
                details2 = cursor.fetchall()

                if details2:
                    print(f"  前10条异常记录:")
                    for idx, row in enumerate(details2, 1):
                        print(f"    {idx}. {row['code']} {row['report_date']} {row['report_type']}: "
                              f"总资产={row['总资产']:,.0f}, 净资产={row['净资产']:,.0f}, "
                              f"差额={row['差额']:,.0f}")

        except Exception as e:
            print(f"[错误] 查找异常数据失败: {e}")

        print("\n" + "=" * 80)

    def run_full_verification(self):
        """运行完整验证流程"""
        print("=" * 80)
        print("=== 财务报表数据完整性验证 ===")
        print("=" * 80)

        self.print_basic_stats()
        self.check_null_rates()
        self.check_moutai_data()
        self.find_anomalies()

        print("\n[完成] 验证流程结束")
        print("=" * 80)


def main():
    """主函数"""
    print("=" * 80)
    print("=== A股财务报表数据验证工具 ===")
    print("=" * 80)

    try:
        # 初始化验证器
        verifier = FinancialDataVerifier()

        # 注册Ctrl+C中断处理
        import signal
        def signal_handler(sig, frame):
            print("\n\n[警告] 用户中断，正在退出...")
            verifier.close()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)

        # 解析命令行参数
        if len(sys.argv) > 1:
            command = sys.argv[1].lower()

            if command == 'basic':
                # 只打印基本情况
                verifier.print_basic_stats()

            elif command == 'null':
                # 只检查空值率
                verifier.check_null_rates()

            elif command == 'moutai':
                # 只检查茅台数据
                verifier.check_moutai_data()

            elif command == 'anomaly':
                # 只检查异常数据
                verifier.find_anomalies()

            elif command == 'full' or command == 'verify':
                # 完整验证
                verifier.run_full_verification()

            elif command == 'help':
                print("\n使用方式:")
                print("  python verify_financial.py basic     # 打印基本情况")
                print("  python verify_financial.py null      # 检查空值率")
                print("  python verify_financial.py moutai    # 抽查茅台数据")
                print("  python verify_financial.py anomaly   # 检查异常数据")
                print("  python verify_financial.py full      # 完整验证")
                print("  python verify_financial.py help      # 显示帮助")
                print("\n示例:")
                print("  python verify_financial.py full      # 运行完整验证流程")
                print("  python verify_financial.py moutai    # 仅抽查茅台数据")

            else:
                print(f"未知命令: {command}")
                print("使用 'python verify_financial.py help' 查看帮助")

        else:
            # 默认显示帮助
            print("\n请指定命令:")
            print("  python verify_financial.py basic     # 打印基本情况")
            print("  python verify_financial.py null      # 检查空值率")
            print("  python verify_financial.py moutai    # 抽查茅台数据")
            print("  python verify_financial.py anomaly   # 检查异常数据")
            print("  python verify_financial.py full      # 完整验证")
            print("\n示例:")
            print("  python verify_financial.py full      # 运行完整验证流程")

        # 关闭数据库连接
        verifier.close()

    except Exception as e:
        print(f"[错误] 程序异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()