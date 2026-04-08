#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
选股策略模块 - 实现各种选股策略
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Any

class StockScreening:
    """股票筛选器"""

    def __init__(self):
        """初始化股票筛选器"""
        pass

    def screen_by_technical_indicators(self, stock_data_dict: Dict[str, pd.DataFrame],
                                     min_volume: float = 1000000) -> Dict[str, pd.DataFrame]:
        """
        基于技术指标筛选股票

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典，格式: {symbol: df_with_indicators}
        min_volume : float
            最小成交量阈值

        Returns:
        --------
        dict
            筛选结果，格式: {symbol: df}
        """
        results = {}

        for symbol, df in stock_data_dict.items():
            if df is None or df.empty:
                continue

            # 应用筛选条件
            df_screened = self._apply_technical_filters(df, min_volume)

            if not df_screened.empty:
                results[symbol] = df_screened

        return results

    def _apply_technical_filters(self, df: pd.DataFrame, min_volume: float) -> pd.DataFrame:
        """应用技术指标筛选条件"""
        df_filtered = df.copy()

        # 创建筛选条件标记
        conditions = []

        # 1. 成交量条件
        if 'volume' in df_filtered.columns:
            volume_condition = df_filtered['volume'] >= min_volume
            conditions.append(volume_condition)

        # 2. 价格趋势条件
        if 'ma5' in df_filtered.columns and 'ma20' in df_filtered.columns:
            # 价格在20日均线之上
            price_above_ma20 = df_filtered['close'] > df_filtered['ma20']
            conditions.append(price_above_ma20)

            # 5日线在20日线之上
            ma5_above_ma20 = df_filtered['ma5'] > df_filtered['ma20']
            conditions.append(ma5_above_ma20)

        # 3. RSI条件
        if 'rsi' in df_filtered.columns:
            # RSI在合理区间 (30-70)
            rsi_condition = (df_filtered['rsi'] > 30) & (df_filtered['rsi'] < 70)
            conditions.append(rsi_condition)

        # 4. MACD条件
        if 'macd' in df_filtered.columns and 'macd_signal' in df_filtered.columns:
            # MACD在零轴之上
            macd_above_zero = df_filtered['macd'] > 0
            conditions.append(macd_above_zero)

            # MACD在信号线之上
            macd_above_signal = df_filtered['macd'] > df_filtered['macd_signal']
            conditions.append(macd_above_signal)

        # 5. 布林带条件
        if 'boll_position' in df_filtered.columns:
            # 价格在布林带中轨之上
            boll_condition = df_filtered['boll_position'] > 0.5
            conditions.append(boll_condition)

        # 应用所有条件
        if conditions:
            # 所有条件必须同时满足
            combined_condition = pd.Series(True, index=df_filtered.index)
            for condition in conditions:
                combined_condition = combined_condition & condition

            df_filtered = df_filtered[combined_condition]

        return df_filtered

    def screen_by_momentum(self, stock_data_dict: Dict[str, pd.DataFrame],
                          lookback_days: int = 20,
                          min_return: float = 0.1) -> Dict[str, float]:
        """
        基于动量筛选股票

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典
        lookback_days : int
            回溯天数
        min_return : float
            最小收益率阈值

        Returns:
        --------
        dict
            动量筛选结果，格式: {symbol: momentum_score}
        """
        momentum_scores = {}

        for symbol, df in stock_data_dict.items():
            if df is None or df.empty:
                continue

            # 计算动量得分
            score = self._calculate_momentum_score(df, lookback_days)

            if score >= min_return:
                momentum_scores[symbol] = score

        # 按动量得分排序
        sorted_scores = dict(sorted(momentum_scores.items(),
                                   key=lambda x: x[1], reverse=True))

        return sorted_scores

    def _calculate_momentum_score(self, df: pd.DataFrame, lookback_days: int) -> float:
        """计算动量得分"""
        if 'close' not in df.columns or len(df) < lookback_days:
            return 0

        # 计算过去N天的收益率
        if len(df) >= lookback_days:
            start_price = df['close'].iloc[-lookback_days]
            end_price = df['close'].iloc[-1]
            momentum = (end_price - start_price) / start_price
        else:
            momentum = 0

        return momentum

    def screen_by_mean_reversion(self, stock_data_dict: Dict[str, pd.DataFrame],
                                lookback_days: int = 20,
                                threshold: float = 2.0) -> Dict[str, float]:
        """
        基于均值回归筛选股票

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典
        lookback_days : int
            回溯天数
        threshold : float
            标准差阈值

        Returns:
        --------
        dict
            均值回归筛选结果，格式: {symbol: z_score}
        """
        z_scores = {}

        for symbol, df in stock_data_dict.items():
            if df is None or df.empty or len(df) < lookback_days:
                continue

            # 计算Z分数
            z_score = self._calculate_z_score(df, lookback_days)

            # 筛选Z分数绝对值超过阈值的股票
            if abs(z_score) >= threshold:
                z_scores[symbol] = z_score

        return z_scores

    def _calculate_z_score(self, df: pd.DataFrame, lookback_days: int) -> float:
        """计算Z分数"""
        if 'close' not in df.columns or len(df) < lookback_days:
            return 0

        # 计算最近N天的价格
        recent_prices = df['close'].iloc[-lookback_days:]

        # 计算Z分数
        mean_price = recent_prices.mean()
        std_price = recent_prices.std()

        if std_price > 0:
            z_score = (recent_prices.iloc[-1] - mean_price) / std_price
        else:
            z_score = 0

        return z_score

    def screen_by_volume(self, stock_data_dict: Dict[str, pd.DataFrame],
                        lookback_days: int = 5,
                        volume_multiplier: float = 1.5) -> Dict[str, float]:
        """
        基于成交量筛选股票

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典
        lookback_days : int
            回溯天数
        volume_multiplier : float
            成交量倍数阈值

        Returns:
        --------
        dict
            成交量筛选结果，格式: {symbol: volume_ratio}
        """
        volume_ratios = {}

        for symbol, df in stock_data_dict.items():
            if df is None or df.empty or 'volume' not in df.columns:
                continue

            # 计算成交量比率
            ratio = self._calculate_volume_ratio(df, lookback_days)

            if ratio >= volume_multiplier:
                volume_ratios[symbol] = ratio

        return volume_ratios

    def _calculate_volume_ratio(self, df: pd.DataFrame, lookback_days: int) -> float:
        """计算成交量比率"""
        if len(df) < lookback_days + 1:
            return 0

        # 计算平均成交量
        avg_volume = df['volume'].iloc[-(lookback_days + 1):-1].mean()

        # 计算最新成交量与平均值的比率
        if avg_volume > 0:
            latest_volume = df['volume'].iloc[-1]
            ratio = latest_volume / avg_volume
        else:
            ratio = 0

        return ratio

    def screen_by_composite_strategy(self, stock_data_dict: Dict[str, pd.DataFrame],
                                    weights: Dict[str, float] = None) -> pd.DataFrame:
        """
        基于复合策略筛选股票

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典
        weights : dict
            各策略权重，默认: {'momentum': 0.3, 'mean_reversion': 0.3,
                           'volume': 0.2, 'technical': 0.2}

        Returns:
        --------
        pandas.DataFrame
            综合筛选结果
        """
        if weights is None:
            weights = {
                'momentum': 0.3,
                'mean_reversion': 0.3,
                'volume': 0.2,
                'technical': 0.2
            }

        # 应用各个筛选策略
        momentum_scores = self.screen_by_momentum(stock_data_dict)
        mean_reversion_scores = self.screen_by_mean_reversion(stock_data_dict)
        volume_scores = self.screen_by_volume(stock_data_dict)
        technical_results = self.screen_by_technical_indicators(stock_data_dict)

        # 收集所有股票代码
        all_symbols = set(list(momentum_scores.keys()) +
                         list(mean_reversion_scores.keys()) +
                         list(volume_scores.keys()) +
                         list(technical_results.keys()))

        # 计算综合得分
        composite_scores = []

        for symbol in all_symbols:
            score = 0

            # 动量得分
            momentum = momentum_scores.get(symbol, 0)
            score += momentum * weights['momentum']

            # 均值回归得分（取绝对值，因为方向不重要）
            mean_rev = abs(mean_reversion_scores.get(symbol, 0))
            score += mean_rev * weights['mean_reversion']

            # 成交量得分
            volume = volume_scores.get(symbol, 0)
            score += volume * weights['volume']

            # 技术指标得分（如果有技术筛选结果，加1分）
            if symbol in technical_results:
                score += 1 * weights['technical']

            composite_scores.append({
                'symbol': symbol,
                'composite_score': score,
                'momentum_score': momentum,
                'mean_reversion_score': mean_reversion_scores.get(symbol, 0),
                'volume_score': volume,
                'technical_pass': symbol in technical_results
            })

        # 创建结果DataFrame
        results_df = pd.DataFrame(composite_scores)

        if not results_df.empty:
            # 按综合得分排序
            results_df = results_df.sort_values('composite_score', ascending=False)
            results_df['rank'] = range(1, len(results_df) + 1)

        return results_df

    def generate_trading_signals(self, stock_data_dict: Dict[str, pd.DataFrame],
                                strategy: str = 'composite') -> Dict[str, Dict[str, Any]]:
        """
        生成交易信号

        Parameters:
        -----------
        stock_data_dict : dict
            股票数据字典
        strategy : str
            策略类型: 'momentum', 'mean_reversion', 'volume', 'technical', 'composite'

        Returns:
        --------
        dict
            交易信号，格式: {symbol: {'signal': 1/-1/0, 'strength': float, 'reason': str}}
        """
        signals = {}

        if strategy == 'momentum':
            momentum_scores = self.screen_by_momentum(stock_data_dict)
            for symbol, score in momentum_scores.items():
                signals[symbol] = {
                    'signal': 1 if score > 0 else 0,
                    'strength': abs(score),
                    'reason': f'动量得分: {score:.2%}'
                }

        elif strategy == 'mean_reversion':
            z_scores = self.screen_by_mean_reversion(stock_data_dict)
            for symbol, z_score in z_scores.items():
                signals[symbol] = {
                    'signal': -1 if z_score > 0 else 1,  # 负Z分数买入，正Z分数卖出
                    'strength': abs(z_score),
                    'reason': f'Z分数: {z_score:.2f}'
                }

        elif strategy == 'volume':
            volume_ratios = self.screen_by_volume(stock_data_dict)
            for symbol, ratio in volume_ratios.items():
                signals[symbol] = {
                    'signal': 1,  # 成交量放大视为买入信号
                    'strength': ratio,
                    'reason': f'成交量比率: {ratio:.2f}'
                }

        elif strategy == 'technical':
            technical_results = self.screen_by_technical_indicators(stock_data_dict)
            for symbol in technical_results.keys():
                signals[symbol] = {
                    'signal': 1,
                    'strength': 1.0,
                    'reason': '通过技术指标筛选'
                }

        elif strategy == 'composite':
            composite_results = self.screen_by_composite_strategy(stock_data_dict)
            for _, row in composite_results.iterrows():
                signals[row['symbol']] = {
                    'signal': 1,
                    'strength': row['composite_score'],
                    'reason': f'综合得分: {row["composite_score"]:.2f}'
                }

        return signals


