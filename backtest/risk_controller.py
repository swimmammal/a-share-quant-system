#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
风险控制器模块 - 风险控制和仓位管理
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional

class RiskController:
    """风险控制器"""

    def __init__(self, initial_capital: float = 100000):
        """
        初始化风险控制器

        Parameters:
        -----------
        initial_capital : float
            初始资金
        """
        self.initial_capital = initial_capital
        self.max_position_pct = 1.0  # 最大仓位比例
        self.max_single_position_pct = 0.2  # 单只股票最大仓位比例
        self.stop_loss_pct = 0.1  # 止损比例
        self.take_profit_pct = 0.2  # 止盈比例
        self.max_drawdown_limit = 0.2  # 最大回撤限制
        self.risk_per_trade = 0.02  # 单笔交易风险比例

    def calculate_position_size(self, entry_price: float, stop_loss_price: float,
                                risk_per_trade: float = None) -> float:
        """
        计算头寸大小

        Parameters:
        -----------
        entry_price : float
            入场价格
        stop_loss_price : float
            止损价格
        risk_per_trade : float
            单笔交易风险比例，默认使用self.risk_per_trade

        Returns:
        --------
        float
            头寸大小（股票数量）
        """
        if risk_per_trade is None:
            risk_per_trade = self.risk_per_trade

        # 计算每笔交易允许的最大损失
        max_loss_amount = self.initial_capital * risk_per_trade

        # 计算每股风险
        risk_per_share = abs(entry_price - stop_loss_price)

        if risk_per_share <= 0:
            return 0

        # 计算头寸大小
        position_size = max_loss_amount / risk_per_share

        # 应用最大仓位限制
        max_position_value = self.initial_capital * self.max_single_position_pct
        max_position_by_value = max_position_value / entry_price

        position_size = min(position_size, max_position_by_value)

        return int(position_size)  # 返回整数股数

    def apply_stop_loss(self, current_price: float, entry_price: float,
                        position: float) -> Dict[str, Any]:
        """
        应用止损规则

        Parameters:
        -----------
        current_price : float
            当前价格
        entry_price : float
            入场价格
        position : float
            持仓数量

        Returns:
        --------
        dict
            止损检查结果
        """
        result = {
            'should_stop': False,
            'stop_type': None,
            'stop_price': 0,
            'loss_pct': 0
        }

        if position == 0:
            return result

        # 计算盈亏比例
        if position > 0:  # 多头仓位
            pnl_pct = (current_price - entry_price) / entry_price
            stop_loss_price = entry_price * (1 - self.stop_loss_pct)
            take_profit_price = entry_price * (1 + self.take_profit_pct)
        else:  # 空头仓位（暂不支持）
            pnl_pct = (entry_price - current_price) / entry_price
            stop_loss_price = entry_price * (1 + self.stop_loss_pct)
            take_profit_price = entry_price * (1 - self.take_profit_pct)

        result['loss_pct'] = pnl_pct

        # 检查止损
        if position > 0 and current_price <= stop_loss_price:
            result['should_stop'] = True
            result['stop_type'] = 'stop_loss'
            result['stop_price'] = stop_loss_price
        elif position > 0 and current_price >= take_profit_price:
            result['should_stop'] = True
            result['stop_type'] = 'take_profit'
            result['stop_price'] = take_profit_price
        elif position < 0 and current_price >= stop_loss_price:
            result['should_stop'] = True
            result['stop_type'] = 'stop_loss'
            result['stop_price'] = stop_loss_price
        elif position < 0 and current_price <= take_profit_price:
            result['should_stop'] = True
            result['stop_type'] = 'take_profit'
            result['stop_price'] = take_profit_price

        return result

    def apply_trailing_stop(self, current_price: float, highest_price: float,
                           trail_percent: float = 0.1) -> Dict[str, Any]:
        """
        应用移动止损

        Parameters:
        -----------
        current_price : float
            当前价格
        highest_price : float
            历史最高价格
        trail_percent : float
            移动止损百分比

        Returns:
        --------
        dict
            移动止损检查结果
        """
        result = {
            'should_stop': False,
            'stop_price': highest_price * (1 - trail_percent),
            'current_price': current_price,
            'trail_distance': 0
        }

        # 计算移动止损价格
        trailing_stop_price = highest_price * (1 - trail_percent)

        # 检查是否触发移动止损
        if current_price <= trailing_stop_price:
            result['should_stop'] = True

        # 计算距离移动止损的距离
        if current_price > 0:
            result['trail_distance'] = (current_price - trailing_stop_price) / current_price

        return result

    def check_portfolio_risk(self, portfolio_value: float,
                            peak_portfolio_value: float) -> Dict[str, Any]:
        """
        检查组合风险

        Parameters:
        -----------
        portfolio_value : float
            当前组合价值
        peak_portfolio_value : float
            历史最高组合价值

        Returns:
        --------
        dict
            组合风险检查结果
        """
        result = {
            'should_reduce_risk': False,
            'drawdown_pct': 0,
            'max_drawdown_exceeded': False,
            'suggested_action': None
        }

        # 计算回撤
        if peak_portfolio_value > 0:
            drawdown = (portfolio_value - peak_portfolio_value) / peak_portfolio_value
            result['drawdown_pct'] = drawdown

            # 检查是否超过最大回撤限制
            if abs(drawdown) > self.max_drawdown_limit:
                result['should_reduce_risk'] = True
                result['max_drawdown_exceeded'] = True
                result['suggested_action'] = 'reduce_position'

        return result

    def calculate_var_position_adjustment(self, portfolio_returns: pd.Series,
                                         confidence_level: float = 0.95,
                                         current_position: float = 1.0) -> float:
        """
        基于VaR计算仓位调整

        Parameters:
        -----------
        portfolio_returns : pandas.Series
            组合收益率序列
        confidence_level : float
            置信水平
        current_position : float
            当前仓位比例

        Returns:
        --------
        float
            建议的仓位比例
        """
        if portfolio_returns.empty:
            return current_position

        # 计算VaR
        var = np.percentile(portfolio_returns, (1 - confidence_level) * 100)

        # 基于VaR调整仓位
        # 如果VaR（负值）绝对值较大，减小仓位
        risk_multiplier = abs(var) / 0.1  # 以10%作为基准风险

        # 调整仓位：风险越高，仓位越低
        adjusted_position = current_position / max(risk_multiplier, 1.0)

        # 确保仓位在合理范围内
        adjusted_position = max(min(adjusted_position, 1.0), 0)

        return adjusted_position

    def apply_dynamic_position_sizing(self, market_volatility: float,
                                     signal_strength: float,
                                     base_position: float = 0.5) -> float:
        """
        应用动态仓位管理

        Parameters:
        -----------
        market_volatility : float
            市场波动率
        signal_strength : float
            信号强度（0-1）
        base_position : float
            基础仓位比例

        Returns:
        --------
        float
            动态调整后的仓位比例
        """
        # 基于波动率调整
        if market_volatility > 0.2:  # 高波动率
            vol_adjustment = 0.5
        elif market_volatility > 0.1:  # 中等波动率
            vol_adjustment = 0.8
        else:  # 低波动率
            vol_adjustment = 1.0

        # 基于信号强度调整
        signal_adjustment = signal_strength

        # 计算动态仓位
        dynamic_position = base_position * vol_adjustment * signal_adjustment

        # 应用仓位限制
        dynamic_position = min(dynamic_position, self.max_position_pct)

        return dynamic_position

    def generate_risk_report(self, portfolio_values: pd.Series,
                            trades: List[Dict], current_positions: Dict[str, float]) -> str:
        """
        生成风险报告

        Parameters:
        -----------
        portfolio_values : pandas.Series
            组合价值序列
        trades : list
            交易记录
        current_positions : dict
            当前持仓，格式: {symbol: position}

        Returns:
        --------
        str
            风险报告
        """
        report_lines = []
        report_lines.append("风险控制报告")
        report_lines.append("=" * 50)

        # 组合风险分析
        report_lines.append("\n1. 组合风险分析:")
        report_lines.append("-" * 30)

        if not portfolio_values.empty:
            # 计算回撤
            peak_value = portfolio_values.expanding().max()
            drawdown = (portfolio_values - peak_value) / peak_value
            max_drawdown = drawdown.min()

            report_lines.append(f"当前组合价值: {portfolio_values.iloc[-1]:.2f}")
            report_lines.append(f"最大回撤: {abs(max_drawdown):.2%}")
            report_lines.append(f"最大回撤限制: {self.max_drawdown_limit:.2%}")

            if abs(max_drawdown) > self.max_drawdown_limit:
                report_lines.append("⚠️ 警告: 超过最大回撤限制")

        # 持仓风险分析
        report_lines.append("\n2. 持仓风险分析:")
        report_lines.append("-" * 30)

        if current_positions:
            total_position_value = 0
            for symbol, position in current_positions.items():
                position_pct = abs(position) / self.initial_capital
                report_lines.append(f"{symbol}: 仓位 {position_pct:.2%}")

                if position_pct > self.max_single_position_pct:
                    report_lines.append(f"  ⚠️ 超过单只股票最大仓位限制")

                total_position_value += abs(position)

            total_position_pct = total_position_value / self.initial_capacity
            report_lines.append(f"\n总仓位: {total_position_pct:.2%}")
            report_lines.append(f"最大仓位限制: {self.max_position_pct:.2%}")

            if total_position_pct > self.max_position_pct:
                report_lines.append("⚠️ 警告: 超过总仓位限制")
        else:
            report_lines.append("无持仓")

        # 交易风险分析
        report_lines.append("\n3. 交易风险分析:")
        report_lines.append("-" * 30)

        if trades:
            winning_trades = [t for t in trades if t.get('pnl', 0) > 0]
            losing_trades = [t for t in trades if t.get('pnl', 0) <= 0]

            report_lines.append(f"总交易次数: {len(trades)}")
            report_lines.append(f"盈利交易: {len(winning_trades)}")
            report_lines.append(f"亏损交易: {len(losing_trades)}")

            if trades:
                win_rate = len(winning_trades) / len(trades)
                report_lines.append(f"胜率: {win_rate:.2%}")

                # 平均盈亏比
                if winning_trades:
                    avg_win = np.mean([t.get('pnl', 0) for t in winning_trades])
                else:
                    avg_win = 0

                if losing_trades:
                    avg_loss = np.mean([abs(t.get('pnl', 0)) for t in losing_trades])
                else:
                    avg_loss = 0

                if avg_loss > 0:
                    profit_loss_ratio = avg_win / avg_loss
                    report_lines.append(f"平均盈亏比: {profit_loss_ratio:.2f}")
        else:
            report_lines.append("无交易记录")

        # 风险控制建议
        report_lines.append("\n4. 风险控制建议:")
        report_lines.append("-" * 30)

        # 基于当前情况给出建议
        if not portfolio_values.empty:
            current_value = portfolio_values.iloc[-1]
            initial_value = portfolio_values.iloc[0] if not portfolio_values.empty else self.initial_capital

            if current_value < initial_value * 0.9:
                report_lines.append("⚠️ 建议: 当前亏损超过10%，建议暂停交易")
                report_lines.append("⚠️ 建议: 重新评估策略有效性")
            elif current_value > initial_value * 1.2:
                report_lines.append("✓ 建议: 当前盈利良好，可适当增加仓位")
            else:
                report_lines.append("✓ 建议: 当前表现正常，继续执行策略")

            # 基于波动率的建议
            if len(portfolio_values) > 20:
                returns = portfolio_values.pct_change().dropna()
                volatility = returns.std() * np.sqrt(252)

                if volatility > 0.25:
                    report_lines.append("⚠️ 建议: 市场波动率较高，建议减小仓位")
                elif volatility < 0.1:
                    report_lines.append("✓ 建议: 市场波动率较低，可适当增加仓位")

        return "\n".join(report_lines)

    def set_risk_parameters(self, max_position_pct: float = None,
                           max_single_position_pct: float = None,
                           stop_loss_pct: float = None,
                           take_profit_pct: float = None,
                           max_drawdown_limit: float = None,
                           risk_per_trade: float = None):
        """
        设置风险参数

        Parameters:
        -----------
        max_position_pct : float
            最大仓位比例
        max_single_position_pct : float
            单只股票最大仓位比例
        stop_loss_pct : float
            止损比例
        take_profit_pct : float
            止盈比例
        max_drawdown_limit : float
            最大回撤限制
        risk_per_trade : float
            单笔交易风险比例
        """
        if max_position_pct is not None:
            self.max_position_pct = max_position_pct
        if max_single_position_pct is not None:
            self.max_single_position_pct = max_single_position_pct
        if stop_loss_pct is not None:
            self.stop_loss_pct = stop_loss_pct
        if take_profit_pct is not None:
            self.take_profit_pct = take_profit_pct
        if max_drawdown_limit is not None:
            self.max_drawdown_limit = max_drawdown_limit
        if risk_per_trade is not None:
            self.risk_per_trade = risk_per_trade


