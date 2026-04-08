#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票分析系统Web应用主程序（Flask版本 - 备份）
"""

import os
from flask import Flask, render_template, jsonify, request
from dotenv import load_dotenv
import pandas as pd
import json
from datetime import datetime, timedelta

# 加载环境变量
load_dotenv()

def create_app():
    """创建Flask应用"""
    app = Flask(__name__)

    # 配置
    app.config['SECRET_KEY'] = os.getenv('FLASK_SECRET_KEY', 'dev-secret-key')
    app.config['DEBUG'] = os.getenv('FLASK_DEBUG', 'false').lower() == 'true'

    # 注册蓝图（路由）
    from routes import data_routes, analysis_routes, backtest_routes

    app.register_blueprint(data_routes.bp)
    app.register_blueprint(analysis_routes.bp)
    app.register_blueprint(backtest_routes.bp)

    @app.route('/')
    def index():
        """首页"""
        return render_template('index.html')

    @app.route('/api/health')
    def health_check():
        """健康检查接口"""
        return jsonify({
            'status': 'healthy',
            'timestamp': datetime.now().isoformat(),
            'version': '1.0.0'
        })

    @app.route('/api/config')
    def get_config():
        """获取配置信息（隐藏敏感信息）"""
        config = {
            'debug': app.config['DEBUG'],
            'host': os.getenv('FLASK_HOST', '0.0.0.0'),
            'port': os.getenv('FLASK_PORT', '5000'),
            'database_host': os.getenv('DB_HOST', 'localhost'),
            'database_name': os.getenv('DB_NAME', 'stock_db')
        }
        return jsonify(config)

    # 错误处理
    @app.errorhandler(404)
    def not_found_error(error):
        return render_template('404.html'), 404

    @app.errorhandler(500)
    def internal_error(error):
        return render_template('500.html'), 500

    return app

# 导入路由模块（避免循环导入）
try:
    from routes import data_routes, analysis_routes, backtest_routes
except ImportError:
    # 如果路由模块不存在，创建空模块
    pass

if __name__ == '__main__':
    app = create_app()

    host = os.getenv('FLASK_HOST', '0.0.0.0')
    port = int(os.getenv('FLASK_PORT', '5000'))
    debug = os.getenv('FLASK_DEBUG', 'false').lower() == 'true'

    print(f"启动股票分析系统Web应用...")
    print(f"访问地址: http://{host}:{port}")
    print(f"调试模式: {debug}")

    app.run(host=host, port=port, debug=debug)