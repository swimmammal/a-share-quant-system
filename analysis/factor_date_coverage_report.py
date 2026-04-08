#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
因子日期覆盖情况报告 - 对比margin_flow与其他因子的数据完整性
"""
import pymysql
import pandas as pd
import os
import sys
from dotenv import load_dotenv
from datetime import datetime, timedelta

# 修复Windows控制台编码问题
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except AttributeError:
    pass

# 加载环境变量
load_dotenv()

# 数据库配置
host = os.getenv('DB_HOST', 'localhost')
port = int(os.getenv('DB_PORT', 3306))
user = os.getenv('DB_USER', 'root')
password = os.getenv('DB_PASSWORD', '')
database = os.getenv('DB_NAME', 'stock_db')

# 连接数据库
connection = pymysql.connect(
    host=host,
    port=port,
    user=user,
    password=password,
    database=database,
    charset='utf8mb4',
    cursorclass=pymysql.cursors.DictCursor
)

print("=== 因子日期覆盖情况详细报告 ===\n")

try:
    with connection.cursor() as cursor:
        # 1. 获取stock_pool日期范围
        print("1. 基准日期范围 (stock_pool):")
        print("-" * 60)
        cursor.execute("""
            SELECT MIN(trade_date) as min_date,
                   MAX(trade_date) as max_date,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(DISTINCT code) as stock_count
            FROM stock_pool
        """)
        pool_stats = cursor.fetchone()

        if pool_stats:
            print(f"   日期范围: {pool_stats['min_date']} ~ {pool_stats['max_date']}")
            print(f"   日期数: {pool_stats['date_count']}")
            print(f"   股票数: {pool_stats['stock_count']}")

            # 获取所有日期列表
            cursor.execute("SELECT DISTINCT trade_date FROM stock_pool ORDER BY trade_date")
            pool_dates = [row['trade_date'] for row in cursor.fetchall()]
            pool_dates_set = set(pool_dates)
            print(f"   示例日期: {pool_dates[0]}, {pool_dates[1]}, ..., {pool_dates[-1]}")
        else:
            print("   [FAIL] 无法获取stock_pool统计信息")
            pool_dates_set = set()

        # 2. 获取所有因子列表及其日期统计
        print("\n2. 各因子日期覆盖统计 (与stock_pool对比):")
        print("-" * 60)

        cursor.execute("""
            SELECT factor_name,
                   COUNT(DISTINCT trade_date) as date_count,
                   MIN(trade_date) as min_date,
                   MAX(trade_date) as max_date,
                   COUNT(DISTINCT code) as stock_count,
                   COUNT(*) as total_records
            FROM factor_values
            GROUP BY factor_name
            ORDER BY date_count DESC, factor_name
        """)
        all_factors_stats = cursor.fetchall()

        # 创建统计表格
        stats_data = []
        for row in all_factors_stats:
            factor_name = row['factor_name']

            # 获取该因子的具体日期
            cursor.execute("""
                SELECT DISTINCT trade_date
                FROM factor_values
                WHERE factor_name = %s
                ORDER BY trade_date
            """, (factor_name,))
            factor_dates = [row2['trade_date'] for row2 in cursor.fetchall()]
            factor_dates_set = set(factor_dates)

            # 计算与stock_pool的公共日期
            common_dates = factor_dates_set.intersection(pool_dates_set)
            common_count = len(common_dates)

            # 计算覆盖率
            pool_date_count = len(pool_dates_set)
            coverage_pct = common_count / pool_date_count * 100 if pool_date_count > 0 else 0

            # 计算日期连续性
            date_gaps = []
            if len(factor_dates) > 1:
                factor_dates_sorted = sorted(factor_dates)
                for i in range(1, len(factor_dates_sorted)):
                    prev = factor_dates_sorted[i-1]
                    curr = factor_dates_sorted[i]
                    if hasattr(prev, 'to_pydatetime'):
                        prev_dt = prev.to_pydatetime()
                        curr_dt = curr.to_pydatetime()
                    else:
                        prev_dt = prev
                        curr_dt = curr
                    gap = (curr_dt - prev_dt).days
                    if gap > 35:  # 超过35天视为缺口
                        date_gaps.append(f"{prev}~{curr}({gap}天)")

            stats_data.append({
                'factor_name': factor_name,
                'date_count': row['date_count'],
                'common_with_pool': common_count,
                'coverage_pct': coverage_pct,
                'min_date': row['min_date'],
                'max_date': row['max_date'],
                'stock_count': row['stock_count'],
                'total_records': row['total_records'],
                'date_gaps': len(date_gaps),
                'gap_example': date_gaps[0] if date_gaps else None
            })

        # 转换为DataFrame并排序
        df_stats = pd.DataFrame(stats_data)
        df_stats = df_stats.sort_values(['coverage_pct', 'date_count'], ascending=[False, False])

        # 打印表格
        print(f"   共 {len(df_stats)} 个因子:")
        print()
        print(f"   {'因子名称':<20} {'总日期数':>8} {'与pool公共日期':>12} {'覆盖率':>8} {'最早日期':>12} {'最晚日期':>12} {'股票数':>8} {'记录数':>10} {'日期缺口':>8}")
        print(f"   {'-'*20} {'-'*8} {'-'*12} {'-'*8} {'-'*12} {'-'*12} {'-'*8} {'-'*10} {'-'*8}")

        for _, row in df_stats.iterrows():
            # 高亮显示margin_flow
            highlight = '*' if row['factor_name'] == 'margin_flow' else ' '
            coverage_color = ''
            if row['coverage_pct'] < 50:
                coverage_color = '[低]'
            elif row['coverage_pct'] < 80:
                coverage_color = '[中]'
            else:
                coverage_color = '[高]'

            print(f"   {highlight}{row['factor_name']:<19} {row['date_count']:>8} {row['common_with_pool']:>12} {row['coverage_pct']:>7.1f}%{coverage_color:<3} {row['min_date']:>12} {row['max_date']:>12} {row['stock_count']:>8} {row['total_records']:>10} {row['date_gaps']:>8}")

            # 如果有日期缺口，显示示例
            if row['gap_example']:
                print(f"       缺口示例: {row['gap_example']}")

        # 3. margin_flow详细分析
        print("\n3. margin_flow因子详细分析:")
        print("-" * 60)

        margin_flow_stats = df_stats[df_stats['factor_name'] == 'margin_flow']
        if not margin_flow_stats.empty:
            mf_row = margin_flow_stats.iloc[0]
            print(f"   总日期数: {mf_row['date_count']} (其他因子平均: {df_stats['date_count'].mean():.1f})")
            print(f"   与stock_pool公共日期: {mf_row['common_with_pool']}")
            print(f"   覆盖率: {mf_row['coverage_pct']:.1f}% (排名: {df_stats.index.get_loc(mf_row.name) + 1}/{len(df_stats)})")
            print(f"   日期范围: {mf_row['min_date']} ~ {mf_row['max_date']}")
            print(f"   股票数: {mf_row['stock_count']}")
            print(f"   记录数: {mf_row['total_records']}")
            print(f"   日期缺口数: {mf_row['date_gaps']}")

            # 检查具体缺失的日期段
            cursor.execute("""
                SELECT trade_date
                FROM factor_values
                WHERE factor_name = 'margin_flow'
                ORDER BY trade_date
            """)
            mf_dates = [row['trade_date'] for row in cursor.fetchall()]

            # 找出缺失的主要连续日期段（相对于stock_pool）
            missing_periods = []
            current_gap_start = None
            current_gap_end = None

            for i, pool_date in enumerate(pool_dates):
                if pool_date not in set(mf_dates):
                    if current_gap_start is None:
                        current_gap_start = pool_date
                    current_gap_end = pool_date
                else:
                    if current_gap_start is not None:
                        missing_periods.append((current_gap_start, current_gap_end))
                        current_gap_start = None
                        current_gap_end = None

            if current_gap_start is not None:
                missing_periods.append((current_gap_start, current_gap_end))

            if missing_periods:
                print(f"\n   主要缺失日期段 (相对于stock_pool):")
                for start, end in missing_periods[:5]:  # 显示前5个
                    print(f"     {start} ~ {end}")
                if len(missing_periods) > 5:
                    print(f"      ... 共{len(missing_periods)}个缺失段")

            # 检查最近一年的数据完整性
            recent_cutoff = datetime.now() - timedelta(days=365)
            recent_cutoff_date = recent_cutoff.date()
            recent_pool_dates = [d for d in pool_dates if d >= recent_cutoff_date]
            recent_mf_dates = [d for d in mf_dates if d >= recent_cutoff_date]
            recent_coverage = len(set(recent_mf_dates).intersection(set(recent_pool_dates))) / len(recent_pool_dates) * 100 if recent_pool_dates else 0

            print(f"\n   最近一年数据完整性:")
            print(f"     stock_pool日期数: {len(recent_pool_dates)}")
            print(f"     margin_flow日期数: {len(recent_mf_dates)}")
            print(f"     覆盖率: {recent_coverage:.1f}%")

        # 4. 对其他因子的影响分析
        print("\n4. 对动态因子引擎的影响分析:")
        print("-" * 60)

        # 获取动态因子引擎中定义的因子列表
        try:
            from dynamic_factor_engine import DynamicFactorEngine
            engine_factors = DynamicFactorEngine.FACTORS
            print(f"   动态因子引擎定义因子数: {len(engine_factors)}")

            # 检查哪些因子覆盖率低
            low_coverage_factors = []
            for factor in engine_factors:
                factor_stats = df_stats[df_stats['factor_name'] == factor]
                if not factor_stats.empty:
                    coverage = factor_stats.iloc[0]['coverage_pct']
                    if coverage < 50:
                        low_coverage_factors.append((factor, coverage))

            if low_coverage_factors:
                print(f"   覆盖率低于50%的因子 ({len(low_coverage_factors)}个):")
                for factor, coverage in low_coverage_factors:
                    print(f"     {factor}: {coverage:.1f}%")
            else:
                print(f"   所有因子覆盖率均高于50%")

            # 检查因子数据时间范围是否足够
            early_factors = []
            for factor in engine_factors:
                factor_stats = df_stats[df_stats['factor_name'] == factor]
                if not factor_stats.empty:
                    min_date = factor_stats.iloc[0]['min_date']
                    if hasattr(min_date, 'year'):
                        min_year = min_date.year
                    else:
                        min_year = pd.to_datetime(min_date).year
                    if min_year > 2018:
                        early_factors.append((factor, min_date))

            if early_factors:
                print(f"\n   数据起始较晚的因子 ({len(early_factors)}个):")
                for factor, min_date in early_factors:
                    print(f"     {factor}: {min_date}")

        except ImportError as e:
            print(f"   无法导入dynamic_factor_engine: {e}")

        # 5. 建议
        print("\n5. 建议:")
        print("-" * 60)

        if not margin_flow_stats.empty:
            mf_coverage = margin_flow_stats.iloc[0]['coverage_pct']

            if mf_coverage < 30:
                print("   [严重] margin_flow覆盖率极低 (<30%)")
                print("   建议:")
                print("   1. 检查margin_flow因子的数据源和计算逻辑")
                print("   2. 确认数据导入过程是否完整")
                print("   3. 考虑暂时从因子列表中移除margin_flow")
                print("   4. 或者补充缺失数据")
            elif mf_coverage < 50:
                print("   [警告] margin_flow覆盖率较低 (30-50%)")
                print("   建议:")
                print("   1. 检查margin_flow因子的数据更新频率")
                print("   2. 确认是否所有股票都有该因子数据")
                print("   3. 可尝试运行Step2，但RankIC计算结果可能不可靠")
                print("   4. 考虑调整因子计算参数")
            else:
                print("   [注意] margin_flow覆盖率尚可 (>=50%)")
                print("   建议:")
                print("   1. 清空factor_rankic表重新运行Step2")
                print("   2. 检查Step2日志，确认margin_flow是否被跳过")
                print("   3. 如果仍无结果，检查因子方向配置")

        print("\n   通用建议:")
        print("   1. 确保所有因子数据与stock_pool日期对齐")
        print("   2. 检查因子数据更新频率（月频、周频、日频）")
        print("   3. 定期监控因子数据完整性")
        print("   4. 对于覆盖率低的因子，考虑从动态选择中排除")

finally:
    connection.close()
    print("\n=== 报告生成完成 ===")