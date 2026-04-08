#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据路由模块 - 提供数据相关API接口
"""

from flask import Blueprint, request, jsonify, current_app
import pandas as pd
from datetime import datetime, timedelta
import json

# 创建蓝图
bp = Blueprint('data', __name__, url_prefix='/api/data')

@bp.route('/stocks', methods=['GET'])
def get_stocks():
    """
    获取股票列表
    ---
    tags:
      - 数据
    parameters:
      - name: market
        in: query
        type: string
        description: 市场类型 (sh/sz)
      - name: page
        in: query
        type: integer
        description: 页码
      - name: limit
        in: query
        type: integer
        description: 每页数量
    responses:
      200:
        description: 股票列表
    """
    try:
        market = request.args.get('market', '').upper()
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 50))

        # 这里应该从数据库获取股票列表
        # 暂时返回模拟数据
        stocks = []

        # 模拟数据
        if not market or market == 'SH':
            stocks.extend([
                {'symbol': '600519', 'name': '贵州茅台', 'market': 'SH'},
                {'symbol': '600036', 'name': '招商银行', 'market': 'SH'},
                {'symbol': '600887', 'name': '伊利股份', 'market': 'SH'},
            ])

        if not market or market == 'SZ':
            stocks.extend([
                {'symbol': '000001', 'name': '平安银行', 'market': 'SZ'},
                {'symbol': '000858', 'name': '五粮液', 'market': 'SZ'},
                {'symbol': '002415', 'name': '海康威视', 'market': 'SZ'},
            ])

        # 分页
        start = (page - 1) * limit
        end = start + limit
        paged_stocks = stocks[start:end]

        return jsonify({
            'success': True,
            'data': paged_stocks,
            'total': len(stocks),
            'page': page,
            'limit': limit,
            'total_pages': (len(stocks) + limit - 1) // limit
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/price/<symbol>', methods=['GET'])
def get_stock_price(symbol):
    """
    获取股票价格数据
    ---
    tags:
      - 数据
    parameters:
      - name: symbol
        in: path
        required: true
        type: string
        description: 股票代码
      - name: start_date
        in: query
        type: string
        description: 开始日期 (YYYY-MM-DD)
      - name: end_date
        in: query
        type: string
        description: 结束日期 (YYYY-MM-DD)
      - name: frequency
        in: query
        type: string
        description: 频率 (1d, 1w, 1m)
    responses:
      200:
        description: 价格数据
    """
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date', datetime.now().strftime('%Y-%m-%d'))
        frequency = request.args.get('frequency', '1d')

        # 如果没有指定开始日期，默认最近30天
        if not start_date:
            end = datetime.strptime(end_date, '%Y-%m-%d')
            start = end - timedelta(days=30)
            start_date = start.strftime('%Y-%m-%d')

        # 这里应该从数据库或API获取数据
        # 暂时返回模拟数据

        # 生成模拟数据
        dates = pd.date_range(start_date, end_date, freq='D')
        n_days = len(dates)

        if n_days == 0:
            return jsonify({
                'success': True,
                'data': [],
                'symbol': symbol,
                'start_date': start_date,
                'end_date': end_date
            })

        import numpy as np
        np.random.seed(42)

        # 模拟价格序列
        base_price = 100
        returns = np.random.normal(0.001, 0.02, n_days)
        price = base_price * (1 + returns).cumprod()

        data = []
        for i, date in enumerate(dates):
            data.append({
                'date': date.strftime('%Y-%m-%d'),
                'open': round(price[i] * 0.99, 2),
                'high': round(price[i] * 1.02, 2),
                'low': round(price[i] * 0.98, 2),
                'close': round(price[i], 2),
                'volume': np.random.randint(1000000, 10000000)
            })

        return jsonify({
            'success': True,
            'data': data,
            'symbol': symbol,
            'start_date': start_date,
            'end_date': end_date,
            'frequency': frequency,
            'count': len(data)
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/indicators/<symbol>', methods=['GET'])
def get_technical_indicators(symbol):
    """
    获取技术指标数据
    ---
    tags:
      - 数据
    parameters:
      - name: symbol
        in: path
        required: true
        type: string
        description: 股票代码
      - name: indicators
        in: query
        type: string
        description: 指标列表，逗号分隔 (ma,rsi,macd,boll)
      - name: start_date
        in: query
        type: string
        description: 开始日期
      - name: end_date
        in: query
        type: string
        description: 结束日期
    responses:
      200:
        description: 技术指标数据
    """
    try:
        indicators = request.args.get('indicators', 'ma,rsi,macd,boll').split(',')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date', datetime.now().strftime('%Y-%m-%d'))

        # 如果没有指定开始日期，默认最近60天
        if not start_date:
            end = datetime.strptime(end_date, '%Y-%m-%d')
            start = end - timedelta(days=60)
            start_date = start.strftime('%Y-%m-%d')

        # 这里应该从数据库或计算模块获取技术指标
        # 暂时返回模拟数据

        # 生成模拟价格数据
        dates = pd.date_range(start_date, end_date, freq='D')
        n_days = len(dates)

        if n_days == 0:
            return jsonify({
                'success': True,
                'data': [],
                'symbol': symbol,
                'indicators': indicators
            })

        import numpy as np
        np.random.seed(42)

        base_price = 100
        returns = np.random.normal(0.001, 0.02, n_days)
        price = base_price * (1 + returns).cumprod()

        data = []
        for i, date in enumerate(dates):
            item = {
                'date': date.strftime('%Y-%m-%d'),
                'price': round(price[i], 2)
            }

            # 模拟技术指标
            if 'ma' in indicators:
                item['ma5'] = round(price[max(0, i-4):i+1].mean(), 2) if i >= 4 else None
                item['ma10'] = round(price[max(0, i-9):i+1].mean(), 2) if i >= 9 else None
                item['ma20'] = round(price[max(0, i-19):i+1].mean(), 2) if i >= 19 else None

            if 'rsi' in indicators:
                item['rsi'] = round(np.random.uniform(30, 70), 2)

            if 'macd' in indicators:
                item['macd'] = round(np.random.normal(0, 1), 4)
                item['macd_signal'] = round(np.random.normal(0, 1), 4)
                item['macd_hist'] = round(np.random.normal(0, 0.5), 4)

            if 'boll' in indicators:
                item['boll_upper'] = round(price[i] * 1.1, 2)
                item['boll_middle'] = round(price[i], 2)
                item['boll_lower'] = round(price[i] * 0.9, 2)

            data.append(item)

        return jsonify({
            'success': True,
            'data': data,
            'symbol': symbol,
            'indicators': indicators,
            'start_date': start_date,
            'end_date': end_date
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/update/<symbol>', methods=['POST'])
def update_stock_data(symbol):
    """
    更新股票数据
    ---
    tags:
      - 数据
    parameters:
      - name: symbol
        in: path
        required: true
        type: string
        description: 股票代码
      - name: force
        in: query
        type: boolean
        description: 是否强制更新
    responses:
      200:
        description: 更新结果
    """
    try:
        force = request.args.get('force', 'false').lower() == 'true'

        # 这里应该调用数据更新逻辑
        # 暂时返回模拟结果

        return jsonify({
            'success': True,
            'message': f'股票 {symbol} 数据更新成功',
            'symbol': symbol,
            'force_update': force,
            'updated_at': datetime.now().isoformat(),
            'data_count': 100  # 模拟更新数据条数
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@bp.route('/search', methods=['GET'])
def search_stocks():
    """
    搜索股票
    ---
    tags:
      - 数据
    parameters:
      - name: q
        in: query
        required: true
        type: string
        description: 搜索关键词
    responses:
      200:
        description: 搜索结果
    """
    try:
        query = request.args.get('q', '').strip().lower()

        if not query:
            return jsonify({
                'success': True,
                'data': [],
                'query': query
            })

        # 模拟股票数据
        all_stocks = [
            {'symbol': '600519', 'name': '贵州茅台', 'pinyin': 'gzm'},
            {'symbol': '000858', 'name': '五粮液', 'pinyin': 'wly'},
            {'symbol': '600036', 'name': '招商银行', 'pinyin': 'zsyh'},
            {'symbol': '000001', 'name': '平安银行', 'pinyin': 'payh'},
            {'symbol': '002415', 'name': '海康威视', 'pinyin': 'hks'},
            {'symbol': '600887', 'name': '伊利股份', 'pinyin': 'yl'},
        ]

        # 搜索逻辑
        results = []
        for stock in all_stocks:
            if (query in stock['symbol'] or
                query in stock['name'] or
                query in stock['pinyin']):
                results.append(stock)

        return jsonify({
            'success': True,
            'data': results,
            'query': query,
            'count': len(results)
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500