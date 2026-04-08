#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据清洗模块 - 处理缺失值、异常值、数据标准化
"""

import pandas as pd
import numpy as np

class DataCleaner:
    """数据清洗器"""

    def __init__(self):
        """初始化数据清洗器"""
        pass

    def clean_stock_data(self, df):
        """
        清洗股票数据

        Parameters:
        -----------
        df : pandas.DataFrame
            原始股票数据

        Returns:
        --------
        pandas.DataFrame
            清洗后的数据
        """
        if df is None or df.empty:
            return df

        # 复制数据，避免修改原始数据
        df_clean = df.copy()

        # 1. 处理缺失值
        df_clean = self._handle_missing_values(df_clean)

        # 2. 处理异常值
        df_clean = self._handle_outliers(df_clean)

        # 3. 数据标准化（可选）
        # df_clean = self._normalize_data(df_clean)

        # 4. 计算收益率
        df_clean = self._calculate_returns(df_clean)

        return df_clean

    def _handle_missing_values(self, df):
        """处理缺失值"""
        # 检查是否有缺失值
        if df.isnull().sum().sum() == 0:
            return df

        print(f"发现缺失值: {df.isnull().sum().to_dict()}")

        # 前向填充（用前一个有效值填充）
        df_filled = df.ffill()

        # 如果开头还有缺失值，使用后向填充
        df_filled = df_filled.bfill()

        # 如果仍有缺失值，使用列均值填充
        for col in df_filled.columns:
            if df_filled[col].isnull().any():
                df_filled[col] = df_filled[col].fillna(df_filled[col].mean())

        return df_filled

    def _handle_outliers(self, df):
        """处理异常值"""
        # 只对价格和成交量列进行处理
        price_cols = ['open', 'high', 'low', 'close']
        volume_col = 'volume'

        df_outliers = df.copy()

        # 检查价格列是否存在
        available_price_cols = [col for col in price_cols if col in df_outliers.columns]
        if not available_price_cols:
            return df_outliers

        # 对价格列使用IQR方法检测异常值
        for col in available_price_cols:
            Q1 = df_outliers[col].quantile(0.25)
            Q3 = df_outliers[col].quantile(0.75)
            IQR = Q3 - Q1
            lower_bound = Q1 - 1.5 * IQR
            upper_bound = Q3 + 1.5 * IQR

            # 将异常值替换为边界值
            df_outliers[col] = df_outliers[col].clip(lower_bound, upper_bound)

        # 处理成交量异常值
        if volume_col in df_outliers.columns:
            # 成交量通常具有偏态分布，使用对数转换
            df_outliers[volume_col] = np.log1p(df_outliers[volume_col])

        return df_outliers

    def _normalize_data(self, df):
        """数据标准化（Z-score标准化）"""
        df_normalized = df.copy()

        # 只对数值列进行标准化
        numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()

        for col in numeric_cols:
            mean = df_normalized[col].mean()
            std = df_normalized[col].std()
            if std > 0:  # 避免除零
                df_normalized[col] = (df_normalized[col] - mean) / std

        return df_normalized

    def _calculate_returns(self, df):
        """计算收益率"""
        df_returns = df.copy()

        if 'close' in df_returns.columns:
            # 日收益率
            df_returns['return'] = df_returns['close'].pct_change()

            # 对数收益率
            df_returns['log_return'] = np.log(df_returns['close'] / df_returns['close'].shift(1))

            # 累计收益率
            df_returns['cum_return'] = (1 + df_returns['return']).cumprod()

        return df_returns

    def filter_by_volume(self, df, min_volume=1000000):
        """
        按成交量过滤数据

        Parameters:
        -----------
        df : pandas.DataFrame
            股票数据
        min_volume : int
            最小成交量阈值

        Returns:
        --------
        pandas.DataFrame
            过滤后的数据
        """
        if 'volume' not in df.columns:
            print("警告: 数据中没有成交量列")
            return df

        df_filtered = df[df['volume'] >= min_volume].copy()
        print(f"成交量过滤: 原始{len(df)}条, 过滤后{len(df_filtered)}条")

        return df_filtered

    def resample_data(self, df, freq='W'):
        """
        重采样数据（如日线转周线）

        Parameters:
        -----------
        df : pandas.DataFrame
            原始数据
        freq : str
            重采样频率:
            - 'W': 周线
            - 'M': 月线
            - 'Q': 季线
            - 'Y': 年线

        Returns:
        --------
        pandas.DataFrame
            重采样后的数据
        """
        if df is None or df.empty:
            return df

        # 确保索引是DatetimeIndex
        if not isinstance(df.index, pd.DatetimeIndex):
            df_resampled = df.copy()
        else:
            # 重采样规则
            resample_rules = {
                'W': {'rule': 'W', 'label': 'right', 'closed': 'right'},
                'M': {'rule': 'M', 'label': 'right', 'closed': 'right'},
                'Q': {'rule': 'Q', 'label': 'right', 'closed': 'right'},
                'Y': {'rule': 'Y', 'label': 'right', 'closed': 'right'}
            }

            if freq not in resample_rules:
                print(f"不支持的频率: {freq}")
                return df

            rule = resample_rules[freq]

            # 重采样
            df_resampled = df.resample(rule['rule'], label=rule['label'], closed=rule['closed']).agg({
                'open': 'first',
                'high': 'max',
                'low': 'min',
                'close': 'last',
                'volume': 'sum'
            })

            # 重新计算收益率
            df_resampled = self._calculate_returns(df_resampled)

        return df_resampled


# 使用示例
if __name__ == '__main__':
    cleaner = DataCleaner()

    # 示例数据（模拟）
    dates = pd.date_range('2024-01-01', periods=10, freq='D')
    df = pd.DataFrame({
        'open': [100, 101, np.nan, 103, 104, 105, 106, 107, 108, 109],
        'high': [102, 103, 104, 105, 106, 107, 108, 109, 110, 111],
        'low': [99, 100, 101, 102, 103, 104, 105, 106, 107, 108],
        'close': [101, 102, 103, 104, 105, 106, 107, 108, 109, 110],
        'volume': [1000000, 2000000, 3000000, 4000000, 5000000, 6000000, 7000000, 8000000, 9000000, 10000000]
    }, index=dates)

    print("原始数据:")
    print(df)

    # 清洗数据
    df_clean = cleaner.clean_stock_data(df)
    print("\n清洗后数据:")
    print(df_clean)

    # 按成交量过滤
    df_filtered = cleaner.filter_by_volume(df_clean, min_volume=3000000)
    print("\n成交量过滤后:")
    print(df_filtered)