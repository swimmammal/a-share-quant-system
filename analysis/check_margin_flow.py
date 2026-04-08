#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查margin_flow因子表现
"""
import pymysql
import pandas as pd
import os
import sys
from dotenv import load_dotenv
import json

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

print("=== margin_flow因子表现分析 ===\n")

try:
    with connection.cursor() as cursor:
        # 1. 查询ICIR统计
        print("1. ICIR统计（各池平均ICIR）:")
        print("-" * 60)
        cursor.execute("""
            SELECT pool, factor_name,
                   AVG(icir) as avg_icir,
                   STD(icir) as std_icir,
                   COUNT(*) as count,
                   AVG(ic_mean) as avg_ic_mean,
                   AVG(ic_std) as avg_ic_std,
                   AVG(ic_positive_ratio) as avg_positive_ratio
            FROM factor_icir
            WHERE factor_name = 'margin_flow'
            GROUP BY pool, factor_name
            ORDER BY pool
        """)
        icir_results = cursor.fetchall()

        if icir_results:
            for row in icir_results:
                print(f"  池: {row['pool'].upper()}")
                print(f"    平均ICIR: {row['avg_icir']:.6f}")
                print(f"    ICIR标准差: {row['std_icir']:.6f}")
                print(f"    样本数: {row['count']}")
                print(f"    平均原始IC均值: {row['avg_ic_mean']:.6f}")
                print(f"    平均原始IC标准差: {row['avg_ic_std']:.6f}")
                print(f"    平均正向比例: {row['avg_positive_ratio']*100:.2f}%")
                print()
        else:
            print("   无ICIR数据")

        # 2. 查询RankIC统计
        print("\n2. RankIC统计（各池平均RankIC）:")
        print("-" * 60)
        cursor.execute("""
            SELECT pool, factor_name,
                   AVG(rankic) as avg_rankic,
                   STD(rankic) as std_rankic,
                   COUNT(*) as count,
                   MIN(rankic) as min_rankic,
                   MAX(rankic) as max_rankic,
                   SUM(CASE WHEN rankic > 0 THEN 1 ELSE 0 END) as positive_count
            FROM factor_rankic
            WHERE factor_name = 'margin_flow'
            GROUP BY pool, factor_name
            ORDER BY pool
        """)
        rankic_results = cursor.fetchall()

        if rankic_results:
            for row in rankic_results:
                print(f"  池: {row['pool'].upper()}")
                print(f"    平均RankIC: {row['avg_rankic']:.6f}")
                print(f"    RankIC标准差: {row['std_rankic']:.6f}")
                print(f"    样本数: {row['count']}")
                print(f"    RankIC范围: [{row['min_rankic']:.6f}, {row['max_rankic']:.6f}]")
                positive_ratio = row['positive_count'] / row['count'] * 100 if row['count'] > 0 else 0
                print(f"    正向比例: {positive_ratio:.2f}%")
                print()
        else:
            print("   无RankIC数据")

        # 3. 查询时序数据（最近12个月）
        print("\n3. 最近12个月的ICIR时序数据:")
        print("-" * 60)
        cursor.execute("""
            SELECT pool, trade_date, icir, ic_mean, ic_std, ic_positive_ratio
            FROM factor_icir
            WHERE factor_name = 'margin_flow'
            AND trade_date >= DATE_SUB((SELECT MAX(trade_date) FROM factor_icir WHERE factor_name = 'margin_flow'), INTERVAL 12 MONTH)
            ORDER BY pool, trade_date DESC
        """)
        ts_results = cursor.fetchall()

        if ts_results:
            current_pool = None
            for row in ts_results:
                pool = row['pool']
                if pool != current_pool:
                    print(f"\n  池: {pool.upper()}")
                    print(f"    {'日期':<12} {'ICIR':>10} {'原始IC均值':>12} {'原始IC标准差':>12} {'正向比例':>10}")
                    print(f"    {'-'*12} {'-'*10} {'-'*12} {'-'*12} {'-'*10}")
                    current_pool = pool

                date_str = row['trade_date'].strftime('%Y-%m-%d') if hasattr(row['trade_date'], 'strftime') else str(row['trade_date'])
                print(f"    {date_str:<12} {row['icir']:>10.4f} {row['ic_mean']:>12.4f} {row['ic_std']:>12.4f} {row['ic_positive_ratio']*100:>9.1f}%")
        else:
            print("   无最近12个月数据")

        # 4. 与其他因子比较（ICIR排名）
        print("\n4. 在各池中的ICIR排名:")
        print("-" * 60)
        cursor.execute("""
            WITH factor_icir_avg AS (
                SELECT pool, factor_name, AVG(icir) as avg_icir,
                       ROW_NUMBER() OVER (PARTITION BY pool ORDER BY AVG(icir) DESC) as rank_desc,
                       ROW_NUMBER() OVER (PARTITION BY pool ORDER BY AVG(icir) ASC) as rank_asc
                FROM factor_icir
                WHERE icir IS NOT NULL
                GROUP BY pool, factor_name
            )
            SELECT pool, factor_name, avg_icir, rank_desc, rank_asc
            FROM factor_icir_avg
            WHERE factor_name = 'margin_flow'
            ORDER BY pool
        """)
        rank_results = cursor.fetchall()

        if rank_results:
            for row in rank_results:
                print(f"  池: {row['pool'].upper()}")
                print(f"    平均ICIR: {row['avg_icir']:.6f}")
                print(f"    排名（降序）: {row['rank_desc']}")
                print(f"    排名（升序）: {row['rank_asc']}")

                # 获取总因子数
                cursor.execute("SELECT COUNT(DISTINCT factor_name) as total FROM factor_icir WHERE pool = %s", (row['pool'],))
                total_result = cursor.fetchone()
                total_factors = total_result['total'] if total_result else 0
                print(f"    总因子数: {total_factors}")
                print()
        else:
            print("   无排名数据（可能ICIR全为NULL）")

        # 5. 检查方向配置
        print("\n5. 因子方向配置检查:")
        print("-" * 60)
        cursor.execute("SELECT direction FROM factor_icir WHERE factor_name = 'margin_flow' LIMIT 1")
        direction_result = cursor.fetchone()
        if direction_result:
            direction = direction_result['direction']
            print(f"  数据库中存储的方向系数: {direction}")
            print(f"  解释: {direction} = {'正向因子（IC>0为有效）' if direction > 0 else '负向因子（IC<0为有效）'}")
        else:
            print("  未找到方向配置")

finally:
    connection.close()
    print("\n=== 分析完成 ===")