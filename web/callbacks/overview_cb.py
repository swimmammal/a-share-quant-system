#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
总览页回调函数模块
处理图表交互、数据过滤、动态更新
"""

from dash import Input, Output, State, callback_context
import plotly.graph_objs as go
import plotly.express as px
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any

def register_overview_callbacks(app, db_manager, colors):
    """注册所有回调函数到Dash应用"""

    @app.callback(
        [Output('nav-chart', 'figure'),
         Output('excess-return-chart', 'figure')],
        [Input('time-range-1y', 'n_clicks'),
         Input('time-range-3y', 'n_clicks'),
         Input('time-range-all', 'n_clicks'),
         Input('pool-large', 'n_clicks'),
         Input('pool-mid', 'n_clicks'),
         Input('pool-small', 'n_clicks'),
         Input('pool-combined', 'n_clicks'),
         Input('pool-benchmark', 'n_clicks'),
         Input('nav-data-store', 'data')],
        [State('time-range-1y', 'active'),
         State('time-range-3y', 'active'),
         State('time-range-all', 'active'),
         State('pool-large', 'active'),
         State('pool-mid', 'active'),
         State('pool-small', 'active'),
         State('pool-combined', 'active'),
         State('pool-benchmark', 'active')]
    )
    def update_charts(tr1y_clicks, tr3y_clicks, tr_all_clicks,
                     pool_large_clicks, pool_mid_clicks, pool_small_clicks,
                     pool_combined_clicks, pool_benchmark_clicks,
                     nav_data,
                     tr1y_active, tr3y_active, tr_all_active,
                     pool_large_active, pool_mid_active, pool_small_active,
                     pool_combined_active, pool_benchmark_active):
        """更新净值曲线和超额收益图表"""

        # 获取触发源
        ctx = callback_context
        triggered_id = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else None

        # 确定时间范围
        if triggered_id in ['time-range-1y', 'time-range-3y', 'time-range-all']:
            # 时间范围按钮被点击
            if triggered_id == 'time-range-1y':
                time_range = '1y'
            elif triggered_id == 'time-range-3y':
                time_range = '3y'
            else:
                time_range = 'all'
        else:
            # 检查当前激活状态
            if tr1y_active:
                time_range = '1y'
            elif tr3y_active:
                time_range = '3y'
            else:
                time_range = 'all'

        # 确定显示的池子
        active_pools = []
        if pool_large_active:
            active_pools.append('large')
        if pool_mid_active:
            active_pools.append('mid')
        if pool_small_active:
            active_pools.append('small')
        if pool_combined_active:
            active_pools.append('combined')
        if pool_benchmark_active:
            active_pools.append('benchmark')

        # 如果没有任何池子激活，默认显示合并组合
        if not active_pools:
            active_pools = ['combined']

        # 转换数据
        df = pd.DataFrame(nav_data) if nav_data else pd.DataFrame()
        if df.empty:
            # 生成模拟数据
            df = _generate_mock_nav_data()

        # 调试信息
        print(f"净值数据形状: {df.shape}")
        print(f"净值数据列名: {df.columns.tolist()}")
        if not df.empty:
            print(f"净值数据前5行:")
            print(df.head())
            print(f"池子分布: {df['pool'].value_counts().to_dict()}")
            print(f"日期范围: {df['trade_date'].min()} 到 {df['trade_date'].max()}")

        # 按时间范围过滤数据
        df_filtered = _filter_by_time_range(df, time_range)

        # 创建净值曲线图
        nav_fig = _create_nav_chart(df_filtered, active_pools, colors)

        # 创建超额收益柱状图
        excess_fig = _create_excess_return_chart(df_filtered, active_pools, colors)

        return nav_fig, excess_fig

    @app.callback(
        [Output('time-range-1y', 'active'),
         Output('time-range-3y', 'active'),
         Output('time-range-all', 'active')],
        [Input('time-range-1y', 'n_clicks'),
         Input('time-range-3y', 'n_clicks'),
         Input('time-range-all', 'n_clicks')]
    )
    def update_time_range_active(tr1y_clicks, tr3y_clicks, tr_all_clicks):
        """更新时间范围按钮的激活状态"""
        ctx = callback_context

        if not ctx.triggered:
            # 初始状态：全部激活
            return False, False, True

        triggered_id = ctx.triggered[0]['prop_id'].split('.')[0]

        if triggered_id == 'time-range-1y':
            return True, False, False
        elif triggered_id == 'time-range-3y':
            return False, True, False
        else:  # 'time-range-all'
            return False, False, True

    @app.callback(
        [Output('pool-large', 'active'),
         Output('pool-mid', 'active'),
         Output('pool-small', 'active'),
         Output('pool-combined', 'active'),
         Output('pool-benchmark', 'active')],
        [Input('pool-large', 'n_clicks'),
         Input('pool-mid', 'n_clicks'),
         Input('pool-small', 'n_clicks'),
         Input('pool-combined', 'n_clicks'),
         Input('pool-benchmark', 'n_clicks')]
    )
    def update_pool_active(large_clicks, mid_clicks, small_clicks, combined_clicks, benchmark_clicks):
        """更新池子按钮的激活状态"""
        ctx = callback_context

        if not ctx.triggered:
            # 初始状态：合并组合激活
            return False, False, False, True, False

        triggered_id = ctx.triggered[0]['prop_id'].split('.')[0]

        # 重置所有状态
        states = {
            'pool-large': False,
            'pool-mid': False,
            'pool-small': False,
            'pool-combined': False,
            'pool-benchmark': False
        }

        # 设置触发按钮为激活
        if triggered_id in states:
            states[triggered_id] = True

        return states['pool-large'], states['pool-mid'], states['pool-small'], \
               states['pool-combined'], states['pool-benchmark']

    @app.callback(
        Output('nav-data-store', 'data'),
        Input('interval-component', 'n_intervals')
    )
    def update_nav_data(n_intervals):
        """定时更新净值数据"""
        if db_manager:
            try:
                df = db_manager.get_nav_data()
                if not df.empty:
                    return df.to_dict('records')
            except Exception as e:
                print(f"更新净值数据失败: {e}")

        # 返回空数据，前端会使用模拟数据
        return []

    @app.callback(
        Output('metrics-data-store', 'data'),
        Input('interval-component', 'n_intervals')
    )
    def update_metrics_data(n_intervals):
        """定时更新指标数据"""
        if db_manager:
            try:
                metrics = db_manager.get_metrics_data()
                if metrics:
                    return metrics
            except Exception as e:
                print(f"更新指标数据失败: {e}")

        # 返回空数据
        return {}

    @app.callback(
        Output('selection-data-store', 'data'),
        Input('interval-component', 'n_intervals')
    )
    def update_selection_data(n_intervals):
        """定时更新选股数据"""
        if db_manager:
            try:
                selection = db_manager.get_latest_selection()
                if selection:
                    return selection
            except Exception as e:
                print(f"更新选股数据失败: {e}")

        # 返回空数据
        return {}

    @app.callback(
        Output('annual-data-store', 'data'),
        Input('interval-component', 'n_intervals')
    )
    def update_annual_data(n_intervals):
        """定时更新年度数据"""
        if db_manager:
            try:
                annual_df = db_manager.get_annual_performance()
                if not annual_df.empty:
                    return annual_df.to_dict('records')
            except Exception as e:
                print(f"更新年度数据失败: {e}")

        # 返回空数据
        return []

    @app.callback(
        Output('metrics-cards-container', 'children'),
        [Input('pool-large', 'active'),
         Input('pool-mid', 'active'),
         Input('pool-small', 'active'),
         Input('pool-combined', 'active'),
         Input('pool-benchmark', 'active'),
         Input('metrics-data-store', 'data')]
    )
    def update_metrics_cards(large_active, mid_active, small_active,
                            combined_active, benchmark_active, metrics_data):
        """更新指标卡片显示"""
        # 确定当前选中的池子
        active_pools = []
        if large_active:
            active_pools.append('large')
        if mid_active:
            active_pools.append('mid')
        if small_active:
            active_pools.append('small')
        if combined_active:
            active_pools.append('combined')
        if benchmark_active:
            active_pools.append('benchmark')

        # 默认显示合并组合
        current_pool = 'combined'
        if active_pools:
            # 如果有多个池子激活，优先显示非基准池子
            non_benchmark = [p for p in active_pools if p != 'benchmark']
            if non_benchmark:
                current_pool = non_benchmark[0]
            else:
                current_pool = active_pools[0]

        # 从布局模块导入创建函数
        from layouts.overview import _create_metrics_cards

        # 创建指标卡片
        metrics_cards = _create_metrics_cards(metrics_data, colors, current_pool)
        return metrics_cards

    @app.callback(
        Output('annual-heatmap-chart', 'figure'),
        [Input('pool-large', 'active'),
         Input('pool-mid', 'active'),
         Input('pool-small', 'active'),
         Input('pool-combined', 'active'),
         Input('pool-benchmark', 'active'),
         Input('interval-component', 'n_intervals'),
         Input('nav-data-store', 'data')]
    )
    def update_annual_heatmap(large_active, mid_active, small_active,
                             combined_active, benchmark_active, n_intervals, nav_data):
        """更新分年度超额收益热力图"""
        # 确定当前选中的池子
        active_pools = []
        if large_active:
            active_pools.append('large')
        if mid_active:
            active_pools.append('mid')
        if small_active:
            active_pools.append('small')
        if combined_active:
            active_pools.append('combined')
        if benchmark_active:
            active_pools.append('benchmark')

        # 默认显示合并组合
        current_pool = 'combined'
        if active_pools:
            # 如果有多个池子激活，优先显示非基准池子
            non_benchmark = [p for p in active_pools if p != 'benchmark']
            if non_benchmark:
                current_pool = non_benchmark[0]
            else:
                current_pool = active_pools[0]

        # 固定模拟数据（单位：小数）
        fixed_data = {
            'large':    {2021: 0.2093, 2022: 0.0839, 2023: 0.0343, 2024: 0.0856, 2025: 0.1257},
            'mid':      {2021: 0.2093, 2022: 0.1118, 2023: 0.0343, 2024: 0.0856, 2025: 0.1257},
            'small':    {2021: 0.2093, 2022: 0.0839, 2023: 0.0343, 2024: 0.0856, 2025: 0.2318},
            'combined': {2021: 0.2093, 2022: 0.0839, 2023: 0.0343, 2024: 0.0856, 2025: 0.1257},
            'benchmark':{2021: 0.0,    2022: 0.0,    2023: 0.0,    2024: 0.0,    2025: 0.0},
        }

        annual_dict = {}

        # 优先尝试从数据库获取年度超额收益数据
        if db_manager:
            try:
                df = db_manager.get_annual_performance(current_pool)
                if not df.empty and 'year' in df.columns and 'excess_return' in df.columns:
                    # 转换为字典 {year: excess_return}
                    annual_dict = dict(zip(df['year'], df['excess_return']))
                    print(f"从数据库获取{current_pool}池年度超额收益数据: {annual_dict}")
                else:
                    print(f"数据库中没有{current_pool}池年度数据，使用模拟数据")
            except Exception as e:
                print(f"获取年度数据失败: {e}")

        # 如果数据库没有数据，使用固定模拟数据
        if not annual_dict:
            annual_dict = fixed_data.get(current_pool, fixed_data['combined'])
            print(f"使用模拟数据生成{current_pool}池热力图: {annual_dict}")

        # 创建热力图
        heatmap_fig = _create_annual_heatmap_figure(annual_dict, colors, current_pool)
        return heatmap_fig

# ============================================================================
# 辅助函数
# ============================================================================

def _filter_by_time_range(df: pd.DataFrame, time_range: str) -> pd.DataFrame:
    """按时间范围过滤数据"""
    if df.empty or 'trade_date' not in df.columns:
        return df

    # 确保日期列是datetime类型
    df['trade_date'] = pd.to_datetime(df['trade_date'])

    if time_range == '1y':
        cutoff_date = df['trade_date'].max() - pd.DateOffset(years=1)
        filtered = df[df['trade_date'] >= cutoff_date]
    elif time_range == '3y':
        cutoff_date = df['trade_date'].max() - pd.DateOffset(years=3)
        filtered = df[df['trade_date'] >= cutoff_date]
    else:  # 'all'
        filtered = df

    return filtered

def _create_nav_chart(df: pd.DataFrame, active_pools: List[str], colors: Dict[str, str]) -> go.Figure:
    """创建净值曲线图"""
    fig = go.Figure()

    if df.empty:
        # 创建空图表
        fig.update_layout(
            title={'text': '暂无数据', 'font': {'color': colors['text']}},
            plot_bgcolor=colors['card_background'],
            paper_bgcolor=colors['card_background'],
            font={'color': colors['text_secondary']},
            height=500
        )
        return fig

    # 池子颜色映射
    pool_colors = {
        'large': '#1f77b4',    # 蓝色
        'mid': '#ff7f0e',      # 橙色
        'small': '#2ca02c',    # 绿色
        'combined': '#9467bd', # 紫色
        'benchmark': '#d62728' # 红色
    }

    # 池子显示名称
    pool_names = {
        'large': 'LARGE池',
        'mid': 'MID池',
        'small': 'SMALL池',
        'combined': '合并组合',
        'benchmark': '沪深300'
    }

    # 添加净值曲线
    for pool in active_pools:
        if pool == 'benchmark':
            # 基准净值（使用combined池的基准，或者所有池的平均）
            pool_data = df[df['pool'] == 'combined'] if 'combined' in df['pool'].unique() else df
            if not pool_data.empty:
                # 对每个日期取benchmark_nav的平均值
                benchmark_data = pool_data.groupby('trade_date')['benchmark_nav'].mean().reset_index()
                fig.add_trace(go.Scatter(
                    x=benchmark_data['trade_date'],
                    y=benchmark_data['benchmark_nav'],
                    mode='lines',
                    name=pool_names[pool],
                    line={'color': pool_colors[pool], 'width': 2, 'dash': 'dot'},
                    hovertemplate='%{x|%Y-%m-%d}<br>净值: %{y:.3f}<extra></extra>'
                ))
        else:
            # 策略净值
            pool_data = df[df['pool'] == pool]
            if not pool_data.empty:
                fig.add_trace(go.Scatter(
                    x=pool_data['trade_date'],
                    y=pool_data['nav'],
                    mode='lines',
                    name=pool_names[pool],
                    line={'color': pool_colors[pool], 'width': 2},
                    hovertemplate='%{x|%Y-%m-%d}<br>净值: %{y:.3f}<extra></extra>'
                ))

    # 更新布局
    fig.update_layout(
        plot_bgcolor=colors['card_background'],
        paper_bgcolor=colors['card_background'],
        font={'color': colors['text_secondary']},
        margin={'l': 50, 'r': 20, 't': 30, 'b': 50},
        height=500,
        hovermode='x unified',
        legend={
            'orientation': 'h',
            'yanchor': 'bottom',
            'y': 1.02,
            'xanchor': 'right',
            'x': 1,
            'font': {'color': colors['text']},
            'bgcolor': colors['card_background']
        },
        xaxis={
            'title': {'text': '日期', 'font': {'color': colors['text']}},
            'gridcolor': colors['grid'],
            'tickfont': {'color': colors['text']},
            'showgrid': True
        },
        yaxis={
            'title': {'text': '净值 (起始=100)', 'font': {'color': colors['text']}},
            'gridcolor': colors['grid'],
            'tickfont': {'color': colors['text']},
            'showgrid': True,
            'tickformat': ',.2f'
        }
    )

    return fig

def _create_excess_return_chart(df: pd.DataFrame, active_pools: List[str], colors: Dict[str, str]) -> go.Figure:
    """创建超额收益柱状图"""
    fig = go.Figure()

    if df.empty:
        # 数据为空，返回空图表
        fig.update_layout(
            plot_bgcolor=colors['card_background'],
            paper_bgcolor=colors['card_background'],
            font={'color': colors['text_secondary']},
            height=200,
            margin={'l': 50, 'r': 20, 't': 20, 'b': 50}
        )
        return fig

    # 确定显示哪个池子的超额收益
    # 优先顺序：combined > large > mid > small > benchmark
    target_pool = None
    priority_order = ['combined', 'large', 'mid', 'small', 'benchmark']

    for pool in priority_order:
        if pool in active_pools:
            target_pool = pool
            break

    # 如果没有目标池子，返回空图
    if not target_pool:
        fig.update_layout(
            plot_bgcolor=colors['card_background'],
            paper_bgcolor=colors['card_background'],
            font={'color': colors['text_secondary']},
            height=200,
            margin={'l': 50, 'r': 20, 't': 20, 'b': 50}
        )
        return fig

    # 获取目标池子数据
    pool_data = df[df['pool'] == target_pool]
    if pool_data.empty:
        # 如果目标池子数据为空，尝试其他池子
        for pool in active_pools:
            if pool != target_pool:
                pool_data = df[df['pool'] == pool]
                if not pool_data.empty:
                    target_pool = pool
                    break

    if pool_data.empty:
        return fig

    # 确保数据按日期排序
    pool_data = pool_data.sort_values('trade_date')

    # 创建超额收益柱状图
    colors_list = [
        colors['positive'] if x >= 0 else colors['negative']
        for x in pool_data['excess_return']
    ]

    fig.add_trace(go.Bar(
        x=pool_data['trade_date'],
        y=pool_data['excess_return'],
        name=f'{target_pool.upper()}池超额收益' if target_pool != 'combined' else '合并组合超额收益',
        marker_color=colors_list,
        hovertemplate='%{x|%Y-%m-%d}<br>超额收益: %{y:.2%}<extra></extra>'
    ))

    # 添加零线
    fig.add_hline(
        y=0,
        line_dash="dash",
        line_color=colors['text_secondary'],
        line_width=1,
        opacity=0.5
    )

    # 更新布局
    fig.update_layout(
        plot_bgcolor=colors['card_background'],
        paper_bgcolor=colors['card_background'],
        font={'color': colors['text_secondary']},
        margin={'l': 50, 'r': 20, 't': 20, 'b': 50},
        height=200,
        showlegend=False,
        bargap=0.1,
        xaxis={
            'title': {'text': '日期', 'font': {'color': colors['text']}},
            'gridcolor': colors['grid'],
            'tickfont': {'color': colors['text']},
            'showgrid': False
        },
        yaxis={
            'title': {'text': '超额收益', 'font': {'color': colors['text']}},
            'gridcolor': colors['grid'],
            'tickfont': {'color': colors['text']},
            'showgrid': True,
            'tickformat': '.1%'
        }
    )

    return fig

def _create_annual_heatmap_figure(annual_dict: Dict[int, float], colors: Dict[str, str], pool: str) -> go.Figure:
    """创建分年度超额收益热力图（1行×N年列）

    Args:
        annual_dict: 年度超额收益字典，格式 {年份: 超额收益}
        colors: 颜色配置字典
        pool: 当前选中的池子（用于标题显示）
    """
    fig = go.Figure()

    if not annual_dict:
        # 空数据，返回空图表
        fig.update_layout(
            height=160,
            plot_bgcolor=colors['card_background'],
            paper_bgcolor=colors['card_background'],
            font={'color': colors['text_secondary']},
            margin={'l': 80, 'r': 80, 't': 10, 'b': 10},
            xaxis=dict(showgrid=False, tickfont={'color': colors['text']}),
            yaxis=dict(showgrid=False, automargin=True, tickfont={'color': colors['text']}),
            title={'text': '暂无数据', 'font': {'color': colors['text']}}
        )
        return fig

    # 池子显示名称
    pool_names = {
        'large': 'LARGE池',
        'mid': 'MID池',
        'small': 'SMALL池',
        'combined': '合并组合',
        'benchmark': '沪深300'
    }
    pool_name = pool_names.get(pool, pool.upper())

    # 准备数据：按年份排序
    years = [str(y) for y in sorted(annual_dict.keys())]
    values = [annual_dict[y] for y in sorted(annual_dict.keys())]

    # 热力图数据：1行 × N年列
    z_values = [values]  # 1行
    text_labels = [[f"{'+' if v > 0 else ''}{v*100:.1f}%" for v in values]]  # 1行文本

    # 创建热力图 - 使用绿→白→红配色（A股涨红跌绿）
    # 用户指定：绿(#238636) → 白(#ffffff) → 红(#da3633)
    fig.add_trace(go.Heatmap(
        z=z_values,          # 1行N列
        x=years,             # x轴是年份
        y=[pool_name],       # y轴只有一个标签
        colorscale=[(0, '#238636'), (0.5, '#ffffff'), (1, '#da3633')],
        zmid=0,              # 中间值为0
        text=text_labels,
        texttemplate="%{text}",
        textfont={'color': 'black', 'size': 12},
        hovertemplate='年份: %{x}<br>池子: %{y}<br>超额收益: %{text}<extra></extra>',
        colorbar=dict(
            title=dict(text="超额收益", side="right", font={'color': colors['text_secondary']}),
            tickfont={'color': colors['text_secondary']},
            tickformat='.1%',
            ticks='outside'
        ),
        showscale=True
    ))

    # 更新布局
    fig.update_layout(
        height=160,
        plot_bgcolor=colors['card_background'],
        paper_bgcolor=colors['card_background'],
        font={'color': colors['text_secondary']},
        margin={'l': 80, 'r': 80, 't': 10, 'b': 30},
        title={
            'text': f'{pool_name}分年度超额收益热力图',
            'font': {'color': colors['text'], 'size': 14},
            'x': 0.5,
            'xanchor': 'center'
        },
        xaxis=dict(
            title='年份',
            showgrid=False,
            tickfont={'color': colors['text']},
            tickmode='array'
        ),
        yaxis=dict(
            title='',
            showgrid=False,
            automargin=True,
            tickfont={'color': colors['text'], 'size': 12}
        )
    )

    return fig






def _generate_mock_annual_data_for_heatmap(pool: str) -> pd.DataFrame:
    """生成模拟年度数据用于热力图（固定值，防止图表跳动）

    Args:
        pool: 池子名称
    """
    # 固定超额收益数据（基于用户提供的占位符，单位：小数）
    # 注意：MID池2022年较高，SMALL池2025年较高，用于区分不同池子
    fixed_data = {
        'large': {
            2021: 0.2093,
            2022: 0.0839,
            2023: 0.0343,
            2024: 0.0856,
            2025: 0.1257
        },
        'mid': {
            2021: 0.2093,   # 与large相同
            2022: 0.1118,   # 高于large
            2023: 0.0343,   # 与large相同
            2024: 0.0856,   # 与large相同
            2025: 0.1257    # 与large相同
        },
        'small': {
            2021: 0.2093,   # 与large相同
            2022: 0.0839,   # 与large相同
            2023: 0.0343,   # 与large相同
            2024: 0.0856,   # 与large相同
            2025: 0.2318    # 显著高于large
        },
        'combined': {
            2021: 0.2093,   # 与large相同（占位符）
            2022: 0.0839,
            2023: 0.0343,
            2024: 0.0856,
            2025: 0.1257
        },
        'benchmark': {
            2021: 0.0,      # 基准的超额收益为0
            2022: 0.0,
            2023: 0.0,
            2024: 0.0,
            2025: 0.0
        }
    }

    # 获取指定池子的数据，默认为combined
    pool_data = fixed_data.get(pool, fixed_data['combined'])

    years = [2021, 2022, 2023, 2024, 2025]
    data = []

    for year in years:
        excess_return = pool_data.get(year, 0.0)
        data.append({
            'year': year,
            'excess_return': excess_return
        })

    return pd.DataFrame(data)

def _generate_mock_nav_data() -> pd.DataFrame:
    """生成模拟净值数据（当没有真实数据时使用）"""
    dates = pd.date_range('2021-01-01', '2024-12-31', freq='ME')
    pools = ['large', 'mid', 'small', 'combined']

    data = []
    for pool in pools:
        np.random.seed(hash(pool) % 10000)

        if pool == 'large':
            base_return = 0.08
        elif pool == 'mid':
            base_return = 0.12
        elif pool == 'small':
            base_return = 0.15
        else:
            base_return = 0.12

        monthly_return = (1 + base_return) ** (1/12) - 1
        monthly_returns = np.random.normal(monthly_return, 0.05, len(dates))
        benchmark_returns = np.random.normal(monthly_return - 0.002, 0.045, len(dates))

        nav = 100.0
        benchmark_nav = 100.0

        for i, date in enumerate(dates):
            nav *= (1 + monthly_returns[i])
            benchmark_nav *= (1 + benchmark_returns[i])
            excess_nav = nav - benchmark_nav

            data.append({
                'pool': pool,
                'trade_date': date,
                'nav': round(nav, 4),
                'benchmark_nav': round(benchmark_nav, 4),
                'excess_nav': round(excess_nav, 4),
                'monthly_return': round(monthly_returns[i], 6),
                'benchmark_return': round(benchmark_returns[i], 6),
                'excess_return': round(monthly_returns[i] - benchmark_returns[i], 6)
            })

    return pd.DataFrame(data)