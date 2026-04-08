#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
导入测试脚本 - 检查所有模块是否可以正常导入
"""

import sys
import os

# 添加当前目录到Python路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def test_import(module_name, class_name=None):
    """测试导入模块"""
    try:
        if class_name:
            exec(f"from {module_name} import {class_name}")
            print(f"[OK] 成功导入 {module_name}.{class_name}")
        else:
            exec(f"import {module_name}")
            print(f"[OK] 成功导入 {module_name}")
        return True
    except Exception as e:
        print(f"[FAIL] 导入失败 {module_name}" + (f".{class_name}" if class_name else ""))
        print(f"  错误: {e}")
        return False

def test_all_imports():
    """测试所有主要模块导入"""
    print("股票分析系统 - 导入测试")
    print("=" * 50)

    tests = [
        # data 模块
        ("data.data_fetcher", "DataFetcher"),
        ("data.data_cleaner", "DataCleaner"),
        ("data.data_storage", "DataStorage"),
        ("data.data_manager", "DataManager"),

        # analysis 模块
        ("analysis.technical_indicators", "TechnicalIndicators"),
        ("analysis.fundamental_analysis", "FundamentalAnalysis"),
        ("analysis.screening_strategies", "ScreeningStrategies"),
        ("analysis.risk_assessment", "RiskAssessment"),

        # backtest 模块
        ("backtest.backtest_engine", "BacktestEngine"),
        ("backtest.performance_metrics", "PerformanceMetrics"),
        ("backtest.strategy_optimizer", "StrategyOptimizer"),
        ("backtest.risk_controller", "RiskController"),

        # web 模块
        ("web.app", None),
        ("web.views", "ResponseHelper"),
        ("web.views", "DataProcessor"),
        ("web.views", "DateHelper"),
        ("web.views", "ValidationHelper"),

        # scheduler 模块
        ("scheduler.scheduler", "StockScheduler"),
        ("scheduler.tasks.data_update", "update_stock_data"),
        ("scheduler.tasks.analysis_tasks", "run_daily_analysis"),
        ("scheduler.tasks.cleanup_tasks", "cleanup_old_data"),
    ]

    success_count = 0
    total_count = len(tests)

    for test in tests:
        module_name, class_name = test
        if test_import(module_name, class_name):
            success_count += 1
        print()

    print("=" * 50)
    print(f"测试结果: {success_count}/{total_count} 通过")

    if success_count == total_count:
        print("[PASS] 所有模块导入测试通过!")
        return True
    else:
        print(f"[WARN] 有 {total_count - success_count} 个模块导入失败")
        print("请检查:")
        print("1. 依赖是否安装: pip install -r requirements.txt")
        print("2. 模块文件是否存在")
        print("3. Python路径是否正确")
        return False

def test_basic_functionality():
    """测试基本功能"""
    print("\n基本功能测试")
    print("=" * 50)

    try:
        # 测试数据处理器
        from web.views import DataProcessor
        import pandas as pd
        import numpy as np

        # 创建测试数据
        prices = pd.Series([100, 101, 102, 101, 103])

        # 测试收益率计算
        returns = DataProcessor.calculate_returns(prices)
        print(f"[OK] 收益率计算: {list(returns)}")

        # 测试移动平均
        ma = DataProcessor.calculate_moving_average(prices, 3)
        print(f"[OK] 移动平均计算: {list(ma)}")

        # 测试响应辅助类
        from web.views import ResponseHelper

        success_resp = ResponseHelper.success({'test': 'data'}, '测试成功')
        print(f"[OK] 响应辅助类: 成功响应创建")

        error_resp = ResponseHelper.error('测试错误', 400)
        print(f"[OK] 响应辅助类: 错误响应创建")

        print("\n[PASS] 基本功能测试通过!")
        return True

    except Exception as e:
        print(f"[FAIL] 基本功能测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def check_requirements():
    """检查依赖包"""
    print("\n依赖包检查")
    print("=" * 50)

    required_packages = [
        'pandas',
        'numpy',
        'pymysql',
        'flask',
        'apscheduler',
        'python-dotenv',
        'pandas_ta',
    ]

    missing_packages = []

    for package in required_packages:
        try:
            __import__(package)
            print(f"[OK] {package}")
        except ImportError:
            print(f"[FAIL] {package} (未安装)")
            missing_packages.append(package)

    if missing_packages:
        print(f"\n[WARN] 缺少依赖包: {', '.join(missing_packages)}")
        print("请运行: pip install " + " ".join(missing_packages))
        return False
    else:
        print("\n[OK] 所有依赖包已安装")
        return True

if __name__ == '__main__':
    print("股票分析系统 - 完整性测试")
    print("=" * 50)

    # 检查依赖
    deps_ok = check_requirements()

    if deps_ok:
        # 测试导入
        imports_ok = test_all_imports()

        # 测试基本功能
        if imports_ok:
            functionality_ok = test_basic_functionality()
        else:
            functionality_ok = False

        # 总结
        print("\n" + "=" * 50)
        print("测试总结:")
        print(f"  依赖检查: {'通过' if deps_ok else '失败'}")
        print(f"  导入测试: {'通过' if imports_ok else '失败'}")
        print(f"  功能测试: {'通过' if functionality_ok else '失败'}")

        if deps_ok and imports_ok and functionality_ok:
            print("\n[SUCCESS] 所有测试通过! 系统可以正常运行。")
            sys.exit(0)
        else:
            print("\n[WARN] 测试未完全通过，请检查上述错误。")
            sys.exit(1)
    else:
        print("\n[ERROR] 依赖检查失败，请先安装依赖包。")
        sys.exit(1)