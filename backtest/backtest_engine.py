#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
回测引擎模块 - 简单的回测框架
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings('ignore')

class BacktestEngine:
    """回测引擎"""

    def __init__(self, initial_capital=100000, commission_rate=0.001):
        """
        初始化回测引擎

        Parameters:
        -----------
        initial_capital : float
            初始资金
        commission_rate : float
            佣金率
        """
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.results = {}

    def run_backtest(self, price_data, signals, strategy_name='default'):
        """
        运行回测

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据，必须包含'close'列
        signals : pandas.Series
            交易信号，1:买入，-1:卖出，0:持有
        strategy_name : str
            策略名称

        Returns:
        --------
        dict
            回测结果
        """
        if price_data is None or price_data.empty:
            print("价格数据为空")
            return None

        if 'close' not in price_data.columns:
            print("价格数据必须包含'close'列")
            return None

        if signals is None or signals.empty:
            print("交易信号为空")
            return None

        # 对齐数据
        aligned_data = pd.concat([price_data['close'], signals], axis=1, join='inner')
        aligned_data.columns = ['close', 'signal']

        if aligned_data.empty:
            print("数据对齐后为空")
            return None

        print(f"运行回测: {strategy_name}")
        print(f"数据期间: {aligned_data.index[0]} 到 {aligned_data.index[-1]}")
        print(f"数据条数: {len(aligned_data)}")

        # 初始化变量
        capital = self.initial_capital
        position = 0  # 持仓数量
        trades = []  # 交易记录
        portfolio_values = []  # 组合价值序列
        dates = []  # 日期序列

        # 遍历每个交易日
        for i in range(len(aligned_data)):
            date = aligned_data.index[i]
            price = aligned_data['close'].iloc[i]
            signal = aligned_data['signal'].iloc[i]

            # 记录当前持仓价值
            current_value = capital + position * price
            portfolio_values.append(current_value)
            dates.append(date)

            # 处理交易信号
            if signal == 1 and position == 0:  # 买入信号，空仓时买入
                # 计算可买数量（全部买入）
                available_capital = capital
                commission = available_capital * self.commission_rate
                invest_amount = available_capital - commission

                if invest_amount > 0:
                    position = invest_amount / price
                    capital = 0

                    trades.append({
                        'date': date,
                        'type': 'buy',
                        'price': price,
                        'shares': position,
                        'amount': invest_amount,
                        'commission': commission
                    })

            elif signal == -1 and position > 0:  # 卖出信号，有持仓时卖出
                sell_amount = position * price
                commission = sell_amount * self.commission_rate
                capital = sell_amount - commission
                position = 0

                trades.append({
                    'date': date,
                    'type': 'sell',
                    'price': price,
                    'shares': position,
                    'amount': sell_amount,
                    'commission': commission
                })

        # 最终平仓（如果还有持仓）
        if position > 0 and len(aligned_data) > 0:
            last_date = aligned_data.index[-1]
            last_price = aligned_data['close'].iloc[-1]
            sell_amount = position * last_price
            commission = sell_amount * self.commission_rate
            capital = sell_amount - commission

            trades.append({
                'date': last_date,
                'type': 'sell',
                'price': last_price,
                'shares': position,
                'amount': sell_amount,
                'commission': commission
            })
            position = 0

        # 计算最终结果
        final_value = capital
        total_return = (final_value - self.initial_capital) / self.initial_capital

        # 创建组合价值序列
        portfolio_series = pd.Series(portfolio_values, index=dates)

        # 计算结果
        results = {
            'strategy_name': strategy_name,
            'initial_capital': self.initial_capital,
            'final_value': final_value,
            'total_return': total_return,
            'total_trades': len(trades),
            'trades': trades,
            'portfolio_values': portfolio_series,
            'price_data': aligned_data['close'],
            'signals': aligned_data['signal']
        }

        self.results[strategy_name] = results
        return results

    def run_multi_strategy_backtest(self, price_data, strategy_dict):
        """
        运行多策略回测

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据
        strategy_dict : dict
            策略字典，格式: {strategy_name: signals_series}

        Returns:
        --------
        dict
            多策略回测结果
        """
        multi_results = {}

        for strategy_name, signals in strategy_dict.items():
            result = self.run_backtest(price_data, signals, strategy_name)
            if result:
                multi_results[strategy_name] = result

        return multi_results

    def calculate_buy_hold_return(self, price_data):
        """
        计算买入持有策略的收益

        Parameters:
        -----------
        price_data : pandas.DataFrame
            价格数据

        Returns:
        --------
        float
            买入持有收益率
        """
        if price_data is None or price_data.empty or 'close' not in price_data.columns:
            return 0

        prices = price_data['close']
        if len(prices) < 2:
            return 0

        buy_price = prices.iloc[0]
        sell_price = prices.iloc[-1]

        # 考虑佣金
        buy_amount = self.initial_capital
        buy_commission = buy_amount * self.commission_rate
        effective_buy_amount = buy_amount - buy_commission

        shares = effective_buy_amount / buy_price

        sell_amount = shares * sell_price
        sell_commission = sell_amount * self.commission_rate
        final_value = sell_amount - sell_commission

        total_return = (final_value - self.initial_capital) / self.initial_capital
        return total_return

    def generate_trade_summary(self, results):
        """
        生成交易总结

        Parameters:
        -----------
        results : dict
            回测结果

        Returns:
        --------
        pandas.DataFrame
            交易总结
        """
        if not results or 'trades' not in results:
            return None

        trades = results['trades']
        if not trades:
            return None

        trade_list = []
        for trade in trades:
            trade_list.append({
                'date': trade['date'],
                'type': trade['type'],
                'price': trade['price'],
                'shares': trade['shares'],
                'amount': trade['amount'],
                'commission': trade['commission']
            })

        summary_df = pd.DataFrame(trade_list)

        if not summary_df.empty:
            # 计算累计收益
            summary_df['cumulative_return'] = (summary_df['amount'].cumsum() -
                                             summary_df['commission'].cumsum()) / self.initial_capital

        return summary_df

    def calculate_position_changes(self, results):
        """
        计算持仓变化

        Parameters:
        -----------
        results : dict
            回测结果

        Returns:
        --------
        pandas.DataFrame
            持仓变化
        """
        if not results or 'portfolio_values' not in results:
            return None

        portfolio_values = results['portfolio_values']
        price_data = results.get('price_data', pd.Series())

        if portfolio_values.empty or price_data.empty:
            return None

        # 计算持仓数量
        position_df = pd.DataFrame({
            'portfolio_value': portfolio_values,
            'price': price_data
        })

        # 计算持仓数量（如果价格大于0）
        position_df['position'] = np.where(
            position_df['price'] > 0,
            (position_df['portfolio_value'] - self.initial_capital) / position_df['price'],
            0
        )

        # 计算持仓比例
        position_df['position_pct'] = position_df['portfolio_value'] / self.initial_capital

        return position_df


