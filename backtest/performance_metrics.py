#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
绩效指标计算模块 - 计算回测绩效指标
"""

import pandas as pd
import numpy as np
from scipy import stats

class PerformanceMetrics:
    """绩效指标计算器"""

    def __init__(self, risk_free_rate=0.02, annualization_factor=252):
        """
        初始化绩效指标计算器

        Parameters:
        -----------
        risk_free_rate : float
            无风险利率（年化）
        annualization_factor : int
            年化因子（日数据:252, 周数据:52, 月数据:12）
        """
        self.risk_free_rate = risk_free_rate
        self.annualization_factor = annualization_factor

    def calculate_all_metrics(self, portfolio_values, benchmark_values=None):
        """
        计算所有绩效指标

        Parameters:
        -----------
        portfolio_values : pandas.Series
            组合价值序列
        benchmark_values : pandas.Series
            基准价值序列（可选）

        Returns:
        --------
        dict
            绩效指标字典
        """
        metrics = {}

        # 计算收益率序列
        portfolio_returns = self._calculate_returns(portfolio_values)

        # 基础指标
        metrics.update(self._calculate_basic_metrics(portfolio_values, portfolio_returns))

        # 风险调整收益指标
        metrics.update(self._calculate_risk_adjusted_metrics(portfolio_returns))

        # 回撤指标
        metrics.update(self._calculate_drawdown_metrics(portfolio_values))

        # 相对绩效指标（如果有基准）
        if benchmark_values is not None and not benchmark_values.empty:
            benchmark_returns = self._calculate_returns(benchmark_values)
            metrics.update(self._calculate_relative_metrics(portfolio_returns, benchmark_returns))

        return metrics

    def _calculate_returns(self, value_series):
        """计算收益率序列"""
        if value_series is None or len(value_series) < 2:
            return pd.Series()

        returns = value_series.pct_change().dropna()
        return returns

    def _calculate_basic_metrics(self, portfolio_values, portfolio_returns):
        """计算基础指标"""
        metrics = {}

        if portfolio_values.empty or portfolio_returns.empty:
            return metrics

        # 总收益率
        total_return = (portfolio_values.iloc[-1] - portfolio_values.iloc[0]) / portfolio_values.iloc[0]
        metrics['total_return'] = total_return

        # 年化收益率
        years = len(portfolio_values) / self.annualization_factor
        if years > 0:
            annualized_return = (1 + total_return) ** (1 / years) - 1
        else:
            annualized_return = total_return
        metrics['annualized_return'] = annualized_return

        # 平均日收益率
        metrics['avg_daily_return'] = portfolio_returns.mean()

        # 收益率标准差
        metrics['daily_std'] = portfolio_returns.std()

        # 年化波动率
        metrics['annualized_volatility'] = portfolio_returns.std() * np.sqrt(self.annualization_factor)

        # 最大单日收益率
        metrics['max_daily_return'] = portfolio_returns.max()

        # 最小单日收益率
        metrics['min_daily_return'] = portfolio_returns.min()

        # 正收益天数比例
        positive_days = (portfolio_returns > 0).sum()
        total_days = len(portfolio_returns)
        metrics['win_rate'] = positive_days / total_days if total_days > 0 else 0

        return metrics

    def _calculate_risk_adjusted_metrics(self, portfolio_returns):
        """计算风险调整收益指标"""
        metrics = {}

        if portfolio_returns.empty:
            return metrics

        # 夏普比率
        metrics['sharpe_ratio'] = self._calculate_sharpe_ratio(portfolio_returns)

        # 索提诺比率
        metrics['sortino_ratio'] = self._calculate_sortino_ratio(portfolio_returns)

        # 卡玛比率
        metrics['calmar_ratio'] = self._calculate_calmar_ratio(portfolio_returns)

        # 信息比率（暂时用夏普比率代替，需要基准）
        metrics['information_ratio'] = metrics['sharpe_ratio']

        return metrics

    def _calculate_sharpe_ratio(self, returns):
        """计算夏普比率"""
        if returns.empty:
            return 0

        excess_returns = returns - (self.risk_free_rate / self.annualization_factor)
        sharpe = excess_returns.mean() / returns.std() * np.sqrt(self.annualization_factor)

        return sharpe if not np.isnan(sharpe) else 0

    def _calculate_sortino_ratio(self, returns):
        """计算索提诺比率"""
        if returns.empty:
            return 0

        # 计算下行标准差
        negative_returns = returns[returns < 0]
        if len(negative_returns) > 0:
            downside_std = negative_returns.std()
        else:
            downside_std = 0

        excess_returns = returns - (self.risk_free_rate / self.annualization_factor)
        mean_excess_return = excess_returns.mean()

        if downside_std > 0:
            sortino = mean_excess_return / downside_std * np.sqrt(self.annualization_factor)
        else:
            sortino = 0 if mean_excess_return == 0 else np.inf

        return sortino if not np.isnan(sortino) else 0

    def _calculate_calmar_ratio(self, returns):
        """计算卡玛比率"""
        # 需要最大回撤数据，这里暂时返回0
        return 0

    def _calculate_drawdown_metrics(self, portfolio_values):
        """计算回撤指标"""
        metrics = {}

        if portfolio_values.empty:
            return metrics

        # 计算回撤
        cumulative_max = portfolio_values.expanding().max()
        drawdown = (portfolio_values - cumulative_max) / cumulative_max

        # 最大回撤
        max_drawdown = drawdown.min()
        metrics['max_drawdown'] = max_drawdown

        # 平均回撤
        metrics['avg_drawdown'] = drawdown.mean()

        # 回撤标准差
        metrics['drawdown_std'] = drawdown.std()

        # 最长回撤期
        metrics['max_drawdown_duration'] = self._calculate_max_drawdown_duration(drawdown)

        # 恢复因子
        metrics['recovery_factor'] = self._calculate_recovery_factor(portfolio_values, drawdown)

        return metrics

    def _calculate_max_drawdown_duration(self, drawdown):
        """计算最长回撤期"""
        if drawdown.empty:
            return 0

        # 找到连续的负回撤期
        drawdown_negative = drawdown < 0
        durations = []
        current_duration = 0

        for is_negative in drawdown_negative:
            if is_negative:
                current_duration += 1
            else:
                if current_duration > 0:
                    durations.append(current_duration)
                    current_duration = 0

        if current_duration > 0:
            durations.append(current_duration)

        return max(durations) if durations else 0

    def _calculate_recovery_factor(self, portfolio_values, drawdown):
        """计算恢复因子"""
        if portfolio_values.empty or drawdown.empty:
            return 0

        # 找到最大回撤
        max_dd_idx = drawdown.idxmin()
        max_dd_value = drawdown.min()

        if max_dd_value >= 0:  # 没有回撤
            return 0

        # 找到回撤恢复的日期
        recovery_idx = None
        for i in range(len(drawdown)):
            if drawdown.iloc[i] >= 0 and drawdown.index[i] > max_dd_idx:
                recovery_idx = drawdown.index[i]
                break

        if recovery_idx is None:
            return 0

        # 计算恢复期间的收益
        recovery_return = (portfolio_values.loc[recovery_idx] -
                         portfolio_values.loc[max_dd_idx]) / abs(portfolio_values.loc[max_dd_idx])

        # 恢复因子 = 恢复收益 / 最大回撤
        recovery_factor = abs(recovery_return / max_dd_value)

        return recovery_factor

    def _calculate_relative_metrics(self, portfolio_returns, benchmark_returns):
        """计算相对绩效指标"""
        metrics = {}

        if portfolio_returns.empty or benchmark_returns.empty:
            return metrics

        # 对齐数据
        aligned_data = pd.concat([portfolio_returns, benchmark_returns], axis=1, join='inner')
        aligned_data.columns = ['portfolio', 'benchmark']

        if aligned_data.empty:
            return metrics

        # 超额收益
        excess_returns = aligned_data['portfolio'] - aligned_data['benchmark']
        metrics['excess_return'] = excess_returns.mean() * self.annualization_factor

        # 跟踪误差
        tracking_error = excess_returns.std() * np.sqrt(self.annualization_factor)
        metrics['tracking_error'] = tracking_error

        # 信息比率
        if tracking_error > 0:
            metrics['information_ratio'] = metrics['excess_return'] / tracking_error
        else:
            metrics['information_ratio'] = 0

        # 贝塔系数
        covariance = aligned_data['portfolio'].cov(aligned_data['benchmark'])
        benchmark_variance = aligned_data['benchmark'].var()

        if benchmark_variance > 0:
            metrics['beta'] = covariance / benchmark_variance
        else:
            metrics['beta'] = 0

        # 阿尔法系数
        metrics['alpha'] = metrics['excess_return'] - metrics['beta'] * (
            aligned_data['benchmark'].mean() * self.annualization_factor - self.risk_free_rate)

        # 决定系数 (R-squared)
        correlation = aligned_data['portfolio'].corr(aligned_data['benchmark'])
        metrics['r_squared'] = correlation ** 2

        return metrics

    def generate_performance_report(self, portfolio_values, benchmark_values=None):
        """
        生成绩效报告

        Parameters:
        -----------
        portfolio_values : pandas.Series
            组合价值序列
        benchmark_values : pandas.Series
            基准价值序列（可选）

        Returns:
        --------
        str
            绩效报告文本
        """
        # 计算所有指标
        metrics = self.calculate_all_metrics(portfolio_values, benchmark_values)

        # 生成报告
        report_lines = []
        report_lines.append("投资绩效分析报告")
        report_lines.append("=" * 50)

        # 收益表现
        report_lines.append("\n1. 收益表现:")
        report_lines.append("-" * 30)

        if 'total_return' in metrics:
            report_lines.append(f"总收益率: {metrics['total_return']:.2%}")

        if 'annualized_return' in metrics:
            report_lines.append(f"年化收益率: {metrics['annualized_return']:.2%}")

        if 'win_rate' in metrics:
            report_lines.append(f"胜率: {metrics['win_rate']:.2%}")

        # 风险指标
        report_lines.append("\n2. 风险指标:")
        report_lines.append("-" * 30)

        if 'annualized_volatility' in metrics:
            report_lines.append(f"年化波动率: {metrics['annualized_volatility']:.2%}")

        if 'max_drawdown' in metrics:
            report_lines.append(f"最大回撤: {abs(metrics['max_drawdown']):.2%}")

        if 'max_drawdown_duration' in metrics:
            report_lines.append(f"最长回撤期: {metrics['max_drawdown_duration']} 天")

        # 风险调整收益
        report_lines.append("\n3. 风险调整收益:")
        report_lines.append("-" * 30)

        if 'sharpe_ratio' in metrics:
            report_lines.append(f"夏普比率: {metrics['sharpe_ratio']:.2f}")

        if 'sortino_ratio' in metrics:
            report_lines.append(f"索提诺比率: {metrics['sortino_ratio']:.2f}")

        if 'information_ratio' in metrics:
            report_lines.append(f"信息比率: {metrics['information_ratio']:.2f}")

        # 相对绩效（如果有基准）
        if benchmark_values is not None:
            report_lines.append("\n4. 相对绩效:")
            report_lines.append("-" * 30)

            if 'excess_return' in metrics:
                report_lines.append(f"超额收益: {metrics['excess_return']:.2%}")

            if 'tracking_error' in metrics:
                report_lines.append(f"跟踪误差: {metrics['tracking_error']:.2%}")

            if 'alpha' in metrics:
                report_lines.append(f"阿尔法: {metrics['alpha']:.2%}")

            if 'beta' in metrics:
                report_lines.append(f"贝塔: {metrics['beta']:.2f}")

            if 'r_squared' in metrics:
                report_lines.append(f"决定系数: {metrics['r_squared']:.2f}")

        # 综合评价
        report_lines.append("\n5. 综合评价:")
        report_lines.append("-" * 30)

        # 简单评价逻辑
        sharpe = metrics.get('sharpe_ratio', 0)
        max_dd = abs(metrics.get('max_drawdown', 0))

        if sharpe > 1.0 and max_dd < 0.2:
            report_lines.append("✓ 优秀: 高收益低风险")
            report_lines.append("✓ 建议加大投资")
        elif sharpe > 0.5 and max_dd < 0.3:
            report_lines.append("✓ 良好: 收益风险平衡")
            report_lines.append("✓ 建议保持投资")
        elif sharpe > 0:
            report_lines.append("⚠️ 一般: 收益风险匹配")
            report_lines.append("⚠️ 建议谨慎观察")
        else:
            report_lines.append("⚠️ 较差: 高风险低收益")
            report_lines.append("⚠️ 建议减少投资")

        return "\n".join(report_lines)


# 使用示例
if __name__ == '__main__':
    # 示例数据
    np.random.seed(42)
    n_days = 252  # 一年交易日

    dates = pd.date_range('2024-01-01', periods=n_days, freq='D')

    # 生成组合价值序列
    portfolio_returns = np.random.normal(0.001, 0.02, n_days)
    portfolio_values = 100000 * (1 + portfolio_returns).cumprod()
    portfolio_series = pd.Series(portfolio_values, index=dates)

    # 生成基准价值序列
    benchmark_returns = np.random.normal(0.0005, 0.015, n_days)
    benchmark_values = 100000 * (1 + benchmark_returns).cumprod()
    benchmark_series = pd.Series(benchmark_values, index=dates)

    # 创建绩效指标计算器
    metrics_calc = PerformanceMetrics(risk_free_rate=0.02)

    # 计算绩效指标
    print("计算绩效指标...")
    performance_metrics = metrics_calc.calculate_all_metrics(portfolio_series, benchmark_series)

    # 打印关键指标
    print("\n关键绩效指标:")
    print(f"总收益率: {performance_metrics.get('total_return', 0):.2%}")
    print(f"年化收益率: {performance_metrics.get('annualized_return', 0):.2%}")
    print(f"年化波动率: {performance_metrics.get('annualized_volatility', 0):.2%}")
    print(f"最大回撤: {abs(performance_metrics.get('max_drawdown', 0)):.2%}")
    print(f"夏普比率: {performance_metrics.get('sharpe_ratio', 0):.2f}")
    print(f"索提诺比率: {performance_metrics.get('sortino_ratio', 0):.2f}")
    print(f"阿尔法: {performance_metrics.get('alpha', 0):.2%}")
    print(f"贝塔: {performance_metrics.get('beta', 0):.2f}")

    # 生成绩效报告
    print("\n" + "="*50)
    report = metrics_calc.generate_performance_report(portfolio_series, benchmark_series)
    print(report)