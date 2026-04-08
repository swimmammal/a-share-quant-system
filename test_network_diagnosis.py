#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
网络诊断脚本 - 检查 akshare 连接问题
"""

import os
import sys
import requests
import socket
import akshare as ak

print("=== 网络连接诊断 ===")

# 1. 检查网络基本连接
print("\n1. 检查网络基本连通性...")
test_urls = [
    "https://www.baidu.com",
    "https://push2his.eastmoney.com",
    "https://quote.eastmoney.com"
]

for url in test_urls:
    try:
        # 使用不同的配置测试
        session = requests.Session()
        session.trust_env = False  # 不信任系统代理

        # 设置超时
        response = session.get(url, timeout=10)
        print(f"  [OK] {url} - 状态码: {response.status_code}")
    except Exception as e:
        print(f"  [FAIL] {url} - 失败: {e}")

# 2. 检查系统代理设置
print("\n2. 检查系统代理环境变量...")
proxy_env_vars = ['HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy', 'ALL_PROXY', 'all_proxy']
for var in proxy_env_vars:
    value = os.environ.get(var)
    if value:
        print(f"  [WARN] {var} = {value}")
    else:
        print(f"  [OK] {var} = 未设置")

# 3. 测试直接请求东方财富API
print("\n3. 测试直接请求东方财富API...")
try:
    # 简单的API测试
    params = {
        'secid': '1.000001',
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116',
        'klt': '101',
        'fqt': '0',
        'beg': '20240301',
        'end': '20240310'
    }

    session = requests.Session()
    session.trust_env = False
    session.proxies = {}  # 明确清空代理

    # 添加User-Agent
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    })

    response = session.get(
        'https://push2his.eastmoney.com/api/qt/stock/kline/get',
        params=params,
        timeout=15
    )
    print(f"  [OK] 直接API请求 - 状态码: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        if data.get('rc') == 0:
            print(f"    API返回成功，数据条数: {len(data.get('data', {}).get('klines', []))}")
        else:
            print(f"    API返回错误: {data}")
    else:
        print(f"    HTTP错误: {response.text[:200]}")

except Exception as e:
    print(f"  [FAIL] 直接API请求失败: {e}")
    import traceback
    traceback.print_exc()

# 4. 测试 akshare 不同配置
print("\n4. 测试 akshare 不同配置...")
configs = [
    {"name": "默认配置", "trust_env": True},
    {"name": "禁用代理", "trust_env": False},
    {"name": "明确设置空代理", "trust_env": False, "proxies": {}},
]

for config in configs:
    print(f"\n  测试配置: {config['name']}")
    try:
        session = requests.Session()
        session.trust_env = config.get('trust_env', True)
        if 'proxies' in config:
            session.proxies = config['proxies']

        # 保存并设置 session
        original_session = getattr(ak, 'session', None)
        ak.session = session

        # 尝试获取上证指数数据
        df = ak.stock_zh_a_hist(symbol='000001', period='daily',
                                start_date='20240301', end_date='20240305',
                                adjust="")

        if not df.empty:
            print(f"    [OK] 成功获取 {len(df)} 条数据")
            print(f"      列名: {list(df.columns)}")
        else:
            print(f"    [WARN] 返回空数据")

        # 恢复 session
        if original_session is not None:
            ak.session = original_session

    except Exception as e:
        print(f"    [FAIL] 失败: {e}")
        if 'original_session' in locals() and original_session is not None:
            ak.session = original_session

print("\n=== 诊断完成 ===")