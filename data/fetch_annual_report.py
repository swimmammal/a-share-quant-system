#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财务报表抓取脚本 - 抓取全量A股半年报+年报数据

功能：
1. 抓取三大财务报表（利润表、资产负债表、现金流量表）
2. 只保留年报和半年报数据
3. 实现断点续传，避免重复抓取
4. 每只股票间隔1秒，失败重试
5. 先单只股票测试验证，后全量抓取
"""

import akshare as ak
import pymysql
import pandas as pd
import time
import sys
import os
import re
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional, Set
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()


class FinancialDataFetcher:
    """财务报表数据抓取器"""

    def __init__(self):
        """初始化数据库连接"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 配置参数
        self.config = {
            'request_interval': 1.0,      # 每只股票间隔时间（秒）
            'max_retries': 3,             # 最大重试次数
            'years_back': 5,              # 抓取最近几年数据
            'batch_size': 100,            # 每批次大小
            'batch_pause': 30,            # 批次间隔（秒）
        }

        # 统计信息
        self.stats = {
            'total_stocks': 0,
            'processed': 0,
            'success': 0,
            'failed': 0,
            'skipped': 0,
            'income_records': 0,
            'balance_records': 0,
            'cashflow_records': 0,
            'start_time': None,
            'failed_stocks': []
        }
        # 断点续传进度文件
        self.progress_log = 'data/annual_report_progress.log'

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
            print(f"[成功] 数据库连接成功: {self.database}")
        except Exception as e:
            print(f"[错误] 数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("[成功] 数据库连接已关闭")

    def format_symbol_for_akshare(self, symbol: str) -> str:
        """
        转换股票代码格式
        sh.600519 -> SH600519
        sz.000001 -> SZ000001
        """
        if symbol.startswith('sh.'):
            return symbol.replace('sh.', 'SH')
        elif symbol.startswith('sz.'):
            return symbol.replace('sz.', 'SZ')
        elif symbol.startswith('bj.'):
            return symbol.replace('bj.', 'BJ')
        else:
            # 如果不是标准格式，尝试猜测
            if symbol.startswith('6'):
                return 'SH' + symbol
            else:
                return 'SZ' + symbol

    def format_symbol_from_akshare(self, symbol: str) -> str:
        """
        转换股票代码格式回数据库格式
        SH600519 -> sh.600519
        SZ000001 -> sz.000001
        """
        if symbol.startswith('SH'):
            return 'sh.' + symbol[2:]
        elif symbol.startswith('SZ'):
            return 'sz.' + symbol[2:]
        elif symbol.startswith('BJ'):
            return 'bj.' + symbol[2:]
        else:
            return symbol

    def get_all_stocks(self) -> List[str]:
        """
        获取所有需要抓取财务报表的股票列表
        从stock_daily表中获取有日线数据的股票
        """
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                # 获取有日线数据的股票（去重）
                cursor.execute("""
                    SELECT DISTINCT symbol
                    FROM stock_daily
                    ORDER BY symbol
                """)
                results = cursor.fetchall()

                stocks = [row['symbol'] for row in results]
                print(f"[列表] 从数据库获取到 {len(stocks)} 只有日线数据的股票")
                return stocks
        except Exception as e:
            print(f"[错误] 获取股票列表失败: {e}")
            return []

    def fetch_income_statement(self, ak_symbol: str) -> Optional[pd.DataFrame]:
        """
        抓取利润表数据
        ak.stock_profit_sheet_by_report_em(symbol='SH600519')
        """
        try:
            print(f"  抓取利润表: {ak_symbol}")
            df = ak.stock_profit_sheet_by_report_em(symbol=ak_symbol)

            if df is None or df.empty:
                print(f"  利润表无数据: {ak_symbol}")
                return None

            print(f"  利润表获取成功: {ak_symbol} ({len(df)} 行)")
            return df

        except Exception as e:
            print(f"  抓取利润表失败: {ak_symbol}, 错误: {e}")
            return None

    def fetch_balance_sheet(self, ak_symbol: str) -> Optional[pd.DataFrame]:
        """
        抓取资产负债表数据
        ak.stock_balance_sheet_by_report_em(symbol='SH600519')
        """
        try:
            print(f"  抓取资产负债表: {ak_symbol}")
            df = ak.stock_balance_sheet_by_report_em(symbol=ak_symbol)

            if df is None or df.empty:
                print(f"  资产负债表无数据: {ak_symbol}")
                return None

            print(f"  资产负债表获取成功: {ak_symbol} ({len(df)} 行)")
            return df

        except Exception as e:
            print(f"  抓取资产负债表失败: {ak_symbol}, 错误: {e}")
            return None

    def fetch_cashflow_statement(self, ak_symbol: str) -> Optional[pd.DataFrame]:
        """
        抓取现金流量表数据
        ak.stock_cash_flow_sheet_by_report_em(symbol='SH600519')
        """
        try:
            print(f"  抓取现金流量表: {ak_symbol}")
            df = ak.stock_cash_flow_sheet_by_report_em(symbol=ak_symbol)

            if df is None or df.empty:
                print(f"  现金流量表无数据: {ak_symbol}")
                return None

            print(f"  现金流量表获取成功: {ak_symbol} ({len(df)} 行)")
            return df

        except Exception as e:
            print(f"  抓取现金流量表失败: {ak_symbol}, 错误: {e}")
            return None

    def filter_report_type(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        过滤报告类型，只保留年报和半年报
        按报告日期判断：-12-31 为年报，-06-30 为半年报
        """
        if df is None or df.empty:
            return df

        # 查找报告日期列
        date_columns = []
        for col in df.columns:
            if 'date' in col.lower() or '日期' in col or '报告期' in col or 'REPORT_DATE' in col:
                date_columns.append(col)

        if not date_columns:
            print(f"  警告: 未找到报告日期列，列名: {list(df.columns)}")
            return df

        date_col = date_columns[0]
        print(f"  使用日期列: {date_col}")

        # 过滤年报和半年报
        filtered_rows = []
        for idx, row in df.iterrows():
            date_val = row[date_col]
            date_str = str(date_val)
            # 处理可能包含时间的日期字符串
            if ' ' in date_str:
                date_part = date_str.split(' ')[0]
            else:
                date_part = date_str

            # 检查是否是年报（XXXX-12-31）或半年报（XXXX-06-30）
            if date_part.endswith('-12-31'):
                filtered_rows.append(row)
            elif date_part.endswith('-06-30'):
                filtered_rows.append(row)

        if filtered_rows:
            filtered_df = pd.DataFrame(filtered_rows)
            print(f"  报告类型过滤: 原始 {len(df)} 行 -> 保留 {len(filtered_df)} 行（年报+半年报）")
            return filtered_df
        else:
            print(f"  警告: 未找到年报或半年报数据")
            return df

    def extract_income_data(self, df: pd.DataFrame, code: str) -> List[Dict]:
        """
        从利润表数据中提取关键字段
        """
        records = []

        if df is None or df.empty:
            return records

        try:
            # 需要的字段映射（根据akshare返回的实际字段名调整）
            for idx, row in df.iterrows():
                record = {
                    'code': code,
                    'report_date': None,
                    'report_type': None,
                    'revenue': None,       # 营业收入
                    'gross_profit': None,  # 毛利润
                    'net_profit': None,    # 净利润
                }

                # 查找报告日期列
                date_col = None
                for col in df.columns:
                    if 'date' in col.lower() or '日期' in col or '报告期' in col or 'REPORT_DATE' in col:
                        date_col = col
                        break

                if date_col:
                    report_date_val = row[date_col]
                    if isinstance(report_date_val, str):
                        # 处理可能包含时间的日期字符串
                        date_str = str(report_date_val)
                        if ' ' in date_str:
                            date_part = date_str.split(' ')[0]
                        else:
                            date_part = date_str

                        try:
                            record['report_date'] = pd.to_datetime(date_part).date()
                            # 根据日期判断报告类型
                            if date_part.endswith('-12-31'):
                                record['report_type'] = '年报'
                            elif date_part.endswith('-06-30'):
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                    elif isinstance(report_date_val, pd.Timestamp):
                        # 如果是Timestamp类型
                        try:
                            record['report_date'] = report_date_val.date()
                            # 根据月份和日期判断报告类型
                            if report_date_val.month == 12 and report_date_val.day == 31:
                                record['report_type'] = '年报'
                            elif report_date_val.month == 6 and report_date_val.day == 30:
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                else:
                    record['report_date'] = None
                    record['report_type'] = None

                # 提取财务数据
                # 营业收入 - 根据akshare实际列名调整
                for col in ['TOTAL_OPERATE_INCOME', 'OPERATE_INCOME', 'REVENUE', '营业收入', '营业总收入', 'TOI_OTHER']:
                    if col in df.columns and pd.notna(row[col]):
                        record['revenue'] = float(row[col])
                        break

                # 毛利润 - akshare可能没有直接字段，尝试从其他字段计算或查找
                # 可以使用营业利润 OPERATE_PROFIT 作为替代
                for col in ['OPERATE_PROFIT', 'GROSS_PROFIT', '毛利润', '营业毛利润', '营业利润']:
                    if col in df.columns and pd.notna(row[col]):
                        record['gross_profit'] = float(row[col])
                        break
                # 如果找不到毛利润，可以留空

                # 净利润
                for col in ['NETPROFIT', 'PARENT_NETPROFIT', '净利润', '归属母公司股东的净利润', 'NET_PROFIT', 'CONTINUED_NETPROFIT']:
                    if col in df.columns and pd.notna(row[col]):
                        record['net_profit'] = float(row[col])
                        break

                # 只保存有报告日期和类型的数据
                if record['report_date'] and record['report_type']:
                    records.append(record)

            print(f"  提取利润表数据: {len(records)} 条有效记录")
            return records

        except Exception as e:
            print(f"  提取利润表数据失败: {e}")
            return []

    def extract_balance_data(self, df: pd.DataFrame, code: str) -> List[Dict]:
        """
        从资产负债表数据中提取关键字段
        """
        records = []

        if df is None or df.empty:
            return records

        try:
            for idx, row in df.iterrows():
                record = {
                    'code': code,
                    'report_date': None,
                    'report_type': None,
                    'total_assets': None,      # 总资产
                    'total_liabilities': None, # 总负债
                    'net_assets': None,        # 净资产
                }

                # 查找报告日期列
                date_col = None
                for col in df.columns:
                    if 'date' in col.lower() or '日期' in col or '报告期' in col or 'REPORT_DATE' in col:
                        date_col = col
                        break

                if date_col:
                    report_date_val = row[date_col]
                    if isinstance(report_date_val, str):
                        # 处理可能包含时间的日期字符串
                        date_str = str(report_date_val)
                        if ' ' in date_str:
                            date_part = date_str.split(' ')[0]
                        else:
                            date_part = date_str

                        try:
                            record['report_date'] = pd.to_datetime(date_part).date()
                            # 根据日期判断报告类型
                            if date_part.endswith('-12-31'):
                                record['report_type'] = '年报'
                            elif date_part.endswith('-06-30'):
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                    elif isinstance(report_date_val, pd.Timestamp):
                        # 如果是Timestamp类型
                        try:
                            record['report_date'] = report_date_val.date()
                            # 根据月份和日期判断报告类型
                            if report_date_val.month == 12 and report_date_val.day == 31:
                                record['report_type'] = '年报'
                            elif report_date_val.month == 6 and report_date_val.day == 30:
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                else:
                    record['report_date'] = None
                    record['report_type'] = None

                # 提取财务数据
                # 总资产 - 根据akshare实际列名调整
                for col in ['TOTAL_ASSETS', 'ASSETS', '总资产', '资产总计', 'ASSET_TOTAL']:
                    if col in df.columns and pd.notna(row[col]):
                        record['total_assets'] = float(row[col])
                        break

                # 总负债 - 根据akshare实际列名调整
                for col in ['TOTAL_LIABILITIES', 'LIABILITIES', '总负债', '负债合计', 'LIABILITY_TOTAL']:
                    if col in df.columns and pd.notna(row[col]):
                        record['total_liabilities'] = float(row[col])
                        break

                # 净资产（所有者权益合计） - 根据akshare实际列名调整
                for col in ['TOTAL_EQUITY', 'NET_ASSETS', 'EQUITY', '净资产', '所有者权益合计', '股东权益合计', 'EQUITY_TOTAL']:
                    if col in df.columns and pd.notna(row[col]):
                        record['net_assets'] = float(row[col])
                        break

                # 只保存有报告日期和类型的数据
                if record['report_date'] and record['report_type']:
                    records.append(record)

            print(f"  提取资产负债表数据: {len(records)} 条有效记录")
            return records

        except Exception as e:
            print(f"  提取资产负债表数据失败: {e}")
            return []

    def extract_cashflow_data(self, df: pd.DataFrame, code: str) -> List[Dict]:
        """
        从现金流量表数据中提取关键字段
        """
        records = []

        if df is None or df.empty:
            return records

        try:
            for idx, row in df.iterrows():
                record = {
                    'code': code,
                    'report_date': None,
                    'report_type': None,
                    'operating_cashflow': None,  # 经营性现金流
                    'investing_cashflow': None,  # 投资性现金流
                    'financing_cashflow': None,  # 筹资性现金流
                }

                # 查找报告日期列
                date_col = None
                for col in df.columns:
                    if 'date' in col.lower() or '日期' in col or '报告期' in col or 'REPORT_DATE' in col:
                        date_col = col
                        break

                if date_col:
                    report_date_val = row[date_col]
                    if isinstance(report_date_val, str):
                        # 处理可能包含时间的日期字符串
                        date_str = str(report_date_val)
                        if ' ' in date_str:
                            date_part = date_str.split(' ')[0]
                        else:
                            date_part = date_str

                        try:
                            record['report_date'] = pd.to_datetime(date_part).date()
                            # 根据日期判断报告类型
                            if date_part.endswith('-12-31'):
                                record['report_type'] = '年报'
                            elif date_part.endswith('-06-30'):
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                    elif isinstance(report_date_val, pd.Timestamp):
                        # 如果是Timestamp类型
                        try:
                            record['report_date'] = report_date_val.date()
                            # 根据月份和日期判断报告类型
                            if report_date_val.month == 12 and report_date_val.day == 31:
                                record['report_type'] = '年报'
                            elif report_date_val.month == 6 and report_date_val.day == 30:
                                record['report_type'] = '半年报'
                            else:
                                record['report_type'] = '其他'
                        except:
                            record['report_date'] = None
                            record['report_type'] = None
                else:
                    record['report_date'] = None
                    record['report_type'] = None

                # 提取财务数据
                # 经营性现金流 - 根据akshare实际列名调整
                for col in ['NETCASH_OPERATE', 'OPERATING_CASHFLOW', 'NET_CASH_FLOWS_FROM_OPERATING_ACTIVITIES',
                          '经营活动产生的现金流量净额', '经营性现金流量净额']:
                    if col in df.columns and pd.notna(row[col]):
                        record['operating_cashflow'] = float(row[col])
                        break

                # 投资性现金流 - 根据akshare实际列名调整
                for col in ['NETCASH_INVEST', 'INVESTING_CASHFLOW', 'NET_CASH_FLOWS_FROM_INVESTING_ACTIVITIES',
                          '投资活动产生的现金流量净额', '投资性现金流量净额']:
                    if col in df.columns and pd.notna(row[col]):
                        record['investing_cashflow'] = float(row[col])
                        break

                # 筹资性现金流 - 根据akshare实际列名调整
                for col in ['NETCASH_FINANCE', 'FINANCING_CASHFLOW', 'NET_CASH_FLOWS_FROM_FINANCING_ACTIVITIES',
                          '筹资活动产生的现金流量净额', '筹资性现金流量净额']:
                    if col in df.columns and pd.notna(row[col]):
                        record['financing_cashflow'] = float(row[col])
                        break

                # 只保存有报告日期和类型的数据
                if record['report_date'] and record['report_type']:
                    records.append(record)

            print(f"  提取现金流量表数据: {len(records)} 条有效记录")
            return records

        except Exception as e:
            print(f"  提取现金流量表数据失败: {e}")
            return []

    def save_income_data(self, records: List[Dict]) -> int:
        """
        保存利润表数据到数据库
        返回保存的记录数
        """
        if not records or not self.connection:
            return 0

        saved_count = 0
        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO financial_income
                    (code, report_date, report_type, revenue, gross_profit, net_profit)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    revenue = VALUES(revenue),
                    gross_profit = VALUES(gross_profit),
                    net_profit = VALUES(net_profit)
                """

                for record in records:
                    cursor.execute(sql, (
                        record['code'],
                        record['report_date'],
                        record['report_type'],
                        record['revenue'],
                        record['gross_profit'],
                        record['net_profit']
                    ))
                    saved_count += 1

                self.connection.commit()

            print(f"  保存利润表数据: {saved_count} 条")
            return saved_count

        except Exception as e:
            print(f"  保存利润表数据失败: {e}")
            self.connection.rollback()
            return 0

    def save_balance_data(self, records: List[Dict]) -> int:
        """
        保存资产负债表数据到数据库
        返回保存的记录数
        """
        if not records or not self.connection:
            return 0

        saved_count = 0
        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO financial_balance
                    (code, report_date, report_type, total_assets, total_liabilities, net_assets)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    total_assets = VALUES(total_assets),
                    total_liabilities = VALUES(total_liabilities),
                    net_assets = VALUES(net_assets)
                """

                for record in records:
                    cursor.execute(sql, (
                        record['code'],
                        record['report_date'],
                        record['report_type'],
                        record['total_assets'],
                        record['total_liabilities'],
                        record['net_assets']
                    ))
                    saved_count += 1

                self.connection.commit()

            print(f"  保存资产负债表数据: {saved_count} 条")
            return saved_count

        except Exception as e:
            print(f"  保存资产负债表数据失败: {e}")
            self.connection.rollback()
            return 0

    def save_cashflow_data(self, records: List[Dict]) -> int:
        """
        保存现金流量表数据到数据库
        返回保存的记录数
        """
        if not records or not self.connection:
            return 0

        saved_count = 0
        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO financial_cashflow
                    (code, report_date, report_type, operating_cashflow, investing_cashflow, financing_cashflow)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    operating_cashflow = VALUES(operating_cashflow),
                    investing_cashflow = VALUES(investing_cashflow),
                    financing_cashflow = VALUES(financing_cashflow)
                """

                for record in records:
                    cursor.execute(sql, (
                        record['code'],
                        record['report_date'],
                        record['report_type'],
                        record['operating_cashflow'],
                        record['investing_cashflow'],
                        record['financing_cashflow']
                    ))
                    saved_count += 1

                self.connection.commit()

            print(f"  保存现金流量表数据: {saved_count} 条")
            return saved_count

        except Exception as e:
            print(f"  保存现金流量表数据失败: {e}")
            self.connection.rollback()
            return 0

    def check_existing_data(self, code: str) -> Tuple[int, int, int]:
        """
        检查数据库中已存在的财务报表数据
        返回：(利润表记录数, 资产负债表记录数, 现金流量表记录数)
        """
        if not self.connection:
            return 0, 0, 0

        try:
            with self.connection.cursor() as cursor:
                # 检查利润表
                cursor.execute("SELECT COUNT(*) as cnt FROM financial_income WHERE code = %s", (code,))
                income_count = cursor.fetchone()['cnt']

                # 检查资产负债表
                cursor.execute("SELECT COUNT(*) as cnt FROM financial_balance WHERE code = %s", (code,))
                balance_count = cursor.fetchone()['cnt']

                # 检查现金流量表
                cursor.execute("SELECT COUNT(*) as cnt FROM financial_cashflow WHERE code = %s", (code,))
                cashflow_count = cursor.fetchone()['cnt']

                return income_count, balance_count, cashflow_count

        except Exception as e:
            print(f"  检查已有数据失败: {e}")
            return 0, 0, 0

    def process_single_stock(self, symbol: str) -> Tuple[bool, str]:
        """
        处理单只股票的财务报表数据
        返回：(是否成功, 错误信息)
        """
        print(f"\n处理股票: {symbol}")

        # 转换股票代码格式
        ak_symbol = self.format_symbol_for_akshare(symbol)

        # 检查数据库中是否已有数据
        income_count, balance_count, cashflow_count = self.check_existing_data(symbol)
        print(f"  已有数据 - 利润表: {income_count} 条, 资产负债表: {balance_count} 条, 现金流量表: {cashflow_count} 条")

        # 如果三张表都有数据（至少各1条），则跳过
        if income_count > 0 and balance_count > 0 and cashflow_count > 0:
            print(f"  跳过: {symbol} 已有财务报表数据")
            self.stats['skipped'] += 1
            return True, "已有数据"

        # 抓取三大财务报表
        retry_count = 0
        while retry_count < self.config['max_retries']:
            try:
                # 抓取利润表
                income_df = self.fetch_income_statement(ak_symbol)
                if income_df is not None:
                    income_df = self.filter_report_type(income_df)
                    income_records = self.extract_income_data(income_df, symbol)
                else:
                    income_records = []

                # 抓取资产负债表
                balance_df = self.fetch_balance_sheet(ak_symbol)
                if balance_df is not None:
                    balance_df = self.filter_report_type(balance_df)
                    balance_records = self.extract_balance_data(balance_df, symbol)
                else:
                    balance_records = []

                # 抓取现金流量表
                cashflow_df = self.fetch_cashflow_statement(ak_symbol)
                if cashflow_df is not None:
                    cashflow_df = self.filter_report_type(cashflow_df)
                    cashflow_records = self.extract_cashflow_data(cashflow_df, symbol)
                else:
                    cashflow_records = []

                # 保存数据
                income_saved = self.save_income_data(income_records)
                balance_saved = self.save_balance_data(balance_records)
                cashflow_saved = self.save_cashflow_data(cashflow_records)

                # 更新统计
                self.stats['income_records'] += income_saved
                self.stats['balance_records'] += balance_saved
                self.stats['cashflow_records'] += cashflow_saved

                # 判断是否成功
                if income_saved > 0 or balance_saved > 0 or cashflow_saved > 0:
                    print(f"  成功保存: {symbol} - 利润表:{income_saved}, 资产负债表:{balance_saved}, 现金流量表:{cashflow_saved}")
                    self.stats['success'] += 1
                    return True, ""
                else:
                    print(f"  无有效数据: {symbol}")
                    self.stats['failed'] += 1
                    return False, "无有效数据"

            except Exception as e:
                retry_count += 1
                if retry_count < self.config['max_retries']:
                    print(f"  第{retry_count}次重试: {symbol}, 错误: {e}")
                    time.sleep(2)
                else:
                    error_msg = f"重试{self.config['max_retries']}次后失败: {e}"
                    print(f"  {error_msg}")
                    self.stats['failed'] += 1
                    return False, error_msg

        return False, "未知错误"

    def load_progress(self) -> set:
        """读取已完成的股票代码"""
        done = set()
        if os.path.exists(self.progress_log):
            with open(self.progress_log, 'r', encoding='utf-8') as f:
                for line in f:
                    code = line.strip()
                    if code:
                        done.add(code)
        return done

    def save_progress(self, symbol: str):
        """将完成的股票写入进度文件"""
        os.makedirs('data', exist_ok=True)
        with open(self.progress_log, 'a', encoding='utf-8') as f:
            f.write(symbol + '\n')

    def log_failed_stock(self, symbol: str, error: str):
        """记录失败股票到日志文件"""
        try:
            log_file = 'data/failed_financial.log'
            os.makedirs('data', exist_ok=True)

            with open(log_file, 'a', encoding='utf-8') as f:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"[{timestamp}] {symbol} | 错误: {error}\n")

            self.stats['failed_stocks'].append({'symbol': symbol, 'error': error})

        except Exception as e:
            print(f"[错误] 记录失败日志失败: {e}")

    def run_test(self, test_symbol: str = 'sh.600519'):
        """
        测试单只股票，验证字段和数据正确性
        """
        print("=" * 80)
        print("=== 单只股票测试模式 ===")
        print("=" * 80)

        print(f"测试股票: {test_symbol}")
        ak_symbol = self.format_symbol_for_akshare(test_symbol)
        print(f"转换后代码: {ak_symbol}")

        # 抓取数据
        print(f"\n1. 抓取利润表...")
        income_df = self.fetch_income_statement(ak_symbol)
        if income_df is not None:
            print(f"利润表字段: {list(income_df.columns)}")
            print(f"利润表前3行:")
            print(income_df.head(3).to_string())

            # 过滤和提取
            filtered_income = self.filter_report_type(income_df)
            income_records = self.extract_income_data(filtered_income, test_symbol)
            print(f"提取的利润表记录: {len(income_records)} 条")
            if income_records:
                print("第一条记录:")
                print(income_records[0])

        print(f"\n2. 抓取资产负债表...")
        balance_df = self.fetch_balance_sheet(ak_symbol)
        if balance_df is not None:
            print(f"资产负债表字段: {list(balance_df.columns)}")
            print(f"资产负债表前3行:")
            print(balance_df.head(3).to_string())

            filtered_balance = self.filter_report_type(balance_df)
            balance_records = self.extract_balance_data(filtered_balance, test_symbol)
            print(f"提取的资产负债表记录: {len(balance_records)} 条")
            if balance_records:
                print("第一条记录:")
                print(balance_records[0])

        print(f"\n3. 抓取现金流量表...")
        cashflow_df = self.fetch_cashflow_statement(ak_symbol)
        if cashflow_df is not None:
            print(f"现金流量表字段: {list(cashflow_df.columns)}")
            print(f"现金流量表前3行:")
            print(cashflow_df.head(3).to_string())

            filtered_cashflow = self.filter_report_type(cashflow_df)
            cashflow_records = self.extract_cashflow_data(filtered_cashflow, test_symbol)
            print(f"提取的现金流量表记录: {len(cashflow_records)} 条")
            if cashflow_records:
                print("第一条记录:")
                print(cashflow_records[0])

        print("\n" + "=" * 80)
        print("测试完成!")
        print("=" * 80)

    def run_full_fetch(self):
        """
        运行全量抓取
        """
        print("=" * 80)
        print("=== 全量财务报表抓取 ===")
        print("=" * 80)

        # 获取股票列表
        stocks = self.get_all_stocks()
        if not stocks:
            print("[错误] 无法获取股票列表")
            return

        self.stats['total_stocks'] = len(stocks)
        self.stats['start_time'] = time.time()

        print(f"[开始] 开始抓取财务报表，共 {len(stocks)} 只股票")
        print(f"[配置] 每只股票间隔: {self.config['request_interval']}秒")
        print(f"[配置] 最大重试次数: {self.config['max_retries']}次")
        print(f"[配置] 批次大小: {self.config['batch_size']}只")
        print(f"[配置] 批次间隔: {self.config['batch_pause']}秒")
        print("-" * 80)

        # 处理每只股票
        # 加载已完成的股票
        done_stocks = self.load_progress()
        skipped = len([s for s in stocks if s in done_stocks])
        stocks = [s for s in stocks if s not in done_stocks]
        print(f"[续传] 已完成: {skipped} 只，剩余待处理: {len(stocks)} 只")
        self.stats['total_stocks'] = len(stocks)

        for i, symbol in enumerate(stocks):
            self.stats['processed'] += 1

            # 显示进度
            progress = (self.stats['processed'] / self.stats['total_stocks']) * 100
            print(f"\n[{self.stats['processed']}/{self.stats['total_stocks']}] {progress:.1f}% - {symbol}")

            # 处理单只股票
            success, error_msg = self.process_single_stock(symbol)
            if success:
                self.save_progress(symbol)

            # 记录失败
            if not success:
                self.log_failed_stock(symbol, error_msg)

            # 频率控制
            if i < len(stocks) - 1:  # 最后一只股票不需要等待
                time.sleep(self.config['request_interval'])

            # 批次暂停
            if (i + 1) % self.config['batch_size'] == 0 and (i + 1) < len(stocks):
                print(f"[暂停] 已处理 {i + 1} 只股票，休息{self.config['batch_pause']}秒...")
                time.sleep(self.config['batch_pause'])

        # 打印统计摘要
        self._print_summary()

    def _print_summary(self):
        """打印汇总统计"""
        elapsed = time.time() - self.stats['start_time']
        elapsed_str = self._format_time(elapsed)

        print("\n" + "=" * 80)
        print("[统计] 财务报表抓取完成!")
        print("=" * 80)
        print(f"[总计] 处理股票: {self.stats['total_stocks']} 只")
        print(f"[成功] 成功处理: {self.stats['success']} 只")
        print(f"[失败] 处理失败: {self.stats['failed']} 只")
        print(f"[跳过] 跳过已有: {self.stats['skipped']} 只")
        print(f"[记录] 利润表记录: {self.stats['income_records']} 条")
        print(f"[记录] 资产负债表记录: {self.stats['balance_records']} 条")
        print(f"[记录] 现金流量表记录: {self.stats['cashflow_records']} 条")

        success_rate = (self.stats['success'] / self.stats['total_stocks'] * 100) if self.stats['total_stocks'] > 0 else 0
        print(f"[成功率] 抓取成功率: {success_rate:.2f}%")

        if self.stats['failed'] > 0:
            print(f"[日志] 失败列表详见: data/failed_financial.log")

        print(f"[时间] 总耗时: {elapsed_str}")
        print("=" * 80)

        # 显示部分失败股票
        if self.stats['failed_stocks']:
            print("部分失败股票:")
            for failed in self.stats['failed_stocks'][:10]:
                print(f"  {failed['symbol']}: {failed['error']}")

    def _format_time(self, seconds: float) -> str:
        """格式化时间（秒 -> 时分秒）"""
        if seconds < 60:
            return f"{int(seconds)}秒"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            secs = int(seconds % 60)
            return f"{minutes}分{secs}秒"
        else:
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            return f"{hours}时{minutes}分"


def main():
    """主函数"""
    print("=" * 80)
    print("=== A股财务报表抓取工具 ===")
    print("=" * 80)

    try:
        # 初始化抓取器
        fetcher = FinancialDataFetcher()

        # 注册Ctrl+C中断处理
        import signal
        def signal_handler(sig, frame):
            print("\n\n[警告] 用户中断，正在退出...")
            fetcher.close()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)

        # 解析命令行参数
        import sys
        if len(sys.argv) > 1:
            command = sys.argv[1].lower()

            if command == 'test':
                # 测试单只股票
                test_symbol = sys.argv[2] if len(sys.argv) > 2 else 'sh.600519'
                fetcher.run_test(test_symbol)

            elif command == 'fetch':
                # 全量抓取
                fetcher.run_full_fetch()

            elif command == 'help':
                print("\n使用方式:")
                print("  python fetch_annual_report.py test [symbol]  # 测试单只股票")
                print("  python fetch_annual_report.py fetch         # 全量抓取")
                print("\n示例:")
                print("  python fetch_annual_report.py test           # 测试 sh.600519")
                print("  python fetch_annual_report.py test sz.000001 # 测试 sz.000001")
                print("  python fetch_annual_report.py fetch          # 全量抓取")

            else:
                print(f"未知命令: {command}")
                print("使用 'python fetch_annual_report.py help' 查看帮助")

        else:
            # 默认显示帮助
            print("\n请指定命令:")
            print("  python fetch_annual_report.py test [symbol]  # 测试单只股票")
            print("  python fetch_annual_report.py fetch         # 全量抓取")
            print("\n示例:")
            print("  python fetch_annual_report.py test           # 测试 sh.600519")
            print("  python fetch_annual_report.py fetch          # 全量抓取")

        # 关闭数据库连接
        fetcher.close()

    except Exception as e:
        print(f"[错误] 程序异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()