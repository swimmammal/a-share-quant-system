#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
简单测试 fetch_shareholder_data 函数
"""

import sys
import os
import logging

# 设置日志级别为DEBUG以查看更多信息
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from data.fetch_shareholder import ShareholderFetcher

def test_fetch_single_stock():
    """测试单只股票的数据抓取"""
    print("测试单只股票数据抓取...")

    fetcher = ShareholderFetcher()

    # 测试贵州茅台
    test_symbol = "sh.600519"
    print(f"\n测试股票: {test_symbol}")

    # 不需要连接数据库，直接测试数据抓取
    try:
        # 先测试获取最近季度日期
        quarter_date = fetcher.get_latest_quarter_date()
        print(f"最近季度日期: {quarter_date}")

        # 测试数据抓取
        data = fetcher.fetch_shareholder_data(test_symbol)

        if data is None:
            print("数据抓取失败")
            return False

        print(f"成功抓取 {len(data)} 条股东记录")

        if data:
            print("\n前3条记录:")
            for i, record in enumerate(data[:3]):
                print(f"  记录 {i+1}:")
                print(f"    code: {record['code']}")
                print(f"    report_date: {record['report_date']}")
                print(f"    holder_rank: {record['holder_rank']}")
                print(f"    holder_name: {record['holder_name']}")
                print(f"    holder_type: {record['holder_type']}")
                print(f"    hold_amount: {record['hold_amount']}")
                print(f"    hold_ratio: {record['hold_ratio']}")
                print(f"    hold_change: {record['hold_change']}")
                print(f"    hold_change_amount: {record['hold_change_amount']}")

        # 测试机构类型识别
        print("\n测试机构类型识别:")
        test_cases = [
            ("中国证券金融股份有限公司", "券商自营"),
            ("易方达基金管理有限公司", "公募基金"),
            ("全国社保基金一一三组合", "社保基金"),
            ("中国人寿保险股份有限公司", "保险资金"),
            ("摩根士丹利国际股份有限公司", "外资机构"),
            ("张三", "个人"),
        ]

        for holder_name, expected_type in test_cases:
            holder_type = fetcher.identify_holder_type(holder_name, "")
            print(f"  {holder_name}: {holder_type} (期望: {expected_type})")

        return True

    except Exception as e:
        print(f"测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_symbol_normalization():
    """测试股票代码标准化"""
    print("\n\n测试股票代码标准化...")

    fetcher = ShareholderFetcher()

    test_cases = [
        ("600519", "sh.600519"),
        ("sh.600519", "sh.600519"),
        ("sz.000001", "sz.000001"),
        ("sh600519", "sh.600519"),
        ("SZ000001", "sz.000001"),
        ("600519.XSHG", "sh.600519"),
        ("000001.XSHE", "sz.000001"),
    ]

    for input_symbol, expected in test_cases:
        result = fetcher.normalize_symbol(input_symbol)
        match = "PASS" if result == expected else "FAIL"
        print(f"  {input_symbol} -> {result} (期望: {expected}) [{match}]")

    print("\n测试股票代码转换为akshare格式:")
    test_cases2 = [
        ("sh.600519", "SH600519"),
        ("sz.000001", "SZ000001"),
        ("600519", "SH600519"),
        ("000001", "SZ000001"),
    ]

    for input_symbol, expected in test_cases2:
        result = fetcher.format_symbol_for_akshare(input_symbol)
        match = "PASS" if result == expected else "FAIL"
        print(f"  {input_symbol} -> {result} (期望: {expected}) [{match}]")

if __name__ == "__main__":
    print("=" * 60)
    print("fetch_shareholder.py 功能测试")
    print("=" * 60)

    test_symbol_normalization()

    success = test_fetch_single_stock()

    if success:
        print("\n测试通过!")
    else:
        print("\n测试失败!")
        sys.exit(1)