#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
风险评估模块 - 计算风险指标、风险价值等
"""

import pandas as pd
import numpy as np
from scipy import stats
import warnings
warnings.filterwarnings('ignore')

class RiskAssessment:
    """风险评估器"""

    def __init__(self):
        """初始化风险评估器"""
        pass

    def calculate_volatility(self, returns_series, window=20, annualization_factor=252):
        """
        计算波动率

        Parameters:
        -----------
        returns_series : pandas.Series
            收益率序列
        window : int
            滚动窗口大小
        annualization_factor : int
            年化因子（日数据:252, 周数据:52, 月数据:12）

        Returns:
        --------
        pandas.Series
            波动率序列
        """
        if returns_series is None or returns_series.empty:
            return None

        # 计算滚动标准差
        rolling_std = returns_series.rolling(window=window).std()

        # 年化波动率
        annualized_vol = rolling_std * np.sqrt(annualization_factor)

        return annualized_vol

    def calculate_var(self, returns_series, confidence_level=0.95, method='historical'):
        """
        计算风险价值 (Value at Risk)

        Parameters:
        -----------
        returns_series : pandas.Series
            收益率序列
        confidence_level : float
            置信水平（0.95表示95%置信度）
        method : str
            计算方法: 'historical', 'parametric', 'monte_carlo'

        Returns:
        --------
        float
            VaR值
        """
        if returns_series is None or returns_series.empty:
            return None

        returns = returns_series.dropna()

        if method == 'historical':
            # 历史模拟法
            var = np.percentile(returns, (1 - confidence_level) * 100)

        elif method == 'parametric':
            # 参数法（正态分布假设）
            mean = returns.mean()
            std = returns.std()
            z_score = stats.norm.ppf(1 - confidence_level)
            var = mean + z_score * std

        elif method == 'monte_carlo':
            # 蒙特卡洛模拟
            mean = returns.mean()
            std = returns.std()

            # 生成模拟收益率
            np.random.seed(42)
            n_simulations = 10000
            simulated_returns = np.random.normal(mean, std, n_simulations)

            var = np.percentile(simulated_returns, (1 - confidence_level) * 100)

        else:
            raise ValueError(f"不支持的方法: {method}")

        return var

    def calculate_cvar(self, returns_series, confidence_level=0.95):
        """
        计算条件风险价值 (Conditional VaR)

        Parameters:
        -----------
        returns_series : pandas.Series
            收益率序列
        confidence_level : float
            置信水平

        Returns:
        --------
        float
            CVaR值
        """
        if returns_series is None or returns_series.empty:
            return None

        returns = returns_series.dropna()
        var = self.calculate_var(returns, confidence_level, method='historical')

        # CVaR是超过VaR的损失的平均值
        losses_beyond_var = returns[returns <= var]
        if len(losses_beyond_var) > 0:
            cvar = losses_beyond_var.mean()
        else:
            cvar = var

        return cvar

    def calculate_sharpe_ratio(self, returns_series, risk_free_rate=0.02,
                               annualization_factor=252):
        """
        计算夏普比率

        Parameters:
        -----------
        returns_series : pandas.Series
            收益率序列
        risk_free_rate : float
            无风险利率（年化）
        annualization_factor : int
            年化因子

        Returns:
        --------
        float
            夏普比率
        """
        if returns_series is None or returns_series.empty:
            return None

        returns = returns_series.dropna()

        # 计算平均收益率和标准差
        mean_return = returns.mean() * annualization_factor
        std_return = returns.std() * np.sqrt(annualization_factor)

        # 计算超额收益
        excess_return = mean_return - risk_free_rate

        # 计算夏普比率
        if std_return > 0:
            sharpe = excess_return / std_return
        else:
            sharpe = 0

        return sharpe

    def calculate_sortino_ratio(self, returns_series, risk_free_rate=0.02,
                                annualization_factor=252):
        """
        计算索提诺比率

        Parameters:
        -----------
        returns_series : pandas.Series
            收益率序列
        risk_free_rate : float
            无风险利率
        annualization_factor : int
            年化因子

        Returns:
        --------
        float
            索提诺比率
        """
        if returns_series is None or returns_series.empty:
            return None

        returns = returns_series.dropna()

        # 计算平均收益率
        mean_return = returns.mean() * annualization_factor
        excess_return = mean_return - risk_free_rate

        # 计算下行标准差
        negative_returns = returns[returns < 0]
        if len(negative_returns) > 0:
            downside_std = negative_returns.std() * np.sqrt(annualization_factor)
        else:
            downside_std = 0

        # 计算索提诺比率
        if downside_std > 0:
            sortino = excess_return / downside_std
        else:
            sortino = 0 if excess_return == 0 else np.inf

        return sortino

    def calculate_max_drawdown(self, price_series):
        """
        计算最大回撤

        Parameters:
        -----------
        price_series : pandas.Series
            价格序列

        Returns:
        --------
        dict
            最大回撤信息
        """
        if price_series is None or price_series.empty:
            return None

        # 计算累计最大值
        cumulative_max = price_series.expanding().max()

        # 计算回撤
        drawdown = (price_series - cumulative_max) / cumulative_max

        # 最大回撤
        max_drawdown = drawdown.min()
        max_drawdown_index = drawdown.idxmin()

        # 回撤开始时间（回撤开始前的峰值）
        peak_before_drawdown = price_series.loc[:max_drawdown_index].idxmax()

        return {
            'max_drawdown': max_drawdown,
            'peak_date': peak_before_drawdown,
            'trough_date': max_drawdown_index,
            'recovery_date': None,  # 需要进一步计算恢复日期
            'drawdown_duration': None
        }

    def calculate_beta(self, stock_returns, market_returns):
        """
        计算贝塔系数

        Parameters:
        -----------
        stock_returns : pandas.Series
            股票收益率序列
        market_returns : pandas.Series
            市场收益率序列

        Returns:
        --------
        float
            贝塔系数
        """
        if (stock_returns is None or stock_returns.empty or
            market_returns is None or market_returns.empty):
            return None

        # 对齐数据
        aligned_data = pd.concat([stock_returns, market_returns], axis=1, join='inner')
        aligned_data.columns = ['stock', 'market']

        # 计算协方差和方差
        covariance = aligned_data['stock'].cov(aligned_data['market'])
        market_variance = aligned_data['market'].var()

        if market_variance > 0:
            beta = covariance / market_variance
        else:
            beta = 0

        return beta

    def calculate_tracking_error(self, portfolio_returns, benchmark_returns):
        """
        计算跟踪误差

        Parameters:
        -----------
        portfolio_returns : pandas.Series
            组合收益率序列
        benchmark_returns : pandas.Series
            基准收益率序列

        Returns:
        --------
        float
            跟踪误差
        """
        if (portfolio_returns is None or portfolio_returns.empty or
            benchmark_returns is None or benchmark_returns.empty):
            return None

        # 对齐数据
        aligned_data = pd.concat([portfolio_returns, benchmark_returns], axis=1, join='inner')
        aligned_data.columns = ['portfolio', 'benchmark']

        # 计算超额收益
        excess_returns = aligned_data['portfolio'] - aligned_data['benchmark']

        # 计算跟踪误差（超额收益的标准差）
        tracking_error = excess_returns.std() * np.sqrt(252)  # 年化

        return tracking_error

    def calculate_information_ratio(self, portfolio_returns, benchmark_returns):
        """
        计算信息比率

        Parameters:
        -----------
        portfolio_returns : pandas.Series
            组合收益率序列
        benchmark_returns : pandas.Series
            基准收益率序列

        Returns:
        --------
        float
            信息比率
        """
        if (portfolio_returns is None or portfolio_returns.empty or
            benchmark_returns is None or benchmark_returns.empty):
            return None

        # 对齐数据
        aligned_data = pd.concat([portfolio_returns, benchmark_returns], axis=1, join='inner')
        aligned_data.columns = ['portfolio', 'benchmark']

        # 计算超额收益
        excess_returns = aligned_data['portfolio'] - aligned_data['benchmark']

        # 计算信息比率
        mean_excess_return = excess_returns.mean() * 252  # 年化
        tracking_error = self.calculate_tracking_error(portfolio_returns, benchmark_returns)

        if tracking_error and tracking_error > 0:
            information_ratio = mean_excess_return / tracking_error
        else:
            information_ratio = 0

        return information_ratio

    def calculate_risk_metrics(self, price_series, returns_series,
                               benchmark_series=None, risk_free_rate=0.02):
        """
        计算全面的风险指标

        Parameters:
        -----------
        price_series : pandas.Series
            价格序列
        returns_series : pandas.Series
            收益率序列
        benchmark_series : pandas.Series
            基准序列（可选）
        risk_free_rate : float
            无风险利率

        Returns:
        --------
        dict
            风险指标字典
        """
        metrics = {}

        # 基础风险指标
        if returns_series is not None and not returns_series.empty:
            metrics['volatility'] = self.calculate_volatility(returns_series)
            metrics['var_95'] = self.calculate_var(returns_series, confidence_level=0.95)
            metrics['cvar_95'] = self.calculate_cvar(returns_series, confidence_level=0.95)
            metrics['sharpe_ratio'] = self.calculate_sharpe_ratio(returns_series, risk_free_rate)
            metrics['sortino_ratio'] = self.calculate_sortino_ratio(returns_series, risk_free_rate)

        # 回撤指标
        if price_series is not None and not price_series.empty:
            drawdown_info = self.calculate_max_drawdown(price_series)
            if drawdown_info:
                metrics['max_drawdown'] = drawdown_info['max_drawdown']
                metrics['peak_date'] = drawdown_info['peak_date']
                metrics['trough_date'] = drawdown_info['trough_date']

        # 相对风险指标（如果有基准）
        if (benchmark_series is not None and not benchmark_series.empty and
            returns_series is not None and not returns_series.empty):

            # 计算基准收益率
            benchmark_returns = benchmark_series.pct_change().dropna()

            # 对齐收益率序列
            aligned_returns = pd.concat([returns_series, benchmark_returns],
                                       axis=1, join='inner')
            aligned_returns.columns = ['stock', 'benchmark']

            metrics['beta'] = self.calculate_beta(aligned_returns['stock'],
                                                 aligned_returns['benchmark'])
            metrics['tracking_error'] = self.calculate_tracking_error(
                aligned_returns['stock'], aligned_returns['benchmark'])
            metrics['information_ratio'] = self.calculate_information_ratio(
                aligned_returns['stock'], aligned_returns['benchmark'])

        # 计算风险等级
        metrics['risk_level'] = self._assess_risk_level(metrics)

        return metrics

    def _assess_risk_level(self, metrics):
        """评估风险等级"""
        # 基于波动率和最大回撤评估风险
        volatility = metrics.get('volatility')
        if volatility is not None:
            if isinstance(volatility, pd.Series):
                volatility = volatility.iloc[-1] if not volatility.empty else 0
            else:
                volatility = volatility

        max_drawdown = abs(metrics.get('max_drawdown', 0))

        # 评估逻辑
        risk_score = 0

        if volatility is not None:
            if volatility < 0.15:  # 15%波动率
                risk_score += 1
            elif volatility < 0.25:
                risk_score += 2
            else:
                risk_score += 3

        if max_drawdown < 0.1:  # 10%最大回撤
            risk_score += 1
        elif max_drawdown < 0.2:
            risk_score += 2
        else:
            risk_score += 3

        # 确定风险等级
        if risk_score <= 2:
            return '低风险'
        elif risk_score <= 4:
            return '中风险'
        else:
            return '高风险'

    def generate_risk_report(self, symbol, price_series, returns_series,
                             benchmark_series=None, risk_free_rate=0.02):
        """
        生成风险报告

        Parameters:
        -----------
        symbol : str
            股票代码
        price_series : pandas.Series
            价格序列
        returns_series : pandas.Series
            收益率序列
        benchmark_series : pandas.Series
            基准序列（可选）
        risk_free_rate : float
            无风险利率

        Returns:
        --------
        str
            风险报告文本
        """
        # 计算风险指标
        metrics = self.calculate_risk_metrics(price_series, returns_series,
                                            benchmark_series, risk_free_rate)

        # 生成报告
        report_lines = []
        report_lines.append(f"股票风险报告: {symbol}")
        report_lines.append("=" * 50)

        # 基础风险指标
        report_lines.append("\n1. 基础风险指标:")
        report_lines.append("-" * 30)

        if 'volatility' in metrics and metrics['volatility'] is not None:
            vol = metrics['volatility']
            if isinstance(vol, pd.Series) and not vol.empty:
                vol = vol.iloc[-1]
            report_lines.append(f"年化波动率: {vol:.2%}")

        if 'var_95' in metrics:
            report_lines.append(f"VaR(95%): {metrics['var_95']:.2%}")

        if 'cvar_95' in metrics:
            report_lines.append(f"CVaR(95%): {metrics['cvar_95']:.2%}")

        # 收益风险比
        report_lines.append("\n2. 收益风险比:")
        report_lines.append("-" * 30)

        if 'sharpe_ratio' in metrics:
            report_lines.append(f"夏普比率: {metrics['sharpe_ratio']:.2f}")

        if 'sortino_ratio' in metrics:
            report_lines.append(f"索提诺比率: {metrics['sortino_ratio']:.2f}")

        # 回撤分析
        report_lines.append("\n3. 回撤分析:")
        report_lines.append("-" * 30)

        if 'max_drawdown' in metrics:
            report_lines.append(f"最大回撤: {abs(metrics['max_drawdown']):.2%}")

        if 'peak_date' in metrics and 'trough_date' in metrics:
            report_lines.append(f"回撤期间: {metrics['peak_date']} → {metrics['trough_date']}")

        # 相对风险指标
        if benchmark_series is not None:
            report_lines.append("\n4. 相对风险指标:")
            report_lines.append("-" * 30)

            if 'beta' in metrics:
                report_lines.append(f"贝塔系数: {metrics['beta']:.2f}")

            if 'tracking_error' in metrics:
                report_lines.append(f"跟踪误差: {metrics['tracking_error']:.2%}")

            if 'information_ratio' in metrics:
                report_lines.append(f"信息比率: {metrics['information_ratio']:.2f}")

        # 风险等级
        report_lines.append("\n5. 风险等级评估:")
        report_lines.append("-" * 30)
        report_lines.append(f"风险等级: {metrics.get('risk_level', '未知')}")

        # 投资建议
        report_lines.append("\n6. 投资建议:")
        report_lines.append("-" * 30)

        risk_level = metrics.get('risk_level', '中风险')
        if risk_level == '低风险':
            report_lines.append("✓ 适合保守型投资者")
            report_lines.append("✓ 建议长期持有")
            report_lines.append("✓ 可作为核心持仓")
        elif risk_level == '中风险':
            report_lines.append("✓ 适合平衡型投资者")
            report_lines.append("✓ 建议适当配置")
            report_lines.append("⚠️ 注意市场波动")
        else:
            report_lines.append("⚠️ 适合激进型投资者")
            report_lines.append("⚠️ 建议控制仓位")
            report_lines.append("⚠️ 注意止损设置")

        return "\n".join(report_lines)


# 使用示例
if __name__ == '__main__':
    # 示例数据
    np.random.seed(42)
    n_days = 252  # 一年交易日

    dates = pd.date_range('2024-01-01', periods=n_days, freq='D')

    # 生成股票价格序列
    returns = np.random.normal(0.0005, 0.02, n_days)  # 日均收益0.05%，波动率2%
    price = 100 * (1 + returns).cumprod()
    price_series = pd.Series(price, index=dates)

    # 收益率序列
    returns_series = price_series.pct_change().dropna()

    # 生成基准序列（模拟市场指数）
    market_returns = np.random.normal(0.0003, 0.015, n_days)
    market_price = 1000 * (1 + market_returns).cumprod()
    market_series = pd.Series(market_price, index=dates)

    # 创建风险评估器
    risk = RiskAssessment()

    # 计算风险指标
    print("计算风险指标...")
    metrics = risk.calculate_risk_metrics(price_series, returns_series,
                                        market_series)

    # 打印关键指标
    print("\n关键风险指标:")
    print(f"年化波动率: {metrics.get('volatility'):.2%}")
    print(f"VaR(95%): {metrics.get('var_95'):.2%}")
    print(f"最大回撤: {abs(metrics.get('max_drawdown', 0)):.2%}")
    print(f"夏普比率: {metrics.get('sharpe_ratio', 0):.2f}")
    print(f"贝塔系数: {metrics.get('beta', 0):.2f}")

    # 生成风险报告
    print("\n" + "="*50)
    report = risk.generate_risk_report('600519', price_series, returns_series,
                                      market_series)
    print(report)