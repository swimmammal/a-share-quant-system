#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
策略优化器模块 - 优化策略参数
"""

import pandas as pd
import numpy as np
from itertools import product
import warnings
warnings.filterwarnings('ignore')

class StrategyOptimizer:
    """策略优化器"""

    def __init__(self, backtest_engine, performance_metrics):
        """
        初始化策略优化器

        Parameters:
        -----------
        backtest_engine : BacktestEngine
            回测引擎实例
        performance_metrics : PerformanceMetrics
            绩效指标计算器实例
        """
        self.backtest_engine = backtest_engine
        self.performance_metrics = performance_metrics
        self.optimization_results = {}

    def grid_search_optimization(self, price_data, signal_generator, param_grid,
                                 objective='sharpe_ratio'):
        """
        网格搜索优化

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据
        signal_generator : callable
            信号生成函数，签名: (price_data, **params) -> signals
        param_grid : dict
            参数网格，格式: {'param1': [val1, val2], 'param2': [val3, val4]}
        objective : str
            优化目标，可选: 'sharpe_ratio', 'total_return', 'max_drawdown'

        Returns:
        --------
        pandas.DataFrame
            优化结果
        """
        print("开始网格搜索优化...")
        print(f"参数网格: {param_grid}")
        print(f"优化目标: {objective}")

        # 生成所有参数组合
        param_names = list(param_grid.keys())
        param_values = list(param_grid.values())
        param_combinations = list(product(*param_values))

        results = []

        for i, param_combo in enumerate(param_combinations):
            params = dict(zip(param_names, param_combo))

            try:
                # 生成信号
                signals = signal_generator(price_data, **params)

                # 运行回测
                strategy_name = f"strategy_{i}"
                backtest_result = self.backtest_engine.run_backtest(
                    price_data, signals, strategy_name)

                if backtest_result is None:
                    continue

                # 计算绩效指标
                portfolio_values = backtest_result['portfolio_values']
                metrics = self.performance_metrics.calculate_all_metrics(portfolio_values)

                # 记录结果
                result_entry = {
                    'strategy_id': i,
                    'strategy_name': strategy_name,
                    **params,
                    **{k: v for k, v in metrics.items() if isinstance(v, (int, float))}
                }

                results.append(result_entry)

                print(f"完成参数组合 {i+1}/{len(param_combinations)}: {params}")

            except Exception as e:
                print(f"参数组合 {params} 失败: {e}")
                continue

        # 创建结果DataFrame
        if results:
            results_df = pd.DataFrame(results)

            # 排序（根据优化目标）
            if objective in results_df.columns:
                # 对于最大回撤，我们希望值越小越好（负值，所以取绝对值）
                if objective == 'max_drawdown':
                    results_df['abs_max_drawdown'] = abs(results_df['max_drawdown'])
                    results_df = results_df.sort_values('abs_max_drawdown')
                else:
                    results_df = results_df.sort_values(objective, ascending=False)

            self.optimization_results['grid_search'] = results_df
            return results_df
        else:
            print("没有有效的优化结果")
            return None

    def random_search_optimization(self, price_data, signal_generator, param_distributions,
                                  n_iter=100, objective='sharpe_ratio'):
        """
        随机搜索优化

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据
        signal_generator : callable
            信号生成函数
        param_distributions : dict
            参数分布，格式: {'param1': np.arange(5, 50, 5), 'param2': [True, False]}
        n_iter : int
            迭代次数
        objective : str
            优化目标

        Returns:
        --------
        pandas.DataFrame
            优化结果
        """
        print("开始随机搜索优化...")
        print(f"参数分布: {param_distributions}")
        print(f"迭代次数: {n_iter}")
        print(f"优化目标: {objective}")

        np.random.seed(42)
        results = []

        for i in range(n_iter):
            # 随机选择参数
            params = {}
            for param_name, param_values in param_distributions.items():
                if hasattr(param_values, '__len__'):
                    params[param_name] = np.random.choice(param_values)
                else:
                    params[param_name] = param_values

            try:
                # 生成信号
                signals = signal_generator(price_data, **params)

                # 运行回测
                strategy_name = f"random_{i}"
                backtest_result = self.backtest_engine.run_backtest(
                    price_data, signals, strategy_name)

                if backtest_result is None:
                    continue

                # 计算绩效指标
                portfolio_values = backtest_result['portfolio_values']
                metrics = self.performance_metrics.calculate_all_metrics(portfolio_values)

                # 记录结果
                result_entry = {
                    'strategy_id': i,
                    'strategy_name': strategy_name,
                    **params,
                    **{k: v for k, v in metrics.items() if isinstance(v, (int, float))}
                }

                results.append(result_entry)

                if (i + 1) % 10 == 0:
                    print(f"完成迭代 {i+1}/{n_iter}")

            except Exception as e:
                # print(f"参数组合 {params} 失败: {e}")
                continue

        # 创建结果DataFrame
        if results:
            results_df = pd.DataFrame(results)

            # 排序（根据优化目标）
            if objective in results_df.columns:
                if objective == 'max_drawdown':
                    results_df['abs_max_drawdown'] = abs(results_df['max_drawdown'])
                    results_df = results_df.sort_values('abs_max_drawdown')
                else:
                    results_df = results_df.sort_values(objective, ascending=False)

            self.optimization_results['random_search'] = results_df
            return results_df
        else:
            print("没有有效的优化结果")
            return None

    def walk_forward_optimization(self, price_data, signal_generator, param_grid,
                                 train_ratio=0.7, objective='sharpe_ratio'):
        """
        前向滚动优化

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据
        signal_generator : callable
            信号生成函数
        param_grid : dict
            参数网格
        train_ratio : float
            训练集比例
        objective : str
            优化目标

        Returns:
        --------
        dict
            前向滚动优化结果
        """
        print("开始前向滚动优化...")

        if price_data is None or price_data.empty:
            return None

        # 划分训练集和测试集
        n_samples = len(price_data)
        train_size = int(n_samples * train_ratio)

        train_data = price_data.iloc[:train_size]
        test_data = price_data.iloc[train_size:]

        print(f"训练集: {len(train_data)} 条, 测试集: {len(test_data)} 条")

        # 在训练集上优化
        train_results = self.grid_search_optimization(
            train_data, signal_generator, param_grid, objective)

        if train_results is None or train_results.empty:
            return None

        # 选择最佳参数
        best_params = self._get_best_params(train_results, objective)

        # 在测试集上验证
        test_signals = signal_generator(test_data, **best_params)
        test_backtest = self.backtest_engine.run_backtest(
            test_data, test_signals, 'walk_forward_test')

        if test_backtest is None:
            return None

        # 计算测试集绩效
        test_portfolio = test_backtest['portfolio_values']
        test_metrics = self.performance_metrics.calculate_all_metrics(test_portfolio)

        # 整合结果
        walk_forward_result = {
            'train_results': train_results,
            'best_params': best_params,
            'test_metrics': test_metrics,
            'test_backtest': test_backtest
        }

        self.optimization_results['walk_forward'] = walk_forward_result
        return walk_forward_result

    def _get_best_params(self, results_df, objective):
        """获取最佳参数"""
        if results_df.empty:
            return {}

        # 选择最优行
        if objective == 'max_drawdown':
            if 'abs_max_drawdown' in results_df.columns:
                best_row = results_df.loc[results_df['abs_max_drawdown'].idxmin()]
            else:
                results_df['abs_max_drawdown'] = abs(results_df['max_drawdown'])
                best_row = results_df.loc[results_df['abs_max_drawdown'].idxmin()]
        else:
            best_row = results_df.loc[results_df[objective].idxmax()]

        # 提取参数（排除绩效指标列）
        param_columns = ['strategy_id', 'strategy_name', 'total_return',
                        'annualized_return', 'sharpe_ratio', 'max_drawdown',
                        'annualized_volatility', 'abs_max_drawdown']
        params = {k: v for k, v in best_row.items() if k not in param_columns}

        print(f"最佳参数: {params}")
        return params

    def parameter_sensitivity_analysis(self, price_data, signal_generator,
                                      base_params, param_to_analyze,
                                      values_range):
        """
        参数敏感性分析

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据
        signal_generator : callable
            信号生成函数
        base_params : dict
            基础参数
        param_to_analyze : str
            要分析的参数名
        values_range : list
            参数值范围

        Returns:
        --------
        pandas.DataFrame
            敏感性分析结果
        """
        print(f"参数敏感性分析: {param_to_analyze}")

        sensitivity_results = []

        for value in values_range:
            # 更新参数
            test_params = base_params.copy()
            test_params[param_to_analyze] = value

            try:
                # 生成信号
                signals = signal_generator(price_data, **test_params)

                # 运行回测
                strategy_name = f"sensitivity_{param_to_analyze}_{value}"
                backtest_result = self.backtest_engine.run_backtest(
                    price_data, signals, strategy_name)

                if backtest_result is None:
                    continue

                # 计算绩效指标
                portfolio_values = backtest_result['portfolio_values']
                metrics = self.performance_metrics.calculate_all_metrics(portfolio_values)

                # 记录结果
                result_entry = {
                    param_to_analyze: value,
                    **{k: v for k, v in metrics.items() if isinstance(v, (int, float))}
                }

                sensitivity_results.append(result_entry)

            except Exception as e:
                print(f"参数值 {value} 失败: {e}")
                continue

        # 创建结果DataFrame
        if sensitivity_results:
            sensitivity_df = pd.DataFrame(sensitivity_results)
            self.optimization_results['sensitivity'] = sensitivity_df
            return sensitivity_df
        else:
            return None

    def generate_optimization_report(self, optimization_type='grid_search'):
        """
        生成优化报告

        Parameters:
        -----------
        optimization_type : str
            优化类型: 'grid_search', 'random_search', 'walk_forward'

        Returns:
        --------
        str
            优化报告
        """
        if optimization_type not in self.optimization_results:
            return f"没有找到 {optimization_type} 的优化结果"

        results = self.optimization_results[optimization_type]

        report_lines = []
        report_lines.append(f"{optimization_type} 优化报告")
        report_lines.append("=" * 50)

        if optimization_type in ['grid_search', 'random_search']:
            if isinstance(results, pd.DataFrame) and not results.empty:
                report_lines.append(f"\n总策略数: {len(results)}")

                # 最佳策略
                if 'sharpe_ratio' in results.columns:
                    best_idx = results['sharpe_ratio'].idxmax()
                    best_strategy = results.loc[best_idx]

                    report_lines.append("\n最佳策略:")
                    report_lines.append("-" * 30)
                    for col in results.columns:
                        if col not in ['strategy_id', 'strategy_name']:
                            report_lines.append(f"{col}: {best_strategy[col]}")

                # 参数重要性分析
                report_lines.append("\n参数重要性分析:")
                report_lines.append("-" * 30)

                # 这里可以添加参数重要性的分析
                # 简化处理：显示参数范围
                param_cols = [col for col in results.columns if col not in [
                    'strategy_id', 'strategy_name', 'total_return',
                    'annualized_return', 'sharpe_ratio', 'max_drawdown',
                    'annualized_volatility', 'abs_max_drawdown'
                ]]

                for param in param_cols:
                    if param in results.columns:
                        min_val = results[param].min()
                        max_val = results[param].max()
                        report_lines.append(f"{param}: {min_val} - {max_val}")

        elif optimization_type == 'walk_forward':
            if isinstance(results, dict):
                train_results = results.get('train_results')
                best_params = results.get('best_params')
                test_metrics = results.get('test_metrics')

                report_lines.append("\n训练集结果:")
                report_lines.append("-" * 30)
                if train_results is not None and not train_results.empty:
                    report_lines.append(f"训练策略数: {len(train_results)}")

                report_lines.append("\n最佳参数:")
                report_lines.append("-" * 30)
                for param, value in best_params.items():
                    report_lines.append(f"{param}: {value}")

                report_lines.append("\n测试集结果:")
                report_lines.append("-" * 30)
                if test_metrics:
                    for metric, value in test_metrics.items():
                        if isinstance(value, (int, float)):
                            report_lines.append(f"{metric}: {value}")

        return "\n".join(report_lines)


# 使用示例
if __name__ == '__main__':
    # 示例数据
    np.random.seed(42)
    n_days = 200

    dates = pd.date_range('2024-01-01', periods=n_days, freq='D')

    # 生成价格数据
    returns = np.random.normal(0.001, 0.02, n_days)
    price = 100 * (1 + returns).cumprod()

    price_data = pd.DataFrame({
        'open': price * 0.99,
        'high': price * 1.02,
        'low': price * 0.98,
        'close': price,
        'volume': np.random.randint(1000000, 10000000, n_days)
    }, index=dates)

    # 定义信号生成函数（简单移动平均策略）
    def ma_crossover_signal_generator(price_df, ma_short=5, ma_long=20):
        """移动平均交叉信号生成器"""
        close_prices = price_df['close']

        ma_short_series = close_prices.rolling(ma_short).mean()
        ma_long_series = close_prices.rolling(ma_long).mean()

        signals = pd.Series(0, index=close_prices.index)
        signals[ma_short_series > ma_long_series] = 1
        signals[ma_short_series <= ma_long_series] = 0

        return signals

    # 创建回测引擎和绩效指标计算器
    from backtest_engine import BacktestEngine
    from performance_metrics import PerformanceMetrics

    engine = BacktestEngine(initial_capital=100000, commission_rate=0.001)
    metrics_calc = PerformanceMetrics(risk_free_rate=0.02)

    # 创建策略优化器
    optimizer = StrategyOptimizer(engine, metrics_calc)

    # 定义参数网格
    param_grid = {
        'ma_short': [5, 10, 15],
        'ma_long': [20, 30, 50]
    }

    # 运行网格搜索优化
    print("运行网格搜索优化...")
    grid_results = optimizer.grid_search_optimization(
        price_data, ma_crossover_signal_generator, param_grid,
        objective='sharpe_ratio')

    if grid_results is not None:
        print(f"\n优化结果 ({len(grid_results)} 个策略):")
        print(grid_results[['ma_short', 'ma_long', 'total_return',
                          'sharpe_ratio', 'max_drawdown']].head())

        # 生成优化报告
        print("\n" + "="*50)
        report = optimizer.generate_optimization_report('grid_search')
        print(report)

    # 运行随机搜索优化
    print("\n" + "="*50)
    print("运行随机搜索优化...")

    param_distributions = {
        'ma_short': np.arange(5, 30, 5),
        'ma_long': np.arange(20, 100, 10)
    }

    random_results = optimizer.random_search_optimization(
        price_data, ma_crossover_signal_generator, param_distributions,
        n_iter=50, objective='sharpe_ratio')

    if random_results is not None:
        print(f"\n随机搜索结果 ({len(random_results)} 个策略):")
        print(random_results[['ma_short', 'ma_long', 'total_return',
                            'sharpe_ratio', 'max_drawdown']].head())