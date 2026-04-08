#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据库初始化脚本
用于创建数据库和表结构
"""

import pymysql
import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

def init_database():
    """初始化数据库"""

    # 从环境变量获取配置
    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    print(f"数据库配置:")
    print(f"  主机: {host}:{port}")
    print(f"  用户: {user}")
    print(f"  数据库: {database}")

    try:
        # 1. 连接到MySQL服务器（不指定数据库）
        print(f"\n1. 连接到MySQL服务器...")
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        try:
            with connection.cursor() as cursor:
                # 2. 创建数据库（如果不存在）
                print(f"2. 创建数据库 '{database}'...")
                cursor.execute(f"CREATE DATABASE IF NOT EXISTS {database} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")

                # 3. 切换到新数据库
                print(f"3. 切换到数据库 '{database}'...")
                cursor.execute(f"USE {database}")

                # 4. 创建表结构
                print(f"4. 创建表结构...")

                # 股票基本信息表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_info (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        name VARCHAR(100),
                        market VARCHAR(10),
                        industry VARCHAR(100),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol (symbol)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 stock_info 表")

                # 股票日线数据表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_daily (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        open DECIMAL(10, 2),
                        high DECIMAL(10, 2),
                        low DECIMAL(10, 2),
                        close DECIMAL(10, 2),
                        volume BIGINT,
                        amount DECIMAL(15, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_date (symbol, trade_date),
                        INDEX idx_symbol (symbol),
                        INDEX idx_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 stock_daily 表")

                # 股票分钟线数据表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_minute (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_time DATETIME NOT NULL,
                        frequency VARCHAR(10),
                        open DECIMAL(10, 2),
                        high DECIMAL(10, 2),
                        low DECIMAL(10, 2),
                        close DECIMAL(10, 2),
                        volume BIGINT,
                        amount DECIMAL(15, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_time (symbol, trade_time, frequency),
                        INDEX idx_symbol (symbol),
                        INDEX idx_time (trade_time)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 stock_minute 表")

                # 技术指标表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS technical_indicators (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        trade_date DATE NOT NULL,
                        ma5 DECIMAL(10, 2),
                        ma10 DECIMAL(10, 2),
                        ma20 DECIMAL(10, 2),
                        ma60 DECIMAL(10, 2),
                        rsi DECIMAL(10, 2),
                        macd DECIMAL(10, 4),
                        macd_signal DECIMAL(10, 4),
                        macd_hist DECIMAL(10, 4),
                        k DECIMAL(10, 2),
                        d DECIMAL(10, 2),
                        j DECIMAL(10, 2),
                        boll_upper DECIMAL(10, 2),
                        boll_middle DECIMAL(10, 2),
                        boll_lower DECIMAL(10, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_date (symbol, trade_date),
                        INDEX idx_symbol (symbol),
                        INDEX idx_date (trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 technical_indicators 表")

                # 财务报表 - 利润表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS financial_income (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        report_date DATE NOT NULL,
                        report_type VARCHAR(10),
                        revenue DECIMAL(20, 2),
                        gross_profit DECIMAL(20, 2),
                        net_profit DECIMAL(20, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_code_date_type (code, report_date, report_type),
                        INDEX idx_code (code),
                        INDEX idx_date (report_date),
                        INDEX idx_type (report_type)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 financial_income 表")

                # 财务报表 - 资产负债表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS financial_balance (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        report_date DATE NOT NULL,
                        report_type VARCHAR(10),
                        total_assets DECIMAL(20, 2),
                        total_liabilities DECIMAL(20, 2),
                        net_assets DECIMAL(20, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_code_date_type (code, report_date, report_type),
                        INDEX idx_code (code),
                        INDEX idx_date (report_date),
                        INDEX idx_type (report_type)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 financial_balance 表")

                # 财务报表 - 现金流量表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS financial_cashflow (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        report_date DATE NOT NULL,
                        report_type VARCHAR(10),
                        operating_cashflow DECIMAL(20, 2),
                        investing_cashflow DECIMAL(20, 2),
                        financing_cashflow DECIMAL(20, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_code_date_type (code, report_date, report_type),
                        INDEX idx_code (code),
                        INDEX idx_date (report_date),
                        INDEX idx_type (report_type)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 financial_cashflow 表")

                # 股票行业分类表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_industry (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        code_name VARCHAR(50),
                        industry VARCHAR(50),
                        industry_classification VARCHAR(20) DEFAULT 'SW',
                        updated_date DATE,
                        UNIQUE KEY uk_code (code)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 stock_industry 表")

                # 股票十大流通股东表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_shareholder (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        code VARCHAR(20) NOT NULL,
                        report_date DATE NOT NULL,
                        holder_rank INT,
                        holder_name VARCHAR(100),
                        holder_type VARCHAR(20),
                        hold_amount DECIMAL(20,2),
                        hold_ratio DECIMAL(10,4),
                        hold_change VARCHAR(20),
                        hold_change_amount DECIMAL(20,2),
                        UNIQUE KEY uk_code_date_rank (code, report_date, holder_rank),
                        INDEX idx_code (code),
                        INDEX idx_report_date (report_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 stock_shareholder 表")

                # 分析结果表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS analysis_results (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        symbol VARCHAR(20) NOT NULL,
                        analysis_date DATE NOT NULL,
                        analysis_type VARCHAR(50),
                        result JSON,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE KEY unique_symbol_date_type (symbol, analysis_date, analysis_type),
                        INDEX idx_symbol (symbol),
                        INDEX idx_date (analysis_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 analysis_results 表")

                # 回测结果表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS backtest_results (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        strategy_name VARCHAR(100),
                        symbol VARCHAR(20),
                        start_date DATE,
                        end_date DATE,
                        parameters JSON,
                        results JSON,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        INDEX idx_strategy (strategy_name),
                        INDEX idx_symbol (symbol)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                print("  [OK] 创建 backtest_results 表")

                # 提交事务
                connection.commit()

                print(f"\n数据库初始化完成!")
                print(f"数据库: {database}")
                print(f"表数量: 11")

                return True

        except Exception as e:
            print(f"数据库初始化失败: {e}")
            connection.rollback()
            return False

        finally:
            connection.close()

    except pymysql.err.OperationalError as e:
        print(f"连接数据库失败: {e}")
        print("\n请检查:")
        print("1. MySQL服务器是否正在运行")
        print("2. 连接参数是否正确")
        print("3. 用户是否有创建数据库的权限")
        return False

    except Exception as e:
        print(f"未知错误: {e}")
        return False

def check_database_status():
    """检查数据库状态"""

    # 从环境变量获取配置
    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    try:
        # 连接到数据库
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 检查数据库大小
            cursor.execute("SELECT DATABASE() as db_name")
            db_info = cursor.fetchone()
            print(f"当前数据库: {db_info['db_name']}")

            # 检查表列表
            cursor.execute("SHOW TABLES")
            tables = cursor.fetchall()

            if tables:
                print(f"\n现有表 ({len(tables)} 个):")
                for table in tables:
                    table_name = list(table.values())[0]

                    # 获取表信息
                    cursor.execute(f"SHOW TABLE STATUS LIKE '{table_name}'")
                    table_status = cursor.fetchone()

                    print(f"  {table_name}: {table_status['Rows']} 行")
            else:
                print("\n数据库中没有表")

        connection.close()
        return True

    except Exception as e:
        print(f"检查数据库状态失败: {e}")
        return False

def create_sample_data():
    """创建示例数据"""

    try:
        # 导入数据存储模块
        from data.data_storage import DataStorage

        print("\n创建示例数据...")

        storage = DataStorage()

        # 添加示例股票信息
        sample_stocks = [
            {'symbol': '600519', 'name': '贵州茅台', 'market': 'SH', 'industry': '白酒'},
            {'symbol': '000001', 'name': '平安银行', 'market': 'SZ', 'industry': '银行'},
            {'symbol': '600036', 'name': '招商银行', 'market': 'SH', 'industry': '银行'},
            {'symbol': '000858', 'name': '五粮液', 'market': 'SZ', 'industry': '白酒'},
        ]

        for stock in sample_stocks:
            storage.save_stock_info(
                symbol=stock['symbol'],
                name=stock['name'],
                market=stock['market'],
                industry=stock['industry']
            )

        storage.close()
        print("示例数据创建完成")
        return True

    except Exception as e:
        print(f"创建示例数据失败: {e}")
        return False

if __name__ == '__main__':
    print("股票分析系统 - 数据库初始化工具")
    print("=" * 50)

    import sys

    if len(sys.argv) > 1:
        command = sys.argv[1].lower()

        if command == 'init':
            # 初始化数据库
            init_database()

        elif command == 'status':
            # 检查数据库状态
            check_database_status()

        elif command == 'sample':
            # 创建示例数据
            create_sample_data()

        elif command == 'all':
            # 完整初始化
            if init_database():
                create_sample_data()

        else:
            print(f"未知命令: {command}")
            print("\n可用命令:")
            print("  init    - 初始化数据库（创建数据库和表）")
            print("  status  - 检查数据库状态")
            print("  sample  - 创建示例数据")
            print("  all     - 完整初始化（init + sample）")

    else:
        print("\n请指定命令:")
        print("  python db_init.py init    - 初始化数据库")
        print("  python db_init.py status  - 检查数据库状态")
        print("  python db_init.py sample  - 创建示例数据")
        print("  python db_init.py all     - 完整初始化")