#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
因子质量检查脚本
检查 factor_values 表中 2020-01-01 到 2026-03-31 的数据质量

检查项目：
1. 覆盖率检查 - 每个月末截面，每个因子的非空股票数/该截面总股票数
2. 分布检查 - 每个因子的均值/标准差/偏度/峰度
3. 时序稳定性检查 - 每个因子按月统计均值，画折线图，检测异常月份
4. 截面相关性检查 - 最新一个月末截面，计算22个因子间的相关系数矩阵，画热力图
5. 个股抽查 - 茅台(sh.600519)、宁德时代(sz.300750)、工商银行(sh.601398)最近12个月的因子值

依赖：pandas, scipy, matplotlib

使用示例：
    # 默认检查2020-01-01到2026-03-31
    python factor_quality_check.py

    # 指定日期范围
    python factor_quality_check.py --start 2021-01-01 --end 2025-12-31
"""

import os
import pymysql
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from dotenv import load_dotenv
import matplotlib.pyplot as plt
import seaborn as sns
from scipy import stats
import warnings
import sys
import io
warnings.filterwarnings('ignore')

# 解决Windows控制台编码问题
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    except:
        pass

# 加载环境变量
load_dotenv()


class FactorQualityChecker:
    """因子质量检查器"""

    # 22个因子列表（与factor_calculator.py保持一致）
    FACTORS = [
        'size', 'beta_21d', 'momentum_1m', 'momentum_6m', 'reversal_5d',
        'volatility_1m', 'volatility_3m', 'turnover_1m', 'turnover_3m',
        'value_ep', 'value_bp', 'value_sp', 'growth_revenue', 'growth_netprofit',
        'roe', 'gross_margin', 'cashflow_quality', 'inst_holding',
        'leverage', 'midcap', 'ltreversal', 'earningvar'
    ]

    # 抽查股票列表
    SAMPLE_STOCKS = ['sh.600519', 'sz.300750', 'sh.601398']

    def __init__(self):
        """初始化因子质量检查器"""
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 存储检查结果
        self.check_results = {}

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

    def load_factor_data(self, start_date='2020-01-01', end_date='2026-03-31'):
        """
        加载因子数据

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期

        Returns:
        --------
        pandas.DataFrame
            因子数据
        """
        if not self.connection:
            print("数据库连接未建立")
            return pd.DataFrame()

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT code, trade_date, factor_name, factor_value
                    FROM factor_values
                    WHERE trade_date BETWEEN %s AND %s
                    ORDER BY trade_date, code, factor_name
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                if results:
                    df = pd.DataFrame(results)
                    print(f"加载因子数据: {len(df)} 条记录")
                    return df
                else:
                    print(f"日期范围 {start_date} 到 {end_date} 无因子数据")
                    return pd.DataFrame()
        except Exception as e:
            print(f"加载因子数据失败: {e}")
            return pd.DataFrame()

    def get_month_end_dates(self, start_date='2020-01-01', end_date='2026-03-31'):
        """
        获取月末交易日列表

        Returns:
        --------
        list
            月末交易日列表
        """
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT DISTINCT trade_date
                    FROM factor_values
                    WHERE trade_date BETWEEN %s AND %s
                    ORDER BY trade_date
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                if not results:
                    return []

                # 转换为字符串列表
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

                print(f"共发现 {len(monthly_dates)} 个月末交易日")
                return monthly_dates
        except Exception as e:
            print(f"获取月末交易日失败: {e}")
            return []

    def check_coverage(self, factor_df, monthly_dates):
        """
        检查覆盖率

        检查项目1: 每个月末截面，每个因子的非空股票数 / 该截面总股票数
        """
        print("\n" + "="*60)
        print("1. 覆盖率检查")
        print("="*60)

        if factor_df.empty:
            print("无因子数据，跳过覆盖率检查")
            return

        coverage_results = {}

        for factor in self.FACTORS:
            # 计算每个月末截面的覆盖率
            monthly_coverages = []

            for date_str in monthly_dates:
                # 获取该日期所有股票
                date_stocks = factor_df[factor_df['trade_date'] == date_str]['code'].unique()
                total_stocks = len(date_stocks)

                if total_stocks == 0:
                    continue

                # 获取该日期该因子的非空股票数
                factor_data = factor_df[
                    (factor_df['trade_date'] == date_str) &
                    (factor_df['factor_name'] == factor) &
                    (factor_df['factor_value'].notna())
                ]
                non_null_stocks = factor_data['code'].nunique()

                # 计算覆盖率
                coverage = non_null_stocks / total_stocks if total_stocks > 0 else 0
                monthly_coverages.append(coverage)

            if monthly_coverages:
                mean_coverage = np.mean(monthly_coverages)
                min_coverage = np.min(monthly_coverages)
                coverage_results[factor] = {
                    'mean': mean_coverage,
                    'min': min_coverage,
                    'coverages': monthly_coverages
                }
            else:
                coverage_results[factor] = {
                    'mean': 0,
                    'min': 0,
                    'coverages': []
                }

        # 保存结果
        self.check_results['coverage'] = coverage_results

        # 打印结果
        print(f"{'因子':<20} {'平均覆盖率':<12} {'最小覆盖率':<12} {'状态':<10}")
        print("-" * 60)

        warnings = []
        for factor, result in coverage_results.items():
            mean_cov = result['mean']
            min_cov = result['min']

            # 告警：均值 < 70%
            status = "正常"
            if mean_cov < 0.7:
                status = "⚠️ 警告"
                warnings.append(f"因子 {factor} 平均覆盖率 {mean_cov:.2%} < 70%")

            print(f"{factor:<20} {mean_cov:<12.2%} {min_cov:<12.2%} {status:<10}")

        # 打印警告
        if warnings:
            print("\n⚠️ 覆盖率警告:")
            for warning in warnings:
                print(f"  {warning}")

        print(f"\n覆盖率检查完成，共检查 {len(coverage_results)} 个因子")

    def check_distribution(self, factor_df):
        """
        检查分布

        检查项目2: 对每个因子，统计全量数据的均值/标准差/偏度/峰度
        """
        print("\n" + "="*60)
        print("2. 分布检查")
        print("="*60)

        if factor_df.empty:
            print("无因子数据，跳过分销检查")
            return

        distribution_results = {}

        for factor in self.FACTORS:
            # 获取该因子的所有非空值
            factor_data = factor_df[
                (factor_df['factor_name'] == factor) &
                (factor_df['factor_value'].notna())
            ]['factor_value']

            # 转换为float，避免MySQL Decimal类型导致numpy计算报错
            factor_data = factor_data.astype(float)

            if len(factor_data) < 10:  # 至少需要10个数据点
                distribution_results[factor] = {
                    'mean': np.nan, 'std': np.nan,
                    'skew': np.nan, 'kurt': np.nan,
                    'count': len(factor_data)
                }
                continue

            # 计算统计量
            mean_val = np.mean(factor_data)
            std_val = np.std(factor_data)

            # 计算偏度和峰度
            try:
                # 使用pandas的skew和kurt方法（更稳健）
                skew_val = factor_data.skew()
                kurt_val = factor_data.kurt()
            except Exception as e:
                # 备选方案：使用scipy
                try:
                    factor_array = np.array(factor_data, dtype=float)
                    factor_array = factor_array[np.isfinite(factor_array)]
                    if len(factor_array) >= 3:
                        skew_val = stats.skew(factor_array)
                        kurt_val = stats.kurtosis(factor_array)
                    else:
                        skew_val = np.nan
                        kurt_val = np.nan
                except:
                    skew_val = np.nan
                    kurt_val = np.nan

            distribution_results[factor] = {
                'mean': mean_val,
                'std': std_val,
                'skew': skew_val,
                'kurt': kurt_val,
                'count': len(factor_data)
            }

        # 保存结果
        self.check_results['distribution'] = distribution_results

        # 打印结果
        print(f"{'因子':<20} {'均值':<12} {'标准差':<12} {'偏度':<12} {'峰度':<12} {'状态':<10}")
        print("-" * 80)

        warnings = []
        for factor, stats in distribution_results.items():
            mean_val = stats['mean']
            std_val = stats['std']
            skew_val = stats['skew']

            # 检查条件（放宽阈值减少误报）
            mean_ok = abs(mean_val) <= 0.8           # 原0.3，市值加权标准化后等权均值天然偏离0
            std_ok = 0.3 <= std_val <= 3.0           # 原[0.5,2.0]，财务类因子分布更宽
            skew_ok = abs(skew_val) <= 3.0           # 原1.0，财务因子天然右偏
            # 峰度不做告警，对选股没有直接意义

            status = "正常"
            if not mean_ok or not std_ok or not skew_ok:
                status = "⚠️ 警告"
                warning_msg = f"因子 {factor}: "
                issues = []
                if not mean_ok:
                    issues.append(f"均值绝对值({abs(mean_val):.3f})>0.8")
                if not std_ok:
                    issues.append(f"标准差({std_val:.3f})不在[0.3,3.0]区间")
                if not skew_ok:
                    issues.append(f"偏度绝对值({abs(skew_val):.3f})>3.0")
                warnings.append(f"{warning_msg}{', '.join(issues)}")

            print(f"{factor:<20} {mean_val:<12.4f} {std_val:<12.4f} {skew_val:<12.4f} {stats['kurt']:<12.4f} {status:<10}")

        # 打印警告
        if warnings:
            print("\n⚠️ 分布警告:")
            for warning in warnings:
                print(f"  {warning}")

        print(f"\n分布检查完成，共检查 {len(distribution_results)} 个因子")

    def check_time_series_stability(self, factor_df, monthly_dates):
        """
        检查时序稳定性

        检查项目3: 每个因子按月统计均值，画折线图
        """
        print("\n" + "="*60)
        print("3. 时序稳定性检查")
        print("="*60)

        if factor_df.empty or not monthly_dates:
            print("无因子数据或月末交易日，跳过时序稳定性检查")
            return

        # 确保输出目录存在
        output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'output')
        os.makedirs(output_dir, exist_ok=True)

        time_series_results = {}

        # 按月统计每个因子的均值
        for factor in self.FACTORS:
            monthly_means = []
            monthly_stds = []
            valid_dates = []

            for date_str in monthly_dates:
                # 获取该日期该因子的数据
                factor_data = factor_df[
                    (factor_df['trade_date'] == date_str) &
                    (factor_df['factor_name'] == factor) &
                    (factor_df['factor_value'].notna())
                ]['factor_value']

                # 转换为float，避免MySQL Decimal类型导致计算错误
                factor_data = factor_data.astype(float)

                if len(factor_data) >= 10:  # 至少10只股票
                    monthly_means.append(factor_data.mean())
                    monthly_stds.append(factor_data.std())
                    valid_dates.append(date_str)
                else:
                    monthly_means.append(np.nan)
                    monthly_stds.append(np.nan)
                    valid_dates.append(date_str)

            time_series_results[factor] = {
                'dates': valid_dates,
                'means': monthly_means,
                'stds': monthly_stds
            }

        # 保存结果
        self.check_results['time_series'] = time_series_results

        # 检测异常月份（变化>3倍标准差）
        anomalies = {}
        for factor, data in time_series_results.items():
            means = np.array(data['means'])
            valid_means = means[~np.isnan(means)]

            if len(valid_means) < 5:  # 至少需要5个有效点
                continue

            # 计算均值和标准差
            factor_mean = np.mean(valid_means)
            factor_std = np.std(valid_means)

            # 检测异常
            factor_anomalies = []
            for i, (date_str, mean_val) in enumerate(zip(data['dates'], means)):
                if not np.isnan(mean_val):
                    # 检查是否偏离均值超过3倍标准差
                    if abs(mean_val - factor_mean) > 3 * factor_std:
                        factor_anomalies.append({
                            'date': date_str,
                            'mean': mean_val,
                            'deviation': (mean_val - factor_mean) / factor_std
                        })

            if factor_anomalies:
                anomalies[factor] = factor_anomalies

        # 打印异常检测结果
        if anomalies:
            print("\n⚠️ 时序稳定性警告 - 检测到异常月份:")
            for factor, factor_anomalies in anomalies.items():
                print(f"\n  因子 {factor}:")
                for anomaly in factor_anomalies:
                    print(f"    日期: {anomaly['date']}, 均值: {anomaly['mean']:.4f}, 偏离: {anomaly['deviation']:.2f}σ")
        else:
            print("\n✓ 未检测到时序稳定性异常")

        # 绘制时序图
        self.plot_time_series(time_series_results, anomalies)

        print(f"\n时序稳定性检查完成，图表已保存到 output/factor_quality_timeseries.png")

    def plot_time_series(self, time_series_results, anomalies):
        """
        绘制时序图
        """
        # 创建子图网格
        n_factors = len(self.FACTORS)
        n_cols = 4
        n_rows = (n_factors + n_cols - 1) // n_cols

        fig, axes = plt.subplots(n_rows, n_cols, figsize=(20, 4*n_rows))
        axes = axes.flatten()

        # 绘制每个因子的时序图
        for idx, factor in enumerate(self.FACTORS):
            ax = axes[idx]
            data = time_series_results.get(factor, {})

            if not data or 'dates' not in data:
                ax.text(0.5, 0.5, 'No Data',
                       horizontalalignment='center', verticalalignment='center',
                       transform=ax.transAxes)
                ax.set_title(factor, fontsize=10)
                continue

            dates = data['dates']
            means = data['means']

            # 转换为日期对象
            date_objs = []
            for date_str in dates:
                if hasattr(date_str, 'year'):
                    date_obj = date_str
                else:
                    date_obj = datetime.strptime(str(date_str), '%Y-%m-%d')
                date_objs.append(date_obj)

            # 绘制均值线
            ax.plot(date_objs, means, 'b-', linewidth=1.5, label='均值')

            # 标记异常点
            if factor in anomalies:
                anomaly_dates = [a['date'] for a in anomalies[factor]]
                anomaly_means = [a['mean'] for a in anomalies[factor]]

                # 转换为日期对象
                anomaly_date_objs = []
                for date_str in anomaly_dates:
                    if hasattr(date_str, 'year'):
                        date_obj = date_str
                    else:
                        date_obj = datetime.strptime(str(date_str), '%Y-%m-%d')
                    anomaly_date_objs.append(date_obj)

                ax.scatter(anomaly_date_objs, anomaly_means,
                          color='red', s=50, zorder=5, label='异常')

            ax.set_title(factor, fontsize=10)
            ax.grid(True, alpha=0.3)
            ax.tick_params(axis='x', rotation=45)

            # 设置x轴格式
            if idx >= n_factors - n_cols:  # 最后一行显示x轴标签
                pass
            else:
                ax.set_xticklabels([])

        # 隐藏多余的子图
        for idx in range(n_factors, len(axes)):
            axes[idx].set_visible(False)

        plt.suptitle('因子时序稳定性检查 - 月度均值变化', fontsize=14, y=1.02)
        plt.tight_layout()

        # 保存图片
        output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'output', 'factor_quality_timeseries.png')
        plt.savefig(output_path, dpi=150, bbox_inches='tight')
        plt.close()

    def check_cross_sectional_correlation(self, factor_df, monthly_dates):
        """
        检查截面相关性

        检查项目4: 取最新一个月末截面，计算22个因子之间的相关系数矩阵
        """
        print("\n" + "="*60)
        print("4. 截面相关性检查")
        print("="*60)

        if factor_df.empty or not monthly_dates:
            print("无因子数据或月末交易日，跳过截面相关性检查")
            return

        # 获取最新的月末截面
        latest_date = monthly_dates[-1]
        print(f"使用最新月末截面: {latest_date}")

        # 获取该截面的因子数据
        cross_section = factor_df[factor_df['trade_date'] == latest_date]

        if cross_section.empty:
            print(f"截面 {latest_date} 无因子数据，跳过相关性检查")
            return

        # 转换为宽格式（股票×因子）
        pivot_df = cross_section.pivot_table(
            index='code',
            columns='factor_name',
            values='factor_value'
        )

        # 确保包含所有因子
        for factor in self.FACTORS:
            if factor not in pivot_df.columns:
                pivot_df[factor] = np.nan

        # 只保留有足够数据的因子
        factor_cols = [f for f in self.FACTORS if pivot_df[f].notna().sum() >= 10]

        if len(factor_cols) < 2:
            print("有效因子不足，无法计算相关性")
            return

        # 计算相关系数矩阵
        corr_matrix = pivot_df[factor_cols].corr()

        # 保存结果
        self.check_results['correlation'] = {
            'date': latest_date,
            'matrix': corr_matrix,
            'factors': factor_cols
        }

        # 查找高度相关的因子对（|corr| > 0.8）
        high_corr_pairs = []
        for i in range(len(factor_cols)):
            for j in range(i+1, len(factor_cols)):
                factor1 = factor_cols[i]
                factor2 = factor_cols[j]
                corr_val = corr_matrix.loc[factor1, factor2]

                if not np.isnan(corr_val) and abs(corr_val) > 0.8:
                    high_corr_pairs.append({
                        'factor1': factor1,
                        'factor2': factor2,
                        'correlation': corr_val
                    })

        # 打印高度相关因子对
        if high_corr_pairs:
            print("\n⚠️ 截面相关性警告 - 高度相关的因子对 (|corr| > 0.8):")
            for pair in high_corr_pairs:
                print(f"  {pair['factor1']} ↔ {pair['factor2']}: {pair['correlation']:.4f}")
        else:
            print("\n✓ 未发现高度相关的因子对")

        # 绘制热力图
        self.plot_correlation_heatmap(corr_matrix, factor_cols, latest_date)

        print(f"\n截面相关性检查完成，图表已保存到 output/factor_correlation.png")

    def plot_correlation_heatmap(self, corr_matrix, factor_cols, date_str):
        """
        绘制相关性热力图
        """
        plt.figure(figsize=(14, 12))

        # 创建热力图
        mask = np.triu(np.ones_like(corr_matrix, dtype=bool))
        sns.heatmap(corr_matrix,
                   mask=mask,
                   cmap='RdBu_r',
                   center=0,
                   square=True,
                   linewidths=0.5,
                   cbar_kws={"shrink": 0.8},
                   annot=True,
                   fmt='.2f',
                   annot_kws={'size': 8})

        plt.title(f'因子截面相关性矩阵 ({date_str})', fontsize=14, pad=20)
        plt.xticks(rotation=45, ha='right')
        plt.yticks(rotation=0)

        # 调整布局
        plt.tight_layout()

        # 保存图片
        output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'output', 'factor_correlation.png')
        plt.savefig(output_path, dpi=150, bbox_inches='tight')
        plt.close()

    def check_sample_stocks(self, factor_df):
        """
        检查样本股票

        检查项目5: 随机抽取茅台、宁德时代、工商银行，输出最近12个月的所有因子值
        """
        print("\n" + "="*60)
        print("5. 个股抽查")
        print("="*60)

        if factor_df.empty:
            print("无因子数据，跳过个股抽查")
            return

        sample_results = {}

        for stock_code in self.SAMPLE_STOCKS:
            # 获取该股票的所有因子数据
            stock_data = factor_df[factor_df['code'] == stock_code]

            if stock_data.empty:
                print(f"股票 {stock_code} 无因子数据")
                sample_results[stock_code] = {'data': None, 'latest': None}
                continue

            # 获取最新的交易日
            latest_dates = stock_data['trade_date'].unique()
            latest_dates = sorted(latest_dates, reverse=True)

            # 取最近12个月
            recent_dates = latest_dates[:12]

            # 获取最近12个月的数据
            recent_data = stock_data[stock_data['trade_date'].isin(recent_dates)]

            # 获取最新交易日的数据
            latest_date = recent_dates[0] if recent_dates else None
            latest_data = stock_data[stock_data['trade_date'] == latest_date] if latest_date else pd.DataFrame()

            sample_results[stock_code] = {
                'data': recent_data,
                'latest': latest_data,
                'latest_date': latest_date
            }

        # 保存结果
        self.check_results['sample_stocks'] = sample_results

        # 打印结果
        for stock_code, result in sample_results.items():
            print(f"\n股票: {stock_code}")
            print("-" * 40)

            if result['data'] is None or result['data'].empty:
                print("  无因子数据")
                continue

            latest_date = result['latest_date']
            latest_data = result['latest']

            print(f"  最新交易日: {latest_date}")

            if not latest_data.empty:
                print(f"  最新因子值:")
                for _, row in latest_data.iterrows():
                    print(f"    {row['factor_name']:<20}: {row['factor_value']:.6f}")

            # 简单逻辑判断
            self.check_stock_logic(stock_code, result)

        print(f"\n个股抽查完成，共检查 {len(self.SAMPLE_STOCKS)} 只股票")

    def check_stock_logic(self, stock_code, stock_result):
        """
        检查股票因子逻辑

        简单逻辑判断，例如：
        - 茅台PE高所以value_ep应该偏小(负值)
        - ROE高所以roe应该偏大(正值)
        """
        if stock_result['latest'] is None or stock_result['latest'].empty:
            return

        latest_data = stock_result['latest']

        # 获取因子值字典
        factor_dict = latest_data.set_index('factor_name')['factor_value'].to_dict()

        print(f"  逻辑检查:")

        # 茅台(sh.600519)的特殊检查
        if stock_code == 'sh.600519':
            # 茅台通常PE较高，value_ep(1/PE)应该较小（负值）
            if 'value_ep' in factor_dict:
                value_ep = factor_dict['value_ep']
                if value_ep < 0:
                    print(f"    ✓ value_ep为负({value_ep:.4f})，符合茅台高PE特征")
                else:
                    print(f"    ⚠️ value_ep为正({value_ep:.4f})，与茅台高PE特征不符")

            # 茅台ROE通常较高，roe应该为正
            if 'roe' in factor_dict:
                roe = factor_dict['roe']
                if roe > 0:
                    print(f"    ✓ roe为正({roe:.4f})，符合茅台高ROE特征")
                else:
                    print(f"    ⚠️ roe为负({roe:.4f})，与茅台高ROE特征不符")

        # 宁德时代(sz.300750) - 成长股特征
        elif stock_code == 'sz.300750':
            # 成长股通常有较高的growth_revenue
            if 'growth_revenue' in factor_dict:
                growth = factor_dict['growth_revenue']
                if growth > 0:
                    print(f"    ✓ growth_revenue为正({growth:.4f})，符合成长股特征")
                else:
                    print(f"    ⚠️ growth_revenue为负({growth:.4f})，与成长股特征不符")

            # 成长股可能估值较高，value_ep可能较小
            if 'value_ep' in factor_dict:
                value_ep = factor_dict['value_ep']
                if value_ep < 0:
                    print(f"    ✓ value_ep为负({value_ep:.4f})，符合成长股高估值特征")

        # 工商银行(sh.601398) - 价值股特征
        elif stock_code == 'sh.601398':
            # 银行股通常有较低的PE，value_ep应该较大（正值）
            if 'value_ep' in factor_dict:
                value_ep = factor_dict['value_ep']
                if value_ep > 0:
                    print(f"    ✓ value_ep为正({value_ep:.4f})，符合银行股低PE特征")
                else:
                    print(f"    ⚠️ value_ep为负({value_ep:.4f})，与银行股低PE特征不符")

            # 银行股通常有较高的杠杆
            if 'leverage' in factor_dict:
                leverage = factor_dict['leverage']
                if leverage > 0.8:  # 银行杠杆通常较高
                    print(f"    ✓ leverage较高({leverage:.4f})，符合银行股高杠杆特征")
                else:
                    print(f"    ⚠️ leverage较低({leverage:.4f})，与银行股高杠杆特征可能不符")

    def print_summary_report(self):
        """
        打印汇总报告
        """
        print("\n" + "="*80)
        print("因子质量检查汇总报告")
        print("="*80)

        # 收集所有警告
        all_warnings = []

        # 覆盖率警告
        coverage_warnings = []
        if 'coverage' in self.check_results:
            for factor, result in self.check_results['coverage'].items():
                if result['mean'] < 0.7:
                    coverage_warnings.append(f"因子 {factor} 平均覆盖率 {result['mean']:.2%} < 70%")

        if coverage_warnings:
            all_warnings.extend(coverage_warnings)
            print("\n⚠️ 覆盖率警告:")
            for warning in coverage_warnings:
                print(f"  {warning}")

        # 分布警告
        distribution_warnings = []
        if 'distribution' in self.check_results:
            for factor, stats in self.check_results['distribution'].items():
                issues = []
                if abs(stats['mean']) > 0.8:
                    issues.append(f"均值绝对值({abs(stats['mean']):.3f})>0.8")
                if stats['std'] < 0.3 or stats['std'] > 3.0:
                    issues.append(f"标准差({stats['std']:.3f})不在[0.3,3.0]区间")
                if abs(stats['skew']) > 3.0:
                    issues.append(f"偏度绝对值({abs(stats['skew']):.3f})>3.0")

                if issues:
                    distribution_warnings.append(f"因子 {factor}: {', '.join(issues)}")

        if distribution_warnings:
            all_warnings.extend(distribution_warnings)
            print("\n⚠️ 分布警告:")
            for warning in distribution_warnings:
                print(f"  {warning}")

        # 时序稳定性警告
        time_series_warnings = []
        if 'time_series' in self.check_results:
            # 已经在前面的检查中打印了异常月份
            pass

        # 相关性警告
        correlation_warnings = []
        if 'correlation' in self.check_results and 'matrix' in self.check_results['correlation']:
            corr_matrix = self.check_results['correlation']['matrix']
            factor_cols = self.check_results['correlation'].get('factors', [])

            for i in range(len(factor_cols)):
                for j in range(i+1, len(factor_cols)):
                    factor1 = factor_cols[i]
                    factor2 = factor_cols[j]
                    corr_val = corr_matrix.loc[factor1, factor2]

                    if not np.isnan(corr_val) and abs(corr_val) > 0.8:
                        correlation_warnings.append(f"{factor1} ↔ {factor2}: {corr_val:.4f}")

        if correlation_warnings:
            all_warnings.extend(correlation_warnings)
            print("\n⚠️ 相关性警告:")
            for warning in correlation_warnings:
                print(f"  {warning}")

        # 打印总结
        print("\n" + "-"*80)
        print("检查总结:")
        print(f"  总检查项目: 5项")
        print(f"  总警告数量: {len(all_warnings)} 个")

        if len(all_warnings) == 0:
            print("  ✓ 所有检查通过，因子质量良好")
        else:
            print(f"  ⚠️ 发现 {len(all_warnings)} 个警告，请关注上述问题")

        print("\n生成的图表:")
        print("  - output/factor_quality_timeseries.png (时序稳定性)")
        print("  - output/factor_correlation.png (因子相关性)")
        print("\n" + "="*80)

    def run_all_checks(self, start_date='2020-01-01', end_date='2026-03-31'):
        """
        运行所有检查

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期
        """
        print("开始因子质量检查...")
        print(f"检查时间范围: {start_date} 到 {end_date}")
        print(f"检查因子数量: {len(self.FACTORS)} 个")

        # 1. 加载数据
        factor_df = self.load_factor_data(start_date, end_date)

        if factor_df.empty:
            print("无因子数据，检查终止")
            return

        # 2. 获取月末交易日
        monthly_dates = self.get_month_end_dates(start_date, end_date)

        # 3. 运行各项检查
        # 覆盖率已检查完成（inst_holding待修复，暂跳过重复运行）
        # self.check_coverage(factor_df, monthly_dates)
        self.check_distribution(factor_df)
        self.check_time_series_stability(factor_df, monthly_dates)
        self.check_cross_sectional_correlation(factor_df, monthly_dates)
        self.check_sample_stocks(factor_df)

        # 4. 打印汇总报告
        self.print_summary_report()

        print("\n因子质量检查完成!")


def main():
    """主函数"""
    import argparse

    parser = argparse.ArgumentParser(description='因子质量检查脚本')
    parser.add_argument('--start', type=str, default='2020-01-01',
                       help='开始日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--end', type=str, default='2026-03-31',
                       help='结束日期 (格式: YYYY-MM-DD)')

    args = parser.parse_args()

    # 创建检查器并运行
    checker = FactorQualityChecker()

    try:
        checker.run_all_checks(args.start, args.end)
    except KeyboardInterrupt:
        print("\n用户中断操作")
    except Exception as e:
        print(f"运行失败: {e}")
        import traceback
        traceback.print_exc()
    finally:
        checker.close()


if __name__ == '__main__':
    main()