# 使用示例
if __name__ == '__main__':
    # 示例数据
    np.random.seed(42)
    n_days = 100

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

    # 生成交易信号（简单示例：价格上穿20日均线买入，下穿卖出）
    price_series = price_data['close']
    ma20 = price_series.rolling(20).mean()

    signals = pd.Series(0, index=dates)
    signals[price_series > ma20] = 1
    signals[price_series <= ma20] = 0

    # 创建回测引擎
    engine = BacktestEngine(initial_capital=100000, commission_rate=0.001)

    # 运行回测
    print("运行回测...")
    results = engine.run_backtest(price_data, signals, strategy_name='MA20_Crossover')

    if results:
        print(f"\n回测结果 - {results['strategy_name']}:")
        print(f"初始资金: {results['initial_capital']:,.2f}")
        print(f"最终价值: {results['final_value']:,.2f}")
        print(f"总收益率: {results['total_return']:.2%}")
        print(f"交易次数: {results['total_trades']}")

        # 计算买入持有收益
        bh_return = engine.calculate_buy_hold_return(price_data)
        print(f"买入持有收益率: {bh_return:.2%}")

        # 生成交易总结
        trade_summary = engine.generate_trade_summary(results)
        if trade_summary is not None and not trade_summary.empty:
            print(f"\n交易总结:")
            print(trade_summary)

        # 计算持仓变化
        position_changes = engine.calculate_position_changes(results)
        if position_changes is not None and not position_changes.empty:
            print(f"\n持仓变化 (最后5天):")
            print(position_changes.tail())

    else:
        print("回测失败")