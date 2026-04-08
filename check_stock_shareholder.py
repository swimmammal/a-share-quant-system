#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
临时脚本：检查 stock_shareholder 表结构和数据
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
        print("1. 检查表结构:")
        print("-" * 40)
        cursor.execute("DESCRIBE stock_shareholder;")
        table_structure = cursor.fetchall()

        if table_structure:
            for col in table_structure:
                print(f"字段: {col['Field']:<20} 类型: {col['Type']:<20} 空: {col['Null']:<5} 键: {col['Key']:<5} 默认: {col['Default']}")
        else:
            print("表 stock_shareholder 不存在或没有字段")

        print("\n2. 检查数据统计:")
        print("-" * 40)
        # 注意：用户查询中使用的是 trade_date，但表结构可能是 report_date
        # 先查看实际有哪些字段
        cursor.execute("SELECT * FROM stock_shareholder LIMIT 0;")
        column_names = [desc[0] for desc in cursor.description]
        print(f"表的实际字段: {column_names}")

        # 检查数据量
        cursor.execute("SELECT COUNT(*) as total_count FROM stock_shareholder;")
        count_result = cursor.fetchone()
        print(f"总记录数: {count_result['total_count']}")

        # 检查日期范围 - 先看看有哪些日期字段
        date_fields = []
        for col in table_structure:
            if 'date' in col['Type'].lower() or col['Field'].lower().endswith('_date'):
                date_fields.append(col['Field'])

        print(f"找到日期字段: {date_fields}")

        for date_field in date_fields:
            cursor.execute(f"SELECT MIN({date_field}) as min_date, MAX({date_field}) as max_date FROM stock_shareholder;")
            date_range = cursor.fetchone()
            print(f"字段 {date_field}: 最小值={date_range['min_date']}, 最大值={date_range['max_date']}")

        print("\n3. 检查前3条数据:")
        print("-" * 40)
        cursor.execute("SELECT * FROM stock_shareholder LIMIT 3;")
        sample_data = cursor.fetchall()

        for i, row in enumerate(sample_data):
            print(f"记录 {i+1}:")
            for key, value in row.items():
                print(f"  {key}: {value}")
            print()

        print("\n4. 检查机构类型分布:")
        print("-" * 40)
        # 查看 holder_type 字段的实际值
        cursor.execute("SELECT holder_type, COUNT(*) as count FROM stock_shareholder GROUP BY holder_type ORDER BY count DESC;")
        type_dist = cursor.fetchall()

        if type_dist:
            for item in type_dist:
                print(f"机构类型: '{item['holder_type']}' - {item['count']} 条记录")
        else:
            print("holder_type 字段无数据或不存在")

        print("\n5. 检查代码中定义的机构类型是否在数据库中存在:")
        print("-" * 40)
        institutional_types = ['公募基金', '社保基金', '保险资金', '外资机构']
        for inst_type in institutional_types:
            cursor.execute("SELECT COUNT(*) as count FROM stock_shareholder WHERE holder_type = %s;", (inst_type,))
            result = cursor.fetchone()
            print(f"机构类型 '{inst_type}': {result['count']} 条记录")

    connection.close()

except Exception as e:
    print(f"数据库查询失败: {e}")
    import traceback
    traceback.print_exc()