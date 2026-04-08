#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试 baostock 可用的 API 接口
"""

import baostock as bs
import re

# 登录 baostock
lg = bs.login()
if lg.error_code != '0':
    print(f"登录失败: {lg.error_msg}")
    exit(1)

print("baostock 登录成功")

# 获取 baostock 模块的所有属性和方法
print("\nbaostock 模块的属性和方法:")
for attr_name in dir(bs):
    # 过滤掉私有方法和内置方法
    if not attr_name.startswith('_'):
        attr = getattr(bs, attr_name)
        # 只显示可调用对象（函数/方法）
        if callable(attr):
            print(f"  {attr_name}")

print("\n搜索包含 'holder' 或 'share' 的方法:")
for attr_name in dir(bs):
    if not attr_name.startswith('_'):
        attr = getattr(bs, attr_name)
        if callable(attr):
            if 'holder' in attr_name.lower() or 'share' in attr_name.lower():
                print(f"  {attr_name}")

print("\n搜索包含 'stock' 的方法:")
stock_methods = []
for attr_name in dir(bs):
    if not attr_name.startswith('_'):
        attr = getattr(bs, attr_name)
        if callable(attr) and 'stock' in attr_name.lower():
            stock_methods.append(attr_name)

for method in sorted(stock_methods):
    print(f"  {method}")

# 登出 baostock
bs.logout()
print("\nbaostock 登出成功")