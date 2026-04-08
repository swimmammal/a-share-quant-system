#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
因子计算引擎 - 计算23个量化因子并存入数据库

因子列表:
1. size: 市值自然对数
2. beta_21d: 过去21日个股收益率对中证800回归的beta值
3. momentum_1m: 过去21日收益率
4. momentum_6m: 过去126日收益率 - 过去21日收益率
5. reversal_5d: 过去5日收益率取负
6. volatility_1m: 过去21日收益率标准差
7. volatility_3m: 过去63日收益率标准差
8. turnover_3m: 过去63日换手率均值
9. value_ep: 1/pe_ttm
10. value_bp: 1/pb_mrq
11. value_sp: 1/ps_ttm
12. growth_revenue: 最近报告期营收同比增速
13. growth_netprofit: 最近报告期净利润同比增速
14. roe: net_profit / net_assets
15. gross_margin: gross_profit / revenue
16. cashflow_quality: operating_cashflow / net_profit
17. leverage: 杠杆因子 (total_liabilities / total_assets)
18. midcap: 非线性规模/中市值因子 (size^3 对 size 的回归残差)
19. ltreversal: 长期反转因子 (过去252日收益率 - 过去21日收益率)
20. earningvar: 盈利变异性因子 (net_profit标准差/均值)
21. margin_flow: 融资杠杆资金流向因子 (过去21日融资净买入均值 / 过去21日融资余额均值)