# 使用示例
if __name__ == '__main__':
    # 创建风险控制器
    risk_controller = RiskController(initial_capital=100000)

    # 示例1: 计算头寸大小
    print("示例1: 计算头寸大小")
    entry_price = 100
    stop_loss_price = 90
    position_size = risk_controller.calculate_position_size(entry_price, stop_loss_price)
    print(f"入场价格: {entry_price}, 止损价格: {stop_loss_price}")
    print(f"建议头寸大小: {position_size} 股")
    print(f"头寸价值: {position_size * entry_price:,.2f}")

    # 示例2: 应用止损规则
    print("\n示例2: 应用止损规则")
    current_price = 85
    entry_price = 100
    position = 100
    stop_result = risk_controller.apply_stop_loss(current_price, entry_price, position)
    print(f"当前价格: {current_price}, 入场价格: {entry_price}")
    print(f"止损检查结果: {stop_result}")

    # 示例3: 检查组合风险
    print("\n示例3: 检查组合风险")
    portfolio_value = 90000
    peak_portfolio_value = 110000
    portfolio_risk = risk_controller.check_portfolio_risk(portfolio_value, peak_portfolio_value)
    print(f"当前组合价值: {portfolio_value}, 历史最高: {peak_portfolio_value}")
    print(f"组合风险检查: {portfolio_risk}")

    # 示例4: 动态仓位管理
    print("\n示例4: 动态仓位管理")
    market_volatility = 0.15
    signal_strength = 0.8
    dynamic_position = risk_controller.apply_dynamic_position_sizing(
        market_volatility, signal_strength, base_position=0.5)
    print(f"市场波动率: {market_volatility:.2%}")
    print(f"信号强度: {signal_strength}")
    print(f"建议仓位比例: {dynamic_position:.2%}")

    # 示例5: 生成风险报告
    print("\n示例5: 生成风险报告")
    dates = pd.date_range('2024-01-01', periods=50, freq='D')
    portfolio_values = pd.Series(np.random.normal(100000, 5000, 50), index=dates)

    trades = [
        {'symbol': '600519', 'type': 'buy', 'price': 100, 'shares': 100, 'pnl': 500},
        {'symbol': '000001', 'type': 'sell', 'price': 50, 'shares': 200, 'pnl': -200}
    ]

    current_positions = {'600519': 1000, '000001': 500}

    risk_report = risk_controller.generate_risk_report(portfolio_values, trades, current_positions)
    print(risk_report)