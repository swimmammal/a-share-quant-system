#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快速检查估值数据
"""

import pymysql
import os
from dotenv import load_dotenv

load_dotenv()

DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

def main():
    print("快速检查估值数据")
    print("=" * 50)

    try:
        conn = pymysql.connect(
            host=DB_HOST, port=DB_PORT, user=DB_USER,
            password=DB_PASSWORD, database=DB_NAME,
            charset='utf8mb4', cursorclass=pymysql.cursors.DictCursor
        )

        with conn.cursor() as cursor:
            # 1. 检查表结构
            print("1. 表结构检查:")
            cursor.execute("DESCRIBE stock_daily")
            columns = cursor.fetchall()
            val_cols = [c for c in columns if c['Field'] in ['pe_ttm', 'pb_mrq', 'ps_ttm']]
            for col in val_cols:
                print(f"   {col['Field']}: {col['Type']} ({col['Null']})")

            # 2. 检查贵州茅台数据
            print("\n2. 贵州茅台(sh.600519)估值数据:")
            cursor.execute("""
                SELECT trade_date, close, pe_ttm, pb_mrq, ps_ttm
                FROM stock_daily
                WHERE symbol = 'sh.600519'
                AND (pe_ttm IS NOT NULL OR pb_mrq IS NOT NULL OR ps_ttm IS NOT NULL)
                ORDER BY trade_date DESC
                LIMIT 5
            """)
            rows = cursor.fetchall()
            print(f"   找到 {len(rows)} 条记录:")
            for row in rows:
                pe_str = f"{row['pe_ttm']:.2f}" if row['pe_ttm'] is not None else "NULL"
                pb_str = f"{row['pb_mrq']:.2f}" if row['pb_mrq'] is not None else "NULL"
                ps_str = f"{row['ps_ttm']:.2f}" if row['ps_ttm'] is not None else "NULL"
                print(f"     {row['trade_date']}: 收盘{row['close']:.2f}, "
                      f"PE={pe_str}, PB={pb_str}, PS={ps_str}")

            # 3. 统计总记录
            print("\n3. 数据覆盖统计:")
            cursor.execute("SELECT COUNT(*) as total FROM stock_daily")
            total = cursor.fetchone()['total']
            print(f"   总记录数: {total:,}")

            cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE pe_ttm IS NOT NULL")
            pe_count = cursor.fetchone()['count']
            print(f"   PE非空: {pe_count:,} ({pe_count/total*100:.1f}%)")

            # 4. 检查不同 symbol 格式
            print("\n4. Symbol 格式检查 (取样10个):")
            cursor.execute("SELECT DISTINCT symbol FROM stock_daily LIMIT 10")
            symbols = [row['symbol'] for row in cursor.fetchall()]
            for sym in symbols:
                print(f"   {sym}")

        conn.close()
        print("\n检查完成")
        return True

    except Exception as e:
        print(f"检查失败: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == '__main__':
    main()