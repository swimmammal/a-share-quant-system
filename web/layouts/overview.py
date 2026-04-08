#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
总览页布局模块
包含净值曲线、关键指标卡片、分年度超额收益热力图、当期持仓摘要、信号监控警报条
"""

from dash import dcc, html
import dash_bootstrap_components as dbc
import plotly.graph_objs as go
import plotly.express as px
import pandas as pd
import numpy as np
from datetime import datetime
from typing import Dict, Optional, Any, List

def create_overview_layout(db_manager: Optional[Any], colors: Dict[str, str], config: Dict[str, Any]) -> html.Div:
    """创建总览页布局

    Args:
        db_manager: 数据库管理器实例
        colors: 颜色配置字典
        config: 应用配置字典

    Returns:
        Dash布局组件
    """
    # 获取数据
    nav_data = pd.DataFrame()
    metrics_data = {}
    selection_summary = {}
    signal_status = {}
    annual_data = pd.DataFrame()

    if db_manager:
        try:
            nav_data = db_manager.get_nav_data()
            metrics_data = db_manager.get_metrics_data()
            selection_summary = db_manager.get_latest_selection()
            signal_status = db_manager.get_signal_monitor_status()
            annual_data = db_manager.get_annual_performance()
        except Exception as e:
            print(f"获取数据失败: {e}")

    # 如果数据为空，使用模拟数据占位
    if nav_data.empty:
        nav_data = _create_mock_nav_data()
    if not metrics_data:
        metrics_data = _create_mock_metrics_data()
    if not selection_summary:
        selection_summary = _create_mock_selection_summary()
    if not signal_status:
        signal_status = _create_mock_signal_status()
    if annual_data.empty:
        annual_data = _create_mock_annual_data()

    # 构建布局
    layout = html.Div([
        # 信号监控警报条
        _create_signal_alert_bar(signal_status, colors),

        # 页面标题和更新时间
        _create_header(config, colors),

        # 主内容区
        dbc.Container([
            dbc.Row([
                # 左侧：净值曲线（占7列）
                dbc.Col([
                    _create_nav_chart_card(nav_data, colors)
                ], width=7, className="mb-4"),

                # 右侧：指标卡片和热力图（占5列）
                dbc.Col([
                    # 关键指标卡片（4个）
                    _create_metrics_cards(metrics_data, colors, 'combined'),

                    # 分年度超额收益热力图
                    _create_annual_heatmap_card(annual_data, colors),

                    # 当期持仓摘要
                    _create_selection_summary_card(selection_summary, colors)
                ], width=5, className="mb-4")
            ])
        ], fluid=True, className="mt-3"),

        # 隐藏的间隔组件，用于定时更新
        dcc.Interval(
            id='interval-component',
            interval=config.get('update_interval', 300000),  # 5分钟
            n_intervals=0
        ),

        # 存储组件（用于跨回调共享数据）
        dcc.Store(id='nav-data-store', data=nav_data.to_dict('records') if not nav_data.empty else {}),
        dcc.Store(id='metrics-data-store', data=metrics_data),
        dcc.Store(id='selection-data-store', data=selection_summary),
        dcc.Store(id='annual-data-store', data=annual_data.to_dict('records') if not annual_data.empty else {}),
    ], style={
        'backgroundColor': colors['background'],
        'minHeight': '100vh',
        'paddingBottom': '20px'
    })

    return layout

def _create_signal_alert_bar(signal_status: Dict[str, Any], colors: Dict[str, str]) -> html.Div:
    """创建信号监控警报条"""
    status = signal_status.get('status', 'normal')
    message = signal_status.get('message', '监控正常')
    warning_count = signal_status.get('warning_count', 0)
    last_check = signal_status.get('last_check', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))

    # 根据状态设置颜色
    if status == 'warning':
        bg_color = colors['warning']
        text_color = '#000000'
        icon = '⚠'
    else:
        bg_color = colors['positive']
        text_color = colors['text']
        icon = '✓'

    alert_bar = html.Div([
        dbc.Container([
            dbc.Row([
                dbc.Col([
                    html.Span([
                        html.Span(icon, style={'marginRight': '10px', 'fontWeight': 'bold'}),
                        html.Span(message, style={'fontWeight': 'bold'}),
                        html.Span(f" | 最后检查: {last_check}",
                                 style={'marginLeft': '20px', 'fontSize': '0.9em', 'opacity': 0.8})
                    ], style={'display': 'flex', 'alignItems': 'center'})
                ], width=12)
            ])
        ], fluid=True)
    ], style={
        'backgroundColor': bg_color,
        'color': text_color,
        'padding': '10px 0',
        'borderBottom': f'1px solid {colors["border"]}'
    })

    return alert_bar

def _create_header(config: Dict[str, Any], colors: Dict[str, str]) -> html.Div:
    """创建页面标题和更新时间"""
    return html.Div([
        dbc.Container([
            dbc.Row([
                dbc.Col([
                    html.H1(config.get('title', 'A股量化选股系统'),
                           style={'color': colors['text'], 'marginBottom': '5px'}),
                    html.P(config.get('description', '基于多因子模型的量化选股与回测平台'),
                          style={'color': colors['text_secondary'], 'marginBottom': '5px'}),
                ], width=8),
                dbc.Col([
                    html.Div([
                        html.Div(id='last-update-time',
                                style={'color': colors['text_secondary'], 'textAlign': 'right',
                                       'fontSize': '0.9em'}),
                        html.Div(f"版本: {config.get('version', '1.0.0')}",
                                style={'color': colors['text_secondary'], 'textAlign': 'right',
                                       'fontSize': '0.8em', 'marginTop': '5px'})
                    ], style={'paddingTop': '10px'})
                ], width=4, className="text-right")
            ])
        ], fluid=True, className="mt-3")
    ], style={
        'borderBottom': f'1px solid {colors["border"]}',
        'paddingBottom': '15px'
    })

def _create_nav_chart_card(nav_data: pd.DataFrame, colors: Dict[str, str]) -> dbc.Card:
    """创建净值曲线卡片"""
    # 时间范围切换按钮
    time_range_buttons = dbc.ButtonGroup([
        dbc.Button("1年", id="time-range-1y", color="secondary", outline=True, size="sm"),
        dbc.Button("3年", id="time-range-3y", color="secondary", outline=True, size="sm"),
        dbc.Button("全部", id="time-range-all", color="secondary", outline=True, size="sm", active=True)
    ], className="mr-2 mb-2")

    # 池子选择按钮
    pool_buttons = dbc.ButtonGroup([
        dbc.Button("LARGE", id="pool-large", color="primary", outline=True, size="sm"),
        dbc.Button("MID", id="pool-mid", color="primary", outline=True, size="sm"),
        dbc.Button("SMALL", id="pool-small", color="primary", outline=True, size="sm"),
        dbc.Button("合并", id="pool-combined", color="primary", outline=True, size="sm", active=True),
        dbc.Button("沪深300", id="pool-benchmark", color="info", outline=True, size="sm")
    ], className="mb-2")

    # 图表占位符
    chart = dcc.Graph(
        id='nav-chart',
        config={'displayModeBar': False, 'responsive': True},
        style={'height': '500px'}
    )

    # 超额收益柱状图
    excess_chart = dcc.Graph(
        id='excess-return-chart',
        config={'displayModeBar': False, 'responsive': True},
        style={'height': '200px'}
    )

    card = dbc.Card([
        dbc.CardHeader([
            html.H5("净值曲线与超额收益", className="mb-0", style={'color': colors['text']}),
            html.Div([
                html.Span("时间范围:", style={'marginRight': '10px', 'color': colors['text_secondary']}),
                time_range_buttons,
                html.Span("显示池子:", style={'marginLeft': '20px', 'marginRight': '10px',
                                              'color': colors['text_secondary']}),
                pool_buttons
            ], className="mt-2")
        ], style={'backgroundColor': colors['card_background']}),
        dbc.CardBody([
            # 净值曲线
            chart,
            # 超额收益柱状图
            html.H6("月度超额收益", style={'color': colors['text'], 'marginTop': '20px', 'marginBottom': '10px'}),
            excess_chart
        ], style={'backgroundColor': colors['card_background']})
    ], style={
        'backgroundColor': colors['card_background'],
        'border': f'1px solid {colors["border"]}',
        'height': '100%'
    })

    return card

def _create_metrics_cards(metrics_data: Dict[str, Dict], colors: Dict[str, str], pool: str = 'combined') -> html.Div:
    """创建关键指标卡片（4个）

    Args:
        metrics_data: 所有池子的指标数据字典
        colors: 颜色配置
        pool: 当前选中的池子 (large, mid, small, combined)
    """
    # 获取指定池子的指标
    metrics = metrics_data.get(pool, {})

    # 提取指标值
    annual_return = metrics.get('annual_return', 0)
    max_drawdown = metrics.get('max_drawdown', 0)
    sharpe_ratio = metrics.get('sharpe_ratio', 0)
    win_rate = metrics.get('win_rate', 0)

    # 池子显示名称
    pool_names = {
        'large': 'LARGE池',
        'mid': 'MID池',
        'small': 'SMALL池',
        'combined': '合并组合',
        'benchmark': '沪深300'
    }
    pool_name = pool_names.get(pool, pool.upper())

    # 格式化显示
    def format_percent(value):
        return f"{value*100:.2f}%"

    def format_float(value):
        return f"{value:.2f}"

    # 卡片样式
    card_style = {
        'backgroundColor': colors['card_background'],
        'border': f'1px solid {colors["border"]}',
        'padding': '15px',
        'height': '100%'
    }

    # 数值颜色（正绿负红）
    def get_value_color(value, is_percent=True):
        # 将value转换为float以确保比较安全
        try:
            val = float(value)
        except (ValueError, TypeError):
            val = 0.0

        if is_percent:
            return colors['positive'] if val >= 0 else colors['negative']
        else:
            return colors['positive'] if val >= 1.0 else colors['text']  # 夏普>=1为绿色

    cards = dbc.Row([
        # 年化收益率
        dbc.Col([
            dbc.Card([
                dbc.CardBody([
                    html.H6("年化收益率", className="card-subtitle",
                           style={'color': colors['text_secondary'], 'marginBottom': '5px'}),
                    html.H3(format_percent(annual_return), className="card-title",
                           style={'color': get_value_color(annual_return)}),
                    html.P(pool_name, className="card-text",
                          style={'color': colors['text_secondary'], 'fontSize': '0.8em', 'marginBottom': '0'})
                ])
            ], style=card_style)
        ], width=6, className="mb-3"),

        # 最大回撤
        dbc.Col([
            dbc.Card([
                dbc.CardBody([
                    html.H6("最大回撤", className="card-subtitle",
                           style={'color': colors['text_secondary'], 'marginBottom': '5px'}),
                    html.H3(format_percent(max_drawdown), className="card-title",
                           style={'color': get_value_color(max_drawdown)}),
                    html.P("历史最差", className="card-text",
                          style={'color': colors['text_secondary'], 'fontSize': '0.8em', 'marginBottom': '0'})
                ])
            ], style=card_style)
        ], width=6, className="mb-3"),

        # 夏普比率
        dbc.Col([
            dbc.Card([
                dbc.CardBody([
                    html.H6("夏普比率", className="card-subtitle",
                           style={'color': colors['text_secondary'], 'marginBottom': '5px'}),
                    html.H3(format_float(sharpe_ratio), className="card-title",
                           style={'color': get_value_color(sharpe_ratio, is_percent=False)}),
                    html.P("年化(无风险3%)", className="card-text",
                          style={'color': colors['text_secondary'], 'fontSize': '0.8em', 'marginBottom': '0'})
                ])
            ], style=card_style)
        ], width=6, className="mb-3"),

        # 月度胜率
        dbc.Col([
            dbc.Card([
                dbc.CardBody([
                    html.H6("月度胜率", className="card-subtitle",
                           style={'color': colors['text_secondary'], 'marginBottom': '5px'}),
                    html.H3(format_percent(win_rate), className="card-title",
                           style={'color': get_value_color(float(win_rate) - 0.5)}),  # 胜率>50%为绿色
                    html.P("超额收益>0的月份", className="card-text",
                          style={'color': colors['text_secondary'], 'fontSize': '0.8em', 'marginBottom': '0'})
                ])
            ], style=card_style)
        ], width=6, className="mb-3")
    ])

    return html.Div([
        html.H5("关键绩效指标", style={'color': colors['text'], 'marginBottom': '15px'}),
        cards
    ], id='metrics-cards-container', className="mb-4")

def _create_annual_heatmap_card(annual_data: pd.DataFrame, colors: Dict[str, str]) -> dbc.Card:
    """创建分年度超额收益热力图卡片"""
    # 注意：热力图将在回调函数中动态创建
    # 这里只创建空的图表容器

    card = dbc.Card([
        dbc.CardHeader([
            html.H5("分年度超额收益热力图", className="mb-0", style={'color': colors['text']})
        ], style={'backgroundColor': colors['card_background']}),
        dbc.CardBody([
            dcc.Graph(
                id='annual-heatmap-chart',
                config={'displayModeBar': False},
                style={'height': '180px'}
            ),
            html.Div([
                html.Span("颜色说明:", style={'marginRight': '10px', 'color': colors['text_secondary']}),
                html.Span("红色: 负收益", style={'color': colors['negative'], 'marginRight': '15px'}),
                html.Span("白色: 中性", style={'color': colors['text_secondary'], 'marginRight': '15px'}),
                html.Span("绿色: 正收益", style={'color': colors['positive']})
            ], style={'fontSize': '0.8em', 'marginTop': '10px'})
        ], style={'backgroundColor': colors['card_background']})
    ], style={
        'backgroundColor': colors['card_background'],
        'border': f'1px solid {colors["border"]}',
        'marginBottom': '20px'
    })

    return card

def _create_selection_summary_card(selection_summary: Dict[str, Dict], colors: Dict[str, str]) -> dbc.Card:
    """创建当期持仓摘要卡片"""
    rows = []

    for pool in ['large', 'mid', 'small']:
        data = selection_summary.get(pool, {})
        total = data.get('total', 0)
        new = data.get('new', 0)
        industries = data.get('industries', [])
        latest_date = data.get('latest_date', 'N/A')

        # 行业文本（最多显示2个）
        industry_text = ', '.join(industries[:2])
        if len(industries) > 2:
            industry_text += f' 等{len(industries)}个行业'

        # 池子标签颜色
        if pool == 'large':
            pool_color = colors['positive']
        elif pool == 'mid':
            pool_color = colors['warning']
        else:
            pool_color = colors['text']

        row = dbc.Row([
            dbc.Col([
                html.Div([
                    html.Strong(pool.upper(), style={'color': pool_color, 'fontSize': '1.1em'}),
                    html.Span(f" | {latest_date}", style={'color': colors['text_secondary'], 'fontSize': '0.8em', 'marginLeft': '10px'})
                ], className="mb-1")
            ], width=12, className="mb-2"),
            dbc.Col([
                html.Div([
                    html.Span(f"{total}只", style={'fontWeight': 'bold', 'color': colors['text']}),
                    html.Span(f" | 新进{new}只", style={'marginLeft': '10px', 'color': colors['positive']})
                ], className="mb-1"),
                html.Div([
                    html.Span("主要行业: ", style={'color': colors['text_secondary']}),
                    html.Span(industry_text, style={'color': colors['text']})
                ], style={'fontSize': '0.9em'})
            ], width=12)
        ], className="mb-3")

        rows.append(row)

    card = dbc.Card([
        dbc.CardHeader([
            html.H5("当期持仓摘要", className="mb-0", style={'color': colors['text']})
        ], style={'backgroundColor': colors['card_background']}),
        dbc.CardBody([
            html.Div([
                html.P("最新一期选股结果（仅入选股票）",
                      style={'color': colors['text_secondary'], 'fontSize': '0.9em', 'marginBottom': '15px'}),
                *rows
            ])
        ], style={'backgroundColor': colors['card_background']})
    ], style={
        'backgroundColor': colors['card_background'],
        'border': f'1px solid {colors["border"]}'
    })

    return card

# ============================================================================
# 模拟数据函数（当数据库不可用时使用）
# ============================================================================

def _create_mock_nav_data() -> pd.DataFrame:
    """创建模拟净值数据"""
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

def _create_mock_metrics_data() -> Dict[str, Dict]:
    """创建模拟指标数据"""
    metrics = {}

    for pool in ['large', 'mid', 'small', 'combined']:
        if pool == 'large':
            annual_return = 0.085
            annual_vol = 0.18
            max_drawdown = -0.15
        elif pool == 'mid':
            annual_return = 0.124
            annual_vol = 0.22
            max_drawdown = -0.20
        elif pool == 'small':
            annual_return = 0.156
            annual_vol = 0.28
            max_drawdown = -0.25
        else:
            annual_return = 0.122
            annual_vol = 0.20
            max_drawdown = -0.18

        sharpe_ratio = (annual_return - 0.03) / annual_vol
        calmar_ratio = annual_return / abs(max_drawdown) if max_drawdown != 0 else 0
        excess_annual_return = annual_return - 0.08
        information_ratio = excess_annual_return / (annual_vol * 0.8)
        win_rate = 0.6 + np.random.uniform(-0.1, 0.1)
        avg_turnover = 0.8 + np.random.uniform(-0.2, 0.2)

        metrics[pool] = {
            'pool': pool,
            'annual_return': annual_return,
            'annual_vol': annual_vol,
            'sharpe_ratio': sharpe_ratio,
            'max_drawdown': max_drawdown,
            'calmar_ratio': calmar_ratio,
            'excess_annual_return': excess_annual_return,
            'information_ratio': information_ratio,
            'win_rate': win_rate,
            'avg_turnover': avg_turnover
        }

    return metrics

def _create_mock_selection_summary() -> Dict[str, Dict]:
    """创建模拟选股摘要"""
    industries = [
        'C39 计算机、通信和其他电子设备制造业',
        'C35 专用设备制造业',
        'C38 电气机械和器材制造业',
        'C26 化学原料和化学制品制造业',
        'C36 汽车制造业',
        'C27 医药制造业'
    ]

    return {
        'large': {
            'total': 30,
            'new': 5,
            'industries': industries[:3],
            'latest_date': datetime.now().strftime('%Y-%m-%d')
        },
        'mid': {
            'total': 50,
            'new': 8,
            'industries': industries[1:4],
            'latest_date': datetime.now().strftime('%Y-%m-%d')
        },
        'small': {
            'total': 100,
            'new': 15,
            'industries': industries[2:5],
            'latest_date': datetime.now().strftime('%Y-%m-%d')
        }
    }

def _create_mock_signal_status() -> Dict[str, Any]:
    """创建模拟信号状态"""
    import random

    if random.random() < 0.2:
        return {
            'status': 'warning',
            'message': f'⚠ 发现 {random.randint(1, 5)} 项风险信号，点击查看',
            'warning_count': random.randint(1, 5),
            'last_check': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    else:
        return {
            'status': 'normal',
            'message': '✓ 监控正常',
            'warning_count': 0,
            'last_check': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }

def _create_mock_annual_data() -> pd.DataFrame:
    """创建模拟年度数据"""
    years = [2021, 2022, 2023, 2024]

    data = []

    for year in years:
        if year == 2021:
            strategy_return = 0.15
            benchmark_return = 0.08
        elif year == 2022:
            strategy_return = -0.05
            benchmark_return = -0.12
        elif year == 2023:
            strategy_return = 0.20
            benchmark_return = 0.10
        else:
            strategy_return = 0.12
            benchmark_return = 0.06

        excess_return = strategy_return - benchmark_return
        max_drawdown = -0.15 + np.random.uniform(-0.05, 0.05)
        win_rate = 0.6 + np.random.uniform(-0.1, 0.1)

        data.append({
            'year': year,
            'strategy_return': strategy_return,
            'benchmark_return': benchmark_return,
            'excess_return': excess_return,
            'max_drawdown': max_drawdown,
            'win_rate': win_rate,
            'positive_months': int(12 * win_rate),
            'total_months': 12
        })

    return pd.DataFrame(data)