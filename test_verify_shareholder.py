#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验证股东数据是否已保存到数据库
"""

import pymysql
import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

def verify_data():
    """验证数据"""
    try:
        connection = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 1. 检查记录总数
            cursor.execute("SELECT COUNT(*) as total FROM stock_shareholder")
            total = cursor.fetchone()['total']
            print(f"stock_shareholder表总记录数: {total}")

            # 2. 检查股票代码
            cursor.execute("SELECT DISTINCT code FROM stock_shareholder")
            codes = [row['code'] for row in cursor.fetchall()]
            print(f"包含的股票代码: {codes}")

            # 3. 检查报告期
            cursor.execute("SELECT DISTINCT report_date FROM stock_shareholder ORDER BY report_date DESC")
            dates = [row['report_date'] for row in cursor.fetchall()]
            print(f"报告期: {dates}")

            # 4. 查看贵州茅台的数据
            cursor.execute("""
                SELECT holder_rank, holder_name, holder_type,
                       hold_amount, hold_ratio, hold_change, hold_change_amount
                FROM stock_shareholder
                WHERE code = 'sh.600519'
                ORDER BY holder_rank
                LIMIT 5
            """)
            print("\n贵州茅台前5大股东:")
            for row in cursor.fetchall():
                ratio = f"{row['hold_ratio']:.2f}%" if row['hold_ratio'] else 'N/A'
                change = row['hold_change'] or 'N/A'
                change_amount = row['hold_change_amount'] or 'N/A'
                print(f"  第{row['holder_rank']}大: {row['holder_name'][:20]}... ({row['holder_type']}) - 持股: {row['hold_amount']:,} ({ratio})")

            # 5. 检查机构类型分布
            cursor.execute("""
                SELECT holder_type, COUNT(*) as count
                FROM stock_shareholder
                GROUP BY holder_type
                ORDER BY count DESC
            """)
            print("\n机构类型分布:")
            for row in cursor.fetchall():
                print(f"  {row['holder_type']}: {row['count']}条")

        connection.close()
        return True

    except Exception as e:
        print(f"验证失败: {e}")
        return False

if __name__ == "__main__":
    print("验证股东数据...")
    verify_data()