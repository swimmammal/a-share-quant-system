#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查因子计算后 inst_holding 因子的情况
"""

import pymysql
import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
host = os.getenv('DB_HOST', 'localhost')
port = int(os.getenv('DB_PORT', 3306))
user = os.getenv('DB_USER', 'root')
password = os.getenv('DB_PASSWORD', '')
database = os.getenv('DB_NAME', 'stock_db')

try:
    # 建立数据库连接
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
        print("检查因子计算后 inst_holding 因子情况")
        print("=" * 60)

        # 检查 inst_holding 因子统计
        cursor.execute("""
            SELECT
                trade_date,
                COUNT(*) as total,
                COUNT(CASE WHEN factor_value IS NULL THEN 1 END) as null_count,
                COUNT(CASE WHEN factor_value IS NOT NULL THEN 1 END) as non_null_count
            FROM factor_values
            WHERE factor_name = 'inst_holding'
            GROUP BY trade_date
            ORDER BY trade_date DESC
        """)
        inst_holding_stats = cursor.fetchall()

        if inst_holding_stats:
            print(f"inst_holding 因子统计（按日期分组）:")
            for stat in inst_holding_stats:
                total = stat['total']
                null_count = stat['null_count']
                non_null_count = stat['non_null_count']
                date = stat['trade_date']

                print(f"\n日期: {date}")
                print(f"  总记录数: {total}")
                print(f"  NULL值数: {null_count}")
                print(f"  非NULL值数: {non_null_count}")

                if null_count == total:
                    print(f"  [问题] 所有值都是 NULL")
                elif non_null_count > 0:
                    print(f"  [正常] 有 {non_null_count} 个非NULL值")
        else:
            print("[结果] factor_values 表中没有 inst_holding 因子记录")

        print("\n" + "=" * 60)
        print("所有因子统计（按因子名称）:")
        print("-" * 40)

        cursor.execute("""
            SELECT
                factor_name,
                COUNT(*) as total_records,
                COUNT(DISTINCT trade_date) as date_count,
                COUNT(DISTINCT code) as stock_count
            FROM factor_values
            GROUP BY factor_name
            ORDER BY factor_name
        """)
        all_factors = cursor.fetchall()

        for factor in all_factors:
            name = factor['factor_name']
            records = factor['total_records']
            dates = factor['date_count']
            stocks = factor['stock_count']

            if name == 'inst_holding':
                print(f"  {name:20s}: {records:8d} 条记录 [当前关注的因子]")
                print(f"                     {dates:8d} 个日期, {stocks:8d} 只股票")
            else:
                print(f"  {name:20s}: {records:8d} 条记录")

        print("\n" + "=" * 60)
        print("问题分析:")
        print("-" * 40)
        if not inst_holding_stats:
            print("1. inst_holding 因子完全没有记录")
            print("   原因: get_shareholder_data() 返回空数据")
            print("   SQL查询: SELECT code, report_date, holder_type, hold_ratio FROM stock_shareholder WHERE ...")
            print("   过滤条件: holder_type IN ('公募基金', '社会保障', '保险资金', '券商自营')")
            print("              AND report_date <= DATE_SUB('2024-12-31', INTERVAL 90 DAY)")
            print("   问题: 股东数据 report_date = 2026-03-31 不符合日期过滤条件")
        else:
            for stat in inst_holding_stats:
                if stat['null_count'] == stat['total']:
                    print(f"2. 日期 {stat['trade_date']} 的 inst_holding 值全是 NULL")
                    print("   原因: 可能是计算过程中遇到错误")
                    print("   建议: 检查 calculate_factors_for_date() 中的 inst_holding 计算逻辑")

        print("\n" + "=" * 60)
        print("建议的临时解决方案:")
        print("-" * 40)
        print("1. 临时禁用日期过滤（用于测试）:")
        print("   修改 get_shareholder_data() 方法，注释掉日期过滤条件:")
        print("   # sql += \" AND report_date <= DATE_SUB(%s, INTERVAL 90 DAY)\"")
        print("   # params.append(trade_date)")
        print()
        print("2. 重新运行因子计算:")
        print("   python analysis/factor_calculator.py --date 2024-12-31")
        print()
        print("3. 验证 inst_holding 因子:")
        print("   SELECT COUNT(*) FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL;")

    connection.close()

except Exception as e:
    print(f"数据库查询失败: {e}")
    import traceback
    traceback.print_exc()