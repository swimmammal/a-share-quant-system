#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查日线数据情况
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
        print("1. 检查 stock_daily 表数据统计:")
        print("-" * 40)
        cursor.execute("SELECT COUNT(*) as total_count, MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily;")
        daily_stats = cursor.fetchone()
        print(f"总记录数: {daily_stats['total_count']}")
        print(f"最早日期: {daily_stats['min_date']}")
        print(f"最晚日期: {daily_stats['max_date']}")

        print("\n2. 检查贵州茅台是否有日线数据:")
        print("-" * 40)
        cursor.execute("SELECT trade_date, close FROM stock_daily WHERE symbol = 'sh.600519' ORDER BY trade_date DESC LIMIT 5;")
        maotai_daily = cursor.fetchall()
        if maotai_daily:
            print(f"贵州茅台最近5个交易日的日线数据:")
            for item in maotai_daily:
                print(f"  日期: {item['trade_date']}, 收盘价: {item['close']}")
        else:
            print("贵州茅台没有日线数据")

        print("\n3. 检查 stock_shareholder 表与 stock_daily 表日期匹配情况:")
        print("-" * 40)
        # 获取股东数据的报告日期
        cursor.execute("SELECT DISTINCT report_date FROM stock_shareholder ORDER BY report_date DESC;")
        shareholder_dates = [row['report_date'] for row in cursor.fetchall()]

        for report_date in shareholder_dates:
            # 检查该日期是否有日线数据
            cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE trade_date = %s;", (report_date,))
            daily_count = cursor.fetchone()['count']
            print(f"报告日期 {report_date}: 日线数据记录数 = {daily_count}")

        print("\n4. 检查2024-12-31是否有日线数据:")
        print("-" * 40)
        cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE trade_date = '2024-12-31';")
        count_20241231 = cursor.fetchone()['count']
        print(f"2024-12-31 日线数据记录数: {count_20241231}")

        if count_20241231 > 0:
            cursor.execute("SELECT symbol, close FROM stock_daily WHERE trade_date = '2024-12-31' AND symbol = 'sh.600519';")
            maotai_20241231 = cursor.fetchone()
            if maotai_20241231:
                print(f"贵州茅台在2024-12-31的收盘价: {maotai_20241231['close']}")

    connection.close()

except Exception as e:
    print(f"数据库查询失败: {e}")
    import traceback
    traceback.print_exc()