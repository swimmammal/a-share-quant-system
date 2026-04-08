#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查因子表总记录数
"""

import pymysql
import os
from dotenv import load_dotenv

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
        # 总记录数
        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values;")
        total = cursor.fetchone()['cnt']
        print(f"因子表总记录数: {total}")

        # 2024-12-31的记录数
        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = '2024-12-31';")
        date_count = cursor.fetchone()['cnt']
        print(f"2024-12-31记录数: {date_count}")

        # inst_holding记录数
        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding';")
        inst_count = cursor.fetchone()['cnt']
        print(f"inst_holding总记录数: {inst_count}")

        # 2024-12-31的inst_holding
        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31';")
        inst_date_count = cursor.fetchone()['cnt']
        print(f"2024-12-31 inst_holding记录数: {inst_date_count}")

        if inst_date_count > 0:
            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31' AND factor_value IS NOT NULL;")
            non_null = cursor.fetchone()['cnt']
            print(f"2024-12-31 inst_holding非NULL值: {non_null}")

    connection.close()

except Exception as e:
    print(f"数据库查询失败: {e}")