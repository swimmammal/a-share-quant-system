#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 akshare 十大流通股东数据列名
"""

import akshare as ak
import pandas as pd

print("测试 akshare 十大流通股东数据列名...")

# 测试贵州茅台
test_symbol = "SH600519"

print(f"\n测试股票: {test_symbol}")

try:
    # 使用 stock_gdfx_free_top_10_em 接口
    print("\n1. 使用 stock_gdfx_free_top_10_em 接口:")
    df = ak.stock_gdfx_free_top_10_em(symbol=test_symbol)

    if df is not None and not df.empty:
        print(f"  成功获取 {len(df)} 条记录")
        print(f"  列名: {list(df.columns)}")
        print(f"  列数据类型:")
        for col in df.columns:
            print(f"    {col}: {df[col].dtype}")

        print(f"\n  前3行数据:")
        for i in range(min(3, len(df))):
            row = df.iloc[i]
            print(f"    第{i+1}行:")
            for col in df.columns:
                print(f"      {col}: {row[col]}")

        # 检查是否有报告期信息
        print(f"\n  检查报告期信息:")
        # 查看是否有日期相关的列
        date_cols = [col for col in df.columns if '日期' in col or 'date' in col.lower() or '报告' in col]
        if date_cols:
            for col in date_cols:
                print(f"    列 '{col}' 的值: {df[col].iloc[0] if not df[col].empty else '空'}")
        else:
            print(f"    未找到明显的日期列")

        # 检查数据结构
        print(f"\n  DataFrame 信息:")
        print(df.info())
    else:
        print("  返回空数据或None")

except Exception as e:
    print(f"  失败: {e}")
    import traceback
    traceback.print_exc()

# 测试其他可能的接口
print("\n\n2. 测试其他可能的股东数据接口:")
possible_apis = [
    'stock_gdfx_top_10_em',             # 十大股东
    'stock_gdfx_free_holding_detail_em', # 流通股东持股明细
    'stock_gdfx_holding_analyse_em',    # 股东持股分析
]

for api_name in possible_apis:
    print(f"\n  测试 {api_name}:")
    try:
        api_func = getattr(ak, api_name)
        df2 = api_func(symbol=test_symbol)

        if df2 is not None and not df2.empty:
            print(f"    成功获取 {len(df2)} 条记录")
            print(f"    列名: {list(df2.columns)}")
            print(f"    数据类型: {type(df2)}")
            if len(df2) > 0:
                print(f"    第一行示例:")
                for col in df2.columns:
                    print(f"      {col}: {df2[col].iloc[0]}")
        else:
            print(f"    返回空数据或None")
    except Exception as e:
        print(f"    失败: {str(e)[:100]}")