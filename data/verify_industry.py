#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验证行业分类数据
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
        conn = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with conn.cursor() as cursor:
            # 1. 检查表记录数
            cursor.execute("SELECT COUNT(*) as count FROM stock_industry")
            count = cursor.fetchone()['count']
            print(f"stock_industry 表记录数: {count}")

            # 2. 查看前10条记录
            cursor.execute("SELECT code, code_name, industry, updated_date FROM stock_industry LIMIT 10")
            rows = cursor.fetchall()
            print("\n前10条记录:")
            for row in rows:
                print(f"  {row['code']} - {row['code_name']} - {row['industry']} - {row['updated_date']}")

            # 3. 行业分布统计
            cursor.execute("""
                SELECT industry, COUNT(*) as stock_count
                FROM stock_industry
                GROUP BY industry
                ORDER BY stock_count DESC
                LIMIT 10
            """)
            industries = cursor.fetchall()
            print("\n行业分布统计 (前10):")
            for row in industries:
                print(f"  {row['industry']}: {row['stock_count']}只")

            # 4. 查找缺少行业分类的股票
            cursor.execute("""
                SELECT sd.symbol
                FROM stock_daily sd
                LEFT JOIN stock_industry si ON sd.symbol = si.code
                WHERE si.code IS NULL
                LIMIT 5
            """)
            missing = cursor.fetchall()
            print(f"\n缺少行业分类的股票 (前5只):")
            for row in missing:
                print(f"  {row['symbol']}")
            if not missing:
                print("  无 (所有股票都有行业分类)")

        conn.close()
        return True

    except Exception as e:
        print(f"验证失败: {e}")
        return False

if __name__ == '__main__':
    verify_data()