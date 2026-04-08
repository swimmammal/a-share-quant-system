#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
添加total_share字段到stock_daily表

功能：
1. 检查stock_daily表是否有total_share字段
2. 如果没有，添加DECIMAL(20,4)类型的total_share字段
3. 添加注释：总股本（万股）

注意：该脚本只添加字段，不填充数据。
数据填充请使用backfill_total_share.py脚本。
"""

import pymysql
import os
import sys
import logging
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

def check_column_exists(conn, table_name, column_name):
    """检查表中是否已存在指定列"""
    try:
        with conn.cursor() as cursor:
            cursor.execute(f"DESC {table_name}")
            columns = cursor.fetchall()
            exists = any(col['Field'] == column_name for col in columns)
            return exists
    except Exception as e:
        logger.error(f"检查列存在性失败: {e}")
        return False

def add_total_share_column():
    """添加total_share列到stock_daily表"""
    conn = None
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
        logger.info(f"数据库连接成功: {DB_NAME}")

        # 检查total_share列是否已存在
        if check_column_exists(conn, 'stock_daily', 'total_share'):
            logger.info("total_share字段已存在，无需添加")
            return True

        # 添加total_share列
        with conn.cursor() as cursor:
            sql = """
            ALTER TABLE stock_daily
            ADD COLUMN total_share DECIMAL(20,4)
            COMMENT '总股本（万股）'
            """
            cursor.execute(sql)
            conn.commit()
            logger.info("成功添加total_share字段到stock_daily表")

            # 显示表结构确认
            cursor.execute("DESC stock_daily")
            columns = cursor.fetchall()
            logger.info("stock_daily表结构:")
            for col in columns:
                logger.info(f"  {col['Field']}: {col['Type']} ({'NULL' if col['Null'] == 'YES' else 'NOT NULL'})")

            return True

    except Exception as e:
        logger.error(f"添加total_share字段失败: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()
            logger.info("数据库连接已关闭")

def main():
    """主函数"""
    logger.info("=" * 60)
    logger.info("添加total_share字段到stock_daily表")
    logger.info("=" * 60)

    success = add_total_share_column()

    if success:
        logger.info("字段添加完成")
        return 0
    else:
        logger.error("字段添加失败")
        return 1

if __name__ == '__main__':
    sys.exit(main())