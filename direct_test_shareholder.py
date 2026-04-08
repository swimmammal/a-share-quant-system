#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
直接测试股东数据查询
"""

import sys
import os
import logging
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from analysis.factor_calculator import FactorCalculator

# 设置详细日志
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

def test_direct_query():
    """直接测试查询"""
    print("=" * 60)
    print("直接测试股东数据查询")
    print("=" * 60)

    calculator = FactorCalculator()

    # 测试1: 不带日期过滤
    print("\n1. 测试不带日期过滤:")
    print("-" * 40)
    test_codes = ['sh.600519']
    df = calculator.get_shareholder_data(test_codes, trade_date=None)
    print(f"返回DataFrame形状: {df.shape if df is not None else 'None'}")
    if df is not None and not df.empty:
        print(f"数据预览:")
        print(df.head())
        print(f"\n列数据类型:")
        print(df.dtypes)
        print(f"\nholder_type唯一值: {df['holder_type'].unique()}")
        print(f"hold_ratio类型: {type(df['hold_ratio'].iloc[0]) if len(df) > 0 else 'N/A'}")
    else:
        print("返回空DataFrame或None")

    # 测试2: 带日期过滤（但已注释掉）
    print("\n2. 测试带日期过滤 (trade_date='2024-12-31'):")
    print("-" * 40)
    df2 = calculator.get_shareholder_data(test_codes, trade_date='2024-12-31')
    print(f"返回DataFrame形状: {df2.shape if df2 is not None else 'None'}")
    if df2 is not None and not df2.empty:
        print(f"数据预览:")
        print(df2.head())

    # 测试3: 查看计算过程中的inst_holding_dict
    print("\n3. 测试calculate_factors_for_date中的计算逻辑:")
    print("-" * 40)

    # 模拟计算过程
    codes = ['sh.600519']
    shareholder_df = calculator.get_shareholder_data(codes, trade_date='2024-12-31')

    if shareholder_df is not None and not shareholder_df.empty:
        print(f"获取到股东数据: {len(shareholder_df)} 条记录")

        # 按股票代码分组，计算机构持股比例合计
        inst_holding_dict = {}
        for code in codes:
            stock_shareholder = shareholder_df[shareholder_df['code'] == code]
            if not stock_shareholder.empty:
                print(f"股票 {code} 的股东数据:")
                print(stock_shareholder[['holder_type', 'hold_ratio']])

                # 检查hold_ratio类型并求和
                hold_ratios = stock_shareholder['hold_ratio']
                print(f"hold_ratio类型: {hold_ratios.dtype}")
                print(f"hold_ratio值: {hold_ratios.values}")

                # 尝试转换为float
                try:
                    hold_ratios_float = hold_ratios.astype(float)
                    inst_holding = hold_ratios_float.sum()
                    inst_holding_dict[code] = inst_holding
                    print(f"机构持股比例合计: {inst_holding}")
                except Exception as e:
                    print(f"转换失败: {e}")
                    # 尝试手动转换
                    total = 0
                    for ratio in hold_ratios:
                        try:
                            total += float(ratio)
                        except:
                            print(f"无法转换值: {ratio}, 类型: {type(ratio)}")
                    inst_holding_dict[code] = total
                    print(f"手动计算合计: {total}")
            else:
                print(f"股票 {code} 无股东数据")

        print(f"\ninst_holding_dict: {inst_holding_dict}")
    else:
        print("未获取到股东数据")

    calculator.close()

def test_raw_sql():
    """测试原始SQL查询"""
    print("\n" + "=" * 60)
    print("测试原始SQL查询")
    print("=" * 60)

    import pymysql
    from dotenv import load_dotenv
    load_dotenv()

    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    try:
        connection = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 测试1: 直接查询
            sql = """
                SELECT code, report_date, holder_type, hold_ratio
                FROM stock_shareholder
                WHERE code = 'sh.600519'
                AND holder_type IN ('公募基金', '社会保障', '保险资金', '券商自营')
                ORDER BY code, report_date DESC
            """
            print(f"执行SQL: {sql}")
            cursor.execute(sql)
            results = cursor.fetchall()
            print(f"返回记录数: {len(results)}")
            if results:
                for i, row in enumerate(results):
                    print(f"记录 {i+1}:")
                    print(f"  代码: {row['code']}")
                    print(f"  报告日期: {row['report_date']}")
                    print(f"  机构类型: {row['holder_type']}")
                    print(f"  持股比例: {row['hold_ratio']} (类型: {type(row['hold_ratio'])})")

            # 测试2: 检查代码大小写
            print("\n检查代码大小写问题:")
            test_codes = ['sh.600519', 'SH.600519', 'Sh.600519']
            for test_code in test_codes:
                cursor.execute("SELECT COUNT(*) as cnt FROM stock_shareholder WHERE code = %s", (test_code,))
                count = cursor.fetchone()['cnt']
                print(f"  代码 '{test_code}': {count} 条记录")

            # 测试3: 检查机构类型精确匹配
            print("\n检查机构类型精确匹配:")
            inst_types = ['公募基金', '社会保障', '保险资金', '券商自营', '社保基金', '外资机构']
            for inst_type in inst_types:
                cursor.execute("SELECT COUNT(*) as cnt FROM stock_shareholder WHERE holder_type = %s", (inst_type,))
                count = cursor.fetchone()['cnt']
                print(f"  机构类型 '{inst_type}': {count} 条记录")

        connection.close()
    except Exception as e:
        print(f"数据库查询失败: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    test_direct_query()
    test_raw_sql()