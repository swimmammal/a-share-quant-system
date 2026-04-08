#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 data_fetcher 模拟数据功能
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

print("测试 data_fetcher 模拟数据...")

try:
    from data.data_fetcher import DataFetcher, get_price

    # 测试 get_price 函数
    print("\n1. 测试 get_price 函数:")
    print("  a) 贵州茅台 (sh600519) - 5天日线:")
    df1 = get_price('sh600519', frequency='1d', count=5)
    print(f"     返回数据形状: {df1.shape}")
    print(f"     列名: {list(df1.columns)}")
    if not df1.empty:
        print(f"     前2行:")
        print(df1.head(2))

    print("  b) 上证指数 (sh000001) - 3天日线:")
    df2 = get_price('sh000001', frequency='1d', count=3)
    print(f"     返回数据形状: {df2.shape}")

    print("  c) 分钟线测试 (sh600519) - 10条15分钟线:")
    df3 = get_price('sh600519', frequency='15m', count=10)
    print(f"     返回数据形状: {df3.shape}")
    if not df3.empty:
        print(f"     索引类型: {type(df3.index)}")
        print(f"     前2行:")
        print(df3.head(2))

    # 测试 DataFetcher 类
    print("\n2. 测试 DataFetcher 类:")
    fetcher = DataFetcher()

    print("  a) get_stock_data 方法:")
    df4 = fetcher.get_stock_data('sh600519', frequency='1d', count=7)
    print(f"     返回数据形状: {df4.shape if df4 is not None else 'None'}")
    if df4 is not None and not df4.empty:
        print(f"     数据预览:")
        print(df4.head(3))

    print("  b) get_realtime_data 方法 (分钟线):")
    df5 = fetcher.get_realtime_data('sh600519', frequency='30m', count=8)
    print(f"     返回数据形状: {df5.shape if df5 is not None else 'None'}")

except Exception as e:
    print(f"测试失败: {e}")
    import traceback
    traceback.print_exc()