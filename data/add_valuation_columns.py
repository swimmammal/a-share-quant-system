#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修改 stock_daily 表结构，添加估值数据列
在 stock_daily 表新增 PE/PB/PS 三列（如果不存在）
"""

import pymysql
import os
import sys
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

def add_valuation_columns():
    """添加估值数据列到 stock_daily 表"""
    print("股票日线表估值列添加工具")
    print("=" * 50)

    try:
        # 连接数据库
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
            # 检查表结构
            print("检查 stock_daily 表结构...")
            cursor.execute("DESCRIBE stock_daily")
            columns = cursor.fetchall()
            column_names = [col['Field'] for col in columns]

            print(f"当前字段: {', '.join(column_names)}")

            # 定义要添加的列
            columns_to_add = [
                ('pe_ttm', 'DECIMAL(10,4) DEFAULT NULL COMMENT \'市盈率TTM\''),
                ('pb_mrq', 'DECIMAL(10,4) DEFAULT NULL COMMENT \'市净率MRQ\''),
                ('ps_ttm', 'DECIMAL(10,4) DEFAULT NULL COMMENT \'市销率TTM\'')
            ]

            added_count = 0
            for col_name, col_def in columns_to_add:
                if col_name in column_names:
                    print(f"字段 {col_name} 已存在，跳过")
                else:
                    # 添加列
                    sql = f"ALTER TABLE stock_daily ADD COLUMN {col_name} {col_def}"
                    try:
                        cursor.execute(sql)
                        print(f"添加字段: {col_name} ({col_def})")
                        added_count += 1
                    except Exception as e:
                        print(f"添加字段 {col_name} 失败: {e}")

            if added_count > 0:
                conn.commit()
                print(f"\n成功添加 {added_count} 个字段")
            else:
                print("\n所有字段已存在，无需修改")

            # 再次显示表结构
            print("\n最终表结构:")
            cursor.execute("DESCRIBE stock_daily")
            columns = cursor.fetchall()
            for col in columns:
                print(f"  {col['Field']}: {col['Type']} ({col['Null']})")

        conn.close()
        print("\n表结构修改完成")
        return True

    except Exception as e:
        print(f"修改表结构失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """主函数"""
    if len(sys.argv) > 1 and sys.argv[1] == '--help':
        print("用法: python add_valuation_columns.py [选项]")
        print("选项:")
        print("  --help    显示此帮助信息")
        print("\n无参数: 执行表结构修改")
        return 0

    success = add_valuation_columns()
    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())