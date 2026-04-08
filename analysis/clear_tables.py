#!/usr/bin/env python3
"""
清空回测结果表
"""

import pymysql
import os
from dotenv import load_dotenv

load_dotenv()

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
        cursor.execute("TRUNCATE TABLE backtest_nav")
        print("清空 backtest_nav 表成功")

        cursor.execute("TRUNCATE TABLE backtest_metrics")
        print("清空 backtest_metrics 表成功")

    connection.commit()
    connection.close()
    print("所有表已清空")

except Exception as e:
    print(f"清空表失败: {e}")
    raise