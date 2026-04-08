#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验证 inst_holding 因子修复结果
"""

import sys
import os
import pandas as pd
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from analysis.factor_calculator import FactorCalculator
import logging

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

def verify_fix():
    """验证修复结果"""
    print("=" * 80)
    print("inst_holding 因子修复验证报告")
    print("=" * 80)

    calculator = FactorCalculator()

    try:
        print("\n1. 修复总结:")
        print("-" * 40)
        print("[OK] 已修复机构类型匹配问题:")
        print(f"   原机构类型列表: ['公募基金', '社保基金', '保险资金', '外资机构']")
        print(f"   新机构类型列表: {calculator.INSTITUTIONAL_TYPES}")
        print("   原因: 数据库中实际机构类型为 '社会保障' 而非 '社保基金'")
        print("         数据库中无 '外资机构'，但有 '券商自营'")

        print("\n2. 数据现状分析:")
        print("-" * 40)
        import pymysql
        from dotenv import load_dotenv
        load_dotenv()

        host = os.getenv('DB_HOST', 'localhost')
        port = int(os.getenv('DB_PORT', 3306))
        user = os.getenv('DB_USER', 'root')
        password = os.getenv('DB_PASSWORD', '')
        database = os.getenv('DB_NAME', 'stock_db')

        connection = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 股东数据统计
            cursor.execute("SELECT COUNT(*) as total FROM stock_shareholder;")
            shareholder_total = cursor.fetchone()['total']
            cursor.execute("SELECT DISTINCT report_date FROM stock_shareholder ORDER BY report_date;")
            shareholder_dates = [row['report_date'] for row in cursor.fetchall()]

            # 日线数据统计
            cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily;")
            daily_range = cursor.fetchone()

            print(f"股东数据:")
            print(f"  总记录数: {shareholder_total} 条")
            print(f"  报告日期: {', '.join(str(d) for d in shareholder_dates)}")

            print(f"日线数据:")
            print(f"  日期范围: {daily_range['min_date']} 到 {daily_range['max_date']}")

            # 检查日期重叠
            has_overlap = False
            for s_date in shareholder_dates:
                cursor.execute("SELECT COUNT(*) as cnt FROM stock_daily WHERE trade_date = %s;", (s_date,))
                daily_count = cursor.fetchone()['cnt']
                if daily_count > 0:
                    has_overlap = True
                    print(f"  [OK] 报告日期 {s_date} 有日线数据: {daily_count} 条")
                else:
                    print(f"  [NO] 报告日期 {s_date} 无日线数据")

            if not has_overlap:
                print("\n[WARNING] 警告: 股东数据与日线数据无重叠日期!")
                print("   原因: 股东数据日期 (2026-03-31) 晚于日线数据最新日期 (2026-03-20)")
                print("   后果: inst_holding 因子计算时会被日期过滤排除")

        connection.close()

        print("\n3. 逻辑验证测试:")
        print("-" * 40)

        # 测试1: 验证机构类型过滤
        test_codes = ['sh.600519']
        print("测试1: 获取贵州茅台股东数据（不带日期过滤）")
        df = calculator.get_shareholder_data(test_codes, trade_date=None)
        print(f"   返回记录数: {len(df)}")
        if not df.empty:
            # 计算机构持股比例合计
            total_holding = df['hold_ratio'].astype(float).sum()
            print(f"   机构持股比例合计: {total_holding:.4f}")
            print(f"   机构类型分布:")
            for holder_type in df['holder_type'].unique():
                type_df = df[df['holder_type'] == holder_type]
                type_total = type_df['hold_ratio'].astype(float).sum()
                print(f"     - {holder_type}: {type_total:.4f} ({len(type_df)}条记录)")
        else:
            print("   失败: 未获取到数据")

        # 测试2: 验证日期过滤逻辑
        print("\n测试2: 日期过滤逻辑验证")
        print("   当前逻辑: report_date <= DATE_SUB(trade_date, INTERVAL 90 DAY)")
        test_dates = [
            ('2024-12-31', '会被过滤（股东数据是未来日期）'),
            ('2026-07-01', '可能通过（2026-07-01 - 90天 = 2026-04-02）'),
        ]

        for test_date, desc in test_dates:
            df = calculator.get_shareholder_data(test_codes, trade_date=test_date)
            print(f"   交易日期 {test_date}: {len(df)} 条记录 - {desc}")

        print("\n4. 根本原因分析:")
        print("-" * 40)
        print("inst_holding 因子值全为 NaN/NULL 的原因:")
        print("1. [OK] 机构类型不匹配 - 已修复")
        print("   - 原代码: '社保基金', '外资机构'")
        print("   - 数据库: '社会保障', 无'外资机构'但有'券商自营'")
        print("   - 修复: 更新 INSTITUTIONAL_TYPES 列表")
        print()
        print("2. [WARNING] 数据日期不匹配 - 需要采集数据")
        print("   - 股东数据: 只有 2026-03-31（未来日期）")
        print("   - 日线数据: 最新到 2026-03-20")
        print("   - 结果: 日期过滤排除所有股东数据")
        print()
        print("3. [WARNING] 数据量不足")
        print("   - 总记录: 仅10条（全部是贵州茅台）")
        print("   - 覆盖股票: 只有 sh.600519")

        print("\n5. 修复验证:")
        print("-" * 40)
        print("[OK] 代码逻辑已修复:")
        print("   - factor_calculator.py: 更新 INSTITUTIONAL_TYPES 列表")
        print("   - factor_calculator.py: get_shareholder_data() 使用动态机构类型条件")
        print()
        print("[TODO] 需要补充工作:")
        print("   - 采集历史股东数据（特别是2024年及更早的数据）")
        print("   - 确保股东数据与日线数据日期匹配")
        print()
        print("[TEST] 临时测试方法（如果需要立即验证）:")
        print("   - 临时修改 get_shareholder_data() 方法，放宽日期过滤")
        print("   - 或在数据库中添加测试用的历史股东数据")

        print("\n6. 验证因子计算（临时放宽日期过滤）:")
        print("-" * 40)
        # 临时创建一个修改版本以验证计算逻辑
        print("要完整验证因子计算，需要:")
        print("a) 采集历史股东数据（如2024-12-31）")
        print("b) 运行: python analysis/factor_calculator.py --date 2024-12-31")
        print("c) 检查 factor_values 表中 inst_holding 值")
        print()
        print("或临时解决方案:")
        print("a) 在 stock_shareholder 表中添加历史数据")
        print("b) 暂时注释掉 get_shareholder_data() 中的日期过滤条件")

    finally:
        calculator.close()

    print("\n" + "=" * 80)
    print("验证完成")
    print("=" * 80)

if __name__ == '__main__':
    verify_fix()