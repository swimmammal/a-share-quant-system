#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试akshare接口是否可用
"""

import akshare as ak
import pandas as pd
import sys
import time

def test_stock_value_em():
    """测试stock_value_em接口"""
    print("测试akshare.stock_value_em接口...")
    try:
        # 测试贵州茅台
        start_time = time.time()
        df = ak.stock_value_em(symbol='000001')
        elapsed = time.time() - start_time

        if df is None:
            print("返回None")
            return False

        print(f"成功获取数据，耗时: {elapsed:.2f}秒")
        print(f"DataFrame形状: {df.shape}")
        print(f"列名: {list(df.columns)}")

        if not df.empty:
            print("\n前2行数据:")
            print(df.head(2).to_string())

            # 检查是否有总股本列
            columns = list(df.columns)
            has_total_share = any('总股本' in str(col) for col in columns)
            print(f"\n是否有总股本列: {has_total_share}")
            if has_total_share:
                total_share_col = [col for col in columns if '总股本' in str(col)][0]
                print(f"总股本列名: {total_share_col}")
                # 显示总股本数据
                if total_share_col in df.columns:
                    print(f"总股本示例值: {df[total_share_col].iloc[0]}")

        return True

    except Exception as e:
        print(f"接口调用失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_stock_zh_a_spot_em():
    """测试横截面接口"""
    print("\n测试akshare.stock_zh_a_spot_em接口...")
    try:
        start_time = time.time()
        df = ak.stock_zh_a_spot_em()
        elapsed = time.time() - start_time

        if df is None:
            print("返回None")
            return False

        print(f"成功获取数据，耗时: {elapsed:.2f}秒")
        print(f"DataFrame形状: {df.shape}")
        print(f"列名: {list(df.columns)}")

        if not df.empty:
            print("\n前2行数据:")
            print(df.head(2).to_string())

            # 检查是否有总市值列
            columns = list(df.columns)
            has_total_market_cap = any('总市值' in str(col) for col in columns)
            print(f"\n是否有总市值列: {has_total_market_cap}")

        return True

    except Exception as e:
        print(f"接口调用失败: {e}")
        return False

def main():
    print("=" * 60)
    print("akshare接口测试")
    print("=" * 60)

    # 测试个股历史接口
    success1 = test_stock_value_em()

    # 测试横截面接口
    success2 = test_stock_zh_a_spot_em()

    print("\n" + "=" * 60)
    print("测试结果汇总:")
    print(f"stock_value_em接口: {'成功' if success1 else '失败'}")
    print(f"stock_zh_a_spot_em接口: {'成功' if success2 else '失败'}")
    print("=" * 60)

    if not success1 and not success2:
        print("\n警告: 两个接口都失败，可能需要检查网络或akshare版本")
        return 1

    return 0

if __name__ == '__main__':
    sys.exit(main())