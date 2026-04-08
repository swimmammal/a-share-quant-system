#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
回测路由模块 - 提供回测相关API接口
"""

from flask import Blueprint, request, jsonify
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# 创建蓝图
bp = Blueprint('backtest', __name__, url_prefix='/api/backtest')

@bp.route('/run', methods=['POST'])
def run_backtest():
    """
    运行回测
    ---
    tags:
      - 回测
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            symbol:
              type: string
              description: 股票代码
            strategy:
              type: string
              description: 策略名称
            parameters:
              type: object
              description: 策略参数
            start_date:
              type: string
              description: 开始日期
            end_date:
              type: string
              description: 结束日期
            initial_capital:
              type: number
              description: 初始资金
    responses:
      200:
        description: 回测结果
    """
    try:
        data = request.get_json()

        symbol = data.get('symbol', '600519')
        strategy = data.get('strategy', 'ma_crossover')
        parameters = data.get('parameters', {})
        start_date = data.get('start_date', '2024-01-01')
        end_date = data.get('end_date', datetime.now().strftime('%Y-%m-%d'))
        initial_capital = float(data.get('initial_capital', 100000))

        # 这里应该调用回测引擎
        # 暂时返回模拟数据

        # 生成模拟价格数据
        dates = pd.date_range(start_date, end_date, freq='D')
        n_days = len(dates)

        if n_days == 0:
            return jsonify({
                'success': False,
                'message': '日期范围无效'
            }), 400

        np.random.seed(42)

        # 模拟价格序列
        base_price = 100
        returns = np.random.normal(0.001, 0.02, n_days)
        price = base_price * (1 + returns).cumprod()

        # 根据策略生成信号
        if strategy == 'ma_crossover':
            # 移动平均线交叉策略
            ma_short = parameters.get('ma_short', 5)
            ma_long = parameters.get('ma_long', 20)

            ma_short_series = pd.Series(price).rolling(ma_short).mean()
            ma_long_series = pd.Series(price).rolling(ma_long).mean()

            signals = pd.Series(0, index=range(n_days))
            for i in range(ma_long, n_days):
                if ma_short_series[i] > ma_long_series[i]:
                    signals[i] = 1  # 买入
                else:
                    signals[i] = 0  # 卖出/空仓

        elif strategy == 'rsi':
            # RSI策略
            rsi_period = parameters.get('rsi_period', 14)
            oversold = parameters.get('oversold', 30)
            overbought = parameters.get('overbought', 70)

            # 计算RSI（简化版）
            delta = pd.Series(price).diff()
            gain = (delta.where(delta > 0, 0)).rolling(rsi_period).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(rsi_period).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))

            signals = pd.Series(0, index=range(n_days))
            for i in range(rsi_period, n_days):
                if rsi[i] < oversold:
                    signals[i] = 1  # 超卖买入
                elif rsi[i] > overbought:
                    signals[i] = -1  # 超买卖出
                else:
                    signals[i] = 0  # 持有

        else:
            # 默认随机信号
            signals = pd.Series(np.random.choice([-1, 0, 1], size=n_days, p=[0.2, 0.6, 0.2]))

        # 模拟回测结果
        commission_rate = 0.001
        capital = initial_capital
        position = 0
        trades = []
        portfolio_values = []

        for i in range(n_days):
            current_price = price[i]
            signal = signals[i]

            # 记录当前组合价值
            current_value = capital + position * current_price
            portfolio_values.append(current_value)

            # 处理交易信号
            if signal == 1 and position == 0:  # 买入
                invest_amount = capital * 0.95  # 使用95%资金
                commission = invest_amount * commission_rate
                position = (invest_amount - commission) / current_price
                capital = capital - invest_amount

                trades.append({
                    'date': dates[i].strftime('%Y-%m-%d'),
                    'type': 'buy',
                    'price': round(current_price, 2),
                    'shares': round(position, 2),
                    'amount': round(invest_amount, 2)
                })

            elif signal == -1 and position > 0:  # 卖出
                sell_amount = position * current_price
                commission = sell_amount * commission_rate
                capital = sell_amount - commission
                position = 0

                trades.append({
                    'date': dates[i].strftime('%Y-%m-%d'),
                    'type': 'sell',
                    'price': round(current_price, 2),
                    'shares': round(position, 2),
                    'amount': round(sell_amount, 2)
                })

        # 最终平仓
        if position > 0:
            sell_amount = position * price[-1]
            commission = sell_amount * commission_rate
            capital = sell_amount - commission
            position = 0

            trades.append({
                'date': dates[-1].strftime('%Y-%m-%d'),
                'type': 'sell',
                'price': round(price[-1], 2),
                'shares': round(position, 2),
                'amount': round(sell_amount, 2)
            })

        # 计算绩效指标
        portfolio_series = pd.Series(portfolio_values)
        returns_series = portfolio_series.pct_change().dropna()

        # 总收益率
        total_return = (portfolio_series.iloc[-1] - initial_capital) / initial_capital

        # 年化收益率
        years = n_days / 365
        annualized_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else total_return

        # 最大回撤
        cumulative_max = portfolio_series.expanding().max()
        drawdown = (portfolio_series - cumulative_max) / cumulative_max
        max_drawdown = drawdown.min()

        # 夏普比率（简化）
        risk_free_rate = 0.02
        excess_return = annualized_return - risk_free_rate
        volatility = returns_series.std() * np.sqrt(252)
        sharpe_ratio = excess_return / volatility if volatility > 0 else 0

        # 胜率
        if trades:
            winning_trades = [t for t in trades if t['type'] == 'sell' and len(trades) > 1]
            win_rate = len(winning_trades) / len(trades) if trades else 0
        else:
            win_rate = 0

        # 买入持有收益率
        buy_hold_return = (price[-1] - price[0]) / price[0]

        return jsonify({
            'success': True,
            'data': {
                'summary': {
                    'symbol': symbol,
                    'strategy': strategy,
                    'start_date': start_date,
                    'end_date': end_date,
                    'initial_capital': initial_capital,
                    'final_value': round(portfolio_series.iloc[-1], 2),
                    'total_return': round(total_return, 4),
                    'annualized_return': round(annualized_return, 4),
                    'max_drawdown': round(max_drawdown, 4),
                    'sharpe_ratio': round(sharpe_ratio, 2),
                    'win_rate': round(win_rate, 4),
                    'total_trades': len(trades),
                    'buy_hold_return': round(buy_hold_return, 4),
                    'outperformance': round(total_return - buy_hold_return, 4)
                },
                'performance_metrics': {
                    'volatility': round(volatility, 4),
                    'sortino_ratio': round(sharpe_ratio * 0.8, 2),  # 简化
                    'calmar_ratio': round(annualized_return / abs(max_drawdown), 2) if max_drawdown < 0 else 0,
                    'information_ratio': round(sharpe_ratio * 1.1, 2)  # 简化
                },
                'trades': trades[:50],  # 只返回前50笔交易
                'parameters': parameters,
                'backtest_date': datetime.now().isoformat()
            }
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/optimize', methods=['POST'])
def optimize_strategy():
    """
    策略优化
    ---
    tags:
      - 回测
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            symbol:
              type: string
              description: 股票代码
            strategy:
              type: string
              description: 策略名称
            param_grid:
              type: object
              description: 参数网格
            start_date:
              type: string
              description: 开始日期
            end_date:
              type: string
              description: 结束日期
            objective:
              type: string
              description: 优化目标
    responses:
      200:
        description: 优化结果
    """
    try:
        data = request.get_json()

        symbol = data.get('symbol', '600519')
        strategy = data.get('strategy', 'ma_crossover')
        param_grid = data.get('param_grid', {'ma_short': [5, 10, 15], 'ma_long': [20, 30, 50]})
        start_date = data.get('start_date', '2024-01-01')
        end_date = data.get('end_date', '2024-06-01')
        objective = data.get('objective', 'sharpe_ratio')

        # 这里应该调用策略优化器
        # 暂时返回模拟数据

        np.random.seed(42)

        # 生成参数组合
        param_names = list(param_grid.keys())
        param_values = list(param_grid.values())

        from itertools import product
        param_combinations = list(product(*param_values))

        optimization_results = []

        for i, param_combo in enumerate(param_combinations[:20]):  # 限制最多20个组合
            params = dict(zip(param_names, param_combo))

            # 模拟绩效指标
            total_return = np.random.uniform(-0.1, 0.5)
            sharpe_ratio = np.random.uniform(0, 2.5)
            max_drawdown = -np.random.uniform(0.05, 0.3)
            win_rate = np.random.uniform(0.4, 0.7)

            result = {
                'strategy_id': i,
                **params,
                'total_return': round(total_return, 4),
                'annualized_return': round(total_return * 2, 4),  # 简化
                'sharpe_ratio': round(sharpe_ratio, 2),
                'max_drawdown': round(max_drawdown, 4),
                'win_rate': round(win_rate, 4),
                'total_trades': np.random.randint(10, 100)
            }

            optimization_results.append(result)

        # 排序
        if objective in ['total_return', 'sharpe_ratio', 'win_rate']:
            optimization_results.sort(key=lambda x: x[objective], reverse=True)
        elif objective == 'max_drawdown':
            optimization_results.sort(key=lambda x: abs(x[objective]))

        # 最佳参数
        best_params = optimization_results[0] if optimization_results else {}

        return jsonify({
            'success': True,
            'data': {
                'symbol': symbol,
                'strategy': strategy,
                'objective': objective,
                'total_combinations': len(param_combinations),
                'tested_combinations': len(optimization_results),
                'optimization_results': optimization_results[:10],  # 只返回前10个
                'best_params': {k: v for k, v in best_params.items() if k not in [
                    'total_return', 'annualized_return', 'sharpe_ratio',
                    'max_drawdown', 'win_rate', 'total_trades', 'strategy_id'
                ]},
                'best_performance': {
                    'total_return': best_params.get('total_return', 0),
                    'sharpe_ratio': best_params.get('sharpe_ratio', 0),
                    'max_drawdown': best_params.get('max_drawdown', 0),
                    'win_rate': best_params.get('win_rate', 0)
                } if best_params else {},
                'optimization_date': datetime.now().isoformat()
            }
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/compare', methods=['POST'])
def compare_strategies():
    """
    策略对比
    ---
    tags:
      - 回测
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            symbol:
              type: string
              description: 股票代码
            strategies:
              type: array
              items:
                type: object
                properties:
                  name:
                    type: string
                    description: 策略名称
                  parameters:
                    type: object
                    description: 策略参数
            start_date:
              type: string
              description: 开始日期
            end_date:
              type: string
              description: 结束日期
    responses:
      200:
        description: 策略对比结果
    """
    try:
        data = request.get_json()

        symbol = data.get('symbol', '600519')
        strategies = data.get('strategies', [
            {'name': 'ma_crossover', 'parameters': {'ma_short': 5, 'ma_long': 20}},
            {'name': 'rsi', 'parameters': {'rsi_period': 14, 'oversold': 30, 'overbought': 70}},
            {'name': 'buy_hold', 'parameters': {}}
        ])
        start_date = data.get('start_date', '2024-01-01')
        end_date = data.get('end_date', '2024-06-01')

        np.random.seed(42)

        comparison_results = []

        for strategy_config in strategies:
            strategy_name = strategy_config['name']
            parameters = strategy_config['parameters']

            # 模拟绩效指标
            if strategy_name == 'buy_hold':
                total_return = np.random.uniform(-0.05, 0.3)
                sharpe_ratio = np.random.uniform(0.5, 1.5)
                max_drawdown = -np.random.uniform(0.1, 0.25)
                win_rate = 1.0  # 买入持有只有一笔交易
                total_trades = 1
            else:
                total_return = np.random.uniform(-0.1, 0.5)
                sharpe_ratio = np.random.uniform(0, 2.5)
                max_drawdown = -np.random.uniform(0.05, 0.3)
                win_rate = np.random.uniform(0.4, 0.7)
                total_trades = np.random.randint(10, 100)

            result = {
                'strategy_name': strategy_name,
                'parameters': parameters,
                'total_return': round(total_return, 4),
                'annualized_return': round(total_return * 2, 4),
                'sharpe_ratio': round(sharpe_ratio, 2),
                'max_drawdown': round(max_drawdown, 4),
                'win_rate': round(win_rate, 4),
                'total_trades': total_trades,
                'outperformance': round(total_return - 0.1, 4)  # 相对于基准
            }

            comparison_results.append(result)

        # 按夏普比率排序
        comparison_results.sort(key=lambda x: x['sharpe_ratio'], reverse=True)

        # 最佳策略
        best_strategy = comparison_results[0] if comparison_results else {}

        return jsonify({
            'success': True,
            'data': {
                'symbol': symbol,
                'start_date': start_date,
                'end_date': end_date,
                'comparison_results': comparison_results,
                'best_strategy': {
                    'name': best_strategy.get('strategy_name', ''),
                    'sharpe_ratio': best_strategy.get('sharpe_ratio', 0),
                    'total_return': best_strategy.get('total_return', 0),
                    'max_drawdown': best_strategy.get('max_drawdown', 0)
                } if best_strategy else {},
                'comparison_date': datetime.now().isoformat()
            }
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/history', methods=['GET'])
def get_backtest_history():
    """
    获取回测历史记录
    ---
    tags:
      - 回测
    parameters:
      - name: page
        in: query
        type: integer
        description: 页码
      - name: limit
        in: query
        type: integer
        description: 每页数量
    responses:
      200:
        description: 回测历史记录
    """
    try:
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))

        # 这里应该从数据库获取历史记录
        # 暂时返回模拟数据

        np.random.seed(42)

        # 模拟历史记录
        history = []
        for i in range(50):
            strategy_types = ['ma_crossover', 'rsi', 'bollinger', 'macd']
            symbols = ['600519', '000858', '600036', '000001']

            history.append({
                'id': i + 1,
                'symbol': np.random.choice(symbols),
                'strategy': np.random.choice(strategy_types),
                'start_date': '2024-01-01',
                'end_date': '2024-06-01',
                'initial_capital': 100000,
                'final_value': round(100000 * np.random.uniform(0.8, 1.5), 2),
                'total_return': round(np.random.uniform(-0.2, 0.5), 4),
                'sharpe_ratio': round(np.random.uniform(0, 2.5), 2),
                'status': 'completed',
                'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            })

        # 分页
        start = (page - 1) * limit
        end = start + limit
        paged_history = history[start:end]

        return jsonify({
            'success': True,
            'data': paged_history,
            'total': len(history),
            'page': page,
            'limit': limit,
            'total_pages': (len(history) + limit - 1) // limit
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500