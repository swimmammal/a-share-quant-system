#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据管理器 - 整合数据获取、清洗和存储
"""

from .data_fetcher import DataFetcher
from .data_cleaner import DataCleaner
from .data_storage import DataStorage
import pandas as pd
from datetime import datetime, timedelta

class DataManager:
    """数据管理器，整合所有数据操作"""

    def __init__(self):
        """初始化数据管理器"""
        self.fetcher = DataFetcher()
        self.cleaner = DataCleaner()
        self.storage = DataStorage()

    def get_and_save_stock_data(self, symbol, frequency='1d', count=100,
                                end_date=None, save_to_db=True):
        """
        获取并保存股票数据

        Parameters:
        -----------
        symbol : str
            证券代码
        frequency : str
            频率
        count : int
            数据条数
        end_date : str
            结束日期
        save_to_db : bool
            是否保存到数据库

        Returns:
        --------
        pandas.DataFrame
            处理后的数据
        """
        print(f"获取股票数据: {symbol}, 频率: {frequency}, 条数: {count}")

        # 1. 获取数据
        df = self.fetcher.get_stock_data(symbol, frequency, count, end_date)
        if df is None or df.empty:
            print("获取数据失败")
            return None

        print(f"获取到 {len(df)} 条数据")

        # 2. 清洗数据
        df_clean = self.cleaner.clean_stock_data(df)
        print("数据清洗完成")

        # 3. 保存到数据库
        if save_to_db:
            if frequency == '1d':
                self.storage.save_daily_data(symbol, df_clean)
            elif frequency in ['1m', '5m', '15m', '30m', '60m']:
                self.storage.save_minute_data(symbol, df_clean, frequency)

        return df_clean

    def update_stock_data(self, symbol, frequency='1d'):
        """
        更新股票数据（获取最新数据）

        Parameters:
        -----------
        symbol : str
            证券代码
        frequency : str
            频率

        Returns:
        --------
        pandas.DataFrame
            最新数据
        """
        # 获取数据库中最新日期
        latest_data = self.storage.get_daily_data(symbol)
        if latest_data is not None and not latest_data.empty:
            latest_date = latest_data.index.max()
            if isinstance(latest_date, str):
                latest_date = pd.to_datetime(latest_date)
            start_date = latest_date + timedelta(days=1)
            start_date_str = start_date.strftime('%Y-%m-%d')
        else:
            # 如果数据库中没有数据，获取最近100天数据
            start_date_str = None

        if start_date_str:
            # 获取从最新日期到现在的数据
            today = datetime.now().strftime('%Y-%m-%d')
            df = self.get_and_save_stock_data(
                symbol, frequency=frequency,
                start_date=start_date_str, end_date=today
            )
        else:
            # 获取最近数据
            df = self.get_and_save_stock_data(symbol, frequency=frequency, count=100)

        return df

    def get_stock_data(self, symbol, start_date=None, end_date=None,
                       frequency='1d', use_cache=True):
        """
        获取股票数据（优先从数据库获取）

        Parameters:
        -----------
        symbol : str
            证券代码
        start_date : str
            开始日期
        end_date : str
            结束日期
        frequency : str
            频率
        use_cache : bool
            是否使用数据库缓存

        Returns:
        --------
        pandas.DataFrame
            股票数据
        """
        # 优先从数据库获取
        if use_cache and frequency == '1d':
            df_db = self.storage.get_daily_data(symbol, start_date, end_date)
            if df_db is not None and not df_db.empty:
                print(f"从数据库获取 {symbol} 数据: {len(df_db)} 条")
                return df_db

        # 数据库中没有或需要重新获取
        print(f"从API获取 {symbol} 数据...")

        # 计算需要获取的数据条数
        if start_date and end_date:
            from datetime import datetime
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
            days_diff = (end - start).days
            count = days_diff + 10  # 多获取几天，防止缺失
            df = self.get_and_save_stock_data(symbol, frequency, count, end_date)
        else:
            # 获取最近数据
            df = self.get_and_save_stock_data(symbol, frequency, count=100)

        # 按日期筛选
        if df is not None and start_date and end_date:
            df = df[(df.index >= start_date) & (df.index <= end_date)]

        return df

    def batch_update_stocks(self, symbols, frequency='1d'):
        """
        批量更新多个股票的数据

        Parameters:
        -----------
        symbols : list
            股票代码列表
        frequency : str
            频率

        Returns:
        --------
        dict
            更新结果
        """
        results = {}
        for symbol in symbols:
            try:
                print(f"更新 {symbol} 数据...")
                df = self.update_stock_data(symbol, frequency)
                if df is not None:
                    results[symbol] = {
                        'status': 'success',
                        'data_count': len(df),
                        'latest_date': df.index.max().strftime('%Y-%m-%d') if len(df) > 0 else None
                    }
                else:
                    results[symbol] = {'status': 'failed', 'reason': '获取数据失败'}
            except Exception as e:
                results[symbol] = {'status': 'error', 'reason': str(e)}
                print(f"更新 {symbol} 失败: {e}")

        return results

    def export_to_csv(self, symbol, start_date=None, end_date=None,
                      frequency='1d', filename=None):
        """
        导出数据到CSV文件

        Parameters:
        -----------
        symbol : str
            证券代码
        start_date : str
            开始日期
        end_date : str
            结束日期
        frequency : str
            频率
        filename : str
            文件名，默认: {symbol}_{frequency}_{start_date}_{end_date}.csv

        Returns:
        --------
        bool
            是否导出成功
        """
        df = self.get_stock_data(symbol, start_date, end_date, frequency)
        if df is None or df.empty:
            print("没有数据可导出")
            return False

        # 生成文件名
        if filename is None:
            start_str = start_date or df.index.min().strftime('%Y%m%d')
            end_str = end_date or df.index.max().strftime('%Y%m%d')
            filename = f"{symbol}_{frequency}_{start_str}_{end_str}.csv"

        # 导出到CSV
        df.to_csv(filename)
        print(f"数据已导出到: {filename}")
        return True

    def calculate_technical_indicators(self, symbol, df=None):
        """
        计算技术指标（将在analysis模块中实现）
        这是一个占位函数，实际实现在analysis模块

        Parameters:
        -----------
        symbol : str
            证券代码
        df : pandas.DataFrame
            股票数据，如果为None则从数据库获取

        Returns:
        --------
        pandas.DataFrame
            包含技术指标的数据
        """
        print(f"计算 {symbol} 技术指标...")
        # 实际实现在analysis模块
        # 这里返回原始数据作为占位
        if df is None:
            df = self.get_stock_data(symbol)
        return df

    def close(self):
        """关闭数据库连接"""
        self.storage.close()


# 使用示例
if __name__ == '__main__':
    manager = DataManager()

    # 示例1: 获取并保存股票数据
    print("示例1: 获取上证指数数据")
    df = manager.get_and_save_stock_data('sh000001', frequency='1d', count=10)
    if df is not None:
        print(f"获取到 {len(df)} 条数据")
        print(df.head())

    # 示例2: 批量更新数据
    print("\n示例2: 批量更新股票数据")
    symbols = ['sh000001', 'sz399006', 'sh600519']
    results = manager.batch_update_stocks(symbols[:1], frequency='1d')  # 只测试第一个
    for symbol, result in results.items():
        print(f"{symbol}: {result}")

    # 示例3: 导出数据到CSV
    print("\n示例3: 导出数据到CSV")
    manager.export_to_csv('sh000001', start_date='2024-01-01',
                          end_date='2024-01-10', frequency='1d')

    manager.close()