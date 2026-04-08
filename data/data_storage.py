#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据存储模块 - 使用MySQL存储股票数据
"""

import pymysql
import pandas as pd
from datetime import datetime
import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

class DataStorage:
    """MySQL数据存储"""

    def __init__(self):
        """初始化数据库连接"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 初始化数据库表
        self.init_tables()

    def connect(self):
        """建立数据库连接"""
        try:
            self.connection = pymysql.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            print(f"数据库连接成功: {self.database}")
        except Exception as e:
            print(f"数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("数据库连接已关闭")

    def init_tables(self):
        """初始化数据库表"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                # 创建股票基本信息表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_info (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        name VARCHAR(100),
                        market VARCHAR(10),
                        industry VARCHAR(100),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol (symbol)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                # 创建股票日线数据表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_daily (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        open DECIMAL(10, 2),
                        high DECIMAL(10, 2),
                        low DECIMAL(10, 2),
                        close DECIMAL(10, 2),
                        volume BIGINT,
                        amount DECIMAL(15, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_date (symbol, trade_date),
                        INDEX idx_symbol (symbol),
                        INDEX idx_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                # 创建股票分钟线数据表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_minute (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_time DATETIME NOT NULL,
                        frequency VARCHAR(10),
                        open DECIMAL(10, 2),
                        high DECIMAL(10, 2),
                        low DECIMAL(10, 2),
                        close DECIMAL(10, 2),
                        volume BIGINT,
                        amount DECIMAL(15, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_time (symbol, trade_time, frequency),
                        INDEX idx_symbol (symbol),
                        INDEX idx_time (trade_time)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                # 创建技术指标表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS technical_indicators (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        ma5 DECIMAL(10, 2),
                        ma10 DECIMAL(10, 2),
                        ma20 DECIMAL(10, 2),
                        ma60 DECIMAL(10, 2),
                        rsi DECIMAL(10, 2),
                        macd DECIMAL(10, 4),
                        macd_signal DECIMAL(10, 4),
                        macd_hist DECIMAL(10, 4),
                        k DECIMAL(10, 2),
                        d DECIMAL(10, 2),
                        j DECIMAL(10, 2),
                        boll_upper DECIMAL(10, 2),
                        boll_middle DECIMAL(10, 2),
                        boll_lower DECIMAL(10, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_date (symbol, trade_date),
                        INDEX idx_symbol (symbol),
                        INDEX idx_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                self.connection.commit()
                print("数据库表初始化完成")
        except Exception as e:
            print(f"初始化数据库表失败: {e}")

    def save_stock_info(self, symbol, name=None, market=None, industry=None):
        """保存股票基本信息"""
        if not self.connection:
            return False

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_info (symbol, name, market, industry)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    name = VALUES(name),
                    market = VALUES(market),
                    industry = VALUES(industry)
                """
                cursor.execute(sql, (symbol, name, market, industry))
                self.connection.commit()
                print(f"股票信息已保存: {symbol}")
                return True
        except Exception as e:
            print(f"保存股票信息失败: {e}")
            return False

    def save_daily_data(self, symbol, df):
        """保存日线数据"""
        if not self.connection or df is None or df.empty:
            return False

        try:
            saved_count = 0
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_daily (symbol, trade_date, open, high, low, close, volume)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    open = VALUES(open),
                    high = VALUES(high),
                    low = VALUES(low),
                    close = VALUES(close),
                    volume = VALUES(volume)
                """

                for idx, row in df.iterrows():
                    # 确保索引是日期格式
                    if isinstance(idx, pd.Timestamp):
                        trade_date = idx.date()
                    else:
                        trade_date = idx

                    cursor.execute(sql, (
                        symbol,
                        trade_date,
                        float(row.get('open', 0)),
                        float(row.get('high', 0)),
                        float(row.get('low', 0)),
                        float(row.get('close', 0)),
                        int(row.get('volume', 0))
                    ))
                    saved_count += 1

                self.connection.commit()
                print(f"日线数据已保存: {symbol} ({saved_count}条)")
                return True
        except Exception as e:
            print(f"保存日线数据失败: {e}")
            return False

    def save_minute_data(self, symbol, df, frequency='1m'):
        """保存分钟线数据"""
        if not self.connection or df is None or df.empty:
            return False

        try:
            saved_count = 0
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_minute (symbol, trade_time, frequency, open, high, low, close, volume)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    open = VALUES(open),
                    high = VALUES(high),
                    low = VALUES(low),
                    close = VALUES(close),
                    volume = VALUES(volume)
                """

                for idx, row in df.iterrows():
                    # 确保索引是时间格式
                    if isinstance(idx, pd.Timestamp):
                        trade_time = idx
                    else:
                        trade_time = pd.to_datetime(idx)

                    cursor.execute(sql, (
                        symbol,
                        trade_time,
                        frequency,
                        float(row.get('open', 0)),
                        float(row.get('high', 0)),
                        float(row.get('low', 0)),
                        float(row.get('close', 0)),
                        int(row.get('volume', 0))
                    ))
                    saved_count += 1

                self.connection.commit()
                print(f"分钟线数据已保存: {symbol} ({frequency}, {saved_count}条)")
                return True
        except Exception as e:
            print(f"保存分钟线数据失败: {e}")
            return False

    def save_technical_indicators(self, symbol, df):
        """保存技术指标数据"""
        if not self.connection or df is None or df.empty:
            return False

        try:
            saved_count = 0
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO technical_indicators (
                        symbol, trade_date, ma5, ma10, ma20, ma60, rsi, macd,
                        macd_signal, macd_hist, k, d, j, boll_upper, boll_middle, boll_lower
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    ma5 = VALUES(ma5),
                    ma10 = VALUES(ma10),
                    ma20 = VALUES(ma20),
                    ma60 = VALUES(ma60),
                    rsi = VALUES(rsi),
                    macd = VALUES(macd),
                    macd_signal = VALUES(macd_signal),
                    macd_hist = VALUES(macd_hist),
                    k = VALUES(k),
                    d = VALUES(d),
                    j = VALUES(j),
                    boll_upper = VALUES(boll_upper),
                    boll_middle = VALUES(boll_middle),
                    boll_lower = VALUES(boll_lower)
                """

                for idx, row in df.iterrows():
                    # 确保索引是日期格式
                    if isinstance(idx, pd.Timestamp):
                        trade_date = idx.date()
                    else:
                        trade_date = idx

                    cursor.execute(sql, (
                        symbol,
                        trade_date,
                        float(row.get('ma5', 0)),
                        float(row.get('ma10', 0)),
                        float(row.get('ma20', 0)),
                        float(row.get('ma60', 0)),
                        float(row.get('rsi', 0)),
                        float(row.get('macd', 0)),
                        float(row.get('macd_signal', 0)),
                        float(row.get('macd_hist', 0)),
                        float(row.get('k', 0)),
                        float(row.get('d', 0)),
                        float(row.get('j', 0)),
                        float(row.get('boll_upper', 0)),
                        float(row.get('boll_middle', 0)),
                        float(row.get('boll_lower', 0))
                    ))
                    saved_count += 1

                self.connection.commit()
                print(f"技术指标已保存: {symbol} ({saved_count}条)")
                return True
        except Exception as e:
            print(f"保存技术指标失败: {e}")
            return False

    def get_daily_data(self, symbol, start_date=None, end_date=None):
        """获取日线数据"""
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                sql = "SELECT * FROM stock_daily WHERE symbol = %s"
                params = [symbol]

                if start_date:
                    sql += " AND trade_date >= %s"
                    params.append(start_date)
                if end_date:
                    sql += " AND trade_date <= %s"
                    params.append(end_date)

                sql += " ORDER BY trade_date"
                cursor.execute(sql, params)
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    df.set_index('trade_date', inplace=True)
                    return df
                else:
                    return None
        except Exception as e:
            print(f"获取日线数据失败: {e}")
            return None

    def has_daily_data(self, symbol, start_date=None, end_date=None):
        """检查股票是否有日线数据"""
        if not self.connection:
            return False

        try:
            with self.connection.cursor() as cursor:
                sql = "SELECT COUNT(*) as count FROM stock_daily WHERE symbol = %s"
                params = [symbol]

                if start_date:
                    sql += " AND trade_date >= %s"
                    params.append(start_date)
                if end_date:
                    sql += " AND trade_date <= %s"
                    params.append(end_date)

                cursor.execute(sql, params)
                result = cursor.fetchone()
                return result['count'] > 0 if result else False
        except Exception as e:
            print(f"检查日线数据失败: {e}")
            return False

    def get_technical_indicators(self, symbol, start_date=None, end_date=None):
        """获取技术指标数据"""
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                sql = "SELECT * FROM technical_indicators WHERE symbol = %s"
                params = [symbol]

                if start_date:
                    sql += " AND trade_date >= %s"
                    params.append(start_date)
                if end_date:
                    sql += " AND trade_date <= %s"
                    params.append(end_date)

                sql += " ORDER BY trade_date"
                cursor.execute(sql, params)
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    df.set_index('trade_date', inplace=True)
                    return df
                else:
                    return None
        except Exception as e:
            print(f"获取技术指标失败: {e}")
            return None


# 使用示例
if __name__ == '__main__':
    storage = DataStorage()

    # 测试数据（模拟）
    dates = pd.date_range('2024-01-01', periods=5, freq='D')
    df_daily = pd.DataFrame({
        'open': [100, 101, 102, 103, 104],
        'high': [102, 103, 104, 105, 106],
        'low': [99, 100, 101, 102, 103],
        'close': [101, 102, 103, 104, 105],
        'volume': [1000000, 2000000, 3000000, 4000000, 5000000]
    }, index=dates)

    # 保存股票信息
    storage.save_stock_info('600519', '贵州茅台', 'SH', '白酒')

    # 保存日线数据
    storage.save_daily_data('600519', df_daily)

    # 获取数据
    df_retrieved = storage.get_daily_data('600519')
    print("\n从数据库获取的数据:")
    print(df_retrieved)

    storage.close()