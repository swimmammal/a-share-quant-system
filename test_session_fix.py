#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试修复session配置
"""

import os
os.environ['NO_PROXY'] = '*'
os.environ['no_proxy'] = '*'

import requests
import akshare as ak

print("测试不同的session配置方法...")

# 方法1: 直接在akshare调用前设置session
print("\n方法1: 直接为每个请求创建session")
try:
    session = requests.Session()
    session.trust_env = False
    session.proxies = {}

    # 为这次调用设置session
    original_session = getattr(ak, 'session', None)
    ak.session = session

    df = ak.stock_zh_a_hist(symbol='600519', period='daily',
                           start_date='20240301', end_date='20240305',
                           adjust="", timeout=10)

    if not df.empty:
        print(f"  成功获取 {len(df)} 条数据")
    else:
        print(f"  返回空数据")

    if original_session is not None:
        ak.session = original_session

except Exception as e:
    print(f"  失败: {e}")
    if 'original_session' in locals() and original_session is not None:
        ak.session = original_session

# 方法2: 使用不同的akshare函数
print("\n方法2: 尝试其他akshare函数")
try:
    # 试试其他获取股票数据的函数
    print("  a) stock_zh_a_spot_em (实时数据):")
    spot_df = ak.stock_zh_a_spot_em()
    print(f"    获取到 {len(spot_df)} 条实时数据")
    # 过滤贵州茅台
    maotai_spot = spot_df[spot_df['代码'] == '600519']
    if not maotai_spot.empty:
        print(f"    找到贵州茅台数据: {maotai_spot.iloc[0]['名称']}")

except Exception as e:
    print(f"  失败: {e}")

# 方法3: 尝试指数数据确认网络
print("\n方法3: 再次确认指数数据")
try:
    session = requests.Session()
    session.trust_env = False
    session.proxies = {}

    original_session = getattr(ak, 'session', None)
    ak.session = session

    df_index = ak.stock_zh_a_hist(symbol='000001', period='daily',
                                 start_date='20240301', end_date='20240305',
                                 adjust="", timeout=10)
    print(f"  上证指数: {len(df_index)} 条数据")

    # 再试一个不同的股票
    df_other = ak.stock_zh_a_hist(symbol='000002', period='daily',
                                 start_date='20240301', end_date='20240305',
                                 adjust="", timeout=10)
    print(f"  万科A (000002): {len(df_other)} 条数据")

    if original_session is not None:
        ak.session = original_session

except Exception as e:
    print(f"  失败: {e}")
    if 'original_session' in locals() and original_session is not None:
        ak.session = original_session

# 方法4: 检查是否与secid格式有关
print("\n方法4: 测试secid格式 (1.600519 vs 0.600519)")
try:
    # 东方财富API使用secid参数，格式为: 市场.代码
    # 1.xxxxxx 表示上海证券交易所
    # 0.xxxxxx 表示深圳证券交易所

    # 贵州茅台是上海股票，应该是 1.600519
    # 但akshare内部可能处理有问题

    import requests
    params = {
        'secid': '1.600519',  # 明确指定市场
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116',
        'klt': '101',
        'fqt': '0',
        'beg': '20240301',
        'end': '20240305'
    }

    session = requests.Session()
    session.trust_env = False
    session.proxies = {}
    session.headers.update({'User-Agent': 'Mozilla/5.0'})

    response = session.get(
        'https://push2his.eastmoney.com/api/qt/stock/kline/get',
        params=params,
        timeout=15
    )
    print(f"  直接API请求状态码: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        if data.get('rc') == 0:
            klines = data.get('data', {}).get('klines', [])
            print(f"    获取到 {len(klines)} 条数据")
            if klines:
                print(f"    第一条数据: {klines[0]}")
        else:
            print(f"    API错误: {data}")

except Exception as e:
    print(f"  失败: {e}")