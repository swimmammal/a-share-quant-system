#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 akshare 获取贵州茅台数据
"""

import akshare as ak
import pandas as pd

print("测试 akshare 获取贵州茅台数据...")

# 测试上证指数（之前成功的）
print("\n1. 测试上证指数（对照）:")
try:
    df_sh = ak.stock_zh_a_hist(symbol='000001', period='daily',
                               start_date='20240301', end_date='20240310',
                               adjust="")
    print(f"  成功获取 {len(df_sh)} 条数据")
    if not df_sh.empty:
        print(f"  列名: {list(df_sh.columns)}")
        print(f"  前2行:")
        print(df_sh.iloc[:2])
except Exception as e:
    print(f"  失败: {e}")

# 测试贵州茅台
print("\n2. 测试贵州茅台 (600519):")
try:
    df_maotai = ak.stock_zh_a_hist(symbol='600519', period='daily',
                                   start_date='20240301', end_date='20240310',
                                   adjust="")
    print(f"  成功获取 {len(df_maotai)} 条数据")
    if not df_maotai.empty:
        print(f"  列名: {list(df_maotai.columns)}")
        print(f"  前2行:")
        print(df_maotai.iloc[:2])
except Exception as e:
    print(f"  失败: {e}")
    import traceback
    traceback.print_exc()

# 测试data_fetcher的get_price函数
print("\n3. 测试data_fetcher的get_price函数:")
try:
    from data.data_fetcher import get_price

    print("  a) 测试上证指数:")
    df1 = get_price('sh000001', frequency='1d', count=5)
    print(f"    返回数据形状: {df1.shape if df1 is not None else 'None'}")
    if df1 is not None and not df1.empty:
        print(f"    列名: {list(df1.columns)}")

    print("  b) 测试贵州茅台:")
    df2 = get_price('sh600519', frequency='1d', count=5)
    print(f"    返回数据形状: {df2.shape if df2 is not None else 'None'}")
    if df2 is not None and not df2.empty:
        print(f"    列名: {list(df2.columns)}")
        print(f"    前2行:")
        print(df2.head(2))

except Exception as e:
    print(f"  失败: {e}")
    import traceback
    traceback.print_exc()