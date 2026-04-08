#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
监控测试进度
"""

import time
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

print("监控因子计算测试进度")
print("按 Ctrl+C 停止")

last_count = -1
try:
    while True:
        try:
            connection = pymysql.connect(
                host=host, port=port, user=user, password=password,
                database=database, charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )

            with connection.cursor() as cursor:
                # 检查inst_holding记录数
                cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31';")
                result = cursor.fetchone()
                count = result['cnt'] if result else 0

                if count != last_count:
                    print(f"{time.strftime('%H:%M:%S')} - inst_holding 记录数: {count}")
                    last_count = count

                    if count > 0:
                        # 检查非NULL值
                        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = '2024-12-31' AND factor_value IS NOT NULL;")
                        non_null = cursor.fetchone()['cnt']
                        print(f"      非NULL值: {non_null}")

            connection.close()
        except Exception as e:
            print(f"查询错误: {e}")

        time.sleep(10)  # 每10秒检查一次

except KeyboardInterrupt:
    print("\n监控停止")