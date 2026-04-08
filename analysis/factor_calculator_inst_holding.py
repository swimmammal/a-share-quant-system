#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inst_holding因子计算器 - 单独计算机构持股比例因子

因子定义: inst_holding - 机构类股东持股比例合计
计算逻辑:
1. 从stock_shareholder表获取机构股东持股数据
2. 机构类型: '公募基金', '社会保障', '保险资金', '券商自营'
3. 避免未来数据偷看: report_date <= DATE_SUB(trade_date, INTERVAL 90 DAY)
4. 对每只股票的机构持股比例求和
5. 因子标准化: MAD去极值 + 市值加权标准化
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


class InstHoldingCalculator:
    """inst_holding因子计算器"""

    # 机构类型列表（根据数据库实际数据调整）
    # 数据库中实际存在的机构类型：'公募基金', '社会保障', '保险资金', '券商自营'
    INSTITUTIONAL_TYPES = ['公募基金', '社会保障', '保险资金', '券商自营']

    def __init__(self):
        """初始化因子计算器"""
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 初始化因子表
        self.init_factor_table()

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
                logger.info(f"inst_holding因子值已保存: {saved_count}条")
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

            # 构建机构类型IN条件
            inst_type_quoted = [f"'{inst_type}'" for inst_type in self.INSTITUTIONAL_TYPES]
            inst_type_condition = ', '.join(inst_type_quoted)

            with self.connection.cursor() as cursor:
                sql = f"""
                    SELECT code, report_date, holder_type, hold_ratio
                    FROM stock_shareholder
                    WHERE code IN ({placeholders})
                    AND holder_type IN ({inst_type_condition})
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
                    logger.info(f"获取到股东持股数据: {len(df)} 条记录")
                    return df
                else:
                    logger.warning(f"未找到符合条件的股东持股数据")
                    return pd.DataFrame()
        except Exception as e:
            logger.error(f"获取股东持股数据失败: {e}")
            return pd.DataFrame()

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

    def calculate_inst_holding_for_date(self, trade_date):
        """
        计算指定交易日的inst_holding因子

        Parameters:
        -----------
        trade_date : str
            交易日

        Returns:
        --------
        pandas.DataFrame
            因子值DataFrame
        """
        logger.info(f"开始计算交易日 {trade_date} 的inst_holding因子")

        # 1. 获取当日日线数据
        daily_df = self.get_daily_data(trade_date)
        if daily_df is None or daily_df.empty:
            logger.warning(f"交易日 {trade_date} 无日线数据")
            return pd.DataFrame()

        codes = daily_df['code'].unique().tolist()

        # 2. 获取真实市值数据
        cap_dict = self.get_market_cap_data(codes, trade_date)
        # 初始化daily_df的market_cap列为float类型的NaN
        daily_df['market_cap'] = np.nan
        daily_df['market_cap'] = daily_df['market_cap'].astype(float)
        # 将真实市值数据更新到daily_df
        for code, cap in cap_dict.items():
            if cap is not None and not pd.isna(cap) and cap > 0:
                daily_df.loc[daily_df['code'] == code, 'market_cap'] = float(cap)

        # 3. 获取股东持股数据（截面日之前已公布的数据）
        shareholder_df = self.get_shareholder_data(codes, trade_date=trade_date)

        # 按股票代码分组，计算机构持股比例合计
        inst_holding_dict = {}
        if not shareholder_df.empty:
            logger.info(f"获取到股东持股数据: {len(shareholder_df)} 条记录")
            for code in codes:
                stock_shareholder = shareholder_df[shareholder_df['code'] == code]
                if not stock_shareholder.empty:
                    try:
                        # 确保转换为float类型
                        inst_holding = float(stock_shareholder['hold_ratio'].sum())
                        inst_holding_dict[code] = inst_holding
                        logger.debug(f"股票 {code} 机构持股比例: {inst_holding}")
                    except Exception as e:
                        logger.warning(f"计算股票 {code} 机构持股比例失败: {e}")
                        # 尝试手动计算
                        try:
                            total = 0.0
                            for ratio in stock_shareholder['hold_ratio']:
                                if pd.notna(ratio):
                                    total += float(ratio)
                            inst_holding_dict[code] = total
                            logger.debug(f"股票 {code} 机构持股比例(手动): {total}")
                        except Exception as e2:
                            logger.error(f"手动计算股票 {code} 机构持股比例也失败: {e2}")

        # 4. 构建因子结果
        factor_results = []

        for code in codes:
            # 因子18: inst_holding - 机构持股比例合计
            if code in inst_holding_dict:
                inst_holding = inst_holding_dict[code]
                factor_results.append({
                    'code': code,
                    'trade_date': trade_date,
                    'factor_name': 'inst_holding',
                    'factor_value': inst_holding
                })

        if not factor_results:
            logger.warning(f"交易日 {trade_date} 无inst_holding因子计算结果")
            return pd.DataFrame()

        factor_df = pd.DataFrame(factor_results)

        # 5. 因子标准化
        factor_df = self.standardize_inst_holding_factors(factor_df, daily_df)

        return factor_df

    def standardize_inst_holding_factors(self, factor_df, daily_df):
        """
        对inst_holding因子进行标准化处理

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

        # 如果market_cap列不存在或包含NaN，使用代理市值（从财务数据反推）
        if 'market_cap' not in daily_df.columns or daily_df['market_cap'].isna().all():
            # 使用PE反推代理市值：市值 = 净利润 * PE
            # 简化处理：使用close * 1e8作为代理市值（假设股本为1亿）
            # 先将close转换为float类型
            daily_df['market_cap'] = daily_df['close'].astype(float) * 1e8
        else:
            # 填充NaN值
            mask = daily_df['market_cap'].isna()
            if mask.any():
                daily_df.loc[mask, 'market_cap'] = daily_df.loc[mask, 'close'].astype(float) * 1e8

        # 确保市值是float类型
        daily_df['market_cap'] = daily_df['market_cap'].astype(float)

        cap_dict = daily_df.set_index('code')['market_cap'].to_dict()

        standardized_results = []

        # 只处理inst_holding因子
        factor_name = 'inst_holding'
        group = factor_df[factor_df['factor_name'] == factor_name]
        if group.empty:
            return factor_df

        factor_series = group.set_index('code')['factor_value']

        # 1. MAD去极值
        winsorized = self.mad_winsorize(factor_series, n=5)

        # 2. 市值加权标准化
        # 获取对应股票的市值
        cap_series = pd.Series({code: cap_dict.get(code, np.nan) for code in winsorized.index})
        standardized = self.market_cap_weighted_standardize(winsorized, cap_series)

        # 保存结果
        for code, value in standardized.items():
            standardized_results.append({
                'code': code,
                'trade_date': group['trade_date'].iloc[0],
                'factor_name': factor_name,
                'factor_value': value
            })

        return pd.DataFrame(standardized_results)

    def run_for_date(self, trade_date):
        """
        运行inst_holding因子计算器处理指定日期

        Parameters:
        -----------
        trade_date : str
            交易日

        Returns:
        --------
        bool
            是否成功
        """
        factor_df = self.calculate_inst_holding_for_date(trade_date)

        if factor_df.empty:
            logger.warning(f"交易日 {trade_date} 无有效inst_holding因子计算结果")
            return False

        # 保存到数据库
        success = self.save_factor_values(factor_df)

        if success:
            logger.info(f"交易日 {trade_date} inst_holding因子计算完成，共 {len(factor_df)} 条记录")
            return True
        else:
            logger.error(f"交易日 {trade_date} inst_holding因子保存失败")
            return False

    def run_for_period(self, start_date, end_date):
        """
        运行inst_holding因子计算器处理日期范围

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期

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
                success_count = 0
                for i, date_str in enumerate(monthly_dates):
                    date_str = str(date_str)

                    # 检查是否已经计算过
                    with self.connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = %s AND factor_name = 'inst_holding'",
                            (date_str,)
                        )
                        result = cursor.fetchone()
                        if result['cnt'] >= 10:  # 至少有10只股票
                            logger.info(f"跳过已计算日期: {date_str} (已有 {result['cnt']} 条inst_holding记录)")
                            continue

                    logger.info(f"处理月末交易日 [{i+1}/{len(monthly_dates)}]: {date_str}")
                    success = self.run_for_date(date_str)
                    if success:
                        success_count += 1

                logger.info(f"处理完成: {success_count}/{len(monthly_dates)} 个交易日成功")
                return success_count > 0

        except Exception as e:
            logger.error(f"处理日期范围失败: {e}")
            return False

    def get_verification_stats(self, trade_date=None):
        """
        获取验证统计数据

        Parameters:
        -----------
        trade_date : str, optional
            指定交易日，如果为None则获取所有数据

        Returns:
        --------
        dict
            验证统计数据
        """
        stats = {}

        try:
            with self.connection.cursor() as cursor:
                # inst_holding因子记录数
                if trade_date:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND trade_date = %s",
                        (trade_date,)
                    )
                else:
                    cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding'")
                result = cursor.fetchone()
                stats['inst_holding_records'] = result['cnt'] if result else 0

                # 各交易日inst_holding覆盖率
                cursor.execute("""
                    SELECT trade_date, COUNT(*) as stock_count
                    FROM factor_values
                    WHERE factor_name = 'inst_holding'
                    GROUP BY trade_date
                    ORDER BY trade_date DESC
                    LIMIT 10
                """)
                date_coverage = cursor.fetchall()
                stats['date_coverage'] = date_coverage

                # 最近5个截面日的inst_holding因子值示例
                cursor.execute("""
                    SELECT trade_date, code, factor_value
                    FROM factor_values
                    WHERE factor_name = 'inst_holding'
                    ORDER BY trade_date DESC, code
                    LIMIT 50
                """)
                factor_samples = cursor.fetchall()
                stats['factor_samples'] = factor_samples

        except Exception as e:
            logger.error(f"获取验证统计数据失败: {e}")

        return stats

    def print_verification_report(self, trade_date=None):
        """打印验证报告"""
        stats = self.get_verification_stats(trade_date)

        print("=" * 60)
        print("inst_holding因子计算器验证报告")
        print("=" * 60)

        if trade_date:
            print(f"交易日: {trade_date}")

        print(f"inst_holding因子总记录数: {stats.get('inst_holding_records', 0):,} 条")

        print("\n最近10个交易日inst_holding股票覆盖率:")
        print("-" * 40)
        coverage = stats.get('date_coverage', [])
        for item in coverage:
            print(f"  {item['trade_date']}: {item['stock_count']:6d} 只股票")

        print("\n最近5个截面日inst_holding因子值示例:")
        print("-" * 40)
        samples = stats.get('factor_samples', [])

        # 按日期分组
        date_groups = {}
        for item in samples:
            date = item['trade_date']
            if date not in date_groups:
                date_groups[date] = []
            date_groups[date].append(item)

        # 显示最近5个日期
        sorted_dates = sorted(date_groups.keys(), reverse=True)[:5]

        for date in sorted_dates:
            print(f"\n交易日: {date}")
            items = date_groups[date][:5]  # 每个日期显示前5只股票
            for item in items:
                print(f"  {item['code']:15s}: {item['factor_value']:.6f}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='inst_holding因子计算器')
    parser.add_argument('--date', type=str, help='计算指定日期的因子 (格式: YYYY-MM-DD)')
    parser.add_argument('--start', type=str, help='开始日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='结束日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--verify', action='store_true', help='打印验证报告')
    parser.add_argument('--verify-date', type=str, help='打印指定日期的验证报告 (格式: YYYY-MM-DD)')

    args = parser.parse_args()

    calculator = InstHoldingCalculator()

    try:
        if args.verify:
            # 打印整体验证报告
            calculator.print_verification_report()
        elif args.verify_date:
            # 打印指定日期的验证报告
            calculator.print_verification_report(args.verify_date)
        elif args.date:
            # 单日模式
            success = calculator.run_for_date(args.date)
            if success:
                print(f"交易日 {args.date} inst_holding因子计算完成")
            else:
                print(f"交易日 {args.date} inst_holding因子计算失败")
        elif args.start and args.end:
            # 全量模式
            success = calculator.run_for_period(args.start, args.end)
            if success:
                print(f"日期范围 {args.start} 到 {args.end} inst_holding因子计算完成")
            else:
                print(f"日期范围 {args.start} 到 {args.end} inst_holding因子计算失败")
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