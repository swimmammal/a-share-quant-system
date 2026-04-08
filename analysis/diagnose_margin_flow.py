#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
诊断margin_flow因子RankIC缺失原因
"""
import pymysql
import pandas as pd
import os
import sys
from dotenv import load_dotenv
from datetime import datetime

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

print("=== margin_flow因子RankIC缺失诊断 ===\n")

try:
    with connection.cursor() as cursor:
        # 1. 检查factor_rankic表中是否有margin_flow记录
        print("1. 检查factor_rankic表中的margin_flow记录:")
        print("-" * 60)
        cursor.execute("""
            SELECT COUNT(*) as total_count,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(DISTINCT pool) as pool_count,
                   MIN(trade_date) as first_date,
                   MAX(trade_date) as last_date
            FROM factor_rankic
            WHERE factor_name = 'margin_flow'
        """)
        rankic_stats = cursor.fetchone()

        if rankic_stats and rankic_stats['total_count'] > 0:
            print(f"   [OK] factor_rankic表中有margin_flow记录")
            print(f"   总记录数: {rankic_stats['total_count']}")
            print(f"   日期数: {rankic_stats['date_count']}")
            print(f"   分池数: {rankic_stats['pool_count']}")
            print(f"   最早日期: {rankic_stats['first_date']}")
            print(f"   最晚日期: {rankic_stats['last_date']}")

            # 获取详细记录
            cursor.execute("""
                SELECT pool, COUNT(*) as count,
                       AVG(rankic) as avg_rankic,
                       MIN(rankic) as min_rankic,
                       MAX(rankic) as max_rankic
                FROM factor_rankic
                WHERE factor_name = 'margin_flow'
                GROUP BY pool
                ORDER BY pool
            """)
            pool_stats = cursor.fetchall()
            print("\n   各池统计:")
            for row in pool_stats:
                print(f"     {row['pool'].upper()}: 记录数={row['count']}, 平均RankIC={row['avg_rankic']:.6f}, 范围=[{row['min_rankic']:.6f}, {row['max_rankic']:.6f}]")
        else:
            print(f"   [FAIL] factor_rankic表中无margin_flow记录")

        # 2. 检查factor_icir表中是否有margin_flow记录
        print("\n2. 检查factor_icir表中的margin_flow记录:")
        print("-" * 60)
        cursor.execute("""
            SELECT COUNT(*) as total_count,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(DISTINCT pool) as pool_count
            FROM factor_icir
            WHERE factor_name = 'margin_flow'
        """)
        icir_stats = cursor.fetchone()

        if icir_stats and icir_stats['total_count'] > 0:
            print(f"   [OK] factor_icir表中有margin_flow记录")
            print(f"   总记录数: {icir_stats['total_count']}")
            print(f"   日期数: {icir_stats['date_count']}")
            print(f"   分池数: {icir_stats['pool_count']}")
        else:
            print(f"   [FAIL] factor_icir表中无margin_flow记录")

        # 3. 检查数据日期对齐情况
        print("\n3. 检查数据日期对齐情况:")
        print("-" * 60)

        # 获取factor_values中margin_flow的日期
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM factor_values
            WHERE factor_name = 'margin_flow'
            ORDER BY trade_date
        """)
        factor_dates = [row['trade_date'] for row in cursor.fetchall()]
        print(f"   factor_values中margin_flow的日期数: {len(factor_dates)}")
        print(f"   日期范围: {factor_dates[0]} ~ {factor_dates[-1]}")

        # 获取stock_pool中的日期
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM stock_pool
            ORDER BY trade_date
        """)
        pool_dates = [row['trade_date'] for row in cursor.fetchall()]
        print(f"   stock_pool中的日期数: {len(pool_dates)}")
        print(f"   日期范围: {pool_dates[0]} ~ {pool_dates[-1]}")

        # 获取factor_values中其他因子（如beta_21d）的日期作为参考
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM factor_values
            WHERE factor_name = 'beta_21d'
            ORDER BY trade_date
        """)
        beta_dates = [row['trade_date'] for row in cursor.fetchall()]
        print(f"   factor_values中beta_21d的日期数: {len(beta_dates)}")

        # 检查日期交集
        factor_dates_set = set(factor_dates)
        pool_dates_set = set(pool_dates)
        common_dates = factor_dates_set.intersection(pool_dates_set)
        print(f"   margin_flow与stock_pool的公共日期数: {len(common_dates)}")

        if len(common_dates) < 10:
            print(f"   [WARNING] 公共日期数较少，可能影响RankIC计算")
            # 显示前几个公共日期
            common_dates_sorted = sorted(list(common_dates))
            print(f"   前5个公共日期: {common_dates_sorted[:5]}")

        # 4. 检查Step2处理日期
        print("\n4. 检查Step2处理日期:")
        print("-" * 60)

        # 获取factor_rankic中其他因子（如beta_21d）的日期
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM factor_rankic
            WHERE factor_name = 'beta_21d'
            AND rankic IS NOT NULL
            ORDER BY trade_date
        """)
        beta_rankic_dates = [row['trade_date'] for row in cursor.fetchall()]
        print(f"   factor_rankic中beta_21d的有效日期数: {len(beta_rankic_dates)}")
        print(f"   日期范围: {beta_rankic_dates[0]} ~ {beta_rankic_dates[-1]}")

        # 检查margin_flow在factor_values中是否有这些日期的数据
        missing_in_factor_values = []
        for date in beta_rankic_dates[:10]:  # 检查前10个日期
            cursor.execute("""
                SELECT COUNT(*) as cnt
                FROM factor_values
                WHERE factor_name = 'margin_flow'
                AND trade_date = %s
            """, (date,))
            result = cursor.fetchone()
            if result['cnt'] == 0:
                missing_in_factor_values.append(date)

        if missing_in_factor_values:
            print(f"   [WARNING] beta_21d的前10个RankIC日期中，有{len(missing_in_factor_values)}个日期在margin_flow中无数据:")
            for date in missing_in_factor_values[:5]:
                print(f"     {date}")
        else:
            print(f"   [OK] beta_21d的前10个RankIC日期在margin_flow中都有数据")

        # 5. 检查因子值缺失情况
        print("\n5. 检查因子值缺失情况:")
        print("-" * 60)

        # 选取一个公共日期检查
        if common_dates:
            sample_date = sorted(list(common_dates))[-1]  # 取最近的一个公共日期
            print(f"   以 {sample_date} 为例检查:")

            # 获取该日期stock_pool中的股票
            cursor.execute("""
                SELECT COUNT(*) as pool_stocks
                FROM stock_pool
                WHERE trade_date = %s
            """, (sample_date,))
            pool_result = cursor.fetchone()
            pool_stocks = pool_result['pool_stocks'] if pool_result else 0

            # 获取该日期margin_flow因子值
            cursor.execute("""
                SELECT COUNT(*) as factor_stocks
                FROM factor_values
                WHERE factor_name = 'margin_flow'
                AND trade_date = %s
            """, (sample_date,))
            factor_result = cursor.fetchone()
            factor_stocks = factor_result['factor_stocks'] if factor_result else 0

            print(f"     stock_pool中股票数: {pool_stocks}")
            print(f"     margin_flow因子值数: {factor_stocks}")
            print(f"     覆盖率: {factor_stocks/pool_stocks*100:.1f}%")

            if factor_stocks < pool_stocks * 0.5:
                print(f"     [WARNING] 覆盖率低于50%，可能影响RankIC计算")

        # 6. 建议
        print("\n6. 诊断建议:")
        print("-" * 60)

        if rankic_stats and rankic_stats['total_count'] > 0:
            print("   [INFO] factor_rankic表中已有margin_flow记录")
            print("   建议检查factor_icir表是否已计算ICIR")
            print("   如ICIR未计算，可运行: python dynamic_factor_engine.py --step3")
        else:
            print("   [INFO] factor_rankic表中无margin_flow记录")
            print("   可能原因:")
            print("   1. Step2计算RankIC时跳过margin_flow（检查日期对齐）")
            print("   2. margin_flow因子数据不完整（检查覆盖率）")
            print("   3. Step2运行时出错（检查日志）")
            print("\n   建议操作:")
            print("   1. 清空factor_rankic表重新运行Step2")
            print("      DELETE FROM factor_rankic;")
            print("      python dynamic_factor_engine.py --step2")
            print("   2. 检查margin_flow因子数据完整性")
            print("   3. 确认因子方向配置正确（margin_flow应为正向因子）")

finally:
    connection.close()
    print("\n=== 诊断完成 ===")