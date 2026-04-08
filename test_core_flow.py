#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
核心链路测试脚本
测试数据获取、存储和查询的完整流程
"""

import sys
import os

# 添加当前目录到Python路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def test_core_flow():
    """测试核心链路"""
    print("股票分析系统 - 核心链路测试")
    print("=" * 50)

    try:
        # 1. 导入模块
        print("1. 导入模块...")
        from data.data_fetcher import DataFetcher
        from data.data_storage import DataStorage

        # 2. 获取数据
        print("2. 获取贵州茅台(sh600519)近30天数据...")
        fetcher = DataFetcher()
        df = fetcher.get_stock_data('sh600519', frequency='1d', count=30)

        if df is None or df.empty:
            print("[FAIL] 数据获取失败或返回空数据")
            return False

        print(f"  获取到 {len(df)} 条数据")
        print(f"  日期范围: {df.index[0]} 到 {df.index[-1]}")

        # 3. 存储数据
        print("3. 存储数据到数据库...")
        storage = DataStorage()

        # 首先保存股票信息
        storage.save_stock_info('600519', '贵州茅台', 'SH', '白酒')

        # 保存日线数据
        success = storage.save_daily_data('600519', df)
        if not success:
            print("[FAIL] 数据存储失败")
            storage.close()
            return False

        print("  [OK] 数据存储成功")

        # 4. 验证数据
        print("4. 验证存储的数据...")

        # 查询数据库中的记录数
        if storage.connection:
            with storage.connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) as count FROM stock_daily WHERE symbol = %s", ('600519',))
                result = cursor.fetchone()
                record_count = result['count'] if result else 0
                print(f"  stock_daily 表中记录数: {record_count}")

                # 打印前几条记录
                cursor.execute("SELECT trade_date, close FROM stock_daily WHERE symbol = %s ORDER BY trade_date DESC LIMIT 5", ('600519',))
                records = cursor.fetchall()
                print("  最近5条记录:")
                for record in records:
                    print(f"    {record['trade_date']}: {record['close']}")

        # 5. 关闭连接
        storage.close()

        print("\n[SUCCESS] 核心链路测试通过!")
        return True

    except Exception as e:
        print(f"[FAIL] 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == '__main__':
    success = test_core_flow()
    sys.exit(0 if success else 1)