#!/usr/bin/env python3
# -*- coding: utf-8 -*-

before = {
    'large': {'ar': -0.001765, 'sr': -0.1525, 'ir': 0.3206, 'to': 1.050273},
    'mid':   {'ar': 0.085421, 'sr': 0.2261, 'ir': 0.9485, 'to': 1.015738},
    'small': {'ar': 0.206251, 'sr': 0.7052, 'ir': 1.2360, 'to': 1.172345},
    'combined': {'ar': 0.098106, 'sr': 0.3126, 'ir': 1.1884, 'to': 1.079452}
}

after = {
    'large': {'ar': 0.0013, 'sr': -0.1433, 'ir': 0.3459, 'to': 0.7716},
    'mid':   {'ar': 0.0932, 'sr': 0.2634, 'ir': 0.9999, 'to': 0.7679},
    'small': {'ar': 0.2154, 'sr': 0.7371, 'ir': 1.2614, 'to': 0.9713},
    'combined': {'ar': 0.1045, 'sr': 0.3472, 'ir': 1.2145, 'to': 0.8369}
}

def fmt_pct(x):
    return f'{x*100:.2f}%'

def fmt_float(x):
    return f'{x:.2f}'

print('  指标             | 约束前   | 约束后  | 变化')
print('  ------------------------------------------------')

# 年化收益
for pool in ['large', 'mid', 'small']:
    b = before[pool]['ar']
    a = after[pool]['ar']
    ch = a - b
    print(f'  年化收益({pool.upper()})   | {fmt_pct(b)}  | {fmt_pct(a)} | {fmt_pct(ch)}')

# 换手率
for pool in ['large', 'mid', 'small']:
    b = before[pool]['to']
    a = after[pool]['to']
    ch = a - b
    print(f'  换手率({pool.upper()})     | {fmt_pct(b)}  | {fmt_pct(a)} | {fmt_pct(ch)}')

# 夏普(SMALL)
pool = 'small'
b = before[pool]['sr']
a = after[pool]['sr']
ch = a - b
print(f'  夏普(SMALL)       | {fmt_float(b)}    | {fmt_float(a)}   | {fmt_float(ch)}')

# 信息比率(SMALL)
b = before[pool]['ir']
a = after[pool]['ir']
ch = a - b
print(f'  信息比率(SMALL)   | {fmt_float(b)}    | {fmt_float(a)}   | {fmt_float(ch)}')

print('\n注释：换手率下降显著，年化收益略有提升（除large池转正），信息比率小幅改善。')