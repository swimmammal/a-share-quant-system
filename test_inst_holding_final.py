#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
最终测试：验证 inst_holding 因子计算修复
"""

import sys
import os
import pymysql
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

def check_factor_values():
    """检查 factor_values 表中的 inst_holding 因子"""
    print("=" * 60)
    print("检查 factor_values 表中的 inst_holding 因子")
    print("=" * 60)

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
            # 检查 inst_holding 因子统计
            cursor.execute("""
                SELECT
                    COUNT(*) as total_count,
                    SUM(CASE WHEN factor_value IS NULL THEN 1 ELSE 0 END) as null_count,
                    SUM(CASE WHEN factor_value IS NOT NULL THEN 1 ELSE 0 END) as non_null_count
                FROM factor_values
                WHERE factor_name = 'inst_holding'
            """)
            stats = cursor.fetchone()

            total = stats['total_count'] or 0
            null_count = stats['null_count'] or 0
            non_null_count = stats['non_null_count'] or 0

            print(f"inst_holding 因子统计:")
            print(f"  总记录数: {total}")
            print(f"  NULL值数: {null_count}")
            print(f"  非NULL值数: {non_null_count}")

            if total == 0:
                print("  [INFO] 表中没有 inst_holding 因子记录")
            elif null_count == total:
                print("  [WARNING] 所有 inst_holding 因子值都是 NULL")
            elif non_null_count > 0:
                print(f"  [OK] 有 {non_null_count} 个非NULL值")

            # 查看一些样本数据
            cursor.execute("""
                SELECT trade_date, code, factor_value
                FROM factor_values
                WHERE factor_name = 'inst_holding'
                ORDER BY trade_date DESC, code
                LIMIT 10
            """)
            samples = cursor.fetchall()

            if samples:
                print(f"\ninst_holding 因子样本数据（最新10条）:")
                for i, sample in enumerate(samples):
                    value_str = "NULL" if sample['factor_value'] is None else f"{sample['factor_value']:.6f}"
                    print(f"  日期: {sample['trade_date']}, 股票: {sample['code']}, 值: {value_str}")
            else:
                print(f"\n[INFO] 没有找到 inst_holding 因子记录")

            # 检查其他因子是否有数据（对比）
            cursor.execute("""
                SELECT factor_name, COUNT(*) as count
                FROM factor_values
                GROUP BY factor_name
                ORDER BY factor_name
            """)
            factor_counts = cursor.fetchall()

            print(f"\n所有因子记录数对比:")
            print("-" * 40)
            for item in factor_counts:
                factor_name = item['factor_name']
                count = item['count']
                if factor_name == 'inst_holding':
                    print(f"  {factor_name:20s}: {count:6d} 条 [当前关注的因子]")
                elif count == 0:
                    print(f"  {factor_name:20s}: {count:6d} 条 [空]")
                else:
                    print(f"  {factor_name:20s}: {count:6d} 条")

        connection.close()

    except Exception as e:
        print(f"数据库查询失败: {e}")
        import traceback
        traceback.print_exc()

def main():
    """主函数"""
    print("inst_holding 因子修复最终测试")
    print("=" * 60)

    print("\n1. 修复的代码更改:")
    print("-" * 40)
    print("文件: analysis/factor_calculator.py")
    print("修改1: 第86行 - 更新 INSTITUTIONAL_TYPES 列表")
    print("   原值: ['公募基金', '社保基金', '保险资金', '外资机构']")
    print("   新值: ['公募基金', '社会保障', '保险资金', '券商自营']")
    print()
    print("修改2: 第465-493行 - 更新 get_shareholder_data() 方法")
    print("   - 使用 self.INSTITUTIONAL_TYPES 动态构建SQL条件")
    print("   - 添加调试日志")

    print("\n2. 运行因子计算测试:")
    print("-" * 40)
    print("由于数据日期不匹配问题，inst_holding 因子可能仍为 NULL")
    print("原因: 股东数据日期 (2026-03-31) 晚于日线数据 (2026-03-20)")
    print("解决方案: 采集历史股东数据或临时放宽日期过滤")

    print("\n3. 检查当前因子表状态:")
    check_factor_values()

    print("\n4. 建议下一步:")
    print("-" * 40)
    print("方案A: 采集历史股东数据")
    print("   1. 采集2020-2024年的股东持股数据")
    print("   2. 确保 report_date 与日线数据 trade_date 匹配")
    print("   3. 重新运行因子计算")
    print()
    print("方案B: 临时测试修复")
    print("   1. 临时注释掉 get_shareholder_data() 中的日期过滤条件")
    print("   2. 运行: python analysis/factor_calculator.py --date 2024-12-31")
    print("   3. 验证 inst_holding 因子值非空")
    print()
    print("方案C: 添加测试数据")
    print("   1. 在 stock_shareholder 表中添加2024-12-31的测试数据")
    print("   2. 重新计算因子")

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)

if __name__ == '__main__':
    main()