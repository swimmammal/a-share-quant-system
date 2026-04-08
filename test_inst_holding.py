#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 inst_holding 因子计算逻辑
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from analysis.factor_calculator import FactorCalculator
import logging

# 设置更详细的日志
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

def test_get_shareholder_data():
    """测试获取股东数据"""
    print("=" * 60)
    print("测试 get_shareholder_data 方法")
    print("=" * 60)

    calculator = FactorCalculator()

    # 使用数据库中存在股票的代码（根据检查脚本）
    test_codes = ['sh.600519']  # 贵州茅台

    print(f"\n1. 测试不带日期过滤:")
    print("-" * 40)
    df_no_date = calculator.get_shareholder_data(test_codes, trade_date=None)
    print(f"返回记录数: {len(df_no_date)}")
    if not df_no_date.empty:
        print(f"数据预览:")
        print(df_no_date.head())
        print(f"\n字段类型:")
        print(df_no_date.dtypes)
    else:
        print("无数据返回")

    print(f"\n2. 测试带日期过滤 (trade_date='2024-12-31'):")
    print("-" * 40)
    df_with_date = calculator.get_shareholder_data(test_codes, trade_date='2024-12-31')
    print(f"返回记录数: {len(df_with_date)}")
    if not df_with_date.empty:
        print(f"数据预览:")
        print(df_with_date.head())
    else:
        print("无数据返回（可能是日期过滤问题）")

    print(f"\n3. 测试带未来日期过滤 (trade_date='2026-12-31'):")
    print("-" * 40)
    df_future = calculator.get_shareholder_data(test_codes, trade_date='2026-12-31')
    print(f"返回记录数: {len(df_future)}")
    if not df_future.empty:
        print(f"数据预览:")
        print(df_future.head())
    else:
        print("无数据返回")

    calculator.close()

def test_calculate_factors():
    """测试因子计算"""
    print("\n" + "=" * 60)
    print("测试 calculate_factors_for_date 方法")
    print("=" * 60)

    calculator = FactorCalculator()

    # 测试日期：使用数据库中有数据的日期（2026-03-31）
    # 注意：因子计算可能需要历史数据，这里只是测试 inst_holding
    test_date = '2026-03-31'

    print(f"\n计算交易日 {test_date} 的因子...")
    factor_df = calculator.calculate_factors_for_date(test_date)

    if factor_df.empty:
        print("因子计算结果为空")
    else:
        print(f"因子计算结果: {len(factor_df)} 条记录")
        # 筛选 inst_holding 因子
        inst_holding_df = factor_df[factor_df['factor_name'] == 'inst_holding']
        if inst_holding_df.empty:
            print("未找到 inst_holding 因子")
        else:
            print(f"inst_holding 因子记录数: {len(inst_holding_df)}")
            print("inst_holding 因子值:")
            for _, row in inst_holding_df.iterrows():
                print(f"  股票 {row['code']}: {row['factor_value']}")

    calculator.close()

def check_data_issue():
    """检查数据问题"""
    print("\n" + "=" * 60)
    print("检查数据问题")
    print("=" * 60)

    import pymysql
    from dotenv import load_dotenv
    load_dotenv()

    # 数据库配置
    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    try:
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 检查所有不同的 report_date
            cursor.execute("SELECT DISTINCT report_date FROM stock_shareholder ORDER BY report_date;")
            dates = cursor.fetchall()
            print(f"数据库中共有 {len(dates)} 个不同的报告日期:")
            for date in dates:
                print(f"  {date['report_date']}")

            # 检查每个日期的记录数
            cursor.execute("SELECT report_date, COUNT(*) as count FROM stock_shareholder GROUP BY report_date ORDER BY report_date;")
            date_counts = cursor.fetchall()
            print(f"\n各报告日期的记录数:")
            for item in date_counts:
                print(f"  {item['report_date']}: {item['count']} 条记录")

            # 检查贵州茅台的数据
            cursor.execute("SELECT report_date, holder_type, hold_ratio FROM stock_shareholder WHERE code = 'sh.600519' ORDER BY report_date, holder_rank;")
            maotai_data = cursor.fetchall()
            print(f"\n贵州茅台 (sh.600519) 的股东数据:")
            for item in maotai_data:
                print(f"  报告日期: {item['report_date']}, 机构类型: {item['holder_type']}, 持股比例: {item['hold_ratio']}")

            # 计算贵州茅台的机构持股比例合计
            cursor.execute("""
                SELECT code, report_date, SUM(hold_ratio) as total_inst_holding
                FROM stock_shareholder
                WHERE code = 'sh.600519'
                AND holder_type IN ('公募基金', '社会保障', '保险资金', '券商自营')
                GROUP BY code, report_date
            """)
            maotai_total = cursor.fetchall()
            print(f"\n贵州茅台的机构持股比例合计:")
            for item in maotai_total:
                print(f"  报告日期: {item['report_date']}, 总机构持股比例: {item['total_inst_holding']}")

        connection.close()

    except Exception as e:
        print(f"数据库查询失败: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    print("inst_holding 因子计算问题排查")
    print("=" * 60)

    # 检查数据问题
    check_data_issue()

    # 测试获取股东数据
    test_get_shareholder_data()

    # 测试因子计算
    test_calculate_factors()