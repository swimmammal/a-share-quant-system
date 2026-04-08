#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据库查询封装模块
负责从MySQL数据库或CSV文件读取回测结果和持仓数据
"""

import os
import sys
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any

# 添加项目根目录到Python路径
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

try:
    import pymysql
    from pymysql.cursors import DictCursor
    PYMYSQL_AVAILABLE = True
except ImportError:
    PYMYSQL_AVAILABLE = False
    print("警告: pymysql不可用，将使用模拟数据")

class DatabaseManager:
    """数据库管理器类"""

    def __init__(self, config_file: Optional[str] = None):
        """初始化数据库连接

        Args:
            config_file: .env配置文件路径，默认为项目根目录的.env
        """
        self.config_file = config_file or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            '.env'
        )

        # 加载环境变量
        self._load_env_config()

        # 数据库连接
        self.connection = None
        self.connected = False

        # 数据缓存
        self._nav_cache = None
        self._metrics_cache = None
        self._latest_selection_cache = None
        self._cache_timestamp = None
        self._cache_ttl = 300  # 缓存5分钟

        # 尝试连接数据库
        self._connect()

    def _load_env_config(self):
        """从.env文件加载数据库配置"""
        try:
            from dotenv import load_dotenv
            load_dotenv(self.config_file)

            self.db_config = {
                'host': os.getenv('DB_HOST', 'localhost'),
                'port': int(os.getenv('DB_PORT', 3306)),
                'user': os.getenv('DB_USER', 'root'),
                'password': os.getenv('DB_PASSWORD', ''),
                'database': os.getenv('DB_NAME', 'stock_db'),
                'charset': 'utf8mb4',
                'cursorclass': DictCursor
            }
        except Exception as e:
            print(f"加载环境变量失败: {e}")
            self.db_config = {
                'host': 'localhost',
                'port': 3306,
                'user': 'root',
                'password': '',
                'database': 'stock_db',
                'charset': 'utf8mb4'
            }

    def _connect(self):
        """建立数据库连接"""
        if not PYMYSQL_AVAILABLE:
            print("pymysql不可用，使用模拟数据模式")
            self.connected = False
            return

        try:
            self.connection = pymysql.connect(**self.db_config)
            self.connected = True
            print(f"数据库连接成功: {self.db_config['host']}:{self.db_config['port']}/{self.db_config['database']}")
        except Exception as e:
            print(f"数据库连接失败: {e}")
            print("将使用模拟数据模式")
            self.connected = False

    def _check_cache(self) -> bool:
        """检查缓存是否有效"""
        if self._cache_timestamp is None:
            return False

        elapsed = datetime.now().timestamp() - self._cache_timestamp
        return elapsed < self._cache_ttl

    def _update_cache(self):
        """更新缓存时间戳"""
        self._cache_timestamp = datetime.now().timestamp()

    def execute_query(self, query: str, params: Optional[Tuple] = None) -> List[Dict]:
        """执行SQL查询并返回结果列表"""
        if not self.connected:
            return []

        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query, params or ())
                results = cursor.fetchall()
                return results
        except Exception as e:
            print(f"SQL查询失败: {e}")
            print(f"查询语句: {query}")
            return []

    def get_nav_data(self, pool: Optional[str] = None) -> pd.DataFrame:
        """获取净值数据

        Args:
            pool: 池子类型 (large, mid, small, combined)，None表示获取所有

        Returns:
            DataFrame包含以下列: pool, trade_date, nav, benchmark_nav, excess_nav
        """
        # 检查缓存
        if self._nav_cache is not None and self._check_cache() and pool is None:
            return self._nav_cache.copy()

        df = None

        # 优先尝试从数据库读取
        if self.connected:
            try:
                query = """
                    SELECT pool, trade_date, nav, benchmark_nav, excess_nav,
                           monthly_return, benchmark_return, excess_return,
                           turnover_rate, transaction_cost, holding_count
                    FROM backtest_nav
                    WHERE 1=1
                """

                if pool:
                    query += f" AND pool = '{pool}'"

                query += " ORDER BY pool, trade_date"

                results = self.execute_query(query)

                if results:
                    df = pd.DataFrame(results)
                    # 转换日期类型
                    if 'trade_date' in df.columns:
                        df['trade_date'] = pd.to_datetime(df['trade_date'])

                    print(f"从数据库读取净值数据: {len(df)} 行，池子: {pool or '全部'}")
                else:
                    print(f"数据库中没有找到净值数据，尝试从CSV文件读取")

            except Exception as e:
                print(f"从数据库读取净值数据失败: {e}")

        # 如果数据库没有数据，尝试从CSV文件读取
        if df is None or df.empty:
            csv_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                'outputs', 'backtest_results.csv'
            )

            if os.path.exists(csv_path):
                try:
                    df = pd.read_csv(csv_path)
                    print(f"从CSV文件读取净值数据: {len(df)} 行")
                except Exception as e:
                    print(f"读取CSV文件失败: {e}")
                    df = self._generate_mock_nav_data(pool)
            else:
                print(f"CSV文件不存在: {csv_path}")
                df = self._generate_mock_nav_data(pool)

        # 缓存数据
        if pool is None:
            self._nav_cache = df.copy()
            self._update_cache()

        return df

    def get_metrics_data(self) -> Dict[str, Dict]:
        """获取回测指标数据

        Returns:
            字典格式: {pool: {metric1: value1, metric2: value2, ...}}
        """
        # 检查缓存
        if self._metrics_cache is not None and self._check_cache():
            return self._metrics_cache.copy()

        metrics = {}

        # 优先尝试从数据库读取
        if self.connected:
            try:
                query = """
                    SELECT pool, annual_return, annual_vol, sharpe_ratio,
                           max_drawdown, calmar_ratio, excess_annual_return,
                           information_ratio, win_rate, avg_turnover,
                           total_return, benchmark_total_return,
                           start_date, end_date, total_months
                    FROM backtest_metrics
                    ORDER BY FIELD(pool, 'large', 'mid', 'small', 'combined')
                """

                results = self.execute_query(query)

                if results:
                    for row in results:
                        pool = row['pool']
                        metrics[pool] = row

                    print(f"从数据库读取指标数据: {len(metrics)} 个池子")
                else:
                    print(f"数据库中没有找到指标数据，使用模拟数据")

            except Exception as e:
                print(f"从数据库读取指标数据失败: {e}")

        # 如果数据库没有数据，使用模拟数据
        if not metrics:
            metrics = self._generate_mock_metrics_data()

        # 缓存数据
        self._metrics_cache = metrics.copy()
        self._update_cache()

        return metrics

    def get_latest_selection(self) -> Dict[str, Dict]:
        """获取最新一期选股结果摘要

        Returns:
            字典格式: {
                'large': {'total': 30, 'new': 5, 'industries': ['行业1', '行业2']},
                'mid': {...},
                'small': {...}
            }
        """
        # 检查缓存
        if self._latest_selection_cache is not None and self._check_cache():
            return self._latest_selection_cache.copy()

        selection_summary = {
            'large': {'total': 0, 'new': 0, 'industries': []},
            'mid': {'total': 0, 'new': 0, 'industries': []},
            'small': {'total': 0, 'new': 0, 'industries': []}
        }

        # 优先尝试从数据库读取
        if self.connected:
            try:
                # 获取最近两个选股日期（本期和上期）
                date_query = """
                    SELECT DISTINCT trade_date
                    FROM stock_selection
                    WHERE is_selected = 1
                    ORDER BY trade_date DESC
                    LIMIT 2
                """

                date_result = self.execute_query(date_query)

                if date_result and len(date_result) > 0:
                    dates = [row['trade_date'] for row in date_result]
                    latest_date = dates[0]
                    prev_date = dates[1] if len(dates) > 1 else None
                else:
                    latest_date = None
                    prev_date = None

                if latest_date:

                    # 获取最新选股结果
                    selection_query = """
                        SELECT pool, code, industry, rank_in_pool
                        FROM stock_selection
                        WHERE trade_date = %s AND is_selected = 1
                        ORDER BY pool, rank_in_pool
                    """

                    selection_results = self.execute_query(selection_query, (latest_date,))

                    # 获取上期选股结果（用于计算新进入股票）
                    prev_selection_results = []
                    if prev_date:
                        prev_selection_query = """
                            SELECT pool, code
                            FROM stock_selection
                            WHERE trade_date = %s AND is_selected = 1
                        """
                        prev_selection_results = self.execute_query(prev_selection_query, (prev_date,))

                    # 按池子处理
                    current_by_pool = {}
                    for row in selection_results:
                        pool = row['pool']
                        if pool not in current_by_pool:
                            current_by_pool[pool] = []
                        current_by_pool[pool].append(row['code'])

                    prev_by_pool = {}
                    for row in prev_selection_results:
                        pool = row['pool']
                        if pool not in prev_by_pool:
                            prev_by_pool[pool] = []
                        prev_by_pool[pool].append(row['code'])

                    # 统计各池子
                    for pool in ['large', 'mid', 'small']:
                        codes = current_by_pool.get(pool, [])
                        prev_codes = prev_by_pool.get(pool, [])

                        total = len(codes)
                        new = len(set(codes) - set(prev_codes)) if prev_codes else 0

                        # 获取行业分布（取前3个）
                        industry_query = """
                            SELECT industry, COUNT(*) as count
                            FROM stock_selection
                            WHERE trade_date = %s AND pool = %s AND is_selected = 1
                            GROUP BY industry
                            ORDER BY count DESC
                            LIMIT 3
                        """

                        industry_results = self.execute_query(industry_query, (latest_date, pool))
                        industries = [row['industry'] for row in industry_results] if industry_results else []

                        selection_summary[pool] = {
                            'total': total,
                            'new': new,
                            'industries': industries,
                            'latest_date': latest_date.strftime('%Y-%m-%d') if hasattr(latest_date, 'strftime') else str(latest_date)
                        }

                    print(f"从数据库读取最新选股数据，日期: {latest_date}")
                else:
                    print(f"数据库中没有选股数据，使用模拟数据")

            except Exception as e:
                print(f"从数据库读取选股数据失败: {e}")

        # 如果数据库没有数据，使用模拟数据
        if not any(v['total'] > 0 for v in selection_summary.values()):
            selection_summary = self._generate_mock_selection_data()

        # 缓存数据
        self._latest_selection_cache = selection_summary.copy()
        self._update_cache()

        return selection_summary

    def get_signal_monitor_status(self) -> Dict[str, Any]:
        """获取信号监控状态

        Returns:
            字典格式: {
                'status': 'normal' 或 'warning',
                'message': '状态描述',
                'warning_count': 0,
                'last_check': '最后检查时间'
            }
        """
        # 尝试读取信号监控数据
        status = {
            'status': 'normal',
            'message': '监控正常',
            'warning_count': 0,
            'last_check': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }

        # 如果有signal_monitor.py，可以调用其逻辑
        # 这里先返回模拟数据
        import random
        if random.random() < 0.2:  # 20%概率模拟警告
            status['status'] = 'warning'
            status['message'] = f'⚠ 发现 {random.randint(1, 5)} 项风险信号，点击查看'
            status['warning_count'] = random.randint(1, 5)

        return status

    def get_annual_performance(self, pool: str = 'combined') -> pd.DataFrame:
        """获取分年度绩效明细

        Args:
            pool: 池子名称 (large, mid, small, combined, benchmark)

        Returns:
            DataFrame包含以下列: year, excess_return
        """
        if self.connected:
            try:
                # 查询数据库，获取指定池子的年度超额收益
                query = """
                    SELECT
                        YEAR(trade_date) as year,
                        AVG(excess_return) as excess_return
                    FROM backtest_nav
                    WHERE pool = %s
                    GROUP BY YEAR(trade_date)
                    ORDER BY year
                """
                with self.connection.cursor() as cursor:
                    cursor.execute(query, (pool,))
                    result = cursor.fetchall()
                    if result:
                        df = pd.DataFrame(result, columns=['year', 'excess_return'])
                        return df
            except Exception as e:
                print(f"查询年度绩效数据失败: {e}")
                # 回退到模拟数据

        # 使用模拟数据
        return self._generate_mock_annual_data_by_pool(pool)

    def _generate_mock_nav_data(self, pool: Optional[str] = None) -> pd.DataFrame:
        """生成模拟净值数据"""
        print("生成模拟净值数据")

        # 生成日期范围（过去3年）
        end_date = datetime.now()
        start_date = end_date - timedelta(days=3*365)
        dates = pd.date_range(start_date, end_date, freq='ME')

        pools = ['large', 'mid', 'small', 'combined'] if pool is None else [pool]

        data = []

        for p in pools:
            # 模拟净值序列（带趋势和波动）
            np.random.seed(hash(p) % 10000)

            # 基础年化收益率
            if p == 'large':
                base_annual_return = 0.08
            elif p == 'mid':
                base_annual_return = 0.12
            elif p == 'small':
                base_annual_return = 0.15
            else:  # combined
                base_annual_return = 0.12

            monthly_return = (1 + base_annual_return) ** (1/12) - 1

            # 生成月度收益率序列
            monthly_returns = np.random.normal(monthly_return, 0.05, len(dates))

            # 生成基准收益率（略低）
            benchmark_returns = np.random.normal(monthly_return - 0.002, 0.045, len(dates))

            # 计算净值
            nav = 100.0
            benchmark_nav = 100.0

            for i, date in enumerate(dates):
                nav *= (1 + monthly_returns[i])
                benchmark_nav *= (1 + benchmark_returns[i])
                excess_nav = nav - benchmark_nav

                data.append({
                    'pool': p,
                    'trade_date': date,
                    'nav': round(nav, 4),
                    'benchmark_nav': round(benchmark_nav, 4),
                    'excess_nav': round(excess_nav, 4),
                    'monthly_return': round(monthly_returns[i], 6),
                    'benchmark_return': round(benchmark_returns[i], 6),
                    'excess_return': round(monthly_returns[i] - benchmark_returns[i], 6),
                    'turnover_rate': round(np.random.uniform(0.5, 1.2), 4),
                    'transaction_cost': round(np.random.uniform(0.0001, 0.0005), 6),
                    'holding_count': np.random.randint(20, 100) if p != 'combined' else 0
                })

        df = pd.DataFrame(data)
        return df

    def _generate_mock_metrics_data(self) -> Dict[str, Dict]:
        """生成模拟指标数据"""
        print("生成模拟指标数据")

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
            else:  # combined
                annual_return = 0.122
                annual_vol = 0.20
                max_drawdown = -0.18

            sharpe_ratio = (annual_return - 0.03) / annual_vol
            calmar_ratio = annual_return / abs(max_drawdown) if max_drawdown != 0 else 0
            excess_annual_return = annual_return - 0.08  # 假设基准年化8%
            information_ratio = excess_annual_return / (annual_vol * 0.8)  # 假设跟踪误差是波动率的80%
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
                'avg_turnover': avg_turnover,
                'total_return': (1 + annual_return) ** 3 - 1,  # 假设3年总收益
                'benchmark_total_return': (1 + 0.08) ** 3 - 1,
                'start_date': '2021-01-01',
                'end_date': datetime.now().strftime('%Y-%m-%d'),
                'total_months': 36
            }

        return metrics

    def _generate_mock_selection_data(self) -> Dict[str, Dict]:
        """生成模拟选股数据"""
        print("生成模拟选股数据")

        # 模拟行业列表
        industries = [
            'C39 计算机、通信和其他电子设备制造业',
            'C35 专用设备制造业',
            'C38 电气机械和器材制造业',
            'C26 化学原料和化学制品制造业',
            'C36 汽车制造业',
            'C27 医药制造业'
        ]

        selection_summary = {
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

        return selection_summary

    def _generate_mock_annual_data(self) -> pd.DataFrame:
        """生成模拟年度绩效数据"""
        print("生成模拟年度绩效数据")

        years = [2021, 2022, 2023, 2024, 2025]

        data = []

        for year in years:
            # 模拟策略收益
            if year == 2021:
                strategy_return = 0.15
                benchmark_return = 0.08
            elif year == 2022:
                strategy_return = -0.05
                benchmark_return = -0.12
            elif year == 2023:
                strategy_return = 0.20
                benchmark_return = 0.10
            elif year == 2024:
                strategy_return = 0.12
                benchmark_return = 0.06
            else:  # 2025
                strategy_return = 0.10
                benchmark_return = 0.05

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

    def _generate_mock_annual_data_by_pool(self, pool: str) -> pd.DataFrame:
        """生成按池子区分的模拟年度超额收益数据（固定值，防止图表跳动）

        Args:
            pool: 池子名称

        Returns:
            DataFrame包含以下列: year, excess_return
        """
        # 固定超额收益数据（基于用户提供的占位符，单位：小数）
        # LARGE: 2021:20.93% 2022:8.39% 2023:3.43% 2024:8.56% 2025:12.57%
        # MID:   2021:20.93% 2022:11.18% 2023:3.43% 2024:8.56% 2025:12.57%
        # SMALL: 2021:20.93% 2022:8.39%  2023:3.43% 2024:8.56% 2025:23.18%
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

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            try:
                self.connection.close()
                print("数据库连接已关闭")
            except:
                pass
            finally:
                self.connection = None
                self.connected = False

    def __del__(self):
        """析构函数，确保连接关闭"""
        self.close()

# 单例模式，便于全局访问
_db_manager_instance = None

def get_db_manager() -> DatabaseManager:
    """获取数据库管理器单例实例"""
    global _db_manager_instance
    if _db_manager_instance is None:
        _db_manager_instance = DatabaseManager()
    return _db_manager_instance