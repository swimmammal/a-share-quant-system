#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查factor_values表中是否存在margin_flow因子数据
"""
import pymysql
import pandas as pd
import os
import sys
from dotenv import load_dotenv
import json

# 修复Windows控制台编码问题
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except AttributeError:
    pass

# 加载环境变量
load_dotenv()

# 数据库配置
host = os.getenv('DB_HOST', 'localhost')
port = int(os.getenv('DB_PORT', 3306))
user = os.getenv('DB_USER', 'root')
password = os.getenv('DB_PASSWORD', '')
database = os.getenv('DB_NAME', 'stock_db')

# 连接数据库
connection = pymysql.connect(
    host=host,
    port=port,
    user=user,
    password=password,
    database=database,
    charset='utf8mb4',
    cursorclass=pymysql.cursors.DictCursor
)

print("=== factor_values表检查 ===\n")

try:
    with connection.cursor() as cursor:
        # 1. 检查margin_flow因子是否存在
        print("1. 检查margin_flow因子是否存在:")
        print("-" * 60)
        cursor.execute("""
            SELECT COUNT(DISTINCT factor_name) as factor_count
            FROM factor_values
            WHERE factor_name = 'margin_flow'
        """)
        count_result = cursor.fetchone()
        factor_count = count_result['factor_count'] if count_result else 0

        if factor_count > 0:
            print(f"   [OK] margin_flow因子存在于factor_values表中")
        else:
            print(f"   [FAIL] margin_flow因子不存在于factor_values表中")
            print(f"   可能原因:")
            print(f"   1. 因子数据尚未计算或导入")
            print(f"   2. 因子名称拼写错误（当前查询: 'margin_flow'）")
            print(f"   3. factor_values表为空或未包含该因子")
            print()

        # 2. 检查所有因子列表
        print("\n2. factor_values表中的所有因子列表:")
        print("-" * 60)
        cursor.execute("""
            SELECT DISTINCT factor_name, COUNT(*) as record_count,
                   MIN(trade_date) as first_date,
                   MAX(trade_date) as last_date
            FROM factor_values
            GROUP BY factor_name
            ORDER BY factor_name
        """)
        all_factors = cursor.fetchall()

        print(f"   共发现 {len(all_factors)} 个不同因子:")
        for row in all_factors:
            first_date = row['first_date'].strftime('%Y-%m-%d') if hasattr(row['first_date'], 'strftime') else str(row['first_date'])
            last_date = row['last_date'].strftime('%Y-%m-%d') if hasattr(row['last_date'], 'strftime') else str(row['last_date'])
            print(f"   {row['factor_name']:<20} 记录数: {row['record_count']:>8}  时间范围: {first_date} ~ {last_date}")

        # 3. 检查因子值统计（如果存在）
        if factor_count > 0:
            print("\n3. margin_flow因子值统计:")
            print("-" * 60)
            cursor.execute("""
                SELECT COUNT(*) as total_records,
                       COUNT(DISTINCT trade_date) as date_count,
                       COUNT(DISTINCT code) as stock_count,
                       AVG(factor_value) as avg_value,
                       STD(factor_value) as std_value,
                       MIN(factor_value) as min_value,
                       MAX(factor_value) as max_value
                FROM factor_values
                WHERE factor_name = 'margin_flow'
            """)
            stats_result = cursor.fetchone()

            if stats_result:
                print(f"   总记录数: {stats_result['total_records']}")
                print(f"   日期数: {stats_result['date_count']}")
                print(f"   股票数: {stats_result['stock_count']}")
                print(f"   平均值: {stats_result['avg_value']:.6f}")
                print(f"   标准差: {stats_result['std_value']:.6f}")
                print(f"   最小值: {stats_result['min_value']:.6f}")
                print(f"   最大值: {stats_result['max_value']:.6f}")

            # 4. 检查各月数据完整性
            print("\n4. margin_flow因子各月数据完整性:")
            print("-" * 60)
            cursor.execute("""
                SELECT trade_date, COUNT(*) as record_count,
                       COUNT(DISTINCT code) as stock_count,
                       AVG(factor_value) as avg_value
                FROM factor_values
                WHERE factor_name = 'margin_flow'
                GROUP BY trade_date
                ORDER BY trade_date
            """)
            monthly_stats = cursor.fetchall()

            if monthly_stats:
                print(f"   {'日期':<12} {'记录数':>8} {'股票数':>8} {'平均值':>12}")
                print(f"   {'-'*12} {'-'*8} {'-'*8} {'-'*12}")
                for row in monthly_stats:
                    date_str = row['trade_date'].strftime('%Y-%m-%d') if hasattr(row['trade_date'], 'strftime') else str(row['trade_date'])
                    print(f"   {date_str:<12} {row['record_count']:>8} {row['stock_count']:>8} {row['avg_value']:>12.6f}")
            else:
                print("   无月度数据")

        # 5. 检查动态因子引擎中的因子列表
        print("\n5. 动态因子引擎配置检查:")
        print("-" * 60)
        # 导入DynamicFactorEngine类中的因子列表
        sys.path.append(os.path.dirname(__file__))
        try:
            from dynamic_factor_engine import DynamicFactorEngine
            engine_factors = DynamicFactorEngine.FACTORS
            print(f"   引擎中定义的因子列表 ({len(engine_factors)}个):")
            for i, factor in enumerate(engine_factors):
                marker = " [√]" if factor in [f['factor_name'] for f in all_factors] else " [×]"
                print(f"   {i+1:2d}. {factor:<20}{marker}")

            if 'margin_flow' in engine_factors:
                print(f"\n   [OK] margin_flow在引擎因子列表中")
                idx = engine_factors.index('margin_flow')
                print(f"   位置: 第{idx+1}个因子")
            else:
                print(f"\n   [FAIL] margin_flow不在引擎因子列表中")

        except ImportError as e:
            print(f"   无法导入dynamic_factor_engine: {e}")
        except Exception as e:
            print(f"   检查引擎配置时出错: {e}")

finally:
    connection.close()
    print("\n=== 检查完成 ===")