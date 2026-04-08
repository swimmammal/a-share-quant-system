#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
调试 fetch_shareholder 数据提取问题
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import akshare as ak
import pandas as pd

def debug_data_extraction():
    """调试数据提取过程"""
    print("调试数据提取过程...")

    # 直接调用akshare API
    test_symbol = "SH600519"
    print(f"\n测试股票: {test_symbol}")

    # 获取原始数据
    df = ak.stock_gdfx_free_top_10_em(symbol=test_symbol)

    if df is None or df.empty:
        print("获取数据失败")
        return

    print(f"获取 {len(df)} 条记录")
    print(f"列名: {list(df.columns)}")

    # 打印前几行数据
    print(f"\n前3行原始数据:")
    for i in range(min(3, len(df))):
        row = df.iloc[i]
        print(f"  第{i+1}行:")
        for col in df.columns:
            value = row[col]
            value_type = type(value)
            is_na = pd.isna(value) if hasattr(pd, 'isna') else (value is None or value != value)
            print(f"    {col}: {value} (类型: {value_type}, 是否NA: {is_na})")

    # 测试列映射
    print(f"\n测试列映射:")
    column_mapping = {
        'holder_rank': ['序号', '股东排名', 'RANK', '排名', 'holder_rank', '排名名次'],
        'holder_name': ['股东名称', '股东名', '股东全称', 'HOLDER_NAME', '股东'],
        'holder_type': ['股东性质', '股东类型', 'HOLDER_TYPE', '类型', '属性'],
        'hold_amount': ['持股数', '持股数量', 'HOLD_NUM', '持股数量(股)', '持股', '持股数量（股）'],
        'hold_ratio': ['占流通股持股比例', '持股比例', 'HOLD_RATIO', '比例', '持股比例%', '占总股本比例', '持股比例(%)'],
        'hold_change': ['增减', '持股变动', 'HOLD_CHANGE', '变动', '变动方向', '变动情况'],
        'hold_change_amount': ['变动比例', '持股变动数量', 'HOLD_CHANGE_NUM', '变动数量', '变动数']
    }

    for field, possible_names in column_mapping.items():
        matched = False
        for col_name in possible_names:
            if col_name in df.columns:
                print(f"  {field}: 匹配到列 '{col_name}'")
                matched = True
                # 打印第一行的值
                if len(df) > 0:
                    value = df[col_name].iloc[0]
                    print(f"    第一行值: {value} (类型: {type(value)})")
                break
        if not matched:
            print(f"  {field}: 未匹配到任何列")

    # 测试clean_data_value函数
    print(f"\n测试clean_data_value函数:")
    from data.fetch_shareholder import ShareholderFetcher
    fetcher = ShareholderFetcher()

    # 测试不同类型的数据
    test_values = [
        (54.068839795771, 'hold_ratio'),
        ('54.07%', 'hold_ratio'),
        ('54.07', 'hold_ratio'),
        ('不变', 'hold_change'),
        ('6092413', 'hold_change_amount'),
        (6092413, 'hold_change_amount'),
        ('', 'hold_ratio'),
        (None, 'hold_ratio'),
        (pd.NA, 'hold_ratio'),
        (pd.NaT, 'hold_ratio'),
    ]

    for value, field_name in test_values:
        result = fetcher.clean_data_value(value, field_name)
        print(f"  clean_data_value({value!r}, '{field_name}') -> {result}")

if __name__ == "__main__":
    debug_data_extraction()