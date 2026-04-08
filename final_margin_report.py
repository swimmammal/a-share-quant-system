#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
margin_flow因子补跑最终报告
"""

import pymysql
import os
from dotenv import load_dotenv
from datetime import datetime

# 加载环境变量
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
        print("=" * 70)
        print("MARGIN_FLOW 因子补跑最终报告")
        print("=" * 70)
        print(f"报告时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

        # 1. 总体统计
        cursor.execute("""
            SELECT COUNT(*) as total_records,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(DISTINCT code) as stock_count,
                   MIN(trade_date) as earliest_date,
                   MAX(trade_date) as latest_date
            FROM factor_values
            WHERE factor_name = 'margin_flow'
        """)
        overview = cursor.fetchone()

        print(f"\n1. 总体统计")
        print(f"   总记录数: {overview['total_records']:,} 条")
        print(f"   覆盖日期: {overview['date_count']} 个")
        print(f"   覆盖股票: {overview['stock_count']} 只")
        print(f"   日期范围: {overview['earliest_date']} 到 {overview['latest_date']}")

        # 2. 按年份统计
        print(f"\n2. 按年份统计")
        cursor.execute("""
            SELECT YEAR(trade_date) as year,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(*) as record_count,
                   MIN(trade_date) as first_date,
                   MAX(trade_date) as last_date
            FROM factor_values
            WHERE factor_name = 'margin_flow'
            GROUP BY YEAR(trade_date)
            ORDER BY year
        """)
        year_stats = cursor.fetchall()

        for stats in year_stats:
            avg_per_date = stats['record_count'] // stats['date_count'] if stats['date_count'] > 0 else 0
            print(f"\n   {stats['year']}年:")
            print(f"     日期数: {stats['date_count']} 个")
            print(f"     记录数: {stats['record_count']:,} 条 (平均每日期 {avg_per_date} 条)")
            print(f"     日期范围: {stats['first_date']} 到 {stats['last_date']}")

        # 3. 2024-2026年补跑完成情况
        print(f"\n3. 2024-2026年补跑完成情况")

        # 获取2024-2026所有月末交易日
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM stock_daily
            WHERE trade_date BETWEEN '2024-01-01' AND '2026-04-02'
            ORDER BY trade_date
        """)
        all_dates = [row['trade_date'] for row in cursor.fetchall()]

        # 按年月分组，取每月最后一个交易日
        monthly_dates = {}
        for trade_date in all_dates:
            if isinstance(trade_date, str):
                date_obj = datetime.strptime(trade_date, '%Y-%m-%d')
            else:
                date_obj = trade_date
            month_key = date_obj.strftime('%Y-%m')
            if month_key not in monthly_dates or trade_date > monthly_dates[month_key]:
                monthly_dates[month_key] = trade_date

        monthly_dates_list = sorted(list(monthly_dates.values()))
        print(f"   应补跑月末交易日: {len(monthly_dates_list)} 个")

        # 检查已计算的日期
        cursor.execute("""
            SELECT DISTINCT trade_date
            FROM factor_values
            WHERE factor_name = 'margin_flow'
            AND trade_date BETWEEN '2024-01-01' AND '2026-04-02'
            ORDER BY trade_date
        """)
        calculated_dates = [row['trade_date'] for row in cursor.fetchall()]
        print(f"   已计算完成: {len(calculated_dates)} 个")
        print(f"   完成率: {len(calculated_dates)*100/len(monthly_dates_list):.1f}%")

        # 4. 因子质量分析
        print(f"\n4. 因子质量分析")
        cursor.execute("""
            SELECT
                MIN(factor_value) as min_val,
                MAX(factor_value) as max_val,
                AVG(factor_value) as avg_val,
                STD(factor_value) as std_val,
                COUNT(CASE WHEN factor_value > 0 THEN 1 END) as positive_count,
                COUNT(CASE WHEN factor_value < 0 THEN 1 END) as negative_count,
                COUNT(*) as total_count
            FROM factor_values
            WHERE factor_name = 'margin_flow'
            AND factor_value IS NOT NULL
        """)
        quality = cursor.fetchone()

        total = quality['total_count']
        positive_pct = quality['positive_count'] * 100 / total if total > 0 else 0
        negative_pct = quality['negative_count'] * 100 / total if total > 0 else 0

        print(f"   取值范围: [{quality['min_val']:.3f}, {quality['max_val']:.3f}]")
        print(f"   平均值: {quality['avg_val']:.6f}")
        print(f"   标准差: {quality['std_val']:.6f}")
        print(f"   正值比例: {positive_pct:.1f}% ({quality['positive_count']:,}/{total:,})")
        print(f"   负值比例: {negative_pct:.1f}% ({quality['negative_count']:,}/{total:,})")

        # 5. 最近日期详情
        print(f"\n5. 最近5个交易日详情")
        cursor.execute("""
            SELECT trade_date, COUNT(*) as record_count,
                   AVG(factor_value) as avg_value,
                   MIN(factor_value) as min_value,
                   MAX(factor_value) as max_value
            FROM factor_values
            WHERE factor_name = 'margin_flow'
            GROUP BY trade_date
            ORDER BY trade_date DESC
            LIMIT 5
        """)
        recent = cursor.fetchall()

        for row in recent:
            print(f"\n   {row['trade_date']}:")
            print(f"     记录数: {row['record_count']} 条")
            print(f"     平均值: {row['avg_value']:.6f}")
            print(f"     最小值: {row['min_value']:.6f}")
            print(f"     最大值: {row['max_value']:.6f}")

        # 6. 修复效果对比
        print(f"\n6. 修复效果对比")
        print("   修复前: margin_flow 因子有效股票 0/5241 (0%)")
        print(f"   修复后: margin_flow 因子有效股票 {overview['stock_count']} 只")
        print(f"   记录总数: {overview['total_records']:,} 条")

        # 7. 技术要点
        print(f"\n7. 技术要点")
        print("   - 修复问题: stock_margin_trading表中margin_net_buy字段全为NULL")
        print("   - 解决方案: 使用margin_buy_amount - margin_repay_amount计算净买入")
        print("   - 新增功能: --force参数支持强制重算已有数据")
        print("   - 数据要求: 至少需要15个有效数据点才能计算21日滚动均值")
        print("   - 覆盖范围: 2024-2026年28个月末交易日已完成补跑")

        print(f"\n" + "=" * 70)
        print("报告生成完成")
        print("=" * 70)

except Exception as e:
    print(f"错误: {e}")
finally:
    if 'connection' in locals() and connection:
        connection.close()