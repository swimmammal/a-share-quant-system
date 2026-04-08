#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
视图函数模块 - 辅助函数和通用视图
"""

from flask import render_template, jsonify, request
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

def render_index():
    """渲染首页"""
    return render_template('index.html')

def render_stock_detail(symbol):
    """渲染股票详情页"""
    return render_template('stock_detail.html', symbol=symbol)

def render_backtest():
    """渲染回测页面"""
    return render_template('backtest.html')

def render_screening():
    """渲染选股页面"""
    return render_template('screening.html')

def render_portfolio():
    """渲染组合页面"""
    return render_template('portfolio.html')

def render_risk():
    """渲染风险页面"""
    return render_template('risk.html')

def render_settings():
    """渲染设置页面"""
    return render_template('settings.html')

class ResponseHelper:
    """响应辅助类"""

    @staticmethod
    def success(data=None, message='操作成功'):
        """成功响应"""
        response = {
            'success': True,
            'message': message,
            'timestamp': datetime.now().isoformat()
        }
        if data is not None:
            response['data'] = data
        return jsonify(response)

    @staticmethod
    def error(message='操作失败', code=500, details=None):
        """错误响应"""
        response = {
            'success': False,
            'message': message,
            'code': code,
            'timestamp': datetime.now().isoformat()
        }
        if details:
            response['details'] = details
        return jsonify(response), code

    @staticmethod
    def paginated(data, total, page, limit):
        """分页响应"""
        return ResponseHelper.success({
            'items': data,
            'total': total,
            'page': page,
            'limit': limit,
            'total_pages': (total + limit - 1) // limit
        })

class DataProcessor:
    """数据处理器"""

    @staticmethod
    def normalize_data(df, method='minmax'):
        """
        数据归一化

        Parameters:
        -----------
        df : pandas.DataFrame
            原始数据
        method : str
            归一化方法: 'minmax', 'zscore'

        Returns:
        --------
        pandas.DataFrame
            归一化后的数据
        """
        if df.empty:
            return df

        df_normalized = df.copy()

        if method == 'minmax':
            # 最小最大归一化
            for col in df.columns:
                if df[col].dtype in [np.float64, np.int64]:
                    min_val = df[col].min()
                    max_val = df[col].max()
                    if max_val > min_val:
                        df_normalized[col] = (df[col] - min_val) / (max_val - min_val)

        elif method == 'zscore':
            # Z-score标准化
            for col in df.columns:
                if df[col].dtype in [np.float64, np.int64]:
                    mean = df[col].mean()
                    std = df[col].std()
                    if std > 0:
                        df_normalized[col] = (df[col] - mean) / std

        return df_normalized

    @staticmethod
    def calculate_returns(prices, method='simple'):
        """
        计算收益率

        Parameters:
        -----------
        prices : pandas.Series
            价格序列
        method : str
            计算方法: 'simple', 'log'

        Returns:
        --------
        pandas.Series
            收益率序列
        """
        if len(prices) < 2:
            return pd.Series()

        if method == 'simple':
            returns = prices.pct_change().dropna()
        elif method == 'log':
            returns = np.log(prices / prices.shift(1)).dropna()
        else:
            returns = prices.pct_change().dropna()

        return returns

    @staticmethod
    def calculate_moving_average(prices, window):
        """
        计算移动平均

        Parameters:
        -----------
        prices : pandas.Series
            价格序列
        window : int
            窗口大小

        Returns:
        --------
        pandas.Series
            移动平均序列
        """
        if len(prices) < window:
            return pd.Series([None] * len(prices), index=prices.index)

        return prices.rolling(window=window).mean()

    @staticmethod
    def calculate_rsi(prices, window=14):
        """
        计算RSI

        Parameters:
        -----------
        prices : pandas.Series
            价格序列
        window : int
            窗口大小

        Returns:
        --------
        pandas.Series
            RSI序列
        """
        if len(prices) < window + 1:
            return pd.Series([None] * len(prices), index=prices.index)

        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=window).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=window).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return rsi

class DateHelper:
    """日期辅助类"""

    @staticmethod
    def parse_date(date_str, format='%Y-%m-%d'):
        """解析日期字符串"""
        try:
            return datetime.strptime(date_str, format)
        except ValueError:
            return None

    @staticmethod
    def format_date(date, format='%Y-%m-%d'):
        """格式化日期"""
        if isinstance(date, datetime):
            return date.strftime(format)
        elif isinstance(date, str):
            return date
        else:
            return ''

    @staticmethod
    def get_date_range(start_date, end_date, freq='D'):
        """获取日期范围"""
        start = DateHelper.parse_date(start_date)
        end = DateHelper.parse_date(end_date)

        if not start or not end:
            return []

        if start > end:
            start, end = end, start

        dates = pd.date_range(start=start, end=end, freq=freq)
        return [date.strftime('%Y-%m-%d') for date in dates]

    @staticmethod
    def get_business_days(start_date, end_date):
        """获取交易日（简化版，实际应该使用交易日历）"""
        dates = DateHelper.get_date_range(start_date, end_date, freq='B')  # 工作日
        return dates

class ValidationHelper:
    """验证辅助类"""

    @staticmethod
    def validate_stock_symbol(symbol):
        """验证股票代码"""
        if not symbol:
            return False, '股票代码不能为空'

        # 简单的格式验证
        symbol = symbol.upper().strip()

        # 检查格式
        if len(symbol) < 5 or len(symbol) > 10:
            return False, '股票代码长度无效'

        # 检查市场前缀
        if symbol.startswith(('SH', 'SZ', 'BJ')):
            return True, ''

        # 检查是否为数字代码
        if symbol.isdigit():
            if len(symbol) == 6:
                return True, ''
            else:
                return False, '股票代码应为6位数字'

        return False, '股票代码格式无效'

    @staticmethod
    def validate_date(date_str):
        """验证日期字符串"""
        try:
            datetime.strptime(date_str, '%Y-%m-%d')
            return True, ''
        except ValueError:
            return False, '日期格式应为YYYY-MM-DD'

    @staticmethod
    def validate_date_range(start_date, end_date):
        """验证日期范围"""
        is_valid_start, msg_start = ValidationHelper.validate_date(start_date)
        is_valid_end, msg_end = ValidationHelper.validate_date(end_date)

        if not is_valid_start:
            return False, f'开始日期无效: {msg_start}'
        if not is_valid_end:
            return False, f'结束日期无效: {msg_end}'

        start = datetime.strptime(start_date, '%Y-%m-%d')
        end = datetime.strptime(end_date, '%Y-%m-%d')

        if start > end:
            return False, '开始日期不能晚于结束日期'

        if (end - start).days > 365 * 5:  # 限制5年
            return False, '日期范围不能超过5年'

        return True, ''

    @staticmethod
    def validate_numeric(value, min_val=None, max_val=None):
        """验证数值"""
        try:
            num = float(value)
            if min_val is not None and num < min_val:
                return False, f'数值不能小于{min_val}'
            if max_val is not None and num > max_val:
                return False, f'数值不能大于{max_val}'
            return True, ''
        except (ValueError, TypeError):
            return False, '无效的数值'


# 使用示例
if __name__ == '__main__':
    # 测试ResponseHelper
    print("测试ResponseHelper:")
    success_resp = ResponseHelper.success({'test': 'data'}, '测试成功')
    print(f"成功响应: {success_resp}")

    error_resp = ResponseHelper.error('测试错误', 400)
    print(f"错误响应: {error_resp}")

    # 测试DataProcessor
    print("\n测试DataProcessor:")
    prices = pd.Series([100, 101, 102, 101, 103])
    returns = DataProcessor.calculate_returns(prices)
    print(f"价格序列: {list(prices)}")
    print(f"收益率序列: {list(returns)}")

    ma = DataProcessor.calculate_moving_average(prices, 3)
    print(f"3日移动平均: {list(ma)}")

    # 测试DateHelper
    print("\n测试DateHelper:")
    date_range = DateHelper.get_date_range('2024-01-01', '2024-01-05')
    print(f"日期范围: {date_range}")

    # 测试ValidationHelper
    print("\n测试ValidationHelper:")
    is_valid, msg = ValidationHelper.validate_stock_symbol('600519')
    print(f"验证600519: {is_valid}, {msg}")

    is_valid, msg = ValidationHelper.validate_stock_symbol('SH600519')
    print(f"验证SH600519: {is_valid}, {msg}")