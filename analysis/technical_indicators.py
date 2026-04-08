#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
技术指标计算模块 - 使用pandas-ta计算各种技术指标
"""

import pandas as pd
import pandas_ta as ta

class TechnicalIndicators:
    """技术指标计算器"""

    def __init__(self):
        """初始化技术指标计算器"""
        pass

    def calculate_all_indicators(self, df):
        """
        计算所有常用技术指标

        Parameters:
        -----------
        df : pandas.DataFrame
            股票数据，需要包含以下列:
            - open: 开盘价
            - high: 最高价
            - low: 最低价
            - close: 收盘价
            - volume: 成交量（可选）

        Returns:
        --------
        pandas.DataFrame
            包含所有技术指标的数据
        """
        if df is None or df.empty:
            return df

        df_result = df.copy()

        # 确保有足够的数椐进行计算
        if len(df_result) < 20:
            print(f"数据量不足: {len(df_result)} 条，最少需要 20 条")
            return df_result

        # 1. 移动平均线
        df_result = self._calculate_moving_averages(df_result)

        # 2. 振荡指标
        df_result = self._calculate_oscillators(df_result)

        # 3. 布林带
        df_result = self._calculate_bollinger_bands(df_result)

        # 4. 成交量指标
        if 'volume' in df_result.columns:
            df_result = self._calculate_volume_indicators(df_result)

        # 5. 趋势指标
        df_result = self._calculate_trend_indicators(df_result)

        return df_result

    def _calculate_moving_averages(self, df):
        """计算移动平均线"""
        df_ma = df.copy()

        # 简单移动平均线
        df_ma['ma5'] = ta.sma(df_ma['close'], length=5)
        df_ma['ma10'] = ta.sma(df_ma['close'], length=10)
        df_ma['ma20'] = ta.sma(df_ma['close'], length=20)
        df_ma['ma30'] = ta.sma(df_ma['close'], length=30)
        df_ma['ma60'] = ta.sma(df_ma['close'], length=60)

        # 指数移动平均线
        df_ma['ema12'] = ta.ema(df_ma['close'], length=12)
        df_ma['ema26'] = ta.ema(df_ma['close'], length=26)

        # 加权移动平均线
        df_ma['wma20'] = ta.wma(df_ma['close'], length=20)

        # 计算均线交叉信号
        df_ma['ma5_ma20_cross'] = self._calculate_cross_signal(df_ma['ma5'], df_ma['ma20'])
        df_ma['ma10_ma30_cross'] = self._calculate_cross_signal(df_ma['ma10'], df_ma['ma30'])

        return df_ma

    def _calculate_oscillators(self, df):
        """计算振荡指标"""
        df_osc = df.copy()

        # RSI (相对强弱指数)
        df_osc['rsi'] = ta.rsi(df_osc['close'], length=14)

        # MACD (移动平均收敛发散)
        macd = ta.macd(df_osc['close'], fast=12, slow=26, signal=9)
        if macd is not None:
            df_osc['macd'] = macd['MACD_12_26_9']
            df_osc['macd_signal'] = macd['MACDs_12_26_9']
            df_osc['macd_hist'] = macd['MACDh_12_26_9']

        # 随机振荡指标
        stoch = ta.stoch(df_osc['high'], df_osc['low'], df_osc['close'], k=14, d=3)
        if stoch is not None:
            df_osc['stoch_k'] = stoch['STOCHk_14_3_3']
            df_osc['stoch_d'] = stoch['STOCHd_14_3_3']

        # CCI (商品通道指数)
        df_osc['cci'] = ta.cci(df_osc['high'], df_osc['low'], df_osc['close'], length=20)

        # Williams %R
        df_osc['willr'] = ta.willr(df_osc['high'], df_osc['low'], df_osc['close'], length=14)

        # 动量指标
        df_osc['momentum'] = ta.mom(df_osc['close'], length=10)

        # 变化率
        df_osc['roc'] = ta.roc(df_osc['close'], length=10)

        return df_osc

    def _calculate_bollinger_bands(self, df):
        """计算布林带"""
        df_bb = df.copy()

        # 布林带
        bb = ta.bbands(df_bb['close'], length=20, std=2)
        if bb is not None:
            df_bb['boll_upper'] = bb['BBU_20_2.0']
            df_bb['boll_middle'] = bb['BBM_20_2.0']
            df_bb['boll_lower'] = bb['BBL_20_2.0']

            # 布林带宽度
            df_bb['boll_width'] = df_bb['boll_upper'] - df_bb['boll_lower']

            # 布林带位置
            df_bb['boll_position'] = (df_bb['close'] - df_bb['boll_lower']) / \
                                     (df_bb['boll_upper'] - df_bb['boll_lower'])

        return df_bb

    def _calculate_volume_indicators(self, df):
        """计算成交量指标"""
        df_volume = df.copy()

        # 成交量移动平均
        df_volume['volume_ma5'] = ta.sma(df_volume['volume'], length=5)
        df_volume['volume_ma10'] = ta.sma(df_volume['volume'], length=10)

        # 成交量比率
        df_volume['volume_ratio'] = df_volume['volume'] / df_volume['volume_ma10']

        # OBV (能量潮)
        df_volume['obv'] = ta.obv(df_volume['close'], df_volume['volume'])

        # MFI (资金流量指数)
        df_volume['mfi'] = ta.mfi(df_volume['high'], df_volume['low'],
                                   df_volume['close'], df_volume['volume'], length=14)

        # 成交量加权平均价
        df_volume['vwap'] = ta.vwap(df_volume['high'], df_volume['low'],
                                     df_volume['close'], df_volume['volume'])

        return df_volume

    def _calculate_trend_indicators(self, df):
        """计算趋势指标"""
        df_trend = df.copy()

        # ADX (平均趋向指数)
        adx = ta.adx(df_trend['high'], df_trend['low'], df_trend['close'], length=14)
        if adx is not None:
            df_trend['adx'] = adx['ADX_14']
            df_trend['di_plus'] = adx['DMP_14']
            df_trend['di_minus'] = adx['DMN_14']

        # ATR (平均真实波幅)
        df_trend['atr'] = ta.atr(df_trend['high'], df_trend['low'], df_trend['close'], length=14)

        # 抛物线转向指标
        df_trend['sar'] = ta.sar(df_trend['high'], df_trend['low'], acceleration=0.02, maximum=0.2)

        # 价格通道
        df_trend['donchian_upper'] = ta.donchian(df_trend['high'], length=20)['DCU_20_20']
        df_trend['donchian_lower'] = ta.donchian(df_trend['low'], length=20)['DCL_20_20']
        df_trend['donchian_middle'] = (df_trend['donchian_upper'] + df_trend['donchian_lower']) / 2

        return df_trend

    def _calculate_cross_signal(self, series1, series2):
        """
        计算两条线的交叉信号

        Parameters:
        -----------
        series1 : pandas.Series
            第一条线
        series2 : pandas.Series
            第二条线

        Returns:
        --------
        pandas.Series
            交叉信号:
            - 1: 金叉 (series1上穿series2)
            - -1: 死叉 (series1下穿series2)
            - 0: 无交叉
        """
        if series1 is None or series2 is None:
            return pd.Series([0] * len(series1) if series1 is not None else [])

        # 计算交叉信号
        cross_signal = pd.Series(0, index=series1.index)

        # 金叉: series1上穿series2
        golden_cross = (series1.shift(1) <= series2.shift(1)) & (series1 > series2)
        cross_signal[golden_cross] = 1

        # 死叉: series1下穿series2
        death_cross = (series1.shift(1) >= series2.shift(1)) & (series1 < series2)
        cross_signal[death_cross] = -1

        return cross_signal

    def generate_signals(self, df):
        """
        基于技术指标生成交易信号

        Parameters:
        -----------
        df : pandas.DataFrame
            包含技术指标的数据

        Returns:
        --------
        pandas.DataFrame
            包含信号的数据
        """
        if df is None or df.empty:
            return df

        df_signal = df.copy()
        signals = []

        # 初始化信号列
        df_signal['signal'] = 0  # 0: 无信号, 1: 买入, -1: 卖出
        df_signal['signal_strength'] = 0

        # 1. 移动平均线交叉信号
        if 'ma5_ma20_cross' in df_signal.columns:
            ma_signal = df_signal['ma5_ma20_cross']
            signals.append(('ma_cross', ma_signal))

        # 2. MACD信号
        if 'macd' in df_signal.columns and 'macd_signal' in df_signal.columns:
            macd_signal = self._calculate_cross_signal(df_signal['macd'], df_signal['macd_signal'])
            signals.append(('macd', macd_signal))

        # 3. RSI超买超卖信号
        if 'rsi' in df_signal.columns:
            rsi_signal = pd.Series(0, index=df_signal.index)
            rsi_signal[df_signal['rsi'] < 30] = 1  # 超卖，买入信号
            rsi_signal[df_signal['rsi'] > 70] = -1  # 超买，卖出信号
            signals.append(('rsi', rsi_signal))

        # 4. 布林带信号
        if 'boll_position' in df_signal.columns:
            boll_signal = pd.Series(0, index=df_signal.index)
            boll_signal[df_signal['boll_position'] < 0.2] = 1  # 接近下轨，买入信号
            boll_signal[df_signal['boll_position'] > 0.8] = -1  # 接近上轨，卖出信号
            signals.append(('boll', boll_signal))

        # 综合信号
        for signal_name, signal_series in signals:
            df_signal['signal'] += signal_series
            df_signal['signal_strength'] += signal_series.abs()

        # 归一化信号强度
        if df_signal['signal_strength'].max() > 0:
            df_signal['signal_strength'] = df_signal['signal_strength'] / df_signal['signal_strength'].max()

        # 生成最终信号（当信号强度超过阈值时）
        signal_threshold = 1  # 至少有两个指标发出相同信号
        final_signal = pd.Series(0, index=df_signal.index)

        # 买入信号: 综合信号 >= 信号阈值
        final_signal[df_signal['signal'] >= signal_threshold] = 1

        # 卖出信号: 综合信号 <= -信号阈值
        final_signal[df_signal['signal'] <= -signal_threshold] = -1

        df_signal['final_signal'] = final_signal

        return df_signal


# 使用示例
if __name__ == '__main__':
    # 示例数据
    dates = pd.date_range('2024-01-01', periods=100, freq='D')
    import numpy as np
    np.random.seed(42)
    df_example = pd.DataFrame({
        'open': np.random.normal(100, 5, 100),
        'high': np.random.normal(105, 5, 100),
        'low': np.random.normal(95, 5, 100),
        'close': np.random.normal(102, 5, 100),
        'volume': np.random.randint(1000000, 10000000, 100)
    }, index=dates)

    # 创建技术指标计算器
    ti = TechnicalIndicators()

    # 计算技术指标
    df_with_indicators = ti.calculate_all_indicators(df_example)
    print("计算技术指标完成")
    print(f"数据列数: {len(df_with_indicators.columns)}")
    print("指标列:", list(df_with_indicators.columns))

    # 生成交易信号
    df_with_signals = ti.generate_signals(df_with_indicators)
    print("\n生成交易信号完成")
    print("信号分布:")
    print(df_with_signals['final_signal'].value_counts())

    # 查看最后几行数据
    print("\n最后5行数据:")
    print(df_with_signals[['close', 'ma5', 'ma20', 'rsi', 'macd', 'final_signal']].tail())