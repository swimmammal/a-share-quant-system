#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试baostock基本功能
"""

import baostock as bs
import pandas as pd
from datetime import datetime, timedelta

print("测试baostock基本功能...")

# 1. 登录
print("\n1. 登录baostock...")
lg = bs.login()
if lg.error_code != '0':
    print(f"  登录失败: {lg.error_msg}")
    exit(1)
print(f"  登录成功: {lg.error_msg}")

try:
    # 2. 测试贵州茅台数据
    print("\n2. 测试贵州茅台数据 (sh.600519)...")
    code = "sh.600519"

    # 计算日期：最近30天
    end_date = datetime.now()
    start_date = end_date - timedelta(days=60)  # 多取一些

    rs = bs.query_history_k_data_plus(
        code,
        "date,open,high,low,close,volume",
        start_date=start_date.strftime('%Y-%m-%d'),
        end_date=end_date.strftime('%Y-%m-%d'),
        frequency="d",
        adjustflag="2"  # 前复权
    )

    if rs.error_code != '0':
        print(f"  查询失败: {rs.error_msg}")
    else:
        print(f"  查询成功")

        # 获取数据
        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())

        if not data_list:
            print("  无数据返回")
        else:
            df = pd.DataFrame(data_list, columns=rs.fields)
            print(f"  获取到 {len(df)} 条数据")
            print(f"  列名: {list(df.columns)}")

            # 转换数据类型
            df['date'] = pd.to_datetime(df['date'])
            df['open'] = pd.to_numeric(df['open'])
            df['high'] = pd.to_numeric(df['high'])
            df['low'] = pd.to_numeric(df['low'])
            df['close'] = pd.to_numeric(df['close'])
            df['volume'] = pd.to_numeric(df['volume'])

            print(f"  前3条数据:")
            print(df.head(3))

            # 检查数据质量
            print(f"\n  数据统计:")
            print(f"    日期范围: {df['date'].min()} 到 {df['date'].max()}")
            print(f"    开盘价范围: {df['open'].min():.2f} - {df['open'].max():.2f}")
            print(f"    收盘价范围: {df['close'].min():.2f} - {df['close'].max():.2f}")
            print(f"    成交量范围: {df['volume'].min():,} - {df['volume'].max():,}")

    # 3. 测试股票代码转换
    print("\n3. 测试股票代码转换...")
    test_codes = [
        'sh600519',
        'sz000001',
        '000001.XSHG',
        '399006.XSHE',
        '600519'
    ]

    for test_code in test_codes:
        # 模拟get_price中的转换逻辑
        code = test_code.upper()
        if code.startswith('SH'):
            result = f"sh.{code[2:]}"
        elif code.startswith('SZ'):
            result = f"sz.{code[2:]}"
        elif '.XSHG' in code:
            result = f"sh.{code.split('.')[0]}"
        elif '.XSHE' in code:
            result = f"sz.{code.split('.')[0]}"
        else:
            if code.startswith('6') or code.startswith('9'):
                result = f"sh.{code}"
            else:
                result = f"sz.{code}"

        print(f"  {test_code} -> {result}")

finally:
    # 4. 登出
    print("\n4. 登出baostock...")
    bs.logout()
    print("  登出成功")

print("\n测试完成!")