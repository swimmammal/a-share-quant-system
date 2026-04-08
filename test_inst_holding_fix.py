#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 inst_holding 因子修复
"""

import sys
import os
import pymysql
from dotenv import load_dotenv
import subprocess

# 加载环境变量
load_dotenv()

def cleanup_old_records():
    """清理旧的 inst_holding 记录"""
    print("清理旧的 inst_holding 因子记录...")

    # 数据库配置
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
            # 检查并删除2024-12-31的inst_holding记录
            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31';")
            count = cursor.fetchone()['cnt']
            print(f"找到 {count} 条2024-12-31的inst_holding记录")

            if count > 0:
                cursor.execute("DELETE FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31';")
                deleted = cursor.rowcount
                connection.commit()
                print(f"已删除 {deleted} 条记录")

        connection.close()
    except Exception as e:
        print(f"清理记录失败: {e}")

def run_factor_calculation():
    """运行因子计算"""
    print("\n运行因子计算...")
    cmd = [sys.executable, "analysis/factor_calculator.py", "--date", "2024-12-31"]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        print("标准输出:")
        print(result.stdout)
        if result.stderr:
            print("标准错误:")
            print(result.stderr)
        print(f"返回码: {result.returncode}")
        return result.returncode == 0
    except Exception as e:
        print(f"运行因子计算失败: {e}")
        return False

def check_results():
    """检查结果"""
    print("\n检查计算结果...")

    # 数据库配置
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
            # 检查inst_holding统计
            cursor.execute("""
                SELECT
                    COUNT(*) as total,
                    COUNT(CASE WHEN factor_value IS NULL THEN 1 END) as null_count,
                    COUNT(CASE WHEN factor_value IS NOT NULL THEN 1 END) as non_null_count
                FROM factor_values
                WHERE factor_name = 'inst_holding'
                AND trade_date = '2024-12-31'
            """)
            stats = cursor.fetchone()

            total = stats['total'] if stats else 0
            null_count = stats['null_count'] if stats else 0
            non_null_count = stats['non_null_count'] if stats else 0

            print(f"inst_holding 因子统计 (2024-12-31):")
            print(f"  总记录数: {total}")
            print(f"  NULL值数: {null_count}")
            print(f"  非NULL值数: {non_null_count}")

            if non_null_count > 0:
                print("\n[成功] inst_holding 因子计算修复有效!")

                # 查看样本
                cursor.execute("""
                    SELECT code, factor_value
                    FROM factor_values
                    WHERE factor_name = 'inst_holding'
                    AND trade_date = '2024-12-31'
                    AND factor_value IS NOT NULL
                    LIMIT 5
                """)
                samples = cursor.fetchall()
                print("样本数据:")
                for sample in samples:
                    print(f"  股票: {sample['code']}, 值: {sample['factor_value']}")
            else:
                print("\n[失败] inst_holding 因子仍为NULL")

                # 检查错误原因
                if total == 0:
                    print("  原因: 没有生成任何记录")
                elif null_count == total:
                    print("  原因: 所有值都是NULL")

            # 对比其他因子
            cursor.execute("""
                SELECT factor_name, COUNT(*) as cnt
                FROM factor_values
                WHERE trade_date = '2024-12-31'
                GROUP BY factor_name
                ORDER BY factor_name
            """)
            factor_counts = cursor.fetchall()

            print(f"\n所有因子统计 (2024-12-31):")
            for factor in factor_counts:
                name = factor['factor_name']
                cnt = factor['cnt']
                if name == 'inst_holding':
                    print(f"  {name:20s}: {cnt:6d} 条 [测试中]")
                elif cnt == 0:
                    print(f"  {name:20s}: {cnt:6d} 条 [空]")
                else:
                    print(f"  {name:20s}: {cnt:6d} 条")

        connection.close()
        return non_null_count > 0
    except Exception as e:
        print(f"检查结果失败: {e}")
        return False

def main():
    print("inst_holding 因子修复测试")
    print("=" * 60)

    print("\n1. 修改说明:")
    print("   已临时注释掉 get_shareholder_data() 中的日期过滤条件")
    print("   修改位置: analysis/factor_calculator.py 第482-485行")

    # 清理旧记录
    cleanup_old_records()

    # 运行因子计算
    if run_factor_calculation():
        # 检查结果
        success = check_results()

        if success:
            print("\n" + "=" * 60)
            print("测试成功: inst_holding 因子修复有效!")
            print("=" * 60)
        else:
            print("\n" + "=" * 60)
            print("测试失败: 需要进一步排查")
            print("=" * 60)
    else:
        print("\n因子计算运行失败")

if __name__ == '__main__':
    main()