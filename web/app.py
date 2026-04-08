#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股量化选股系统 - Dash Web Dashboard
入口文件，运行后访问 http://localhost:8050
"""

import os
import sys
from datetime import datetime
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 添加当前目录到Python路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# 尝试导入Dash相关库
try:
    import dash
    from dash import dcc, html, Input, Output, State, callback_context
    import dash_bootstrap_components as dbc
    import plotly.graph_objs as go
    import plotly.express as px
    import pandas as pd
    import numpy as np
    DASH_AVAILABLE = True
except ImportError as e:
    print(f"错误: 缺少必要的Python库: {e}")
    print("请安装依赖: pip install dash dash-bootstrap-components plotly pandas numpy")
    DASH_AVAILABLE = False
    sys.exit(1)

# 尝试导入数据库模块
try:
    from data.db import DatabaseManager
    DB_AVAILABLE = True
except ImportError as e:
    print(f"警告: 数据库模块导入失败: {e}")
    print("将使用模拟数据运行")
    DB_AVAILABLE = False

# 应用配置
APP_CONFIG = {
    'title': 'A股量化选股系统',
    'description': '基于多因子模型的量化选股与回测平台',
    'theme': dbc.themes.DARKLY,  # 深色主题
    'port': 8050,
    'debug': os.getenv('DASH_DEBUG', 'true').lower() == 'true',
    'update_interval': 300000,  # 5分钟自动更新数据（毫秒）
}

# 颜色配置
COLORS = {
    'background': '#0d1117',      # GitHub深色背景
    'card_background': '#161b22',  # 卡片背景
    'text': '#e6edf3',            # 主文字颜色
    'text_secondary': '#8b949e',  # 次要文字颜色
    'positive': '#da3633',        # 正收益红色（A股红涨）
    'negative': '#238636',        # 负收益绿色（A股绿跌）
    'warning': '#d29922',         # 警告黄色
    'border': '#30363d',          # 边框颜色
    'grid': '#30363d',            # 网格线颜色
}

# 创建Dash应用
app = dash.Dash(
    __name__,
    external_stylesheets=[APP_CONFIG['theme']],
    meta_tags=[{'name': 'viewport', 'content': 'width=device-width, initial-scale=1'}],
    suppress_callback_exceptions=True
)

# 应用标题
app.title = APP_CONFIG['title']

# 初始化数据库管理器
db_manager = None
if DB_AVAILABLE:
    try:
        db_manager = DatabaseManager()
        print("数据库连接成功")
    except Exception as e:
        print(f"数据库连接失败: {e}")
        DB_AVAILABLE = False

# 导入布局模块
try:
    from layouts.overview import create_overview_layout
    LAYOUT_AVAILABLE = True
except ImportError as e:
    print(f"警告: 布局模块导入失败: {e}")
    print("将使用基本布局")
    LAYOUT_AVAILABLE = False

# 应用布局
if LAYOUT_AVAILABLE:
    app.layout = create_overview_layout(db_manager, COLORS, APP_CONFIG)
else:
    # 备用布局
    app.layout = html.Div([
        html.H1("A股量化选股系统", style={'color': COLORS['text']}),
        html.P("布局模块加载失败，请检查文件结构。", style={'color': COLORS['text_secondary']}),
        html.P(f"当前时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
               style={'color': COLORS['text_secondary']}),
    ], style={'backgroundColor': COLORS['background'], 'padding': '20px', 'minHeight': '100vh'})

# 导入回调函数
try:
    from callbacks.overview_cb import register_overview_callbacks
    if LAYOUT_AVAILABLE:
        register_overview_callbacks(app, db_manager, COLORS)
        print("回调函数注册成功")
except ImportError as e:
    print(f"警告: 回调函数模块导入失败: {e}")
except Exception as e:
    print(f"回调函数注册失败: {e}")

# 添加数据自动更新回调
@app.callback(
    Output('last-update-time', 'children'),
    Input('interval-component', 'n_intervals')
)
def update_time(n):
    """更新时间显示"""
    return f"最后更新时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

# 主函数
if __name__ == '__main__':
    if not DASH_AVAILABLE:
        print("错误: Dash库不可用，无法启动应用")
        sys.exit(1)

    print("=" * 60)
    print(f"{APP_CONFIG['title']}")
    print(f"描述: {APP_CONFIG['description']}")
    print(f"访问地址: http://localhost:{APP_CONFIG['port']}")
    print(f"调试模式: {APP_CONFIG['debug']}")
    print(f"数据库连接: {'成功' if DB_AVAILABLE else '失败（使用模拟数据）'}")
    print("=" * 60)

    # 启动应用
    app.run(
        host='0.0.0.0',
        port=APP_CONFIG['port'],
        debug=APP_CONFIG['debug']
    )