因子标准化:
1. MAD去极值: 超过中位数±5倍MAD截断
2. 市值加权标准化: 减去市值加权均值，除以标准差
"""

import pymysql
import pandas as pd
import numpy as np
import os
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv
import argparse
import logging

# 加载环境变量
load_dotenv()

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class FactorCalculator:
    """因子计算引擎"""

    # 因子定义
    FACTORS = [
        'size',
        'beta_21d',
        'momentum_1m',
        'momentum_6m',
        'reversal_5d',
        'volatility_1m',
        'volatility_3m',
        'turnover_3m',
        'value_ep',
        'value_bp',
        'value_sp',
        'growth_revenue',
        'growth_netprofit',
        'roe',
        'gross_margin',
        'cashflow_quality',
        'leverage',
        'midcap',
        'ltreversal',
        'earningvar',
        'margin_flow'
    ]


    def __init__(self, outlier_config=None):
        """初始化因子计算器

        Args:
            outlier_config: 极端值处理配置字典
                - method: 'winsorize'|'remove'|'flag' (默认: 'winsorize')
                - z_score_threshold: z-score阈值 (默认: 3.0)
                - iqr_multiplier: IQR倍数 (默认: 3.0)
                - record_stats: 是否记录统计信息 (默认: True)
        """
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        # 极端值处理配置
        default_config = {
            'method': 'winsorize',  # 'winsorize', 'remove', 'flag'
            'z_score_threshold': 3.0,
            'iqr_multiplier': 3.0,
            'record_stats': True
        }
        if outlier_config:
            default_config.update(outlier_config)
        self.outlier_config = default_config

        self.connection = None
        self.connect()

        # 初始化因子表
        self.init_factor_table()

        # 初始化极端值统计表
        self.init_outlier_stats_table()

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
            logger.info(f"数据库连接成功: {self.database}")
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            logger.info("数据库连接已关闭")

    def init_factor_table(self):
        """初始化因子值表"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS factor_values (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        factor_name VARCHAR(50) NOT NULL,
                        factor_value DECIMAL(20,6),
                        UNIQUE KEY uk_code_date_factor (code, trade_date, factor_name),
                        INDEX idx_date_factor (trade_date, factor_name)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                self.connection.commit()
                logger.info("因子值表初始化完成")
        except Exception as e:
            logger.error(f"初始化因子值表失败: {e}")

    def init_outlier_stats_table(self):
        """初始化极端值统计表"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS factor_outlier_stats (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        trade_date DATE NOT NULL,
                        factor_name VARCHAR(50) NOT NULL,
                        outlier_count INT NOT NULL,
                        outlier_rate DECIMAL(10,6),
                        mean_value DECIMAL(20,6),
                        std_value DECIMAL(20,6),
                        q1_value DECIMAL(20,6),
                        q3_value DECIMAL(20,6),
                        iqr_value DECIMAL(20,6),
                        lower_bound DECIMAL(20,6),
                        upper_bound DECIMAL(20,6),
                        outlier_codes TEXT,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        INDEX idx_date_factor (trade_date, factor_name)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                self.connection.commit()
                logger.info("极端值统计表初始化完成")
        except Exception as e:
            logger.error(f"初始化极端值统计表失败: {e}")

    def save_factor_values(self, factor_df):
        """
        保存因子值到数据库

        Parameters:
        -----------
        factor_df : pandas.DataFrame
            因子值DataFrame，需要包含以下列:
            - code: 股票代码
            - trade_date: 交易日
            - factor_name: 因子名称
            - factor_value: 因子值
        """
        if not self.connection or factor_df is None or factor_df.empty:
            return False

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO factor_values (code, trade_date, factor_name, factor_value)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    factor_value = VALUES(factor_value)
                """

                # 准备批量插入数据
                data = []
                for _, row in factor_df.iterrows():
                    data.append((
                        row['code'],
                        row['trade_date'],
                        row['factor_name'],
                        float(row['factor_value']) if not pd.isna(row['factor_value']) else None
                    ))

                # 批量插入
                cursor.executemany(sql, data)
                saved_count = len(data)
                self.connection.commit()
                logger.info(f"因子值已保存: {saved_count}条")
                return True
        except Exception as e:
            logger.error(f"保存因子值失败: {e}")
            self.connection.rollback()
            return False

    def get_daily_data(self, trade_date):
        """
        获取指定交易日的股票日线数据

        Parameters:
        -----------
        trade_date : str
            交易日，格式: 'YYYY-MM-DD'

        Returns:
        --------
        pandas.DataFrame
            日线数据
        """
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT symbol AS code, trade_date, close, volume, turn,
                           pe_ttm, pb_mrq, ps_ttm
                    FROM stock_daily
                    WHERE trade_date = %s
                    ORDER BY symbol
                """
                cursor.execute(sql, (trade_date,))
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    return df
                else:
                    logger.warning(f"交易日 {trade_date} 无数据")
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取日线数据失败: {e}")
            return None

    def get_market_cap_data(self, codes, trade_date):
        """
        从stock_market_cap表读取真实市值数据

        Parameters:
        -----------
        codes : list
            股票代码列表
        trade_date : str
            截面日

        Returns:
        --------
        dict
            {code: total_market_cap} 字典
            对每只股票查询 trade_date <= 截面日的最近一条市值记录
            如果没有找到记录，则不在字典中
        """
        if not self.connection or not codes:
            return {}

        try:
            placeholders = ','.join(['%s'] * len(codes))
            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT code, trade_date, total_market_cap
                    FROM stock_market_cap
                    WHERE code IN ({placeholders})
                    AND trade_date <= %s
                    ORDER BY code, trade_date DESC
                """
                params = codes + [trade_date]
                cursor.execute(sql, params)
                results = cursor.fetchall()

                cap_dict = {}
                # 按code分组，取最近的一条记录
                current_code = None
                for row in results:
                    code = row['code']
                    if code != current_code:
                        try:
                            cap_dict[code] = float(row['total_market_cap'])
                        except (ValueError, TypeError):
                            cap_dict[code] = np.nan
                        current_code = code

                return cap_dict
        except Exception as e:
            logger.error(f"获取市值数据失败: {e}")
            return {}

    def get_historical_daily_data(self, codes, start_date, end_date):
        """
        获取多只股票的历史日线数据

        Parameters:
        -----------
        codes : list
            股票代码列表
        start_date : str
            开始日期
        end_date : str
            结束日期

        Returns:
        --------
        pandas.DataFrame
            历史日线数据
        """
        if not self.connection or not codes:
            return pd.DataFrame()

        try:
            # 构造IN查询
            placeholders = ','.join(['%s'] * len(codes))
            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT symbol AS code, trade_date, close, volume, turn,
                           pe_ttm, pb_mrq, ps_ttm
                    FROM stock_daily
                    WHERE symbol IN ({placeholders})
                    AND trade_date BETWEEN %s AND %s
                    ORDER BY symbol, trade_date
                """
                params = codes + [start_date, end_date]
                cursor.execute(sql, params)
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    return df
                else:
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取历史日线数据失败: {e}")
            return pd.DataFrame()

    def get_market_index_data(self, index_code='sh.000906', start_date=None, end_date=None):
        """
        获取市场指数数据

        Parameters:
        -----------
        index_code : str
            指数代码，默认中证800
        start_date : str
            开始日期
        end_date : str
            结束日期

        Returns:
        --------
        pandas.DataFrame
            指数数据
        """
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT trade_date, close
                    FROM stock_daily
                    WHERE symbol = %s
                """
                params = [index_code]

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
                    logger.warning(f"指数 {index_code} 无数据")
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取指数数据失败: {e}")
            return None

    def get_financial_data(self, codes, trade_date=None):
        """
        获取财务数据（仅截面日之前已公布的数据）

        Parameters:
        -----------
        codes : list
            股票代码列表
        trade_date : str
            截面日，只返回该日期之前已披露的财务数据
            如果为None则获取所有数据（不推荐）

        Returns:
        --------
        pandas.DataFrame
            财务数据
        """
        if not self.connection or not codes:
            return pd.DataFrame()

        try:
            placeholders = ','.join(['%s'] * len(codes))
            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT fi.code, fi.report_date, fi.report_type,
                           fi.revenue, fi.gross_profit, fi.net_profit,
                           fb.total_assets, fb.total_liabilities, fb.net_assets,
                           fc.operating_cashflow
                    FROM financial_income fi
                    LEFT JOIN financial_balance fb ON
                        fi.code = fb.code
                        AND fi.report_date = fb.report_date
                        AND fi.report_type = fb.report_type
                    LEFT JOIN financial_cashflow fc ON
                        fi.code = fc.code
                        AND fi.report_date = fc.report_date
                        AND fi.report_type = fc.report_type
                    WHERE fi.code IN ({placeholders})
                """
                params = codes

                if trade_date:
                    # 保守处理：统一要求 report_date <= trade_date - 90天
                    # 避免未来数据偷看（年报通常有120天披露延迟）
                    sql += " AND fi.report_date <= DATE_SUB(%s, INTERVAL 90 DAY)"
                    params.append(trade_date)

                sql += " ORDER BY fi.code, fi.report_date DESC"

                cursor.execute(sql, params)
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    return df
                else:
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取财务数据失败: {e}")
            return pd.DataFrame()

    def get_shareholder_data(self, codes, trade_date=None):
        """
        获取股东持股数据（仅截面日之前已公布的数据）

        Parameters:
        -----------
        codes : list
            股票代码列表
        trade_date : str
            截面日，只返回该日期之前已披露的股东数据
            如果为None则获取所有数据（不推荐）

        Returns:
        --------
        pandas.DataFrame
            股东持股数据
        """
        if not self.connection or not codes:
            return pd.DataFrame()

        try:
            placeholders = ','.join(['%s'] * len(codes))

            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT code, report_date, holder_type, hold_ratio
                    FROM stock_shareholder
                    WHERE code IN ({placeholders})
                """
                params = codes

                if trade_date:
                    # 避免未来数据偷看 - 使用报告日期 <= 交易日
                    sql += " AND report_date <= %s"
                    params.append(trade_date)

                sql += " ORDER BY code, report_date DESC"

                logger.debug(f"股东数据查询SQL: {sql}")
                logger.debug(f"股东数据查询参数: {params}")

                cursor.execute(sql, params)
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    logger.info(f"获取到股东持股数据: {len(df)} 条记录，涵盖 {df['holder_type'].nunique()} 种机构类型")

                    # 调试：显示机构类型分布
                    if not df.empty and logger.isEnabledFor(logging.DEBUG):
                        type_counts = df['holder_type'].value_counts()
                        logger.debug(f"机构类型分布: {type_counts.to_dict()}")

                    return df
                else:
                    logger.warning(f"未找到符合条件的股东持股数据")
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取股东持股数据失败: {e}")
            return pd.DataFrame()

    def get_margin_data(self, codes, start_date, end_date):
        """
        获取融资融券数据

        Parameters:
        -----------
        codes : list
            股票代码列表
        start_date : str
            开始日期
        end_date : str
            结束日期

        Returns:
        --------
        dict
            {code: pd.DataFrame}，每个DataFrame包含margin_net_buy, margin_balance, margin_buy_amount, margin_repay_amount列，按trade_date排序
        """
        if not self.connection or not codes:
            return {}

        try:
            placeholders = ','.join(['%s'] * len(codes))
            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT code, trade_date, margin_net_buy, margin_balance,
                           margin_buy_amount, margin_repay_amount
                    FROM stock_margin_trading
                    WHERE code IN ({placeholders})
                    AND trade_date BETWEEN %s AND %s
                    ORDER BY code, trade_date
                """
                params = codes + [start_date, end_date]
                cursor.execute(sql, params)
                results = cursor.fetchall()

                if not results:
                    return {}

                # 按股票代码分组
                margin_dict = {}
                for row in results:
                    code = row['code']
                    if code not in margin_dict:
                        margin_dict[code] = []
                    margin_dict[code].append(row)

                # 转换为DataFrame
                margin_dfs = {}
                for code, rows in margin_dict.items():
                    df = pd.DataFrame(rows)
                    df['trade_date'] = pd.to_datetime(df['trade_date'])
                    df.sort_values('trade_date', inplace=True)
                    margin_dfs[code] = df

                return margin_dfs
        except Exception as e:
            logger.error(f"获取融资融券数据失败: {e}")
            return {}

    def calculate_market_cap(self, df):
        """
        计算市值（使用PE反推）

        Parameters:
        -----------
        df : pandas.DataFrame
            日线数据，包含pe_ttm列

        Returns:
        --------
        pandas.Series
            市值
        """
        # 使用PE反推: 市值 = 净利润 * PE
        # 这里需要净利润数据，但日线数据中没有净利润
        # 简化处理: 使用close * 某个基准，或返回None
        # 暂时使用close * 1e8作为代理市值（假设股本为1亿）
        # 实际应用中应该从财务报表获取净利润
        # 使用真实市值数据，此方法不再使用代理市值
        return pd.Series(np.nan, index=df.index)

    def calculate_returns(self, df, window):
        """
        计算收益率

        Parameters:
        -----------
        df : pandas.DataFrame
            日线数据，需按code分组
        window : int
            窗口期

        Returns:
        --------
        pandas.Series
            收益率
        """
        if 'close' not in df.columns:
            return pd.Series(np.nan, index=df.index)

        # 计算收益率: (close_t / close_{t-window}) - 1
        return df.groupby('code')['close'].pct_change(periods=window)

    def calculate_volatility(self, df, window):
        """
        计算收益率波动率

        Parameters:
        -----------
        df : pandas.DataFrame
            日线数据，需按code分组
        window : int
            窗口期

        Returns:
        --------
        pandas.Series
            波动率
        """
        if 'close' not in df.columns:
            return pd.Series(np.nan, index=df.index)

        # 计算日收益率
        returns = df.groupby('code')['close'].pct_change()
        # 计算滚动标准差
        volatility = returns.rolling(window=window).std()
        return volatility

    def calculate_turnover_mean(self, df, window):
        """
        计算换手率均值

        Parameters:
        -----------
        df : pandas.DataFrame
            日线数据，需包含turn列
        window : int
            窗口期

        Returns:
        --------
        pandas.Series
            换手率均值
        """
        if 'turn' not in df.columns:
            return pd.Series(np.nan, index=df.index)

        # 计算滚动均值
        turnover_mean = df.groupby('code')['turn'].rolling(window=window).mean()
        # 重置索引以匹配原始DataFrame
        turnover_mean = turnover_mean.reset_index(level=0, drop=True)
        return turnover_mean

    def calculate_yoy_growth(self, financial_list, latest_financial, metric):
        """
        计算同比增长率

        Parameters:
        -----------
        financial_list : pandas.DataFrame
            财务数据列表，按报告日期降序排列
        latest_financial : pandas.Series
            最新财务数据
        metric : str
            指标名称 ('revenue' 或 'net_profit')

        Returns:
        --------
        float or None
            同比增长率，如果无法计算则返回None
        """
        if financial_list.empty or latest_financial is None:
            return None

        # 获取最新报告期信息
        latest_date = latest_financial.get('report_date')
        latest_report_type = latest_financial.get('report_type')

        if pd.isna(latest_date) or latest_report_type is None:
            return None

        # 尝试将latest_date转换为datetime
        try:
            if isinstance(latest_date, str):
                latest_date_dt = pd.to_datetime(latest_date)
            else:
                latest_date_dt = pd.Timestamp(latest_date)
        except:
            return None

        # 计算去年同期日期范围
        # 去年同期通常在上一年同一时期，时间窗口为300-400天前
        min_date = latest_date_dt - pd.Timedelta(days=400)
        max_date = latest_date_dt - pd.Timedelta(days=300)

        # 查找去年同期数据
        # 条件：1) 同一报告类型 2) 报告日期在去年同期范围内
        same_period_last_year = None

        for _, row in financial_list.iterrows():
            # 跳过最新报告期本身
            if row.get('report_date') == latest_date:
                continue

            # 检查报告类型是否相同
            if row.get('report_type') != latest_report_type:
                continue

            # 检查报告日期
            report_date = row.get('report_date')
            try:
                if isinstance(report_date, str):
                    report_date_dt = pd.to_datetime(report_date)
                else:
                    report_date_dt = pd.Timestamp(report_date)
            except:
                continue

            # 检查是否在去年同期范围内
            if min_date <= report_date_dt <= max_date:
                same_period_last_year = row
                break

        # 如果没有找到精确的去年同期数据，尝试放宽条件
        if same_period_last_year is None:
            # 查找同一报告类型的最早数据（作为最后手段）
            for _, row in financial_list.iterrows():
                if row.get('report_date') == latest_date:
                    continue

                if row.get('report_type') == latest_report_type:
                    same_period_last_year = row
                    break

        # 计算同比增长率
        if same_period_last_year is not None:
            latest_value = latest_financial.get(metric)
            last_year_value = same_period_last_year.get(metric)

            if (not pd.isna(latest_value) and not pd.isna(last_year_value) and
                last_year_value != 0):
                return (latest_value - last_year_value) / abs(last_year_value)

        return None

    def calculate_beta(self, stock_returns, market_returns, window=21):
        """
        计算beta值

        Parameters:
        -----------
        stock_returns : pandas.Series
            个股收益率序列
        market_returns : pandas.Series
            市场收益率序列
        window : int
            滚动窗口

        Returns:
        --------
        pandas.Series
            beta值
        """
        # 对齐数据
        aligned_data = pd.concat([stock_returns, market_returns], axis=1, join='inner')
        if aligned_data.empty:
            return pd.Series(np.nan, index=stock_returns.index)

        # 计算滚动协方差和方差
        cov = aligned_data.iloc[:, 0].rolling(window=window).cov(aligned_data.iloc[:, 1])
        var = aligned_data.iloc[:, 1].rolling(window=window).var()

        # 计算beta
        beta = cov / var
        return beta

    def mad_winsorize(self, series, n=5):
        """
        MAD去极值

        Parameters:
        -----------
        series : pandas.Series
            原始序列
        n : int
            MAD倍数，默认5

        Returns:
        --------
        pandas.Series
            去极值后的序列
        """
        if series.empty:
            return series

        # 确保series是float类型
        series_float = series.astype(float)
        median = series_float.median()
        mad = (series_float - median).abs().median()

        lower_bound = median - n * mad
        upper_bound = median + n * mad

        # 截断
        winsorized = series_float.clip(lower=lower_bound, upper=upper_bound)
        return winsorized

    def detect_and_handle_outliers(self, series, trade_date, factor_name):
        """
        检测和处理极端值

        Args:
            series: 因子值序列
            trade_date: 交易日
            factor_name: 因子名称

        Returns:
            处理后的因子值序列和统计信息
        """
        if series.empty:
            return series, {}

        series_float = series.astype(float).dropna()
        if len(series_float) < 10:  # 数据太少不进行极端值检测
            return series, {}

        # 计算统计量
        mean_val = series_float.mean()
        std_val = series_float.std()
        q1 = series_float.quantile(0.25)
        q3 = series_float.quantile(0.75)
        iqr = q3 - q1

        # 计算阈值
        z_score_threshold = self.outlier_config['z_score_threshold']
        iqr_multiplier = self.outlier_config['iqr_multiplier']

        # Z-score阈值
        z_lower = mean_val - z_score_threshold * std_val
        z_upper = mean_val + z_score_threshold * std_val

        # IQR阈值
        iqr_lower = q1 - iqr_multiplier * iqr
        iqr_upper = q3 + iqr_multiplier * iqr

        # 合并阈值
        lower_bound = max(z_lower, iqr_lower)
        upper_bound = min(z_upper, iqr_upper)

        # 检测极端值
        outliers_mask = (series_float < lower_bound) | (series_float > upper_bound)
        outlier_indices = series_float[outliers_mask].index.tolist()
        outlier_count = len(outlier_indices)
        outlier_rate = outlier_count / len(series_float) if len(series_float) > 0 else 0

        # 根据配置处理方法
        method = self.outlier_config['method']
        processed_series = series_float.copy()

        if method == 'winsorize':
            # 缩尾处理
            processed_series = processed_series.clip(lower=lower_bound, upper=upper_bound)
        elif method == 'remove':
            # 设为NULL
            processed_series.loc[outliers_mask] = np.nan
        elif method == 'flag':
            # 标记但不处理
            pass  # 保持原值

        # 记录统计信息
        stats = {
            'trade_date': trade_date,
            'factor_name': factor_name,
            'outlier_count': outlier_count,
            'outlier_rate': outlier_rate,
            'mean_value': mean_val,
            'std_value': std_val,
            'q1_value': q1,
            'q3_value': q3,
            'iqr_value': iqr,
            'lower_bound': lower_bound,
            'upper_bound': upper_bound,
            'outlier_codes': outlier_indices[:100]  # 最多保存100个
        }

        # 保存统计信息到数据库
        if self.outlier_config['record_stats'] and outlier_count > 0:
            self.save_outlier_stats(stats)

        return processed_series, stats

    def save_outlier_stats(self, stats):
        """保存极端值统计信息到数据库"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO factor_outlier_stats
                    (trade_date, factor_name, outlier_count, outlier_rate,
                     mean_value, std_value, q1_value, q3_value, iqr_value,
                     lower_bound, upper_bound, outlier_codes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """
                outlier_codes_json = str(stats['outlier_codes'])  # 简化处理

                cursor.execute(sql, (
                    stats['trade_date'],
                    stats['factor_name'],
                    stats['outlier_count'],
                    float(stats['outlier_rate']),
                    float(stats['mean_value']),
                    float(stats['std_value']),
                    float(stats['q1_value']),
                    float(stats['q3_value']),
                    float(stats['iqr_value']),
                    float(stats['lower_bound']),
                    float(stats['upper_bound']),
                    outlier_codes_json
                ))
                self.connection.commit()
                logger.info(f"保存极端值统计: {stats['factor_name']} - {stats['outlier_count']}个极端值")

        except Exception as e:
            logger.error(f"保存极端值统计失败: {e}")
            self.connection.rollback()

    def market_cap_weighted_standardize(self, series, market_cap):
        """
        市值加权标准化

        Parameters:
        -----------
        series : pandas.Series
            因子值序列
        market_cap : pandas.Series
            市值序列

        Returns:
        --------
        pandas.Series
            标准化后的因子值
        """
        if series.empty or market_cap.empty:
            return series

        # 对齐数据
        # 确保数据为float类型
        series_float = series.astype(float)
        market_cap_float = market_cap.astype(float)

        aligned = pd.concat([series_float, market_cap_float], axis=1).dropna()
        if aligned.empty:
            return series_float

        factor_vals = aligned.iloc[:, 0]
        cap_vals = aligned.iloc[:, 1]

        # 计算市值加权均值
        weighted_mean = np.average(factor_vals, weights=cap_vals)

        # 计算标准差
        weighted_std = np.sqrt(np.average((factor_vals - weighted_mean) ** 2, weights=cap_vals))

        if weighted_std == 0:
            return series

        # 标准化
        standardized = (series_float - weighted_mean) / weighted_std

        # 返回与原始series相同索引的标准化值
        # 对于无法标准化的值（NaN），保留原值
        result = series_float.copy()
        result[standardized.index] = standardized
        return result

    def calculate_factors_for_date(self, trade_date, factors=None):
        """
        计算指定交易日的因子

        Parameters:
        -----------
        trade_date : str
            交易日
        factors : list, optional
            要计算的因子列表，如果为None则计算所有因子

        Returns:
        --------
        pandas.DataFrame
            因子值DataFrame
        """
        logger.info(f"开始计算交易日 {trade_date} 的因子")

        # 确定要计算的因子列表
        if factors is None:
            factors_to_calc = self.FACTORS
            logger.info(f"计算所有因子 ({len(factors_to_calc)}个)")
        else:
            # 过滤掉不在FACTORS列表中的因子
            factors_to_calc = [f for f in factors if f in self.FACTORS]
            if len(factors_to_calc) == 0:
                logger.warning("指定的因子列表中无有效因子，将计算所有因子")
                factors_to_calc = self.FACTORS
                logger.info(f"计算所有因子 ({len(factors_to_calc)}个)")
            else:
                logger.info(f"计算指定因子 ({len(factors_to_calc)}个): {', '.join(factors_to_calc)}")

        # 调试：打印factors_to_calc
        logger.debug(f"factors_to_calc: {factors_to_calc}")

        # 1. 获取当日日线数据
        daily_df = self.get_daily_data(trade_date)
        if daily_df is None or daily_df.empty:
            logger.warning(f"交易日 {trade_date} 无日线数据")
            return pd.DataFrame()

        codes = daily_df['code'].unique().tolist()
        logger.info(f"获取到 {len(codes)} 只股票")

        # 确定需要哪些类型的数据
        need_market_cap = any(f in factors_to_calc for f in ['size', 'midcap'])
        need_historical = any(f in factors_to_calc for f in ['beta_21d', 'momentum_1m', 'momentum_6m', 'reversal_5d',
                                                           'volatility_1m', 'volatility_3m', 'turnover_3m',
                                                           'ltreversal'])
        need_market_index = 'beta_21d' in factors_to_calc
        need_financial = any(f in factors_to_calc for f in ['growth_revenue', 'growth_netprofit', 'roe', 'gross_margin',
                                                          'cashflow_quality', 'leverage', 'earningvar'])
        need_margin = 'margin_flow' in factors_to_calc

        logger.debug(f"数据需求 - 市值: {need_market_cap}, 历史: {need_historical}, 市场指数: {need_market_index}, "
                    f"财务: {need_financial}, 融资融券: {need_margin}")

        # 2. 获取真实市值数据（如果需要的因子需要市值）
        cap_dict = {}
        if need_market_cap:
            cap_dict = self.get_market_cap_data(codes, trade_date)
            # 初始化daily_df的market_cap列为float类型的NaN
            daily_df['market_cap'] = np.nan
            daily_df['market_cap'] = daily_df['market_cap'].astype(float)
            # 将真实市值数据更新到daily_df
            for code, cap in cap_dict.items():
                if cap is not None and not pd.isna(cap) and cap > 0:
                    daily_df.loc[daily_df['code'] == code, 'market_cap'] = float(cap)
        else:
            daily_df['market_cap'] = np.nan

        # 3. 获取历史数据用于计算需要窗口的因子
        hist_df = pd.DataFrame()
        if need_historical:
            # 计算需要的历史窗口：最大252天（用于ltreversal因子）
            end_date = trade_date
            start_date = (datetime.strptime(trade_date, '%Y-%m-%d') - timedelta(days=400)).strftime('%Y-%m-%d')
            logger.info(f"获取历史数据: {start_date} 到 {end_date}")
            hist_df = self.get_historical_daily_data(codes, start_date, end_date)
            logger.info(f"获取到历史数据: {len(hist_df)} 条记录")

        # 4. 获取市场指数数据
        market_df = pd.DataFrame()
        if need_market_index:
            market_start_date = (datetime.strptime(trade_date, '%Y-%m-%d') - timedelta(days=400)).strftime('%Y-%m-%d')
            market_df = self.get_market_index_data('sh.000906', market_start_date, end_date)
            logger.info(f"获取到市场指数数据: {len(market_df)} 条记录")

        # 5. 获取财务数据（截面日之前已公布的数据）
        financial_df = pd.DataFrame()
        financial_dict = {}
        if need_financial:
            financial_df = self.get_financial_data(codes, trade_date=trade_date)
            logger.info(f"获取到财务数据: {len(financial_df)} 条记录")
            # 按股票代码分组，获取所有报告期数据（用于同比计算）
            if not financial_df.empty:
                for code in codes:
                    stock_financial = financial_df[financial_df['code'] == code]
                    if not stock_financial.empty:
                        # 按报告日期排序
                        sorted_financial = stock_financial.sort_values('report_date', ascending=False)
                        # 存储所有报告期
                        financial_dict[code] = sorted_financial

        # 5.5 获取融资融券数据（如果需要的因子需要）
        margin_dict = {}
        if need_margin:
            # 计算需要的历史窗口：过去400天（覆盖252交易日+缓冲）
            margin_end_date = trade_date
            margin_start_date = (datetime.strptime(trade_date, '%Y-%m-%d') - timedelta(days=400)).strftime('%Y-%m-%d')
            logger.info(f"获取融资融券数据: {margin_start_date} 到 {margin_end_date}")
            margin_dict = self.get_margin_data(codes, margin_start_date, margin_end_date)
            logger.info(f"获取到融资融券数据: {len(margin_dict)} 只股票")

            # 调试：检查前5只股票的margin数据
            if margin_dict:
                debug_codes = list(margin_dict.keys())[:5]
                for dc in debug_codes:
                    mh = margin_dict[dc]
                    net_buy_notnull = mh['margin_net_buy'].notna().sum()
                    balance_notnull = mh['margin_balance'].notna().sum()
                    buy_amt_exists = 'margin_buy_amount' in mh.columns and mh['margin_buy_amount'].notna().sum() > 0
                    repay_amt_exists = 'margin_repay_amount' in mh.columns and mh['margin_repay_amount'].notna().sum() > 0
                    logger.debug(f"DEBUG {dc}: rows={len(mh)}, net_buy_notnull={net_buy_notnull}, balance_notnull={balance_notnull}, "
                                 f"buy_amt_exists={buy_amt_exists}, repay_amt_exists={repay_amt_exists}")
                    if buy_amt_exists and repay_amt_exists:
                        logger.debug(f"DEBUG {dc}: 最近买入额={mh['margin_buy_amount'].iloc[-1]}, 偿还额={mh['margin_repay_amount'].iloc[-1]}")


        # 6. 计算每个因子
        factor_results = []
        margin_valid_count = 0  # 统计margin_flow有效股票数

        for code in codes:
            # 获取该股票的日线数据
            stock_daily = daily_df[daily_df['code'] == code]
            if stock_daily.empty:
                continue

            # 获取该股票的历史数据
            if not hist_df.empty and 'code' in hist_df.columns:
                stock_hist = hist_df[hist_df['code'] == code].sort_values('trade_date')
            else:
                stock_hist = pd.DataFrame()

            # 获取该股票的市值（优先使用真实市值数据，其次使用财务数据反推）
            market_cap = np.nan
            if 'market_cap' in daily_df.columns:
                cap_series = daily_df.loc[daily_df['code'] == code, 'market_cap']
                if not cap_series.empty:
                    market_cap = cap_series.iloc[0]

            # 如果市值缺失或无效，尝试用财务数据反推（PB反推）
            if pd.isna(market_cap) or market_cap <= 0:
                if code in financial_dict and not financial_dict[code].empty:
                    financial_latest = financial_dict[code].iloc[0]
                    # 方法1: 市值 = 净资产 * PB
                    pb = float(stock_daily['pb_mrq'].iloc[0]) if 'pb_mrq' in stock_daily.columns and not pd.isna(stock_daily['pb_mrq'].iloc[0]) else None
                    net_assets = float(financial_latest['net_assets']) if 'net_assets' in financial_latest and not pd.isna(financial_latest['net_assets']) else None
                    if pb is not None and net_assets is not None and pb > 0:
                        market_cap = net_assets * pb
                        # 更新daily_df中的market_cap列
                        daily_df.loc[daily_df['code'] == code, 'market_cap'] = market_cap

            # 因子1: size - 市值自然对数（仅当市值有效时计算）
            if 'size' in factors_to_calc and not pd.isna(market_cap) and market_cap > 0:
                try:
                    market_cap_float = float(market_cap)
                    size_val = np.log(market_cap_float)
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'size',
                        'factor_value': size_val
                    })
                except (ValueError, TypeError) as e:
                    logger.warning(f"股票 {code} 市值转换失败: {market_cap}, 错误: {e}")

            # 因子2: beta_21d - 需要历史数据和市场数据
            if 'beta_21d' in factors_to_calc and not stock_hist.empty and market_df is not None and not market_df.empty:
                # 对齐日期
                stock_hist = stock_hist.set_index('trade_date')
                common_dates = stock_hist.index.intersection(market_df.index)
                if len(common_dates) >= 22:  # 至少需要22个交易日计算21日beta
                    # 确保数据为float类型
                    stock_close = stock_hist.loc[common_dates, 'close'].astype(float)
                    market_close = market_df.loc[common_dates, 'close'].astype(float)

                    stock_returns = stock_close.pct_change().dropna()
                    market_returns = market_close.pct_change().dropna()

                    if len(stock_returns) >= 21 and len(market_returns) >= 21:
                        # 计算滚动beta，取最后一个值
                        beta_series = self.calculate_beta(stock_returns, market_returns, window=21)
                        if not beta_series.empty:
                            beta_val = beta_series.iloc[-1]
                            factor_results.append({
                                'code': code,
                                'trade_date': trade_date,
                                'factor_name': 'beta_21d',
                                'factor_value': beta_val
                            })

            # 因子3: momentum_1m - 过去21日收益率
            if 'momentum_1m' in factors_to_calc and len(stock_hist) >= 22:
                close_series = stock_hist['close'].astype(float)
                if len(close_series) >= 22:
                    momentum_1m = (close_series.iloc[-1] / close_series.iloc[-22]) - 1
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'momentum_1m',
                        'factor_value': momentum_1m
                    })

            # 因子4: momentum_6m - 过去126日收益率 - 过去21日收益率
            if 'momentum_6m' in factors_to_calc and len(stock_hist) >= 127:
                close_series = stock_hist['close'].astype(float)
                if len(close_series) >= 127:
                    momentum_6m = (close_series.iloc[-1] / close_series.iloc[-127]) - 1
                    momentum_1m = (close_series.iloc[-1] / close_series.iloc[-22]) - 1
                    momentum_diff = momentum_6m - momentum_1m
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'momentum_6m',
                        'factor_value': momentum_diff
                    })

            # 因子5: reversal_5d - 过去5日收益率取负
            if 'reversal_5d' in factors_to_calc and len(stock_hist) >= 6:
                close_series = stock_hist['close'].astype(float)
                if len(close_series) >= 6:
                    reversal_5d = -(close_series.iloc[-1] / close_series.iloc[-6] - 1)
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'reversal_5d',
                        'factor_value': reversal_5d
                    })

            # 因子6: volatility_1m - 过去21日收益率标准差
            if 'volatility_1m' in factors_to_calc and len(stock_hist) >= 22:
                close_series = stock_hist['close'].astype(float)
                returns = close_series.pct_change().dropna()
                if len(returns) >= 21:
                    volatility_1m = returns.tail(21).std()
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'volatility_1m',
                        'factor_value': volatility_1m
                    })

            # 因子7: volatility_3m - 过去63日收益率标准差
            if 'volatility_3m' in factors_to_calc and len(stock_hist) >= 64:
                close_series = stock_hist['close'].astype(float)
                returns = close_series.pct_change().dropna()
                if len(returns) >= 63:
                    volatility_3m = returns.tail(63).std()
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'volatility_3m',
                        'factor_value': volatility_3m
                    })


            # 因子9: turnover_3m - 过去63日换手率均值
            if 'turnover_3m' in factors_to_calc and 'turn' in stock_hist.columns and len(stock_hist) >= 64:
                turnover_3m = stock_hist['turn'].tail(63).mean()
                factor_results.append({
                    'code': code,
                    'trade_date': trade_date,
                    'factor_name': 'turnover_3m',
                    'factor_value': turnover_3m
                })

            # 因子10: value_ep - 1/pe_ttm
            if 'value_ep' in factors_to_calc and 'pe_ttm' in stock_daily.columns and not pd.isna(stock_daily['pe_ttm'].iloc[0]):
                pe = float(stock_daily['pe_ttm'].iloc[0])
                if pe > 0:
                    value_ep = 1 / pe
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'value_ep',
                        'factor_value': value_ep
                    })

            # 因子11: value_bp - 1/pb_mrq
            if 'value_bp' in factors_to_calc and 'pb_mrq' in stock_daily.columns and not pd.isna(stock_daily['pb_mrq'].iloc[0]):
                pb = float(stock_daily['pb_mrq'].iloc[0])
                if pb > 0:
                    value_bp = 1 / pb
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'value_bp',
                        'factor_value': value_bp
                    })

            # 因子12: value_sp - 1/ps_ttm
            if 'value_sp' in factors_to_calc and 'ps_ttm' in stock_daily.columns and not pd.isna(stock_daily['ps_ttm'].iloc[0]):
                ps = float(stock_daily['ps_ttm'].iloc[0])
                if ps > 0:
                    value_sp = 1 / ps
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'value_sp',
                        'factor_value': value_sp
                    })

            # 财务相关因子
            if code in financial_dict and len(financial_dict[code]) > 0:
                financial_list = financial_dict[code]
                latest_financial = financial_list.iloc[0]  # 最新财务数据

                # 因子13: growth_revenue - 营收同比增速
                # 使用同比增长率计算：找到去年同期数据
                if 'growth_revenue' in factors_to_calc and not pd.isna(latest_financial.get('revenue')):
                    growth_revenue = self.calculate_yoy_growth(
                        financial_list,
                        latest_financial,
                        'revenue'
                    )
                    if growth_revenue is not None:
                        factor_results.append({
                            'code': code,
                            'trade_date': trade_date,
                            'factor_name': 'growth_revenue',
                            'factor_value': growth_revenue
                        })

                # 因子14: growth_netprofit - 净利润同比增速
                if 'growth_netprofit' in factors_to_calc and not pd.isna(latest_financial.get('net_profit')):
                    growth_netprofit = self.calculate_yoy_growth(
                        financial_list,
                        latest_financial,
                        'net_profit'
                    )
                    if growth_netprofit is not None:
                        factor_results.append({
                            'code': code,
                            'trade_date': trade_date,
                            'factor_name': 'growth_netprofit',
                            'factor_value': growth_netprofit
                        })

                # 因子15: roe - net_profit / net_assets
                if ('roe' in factors_to_calc and
                    not pd.isna(latest_financial.get('net_profit')) and
                    not pd.isna(latest_financial.get('net_assets')) and
                    latest_financial.get('net_assets', 0) != 0):
                    roe = latest_financial['net_profit'] / latest_financial['net_assets']
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'roe',
                        'factor_value': roe
                    })

                # 因子16: gross_margin - gross_profit / revenue
                if ('gross_margin' in factors_to_calc and
                    not pd.isna(latest_financial.get('gross_profit')) and
                    not pd.isna(latest_financial.get('revenue')) and
                    latest_financial.get('revenue', 0) != 0):
                    gross_margin = latest_financial['gross_profit'] / latest_financial['revenue']
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'gross_margin',
                        'factor_value': gross_margin
                    })

                # 因子17: cashflow_quality - operating_cashflow / net_profit
                if ('cashflow_quality' in factors_to_calc and
                    not pd.isna(latest_financial.get('operating_cashflow')) and
                    not pd.isna(latest_financial.get('net_profit')) and
                    latest_financial.get('net_profit', 0) != 0):
                    cashflow_quality = latest_financial['operating_cashflow'] / latest_financial['net_profit']
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'cashflow_quality',
                        'factor_value': cashflow_quality
                    })

                # 因子19: leverage - 杠杆因子
                if ('leverage' in factors_to_calc and
                    not pd.isna(latest_financial.get('total_liabilities')) and
                    not pd.isna(latest_financial.get('total_assets')) and
                    latest_financial.get('total_assets', 0) != 0):
                    leverage = latest_financial['total_liabilities'] / latest_financial['total_assets']
                    # 过滤异常值：leverage < 0 或 leverage > 1 设为 None
                    if leverage < 0 or leverage > 1:
                        leverage = None
                    if leverage is not None:
                        factor_results.append({
                            'code': code,
                            'trade_date': trade_date,
                            'factor_name': 'leverage',
                            'factor_value': leverage
                        })

                # 因子22: earningvar - 盈利变异性因子
                # 从financial_income取过去5个报告期的net_profit
                # 只用同类报告期数据（年报vs年报 或 半年报vs半年报）
                if 'earningvar' in factors_to_calc and not pd.isna(latest_financial.get('net_profit')):
                    latest_report_type = latest_financial.get('report_type')
                    if latest_report_type is None:
                        latest_report_type = ''  # 防止类型错误
                    # 获取相同报告类型的过去5个报告期数据
                    same_type_financial = financial_list[financial_list['report_type'] == latest_report_type]
                    if len(same_type_financial) >= 5:
                        # 取最近5个报告期的net_profit
                        net_profits = same_type_financial.head(5)['net_profit'].astype(float).values
                        # 过滤掉NaN
                        net_profits = net_profits[~pd.isna(net_profits)]
                        if len(net_profits) >= 3:  # 至少3个有效值
                            mean_val = np.mean(net_profits)
                            std_val = np.std(net_profits)
                            # 如果 mean 接近0（<1000万）则跳过该股票，避免除以极小值
                            if abs(mean_val) >= 10000000:  # 1000万
                                earningvar = std_val / abs(mean_val)
                                factor_results.append({
                                    'code': code,
                                    'trade_date': trade_date,
                                    'factor_name': 'earningvar',
                                    'factor_value': earningvar
                                })

            # 因子23: margin_flow - 融资杠杆资金流向因子
            # 计算逻辑: 过去21个交易日融资净买入均值 / 过去21个交易日融资余额均值
            if 'margin_flow' in factors_to_calc and code in margin_dict:
                margin_hist = margin_dict[code]

                try:
                    # 获取数据列
                    balance = margin_hist['margin_balance'].astype(float)

                    # 优先使用 margin_net_buy，如果全为 NaN 则用 买入额-偿还额 计算净买入
                    net_buy_raw = margin_hist['margin_net_buy'].astype(float)

                    # 如果 net_buy_raw 全为 NaN 且表中有买入额和偿还额字段，则计算净买入
                    if net_buy_raw.isna().all() and 'margin_buy_amount' in margin_hist.columns and 'margin_repay_amount' in margin_hist.columns:
                        buy_amt = margin_hist['margin_buy_amount'].astype(float)
                        repay_amt = margin_hist['margin_repay_amount'].astype(float)
                        net_buy = buy_amt - repay_amt
                        logger.debug(f"股票 {code}: 使用买入偿还额计算净买入 (buy_amt={buy_amt.iloc[-1]:.2f}, repay_amt={repay_amt.iloc[-1]:.2f})")
                    else:
                        net_buy = net_buy_raw

                    # 过滤有效数据：净买入和余额都不为空，且余额 > 0
                    valid_mask = net_buy.notna() & balance.notna() & (balance > 0)
                    net_buy_valid = net_buy[valid_mask]
                    balance_valid = balance[valid_mask]

                    if len(net_buy_valid) >= 15:  # 至少需要15个有效数据点
                        # 计算21日滚动均值（基于有效数据索引位置）
                        roll_net = net_buy_valid.rolling(21, min_periods=10).mean()
                        roll_bal = balance_valid.rolling(21, min_periods=10).mean()

                        # 获取最后一个有效值（截面日）
                        net_val = roll_net.iloc[-1]
                        bal_val = roll_bal.iloc[-1]

                        # 计算因子值
                        if not pd.isna(bal_val) and abs(bal_val) > 1e-9:
                            factor_val = net_val / (bal_val + 1e-9)  # 防除零
                            # 检查是否为有效数值
                            if np.isfinite(factor_val):
                                factor_results.append({
                                    'code': code,
                                    'trade_date': trade_date,
                                    'factor_name': 'margin_flow',
                                    'factor_value': factor_val
                                })
                                margin_valid_count += 1
                                logger.debug(f"股票 {code} margin_flow 计算成功: {factor_val:.6f} (net={net_val:.2f}, bal={bal_val:.2f})")
                    else:
                        logger.debug(f"股票 {code} margin_flow 有效数据不足: {len(net_buy_valid)} < 15")

                except Exception as e:
                    logger.debug(f"股票 {code} margin_flow 计算失败: {e}")

            # 因子21: ltreversal - 长期反转因子
            # 过去252日收益率 减去 过去21日收益率
            if 'ltreversal' in factors_to_calc and len(stock_hist) >= 253:
                close_series = stock_hist['close'].astype(float)
                if len(close_series) >= 253:
                    ret_252 = (close_series.iloc[-1] / close_series.iloc[-253]) - 1
                    ret_21 = (close_series.iloc[-1] / close_series.iloc[-22]) - 1
                    ltreversal = ret_252 - ret_21
                    factor_results.append({
                        'code': code,
                        'trade_date': trade_date,
                        'factor_name': 'ltreversal',
                        'factor_value': ltreversal
                    })


        # 记录margin_flow因子统计
        if 'margin_flow' in factors_to_calc:
            logger.info(f"margin_flow: 有效股票 {margin_valid_count}/{len(codes)}")

        # 因子20: midcap - 非线性规模/中市值因子
        if 'midcap' in factors_to_calc:
            # 收集所有有size值的股票
            size_data = []
            for code in codes:
                market_cap = np.nan
                if 'market_cap' in daily_df.columns:
                    cap_series = daily_df.loc[daily_df['code'] == code, 'market_cap']
                    if not cap_series.empty:
                        market_cap = cap_series.iloc[0]
                if not pd.isna(market_cap) and market_cap > 0:
                    size_val = np.log(float(market_cap))
                    size_data.append((code, size_val))

            # 截面日至少有100只股票有size值才进行回归
            if len(size_data) >= 100:
                size_df = pd.DataFrame(size_data, columns=['code', 'size_val'])
                size_df['midcap_raw'] = size_df['size_val'] ** 3

                # OLS回归: midcap_raw ~ size_val
                X = size_df['size_val'].values.reshape(-1, 1)
                y = size_df['midcap_raw'].values

                # 使用numpy的polyfit进行一维线性回归
                slope, intercept = np.polyfit(size_df['size_val'], size_df['midcap_raw'], 1)
                # 计算残差
                size_df['midcap'] = size_df['midcap_raw'] - (slope * size_df['size_val'] + intercept)

                # 添加到因子结果
                for _, row in size_df.iterrows():
                    factor_results.append({
                        'code': row['code'],
                        'trade_date': trade_date,
                        'factor_name': 'midcap',
                        'factor_value': row['midcap']
                    })

        if not factor_results:
            return pd.DataFrame()

        factor_df = pd.DataFrame(factor_results)

        # 7. 因子标准化
        factor_df = self.standardize_factors(factor_df, daily_df)

        return factor_df

    def standardize_factors(self, factor_df, daily_df):
        """
        对因子进行标准化处理

        Parameters:
        -----------
        factor_df : pandas.DataFrame
            原始因子值
        daily_df : pandas.DataFrame
            日线数据，用于获取市值

        Returns:
        --------
        pandas.DataFrame
            标准化后的因子值
        """
        if factor_df.empty:
            return factor_df

        # 获取市值数据
        daily_df = daily_df.copy()

        # 如果market_cap列不存在或包含NaN，计算市值
        if 'market_cap' not in daily_df.columns:
            daily_df['market_cap'] = self.calculate_market_cap(daily_df)
        else:
            # 填充NaN值
            mask = daily_df['market_cap'].isna()
            if mask.any():
                daily_df.loc[mask, 'market_cap'] = self.calculate_market_cap(daily_df[mask])

        # 确保市值是float类型
        daily_df['market_cap'] = daily_df['market_cap'].astype(float)

        cap_dict = daily_df.set_index('code')['market_cap'].to_dict()

        standardized_results = []
        trade_date = factor_df['trade_date'].iloc[0] if not factor_df.empty else None

        # 按因子分组处理
        for factor_name, group in factor_df.groupby('factor_name'):
            factor_series = group.set_index('code')['factor_value']

            # 1. 极端值检测和处理
            processed_series, outlier_stats = self.detect_and_handle_outliers(
                factor_series, trade_date, factor_name
            )

            # 2. 市值加权标准化
            # 获取对应股票的市值
            cap_series = pd.Series({code: cap_dict.get(code, np.nan) for code in processed_series.index})
            standardized = self.market_cap_weighted_standardize(processed_series, cap_series)

            # 保存结果
            for code, value in standardized.items():
                standardized_results.append({
                    'code': code,
                    'trade_date': group['trade_date'].iloc[0],
                    'factor_name': factor_name,
                    'factor_value': value
                })

            # 记录处理日志
            if outlier_stats and outlier_stats.get('outlier_count', 0) > 0:
                logger.info(f"因子 {factor_name}: 检测到 {outlier_stats['outlier_count']} 个极端值 "
                          f"({outlier_stats['outlier_rate']:.2%})")

        return pd.DataFrame(standardized_results)

    def run_for_date(self, trade_date, factors=None, force=False):
        """
        运行因子计算器处理指定日期

        Parameters:
        -----------
        trade_date : str
            交易日
        factors : list, optional
            要计算的因子列表，如果为None则计算所有因子

        Returns:
        --------
        bool
            是否成功
        """
        factor_df = self.calculate_factors_for_date(trade_date, factors=factors)

        if factor_df.empty:
            logger.info(f"交易日 {trade_date} 无有效因子计算结果（可能无数据）")
            return True  # 无数据不是错误，成功处理

        # 保存到数据库
        success = self.save_factor_values(factor_df)

        if success:
            logger.info(f"交易日 {trade_date} 因子计算完成，共 {len(factor_df)} 条记录")
            return True
        else:
            logger.error(f"交易日 {trade_date} 因子保存失败")
            return False

    def run_for_period(self, start_date, end_date, factors=None, force=False):
        """
        运行因子计算器处理日期范围

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期
        factors : list, optional
            要计算的因子列表，如果为None则计算所有因子

        Returns:
        --------
        bool
            是否成功
        """
        # 获取所有交易日（每月最后一个交易日）
        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT DISTINCT trade_date
                    FROM stock_daily
                    WHERE trade_date BETWEEN %s AND %s
                    ORDER BY trade_date
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                if not results:
                    logger.warning(f"日期范围 {start_date} 到 {end_date} 无交易日数据")
                    return False

                trade_dates = [row['trade_date'] for row in results]

                # 按月分组，取每月最后一个交易日
                monthly_dates = []
                current_month = None
                last_date = None

                for date_str in trade_dates:
                    if hasattr(date_str, 'year'):
                        date_obj = datetime(date_str.year, date_str.month, date_str.day)
                    else:
                        date_obj = datetime.strptime(str(date_str), '%Y-%m-%d')
                    month_key = date_obj.strftime('%Y-%m')

                    if month_key != current_month:
                        if last_date:
                            monthly_dates.append(last_date)
                        current_month = month_key

                    last_date = date_str

                # 添加最后一个月的最后一个交易日
                if last_date:
                    monthly_dates.append(last_date)

                logger.info(f"共发现 {len(monthly_dates)} 个月末交易日")

                # 处理每个月末交易日
                total_dates = len(monthly_dates)
                processed_count = 0
                skipped_count = 0
                calculated_count = 0
                no_data_count = 0
                error_count = 0

                for i, date_str in enumerate(monthly_dates):
                    date_str = str(date_str)
                    processed_count += 1

                    # 检查是否跳过该日期
                    should_skip = False

                    if factors is None:
                        # 计算所有因子：检查是否有足够记录（>=100条）
                        with self.connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = %s",
                                (date_str,)
                            )
                            result = cursor.fetchone()
                            if result['cnt'] >= 100:
                                if force:
                                    logger.info(f"强制重算日期（全因子）: {date_str} ({result['cnt']}条已有数据将被覆盖)")
                                else:
                                    logger.info(f"跳过已计算日期（全因子）: {date_str} ({result['cnt']}条)")
                                    should_skip = True
                                    skipped_count += 1
                    else:
                        # 计算指定因子：检查这些特定因子是否已计算
                        factor_placeholders = ','.join(['%s'] * len(factors))
                        with self.connection.cursor() as cursor:
                            sql = f"""
                                SELECT COUNT(DISTINCT factor_name) as cnt
                                FROM factor_values
                                WHERE trade_date = %s
                                AND factor_name IN ({factor_placeholders})
                            """
                            params = [date_str] + factors
                            cursor.execute(sql, params)
                            result = cursor.fetchone()
                            # 如果已经计算了所有指定的因子，跳过
                            if result['cnt'] >= len(factors):
                                if force:
                                    logger.info(f"强制重算日期（指定因子）: {date_str} ({result['cnt']}/{len(factors)}个因子将被覆盖)")
                                else:
                                    logger.info(f"跳过已计算日期（指定因子）: {date_str} ({result['cnt']}/{len(factors)}个因子已计算)")
                                    should_skip = True
                                    skipped_count += 1
                            elif result['cnt'] > 0:
                                logger.info(f"部分因子已计算: {date_str} ({result['cnt']}/{len(factors)}个因子已计算，将继续计算剩余因子)")

                    if should_skip:
                        continue

                    logger.info(f"处理月末交易日 [{i+1}/{total_dates}]: {date_str}")
                    success = self.run_for_date(date_str, factors=factors, force=force)

                    # 检查运行结果，但run_for_date现在在无数据时返回True
                    # 我们需要区分真正成功计算和仅处理（无数据）
                    # 通过检查factor_values表中是否有新增记录来判断
                    with self.connection.cursor() as cursor:
                        sql = f"""
                            SELECT COUNT(*) as cnt
                            FROM factor_values
                            WHERE trade_date = %s
                        """
                        if factors:
                            factor_placeholders = ','.join(['%s'] * len(factors))
                            sql += f" AND factor_name IN ({factor_placeholders})"
                            params = [date_str] + factors
                        else:
                            params = [date_str]

                        cursor.execute(sql, params)
                        result = cursor.fetchone()
                        date_factor_count = result['cnt'] if result else 0

                        if date_factor_count > 0:
                            calculated_count += 1
                            logger.info(f"日期 {date_str} 成功计算 {date_factor_count} 条因子记录")
                        else:
                            no_data_count += 1
                            logger.info(f"日期 {date_str} 无有效因子数据")

                # 总结报告
                logger.info(f"处理完成: 共 {total_dates} 个交易日")
                logger.info(f"  - 跳过已计算: {skipped_count} 个")
                logger.info(f"  - 成功计算因子: {calculated_count} 个")
                logger.info(f"  - 无有效数据: {no_data_count} 个")
                logger.info(f"  - 处理失败: {error_count} 个")

                # 返回True只要没有处理错误（即使没有计算新数据）
                return error_count == 0

        except Exception as e:
            logger.error(f"处理日期范围失败: {e}")
            return False

    def get_verification_stats(self):
        """
        获取验证统计数据

        Returns:
        --------
        dict
            验证统计数据
        """
        stats = {}

        try:
            with self.connection.cursor() as cursor:
                # 总记录数
                cursor.execute("SELECT COUNT(*) as cnt FROM factor_values")
                result = cursor.fetchone()
                stats['total_records'] = result['cnt'] if result else 0

                # 每个因子的股票覆盖率
                cursor.execute("""
                    SELECT factor_name, COUNT(DISTINCT code) as stock_count
                    FROM factor_values
                    GROUP BY factor_name
                    ORDER BY factor_name
                """)
                factor_coverage = cursor.fetchall()
                stats['factor_coverage'] = factor_coverage

                # 获取sh.600519最近5个截面日的全部因子值
                cursor.execute("""
                    SELECT trade_date, factor_name, factor_value
                    FROM factor_values
                    WHERE code = 'sh.600519'
                    ORDER BY trade_date DESC, factor_name
                    LIMIT 100
                """)
                maotai_factors = cursor.fetchall()
                stats['maotai_factors'] = maotai_factors

        except Exception as e:
            logger.error(f"获取验证统计数据失败: {e}")

        return stats

    def print_verification_report(self):
        """打印验证报告"""
        stats = self.get_verification_stats()

        print("=" * 60)
        print("因子计算引擎验证报告")
        print("=" * 60)

        print(f"当前代码定义因子数量: {len(self.FACTORS)} 个")
        print(f"因子值表总记录数: {stats.get('total_records', 0):,} 条")

        print("\n各因子股票覆盖率:")
        print("-" * 40)
        coverage = stats.get('factor_coverage', [])
        for item in coverage:
            print(f"  {item['factor_name']:20s}: {item['stock_count']:6d} 只股票")

        print("\nsh.600519 (贵州茅台) 最近5个截面日因子值:")
        print("-" * 40)
        maotai_factors = stats.get('maotai_factors', [])

        # 按日期分组
        date_groups = {}
        for item in maotai_factors:
            date = item['trade_date']
            if date not in date_groups:
                date_groups[date] = []
            date_groups[date].append(item)

        # 显示最近5个日期
        sorted_dates = sorted(date_groups.keys(), reverse=True)[:5]

        for date in sorted_dates:
            print(f"\n交易日: {date}")
            factors = date_groups[date]
            for item in factors:
                print(f"  {item['factor_name']:20s}: {item['factor_value']:.6f}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='因子计算引擎')
    parser.add_argument('--date', type=str, help='计算指定日期的因子 (格式: YYYY-MM-DD)')
    parser.add_argument('--start', type=str, help='开始日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='结束日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--factors', type=str, help='只计算指定因子，逗号分隔，如: inst_holding 或 inst_holding,roe')
    parser.add_argument('--verify', action='store_true', help='打印验证报告')
    parser.add_argument('--force', action='store_true', help='强制重新计算，忽略已有数据，覆盖写入')

    args = parser.parse_args()

    # 处理factors参数
    factors_list = None
    if args.factors:
        factors_list = [f.strip() for f in args.factors.split(',') if f.strip()]

    calculator = FactorCalculator()

    try:
        if args.verify:
            # 打印验证报告
            calculator.print_verification_report()

        elif args.date:
            # 单日模式
            success = calculator.run_for_date(args.date, factors=factors_list, force=args.force)
            if success:
                print(f"交易日 {args.date} 因子计算完成")
            else:
                print(f"交易日 {args.date} 因子计算失败")

        elif args.start and args.end:
            # 全量模式
            success = calculator.run_for_period(args.start, args.end, factors=factors_list, force=args.force)
            if success:
                print(f"日期范围 {args.start} 到 {args.end} 因子计算完成")
            else:
                print(f"日期范围 {args.start} 到 {args.end} 因子计算失败")

        else:
            # 无参数，显示帮助
            parser.print_help()

    except KeyboardInterrupt:
        print("\n用户中断操作")
    except Exception as e:
        print(f"运行失败: {e}")
        import traceback
        traceback.print_exc()
    finally:
        calculator.close()


if __name__ == '__main__':
    main()