# 使用示例
if __name__ == '__main__':
    # 示例数据
    np.random.seed(42)
    symbols = ['600519', '000001', '000002']

    stock_data = {}
    for symbol in symbols:
        dates = pd.date_range('2024-01-01', periods=50, freq='D')
        df = pd.DataFrame({
            'open': np.random.normal(100, 10, 50),
            'high': np.random.normal(105, 10, 50),
            'low': np.random.normal(95, 10, 50),
            'close': np.random.normal(102, 10, 50),
            'volume': np.random.randint(1000000, 10000000, 50)
        }, index=dates)

        # 添加一些技术指标（简化）
        df['ma5'] = df['close'].rolling(5).mean()
        df['ma20'] = df['close'].rolling(20).mean()
        df['rsi'] = np.random.uniform(30, 70, 50)
        df['macd'] = np.random.normal(0, 1, 50)
        df['macd_signal'] = np.random.normal(0, 1, 50)
        df['boll_position'] = np.random.uniform(0.3, 0.7, 50)

        stock_data[symbol] = df

    # 创建筛选器
    screener = StockScreening()

    # 测试技术指标筛选
    print("技术指标筛选结果:")
    tech_results = screener.screen_by_technical_indicators(stock_data)
    print(f"通过筛选的股票数量: {len(tech_results)}")

    # 测试动量筛选
    print("\n动量筛选结果:")
    momentum_results = screener.screen_by_momentum(stock_data, lookback_days=20)
    for symbol, score in list(momentum_results.items())[:5]:
        print(f"  {symbol}: {score:.2%}")

    # 测试均值回归筛选
    print("\n均值回归筛选结果:")
    mean_reversion_results = screener.screen_by_mean_reversion(stock_data)
    for symbol, z_score in list(mean_reversion_results.items())[:5]:
        print(f"  {symbol}: Z分数={z_score:.2f}")

    # 测试复合策略筛选
    print("\n复合策略筛选结果:")
    composite_results = screener.screen_by_composite_strategy(stock_data)
    print(composite_results.head())

    # 测试交易信号生成
    print("\n交易信号生成:")
    signals = screener.generate_trading_signals(stock_data, strategy='composite')
    for symbol, signal_info in list(signals.items())[:3]:
        print(f"  {symbol}: 信号={signal_info['signal']}, 强度={signal_info['strength']:.2f}")