#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快速检查 inst_holding 因子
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
    # 建立数据库连接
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
        # 快速检查
        cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding';")
        result = cursor.fetchone()

        if result and result['cnt'] > 0:
            print(f"inst_holding 因子有 {result['cnt']} 条记录")

            # 检查非NULL值
            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL;")
            non_null = cursor.fetchone()['cnt']
            print(f"其中非NULL值: {non_null} 条")

            if non_null > 0:
                cursor.execute("SELECT trade_date, code, factor_value FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL LIMIT 3;")
                samples = cursor.fetchall()
                print("样本:")
                for sample in samples:
                    print(f"  日期: {sample['trade_date']}, 股票: {sample['code']}, 值: {sample['factor_value']}")
        else:
            print("inst_holding 因子记录数: 0")

    connection.close()

except Exception as e:
    print(f"数据库查询失败: {e}")