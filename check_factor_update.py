#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查因子表更新情况
"""

import pymysql
import os
from dotenv import load_dotenv
import time

# 加载环境变量
load_dotenv()

# 数据库配置
host = os.getenv('DB_HOST', 'localhost')
port = int(os.getenv('DB_PORT', 3306))
user = os.getenv('DB_USER', 'root')
password = os.getenv('DB_PASSWORD', '')
database = os.getenv('DB_NAME', 'stock_db')

def check_inst_holding():
    """检查 inst_holding 因子"""
    try:
        connection = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 检查 inst_holding 因子
            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding';")
            result = cursor.fetchone()
            count = result['cnt'] if result else 0

            if count > 0:
                print(f"[OK] factor_values 表中有 {count} 条 inst_holding 因子记录")

                # 检查非NULL值
                cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL;")
                non_null = cursor.fetchone()['cnt']
                print(f"  其中非NULL值: {non_null} 条")

                # 查看样本
                cursor.execute("SELECT trade_date, code, factor_value FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL LIMIT 5;")
                samples = cursor.fetchall()
                if samples:
                    print("  样本数据:")
                    for sample in samples:
                        print(f"    日期: {sample['trade_date']}, 股票: {sample['code']}, 值: {sample['factor_value']}")
            else:
                print(f"[INFO] factor_values 表中没有 inst_holding 因子记录")

        connection.close()
        return count
    except Exception as e:
        print(f"数据库查询失败: {e}")
        return 0

def main():
    print("检查因子表更新情况")
    print("=" * 60)

    print("正在检查 inst_holding 因子记录...")
    count = check_inst_holding()

    if count == 0:
        print("\n说明: inst_holding 因子仍为空的可能原因:")
        print("1. 日期过滤问题: 股东数据日期 (2026-03-31) 被日期过滤排除")
        print("2. 因子计算尚未完成或失败")
        print("3. 需要采集历史股东数据")

    return count

if __name__ == '__main__':
    main()