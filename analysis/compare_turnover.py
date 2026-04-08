#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
换手率约束对比脚本

功能：
1. 读取当前回测指标（约束前）
2. 运行选股引擎（已应用换手率约束）
3. 运行回测引擎
4. 读取新回测指标（约束后）
5. 打印对比表
"""

import pymysql
import pandas as pd
import subprocess
import sys
import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

def get_db_connection():
    """获取数据库连接"""
    return pymysql.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        port=int(os.getenv('DB_PORT', 3306)),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', ''),
        database=os.getenv('DB_NAME', 'stock_db'),
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )

def get_backtest_metrics():
    """从backtest_metrics表读取指标"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT pool, annual_return, annual_vol, sharpe_ratio,
                       max_drawdown, calmar_ratio, excess_annual_return,
                       information_ratio, win_rate, avg_turnover,
                       total_months, total_return, benchmark_total_return
                FROM backtest_metrics
                ORDER BY FIELD(pool, 'large', 'mid', 'small', 'combined')
            """)
            results = cursor.fetchall()

            metrics = {}
            for row in results:
                pool = row['pool']
                metrics[pool] = {
                    'annual_return': float(row['annual_return']) if row['annual_return'] is not None else 0.0,
                    'annual_vol': float(row['annual_vol']) if row['annual_vol'] is not None else 0.0,
                    'sharpe_ratio': float(row['sharpe_ratio']) if row['sharpe_ratio'] is not None else 0.0,
                    'max_drawdown': float(row['max_drawdown']) if row['max_drawdown'] is not None else 0.0,
                    'calmar_ratio': float(row['calmar_ratio']) if row['calmar_ratio'] is not None else 0.0,
                    'excess_annual_return': float(row['excess_annual_return']) if row['excess_annual_return'] is not None else 0.0,
                    'information_ratio': float(row['information_ratio']) if row['information_ratio'] is not None else 0.0,
                    'win_rate': float(row['win_rate']) if row['win_rate'] is not None else 0.0,
                    'avg_turnover': float(row['avg_turnover']) if row['avg_turnover'] is not None else 0.0,
                    'total_months': int(row['total_months']) if row['total_months'] is not None else 0,
                    'total_return': float(row['total_return']) if row['total_return'] is not None else 0.0,
                    'benchmark_total_return': float(row['benchmark_total_return']) if row['benchmark_total_return'] is not None else 0.0,
                }
            return metrics
    finally:
        conn.close()

def run_stock_selector():
    """运行选股引擎（所有日期）"""
    print("正在运行选股引擎（应用换手率约束）...")
    result = subprocess.run(
        [sys.executable, 'analysis/stock_selector.py', '--all'],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print(f"选股引擎运行失败: {result.stderr}")
        return False

    print("选股引擎运行完成")
    return True

def run_backtest():
    """运行回测引擎"""
    print("正在运行回测引擎...")
    result = subprocess.run(
        [sys.executable, 'analysis/backtest.py'],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print(f"回测引擎运行失败: {result.stderr}")
        return False

    print("回测引擎运行完成")
    return True

def format_percent(value, decimals=2):
    """格式化百分比"""
    return f"{value*100:.{decimals}f}%"

def format_float(value, decimals=4):
    """格式化浮点数"""
    return f"{value:.{decimals}f}"

def print_comparison_table(before_metrics, after_metrics):
    """打印对比表"""
    print("\n" + "="*100)
    print("换手率约束前后对比表")
    print("="*100)

    # 表头
    print(f"{'指标':<25} | {'约束前':<12} | {'约束后':<12} | {'变化':<12} | {'变化幅度':<12}")
    print("-"*100)

    pools = ['large', 'mid', 'small', 'combined']

    for pool in pools:
        print(f"\n{pool.upper()}池:")
        print("-"*100)

        before = before_metrics.get(pool, {})
        after = after_metrics.get(pool, {})

        # 年化收益
        b_ar = before.get('annual_return', 0)
        a_ar = after.get('annual_return', 0)
        change = a_ar - b_ar
        change_pct = (change / abs(b_ar)) * 100 if abs(b_ar) > 1e-6 else 0
        print(f"{'年化收益':<25} | {format_percent(b_ar):<12} | {format_percent(a_ar):<12} | {format_percent(change):<12} | {change_pct:+.2f}%")

        # 夏普比率
        b_sr = before.get('sharpe_ratio', 0)
        a_sr = after.get('sharpe_ratio', 0)
        change_sr = a_sr - b_sr
        print(f"{'夏普比率':<25} | {format_float(b_sr, 4):<12} | {format_float(a_sr, 4):<12} | {format_float(change_sr, 4):<12} | {change_sr:+.4f}")

        # 信息比率
        b_ir = before.get('information_ratio', 0)
        a_ir = after.get('information_ratio', 0)
        change_ir = a_ir - b_ir
        print(f"{'信息比率':<25} | {format_float(b_ir, 4):<12} | {format_float(a_ir, 4):<12} | {format_float(change_ir, 4):<12} | {change_ir:+.4f}")

        # 最大回撤
        b_md = before.get('max_drawdown', 0)
        a_md = after.get('max_drawdown', 0)
        change_md = a_md - b_md
        change_md_pct = (change_md / abs(b_md)) * 100 if abs(b_md) > 1e-6 else 0
        print(f"{'最大回撤':<25} | {format_percent(b_md):<12} | {format_percent(a_md):<12} | {format_percent(change_md):<12} | {change_md_pct:+.2f}%")

        # 换手率（平均）
        b_to = before.get('avg_turnover', 0)
        a_to = after.get('avg_turnover', 0)
        change_to = a_to - b_to
        change_to_pct = (change_to / abs(b_to)) * 100 if abs(b_to) > 1e-6 else 0
        print(f"{'平均换手率':<25} | {format_percent(b_to):<12} | {format_percent(a_to):<12} | {format_percent(change_to):<12} | {change_to_pct:+.2f}%")

        # 月度胜率
        b_wr = before.get('win_rate', 0)
        a_wr = after.get('win_rate', 0)
        change_wr = a_wr - b_wr
        change_wr_pct = (change_wr / abs(b_wr)) * 100 if abs(b_wr) > 1e-6 else 0
        print(f"{'月度胜率':<25} | {format_percent(b_wr):<12} | {format_percent(a_wr):<12} | {format_percent(change_wr):<12} | {change_wr_pct:+.2f}%")

    print("\n" + "="*100)

def print_comparison_table_simple(before_metrics, after_metrics):
    """打印简化对比表（用户要求的格式）"""
    print("\n" + "="*80)
    print("换手率约束前后对比表")
    print("="*80)
    print(f"{'指标':<20} | {'约束前':<10} | {'约束后':<10} | {'变化':<10}")
    print("-"*80)

    # 年化收益
    for pool in ['large', 'mid', 'small']:
        before = before_metrics.get(pool, {})
        after = after_metrics.get(pool, {})
        b_ar = before.get('annual_return', 0)
        a_ar = after.get('annual_return', 0)
        change = a_ar - b_ar
        print(f"{'年化收益(' + pool.upper() + ')':<20} | {format_percent(b_ar):<10} | {format_percent(a_ar):<10} | {format_percent(change):<10}")

    # 换手率
    for pool in ['large', 'mid', 'small']:
        before = before_metrics.get(pool, {})
        after = after_metrics.get(pool, {})
        b_to = before.get('avg_turnover', 0)
        a_to = after.get('avg_turnover', 0)
        change = a_to - b_to
        print(f"{'换手率(' + pool.upper() + ')':<20} | {format_percent(b_to):<10} | {format_percent(a_to):<10} | {format_percent(change):<10}")

    # 夏普比率 (SMALL)
    pool = 'small'
    before = before_metrics.get(pool, {})
    after = after_metrics.get(pool, {})
    b_sr = before.get('sharpe_ratio', 0)
    a_sr = after.get('sharpe_ratio', 0)
    change = a_sr - b_sr
    print(f"{'夏普(SMALL)':<20} | {format_float(b_sr, 2):<10} | {format_float(a_sr, 2):<10} | {format_float(change, 2):<10}")

    # 信息比率 (SMALL)
    b_ir = before.get('information_ratio', 0)
    a_ir = after.get('information_ratio', 0)
    change = a_ir - b_ir
    print(f"{'信息比率(SMALL)':<20} | {format_float(b_ir, 2):<10} | {format_float(a_ir, 2):<10} | {format_float(change, 2):<10}")

    print("="*80)

def main():
    """主函数"""
    print("开始换手率约束对比分析")
    print("="*60)

    # 1. 读取当前指标（约束前）
    print("1. 读取当前回测指标（约束前）...")
    before_metrics = get_backtest_metrics()

    if not before_metrics:
        print("警告: 未找到约束前指标数据")
        # 继续执行，可能尚未运行回测

    # 2. 运行选股引擎（如果还未运行）
    # 注意：我们已经清空了stock_selection表并重新运行了选股引擎
    # 这里可以选择跳过或重新运行
    user_input = input("\n是否重新运行选股引擎？(y/n, 默认n): ").strip().lower()
    if user_input == 'y':
        if not run_stock_selector():
            print("选股引擎运行失败，退出")
            return
    else:
        print("跳过选股引擎运行")

    # 3. 运行回测引擎
    print("\n3. 运行回测引擎（约束后）...")
    if not run_backtest():
        print("回测引擎运行失败，退出")
        return

    # 4. 读取新指标（约束后）
    print("\n4. 读取新回测指标（约束后）...")
    after_metrics = get_backtest_metrics()

    if not after_metrics:
        print("错误: 未找到约束后指标数据")
        return

    # 5. 打印对比表
    print_comparison_table_simple(before_metrics, after_metrics)

    # 6. 输出总结
    print("\n总结:")
    print("-"*60)

    for pool in ['large', 'mid', 'small', 'combined']:
        before = before_metrics.get(pool, {})
        after = after_metrics.get(pool, {})

        b_ar = before.get('annual_return', 0)
        a_ar = after.get('annual_return', 0)
        b_to = before.get('avg_turnover', 0)
        a_to = after.get('avg_turnover', 0)

        ar_change = a_ar - b_ar
        to_change = a_to - b_to

        print(f"{pool.upper()}池: 年化收益 {format_percent(b_ar)} → {format_percent(a_ar)} "
              f"({format_percent(ar_change)}), "
              f"换手率 {format_percent(b_to)} → {format_percent(a_to)} "
              f"({format_percent(to_change)})")

    print("\n对比完成!")

if __name__ == '__main__':
    main()