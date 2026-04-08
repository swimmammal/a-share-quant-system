#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据获取模块 - 使用baostock获取股票数据
"""

import baostock as bs
import pandas as pd
from datetime import datetime, timedelta
import warnings


def get_price(symbol, frequency='1d', count=100, end_date=None):
    """
    获取股票价格数据（兼容Ashare的get_price接口）

    Parameters:
    -----------
    symbol : str
        证券代码，支持多种格式：
        - 通达信格式: sh000001, sz399006, sh600519
        - 聚宽格式: 000001.XSHG, 399006.XSHE, 600519.XSHG
    frequency : str
        频率，可选值:
        - 日线: '1d'
        - 周线: '1w'
        - 月线: '1M'
        - 分钟线: '1m', '5m', '15m', '30m', '60m'（暂不支持）
    count : int
        获取的数据条数
    end_date : str
        结束日期，格式: 'YYYY-MM-DD'，默认今天

    Returns:
    --------
    pandas.DataFrame
        股票数据，包含以下列:
        - open: 开盘价
        - close: 收盘价
        - high: 最高价
        - low: 最低价
        - volume: 成交量
    """
    try:
        # 登录baostock
        lg = bs.login()
        if lg.error_code != '0':
            warnings.warn(f"baostock登录失败: {lg.error_msg}")
            return pd.DataFrame()

        try:
            # 标准化股票代码格式为baostock格式
            # sh600519 -> sh.600519, sz000001 -> sz.000001
            # 000001.XSHG -> sh.000001, 399006.XSHE -> sz.399006
            code = symbol.upper()

            if code.startswith('SH'):
                code = f"sh.{code[2:]}"
            elif code.startswith('SZ'):
                code = f"sz.{code[2:]}"
            elif '.XSHG' in code:
                code = f"sh.{code.split('.')[0]}"
            elif '.XSHE' in code:
                code = f"sz.{code.split('.')[0]}"
            else:
                # 默认假设为上海股票
                if code.startswith('6') or code.startswith('9'):
                    code = f"sh.{code}"
                else:
                    code = f"sz.{code}"

            # 计算日期范围
            if end_date:
                end = datetime.strptime(end_date, '%Y-%m-%d')
            else:
                end = datetime.now()

            # 根据频率和count计算开始日期
            if frequency == '1d':
                start = end - timedelta(days=count * 2)  # 多取一些数据
                baostock_freq = 'd'
            elif frequency == '1w':
                start = end - timedelta(weeks=count * 2)
                baostock_freq = 'w'
            elif frequency == '1M':
                start = end - timedelta(days=count * 60)
                baostock_freq = 'm'
            elif frequency in ['1m', '5m', '15m', '30m', '60m']:
                warnings.warn(f"baostock暂不支持分钟线频率: {frequency}")
                return pd.DataFrame()
            else:
                warnings.warn(f"不支持的频率: {frequency}")
                return pd.DataFrame()

            # 格式化为baostock需要的日期格式
            start_date = start.strftime('%Y-%m-%d')
            end_date_str = end.strftime('%Y-%m-%d')

            # 获取数据
            rs = bs.query_history_k_data_plus(
                code,
                "date,open,high,low,close,volume",
                start_date=start_date,
                end_date=end_date_str,
                frequency=baostock_freq,
                adjustflag="2"  # 前复权
            )

            if rs.error_code != '0':
                warnings.warn(f"查询数据失败 {code}: {rs.error_msg}")
                return pd.DataFrame()

            # 转换为DataFrame
            data_list = []
            while (rs.error_code == '0') & rs.next():
                data_list.append(rs.get_row_data())

            if not data_list:
                warnings.warn(f"未获取到数据: {code}")
                return pd.DataFrame()

            df = pd.DataFrame(data_list, columns=rs.fields)

            # 转换数据类型
            df['date'] = pd.to_datetime(df['date'])
            df['open'] = pd.to_numeric(df['open'])
            df['high'] = pd.to_numeric(df['high'])
            df['low'] = pd.to_numeric(df['low'])
            df['close'] = pd.to_numeric(df['close'])
            df['volume'] = pd.to_numeric(df['volume'])

            # 设置日期为索引
            df.set_index('date', inplace=True)
            df.sort_index(inplace=True)

            # 按count限制返回数据量
            df = df.tail(count)

            # 重命名列名以匹配预期格式
            df = df.rename(columns={
                'open': 'open',
                'close': 'close',
                'high': 'high',
                'low': 'low',
                'volume': 'volume'
            })

            # 确保返回需要的列
            required_columns = ['open', 'close', 'high', 'low', 'volume']
            result_df = df[required_columns].copy()

            return result_df

        finally:
            # 登出baostock
            bs.logout()

    except Exception as e:
        warnings.warn(f"获取数据失败 {symbol} {frequency}: {e}")
        import traceback
        traceback.print_exc()
        return pd.DataFrame()




class DataFetcher:
    """数据获取器，支持多种频率和历史数据"""

    def __init__(self):
        """初始化数据获取器"""
        pass

    def get_stock_data(self, symbol, frequency='1d', count=100, end_date=None):
        """
        获取股票数据

        Parameters:
        -----------
        symbol : str
            证券代码，支持多种格式：
            - 通达信格式: sh000001, sz399006, sh600519
            - 聚宽格式: 000001.XSHG, 399006.XSHE, 600519.XSHG
        frequency : str
            频率，可选值:
            - 日线: '1d'
            - 周线: '1w'
            - 月线: '1M'
            - 分钟线: '1m', '5m', '15m', '30m', '60m'
        count : int
            获取的数据条数
        end_date : str
            结束日期，格式: 'YYYY-MM-DD'，默认今天

        Returns:
        --------
        pandas.DataFrame
            股票数据，包含以下列:
            - open: 开盘价
            - close: 收盘价
            - high: 最高价
            - low: 最低价
            - volume: 成交量
        """
        try:
            df = get_price(symbol, frequency=frequency, count=count, end_date=end_date)
            return df
        except Exception as e:
            print(f"获取数据失败: {e}")
            return None

    def get_index_data(self, index_code, frequency='1d', count=100, end_date=None):
        """
        获取指数数据

        Parameters:
        -----------
        index_code : str
            指数代码，如: 'sh000001' (上证指数)
        frequency : str
            频率
        count : int
            数据条数
        end_date : str
            结束日期

        Returns:
        --------
        pandas.DataFrame
            指数数据
        """
        return self.get_stock_data(index_code, frequency, count, end_date)

    def get_realtime_data(self, symbol, frequency='1m', count=10):
        """
        获取实时分钟线数据

        Parameters:
        -----------
        symbol : str
            证券代码
        frequency : str
            分钟线频率: '1m', '5m', '15m', '30m', '60m'
        count : int
            数据条数

        Returns:
        --------
        pandas.DataFrame
            实时分钟线数据
        """
        return self.get_stock_data(symbol, frequency=frequency, count=count)

    def get_historical_data(self, symbol, start_date, end_date, frequency='1d'):
        """
        获取指定日期范围的历史数据

        Parameters:
        -----------
        symbol : str
            证券代码
        start_date : str
            开始日期，格式: 'YYYY-MM-DD'
        end_date : str
            结束日期，格式: 'YYYY-MM-DD'
        frequency : str
            频率

        Returns:
        --------
        pandas.DataFrame
            历史数据
        """
        # 计算天数差
        from datetime import datetime
        start = datetime.strptime(start_date, '%Y-%m-%d')
        end = datetime.strptime(end_date, '%Y-%m-%d')
        days_diff = (end - start).days

        # 获取数据，然后按日期筛选
        df = self.get_stock_data(symbol, frequency=frequency, count=days_diff + 100, end_date=end_date)
        if df is not None:
            df = df[df.index >= start_date]
        return df


# 使用示例
if __name__ == '__main__':
    fetcher = DataFetcher()

    # 示例1: 获取上证指数日线行情
    print("上证指数日线行情:")
    df = fetcher.get_stock_data('sh000001', frequency='1d', count=5)
    print(df)

    # 示例2: 获取贵州茅台分钟线
    print("\n贵州茅台15分钟线:")
    df = fetcher.get_realtime_data('sh600519', frequency='15m', count=5)
    print(df)

    # 示例3: 获取历史数据
    print("\n上证指数历史周线:")
    df = fetcher.get_stock_data('000001.XSHG', frequency='1w', count=5, end_date='2021-04-30')
    print(df)