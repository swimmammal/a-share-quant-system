#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
选股引擎 - 基于动态因子选择结果进行股票筛选

功能：
1. 从factor_selection取本期选中的因子列表及其综合评分（权重）
2. 从factor_values取标准化因子值
3. 计算个股加权综合得分（考虑因子方向）
4. 行业中性化处理
5. 过滤条件：排除ST股票、市值<5亿、上市不足3个月
6. 排序选股：large池Top30，mid池Top50，small池Top100
7. 存储结果：stock_score（得分明细）、stock_selection（最终选股）

数据源：
- factor_selection：pool/trade_date/factor_name/composite_score
- factor_values：code/trade_date/factor_name/factor_value（已标准化）
- stock_pool：code/trade_date/pool/cap_rank
- stock_industry：code/code_name/industry
- stock_market_cap：code/trade_date/total_market_cap
- configs/factor_direction.json：因子方向（+1/-1）

断点续传：检查stock_score已有月份，跳过已计算
CLI接口：
  python analysis/stock_selector.py --all        # 计算所有历史截面
  python analysis/stock_selector.py --date 2026-02-27  # 计算单个截面日
  python analysis/stock_selector.py --date 2026-02-27 --show  # 计算并打印结果

作者：Claude Code
日期：2026-03-28
"""

import pymysql
import pandas as pd
import numpy as np
import os
import sys
import json
import argparse
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv
from typing import List, Dict, Tuple, Optional, Set

# 加载环境变量
load_dotenv()

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class StockSelector:
    """选股引擎"""

    # 默认池子定义和选股数量
    DEFAULT_POOL_SELECTION_COUNTS = {
        'large': 30,   # Top 30 (约占300只的10%)
        'mid': 50,     # Top 50 (约占500只的10%)
        'small': 100   # Top 100 (约占3000+只的3%)
    }

    # 过滤条件
    MIN_MARKET_CAP = 5e8  # 5亿市值（单位：元）
    MIN_LISTING_MONTHS = 3  # 上市至少3个月

    # 缺失值处理
    MAX_MISSING_FACTORS = 2  # 最多允许2个因子缺失

    # 换手率约束参数
    TURNOVER_BUFFER = 1.5      # 老股票保护范围（N×TURNOVER_BUFFER）
    REPLACE_THRESHOLD = 1.05   # 新股票得分须高于被替换股的倍数

    def __init__(self, top_n_config: Optional[Dict[str, int]] = None):
        """
        初始化选股引擎

        Args:
            top_n_config: 各池选股数量配置，格式: {'large': 30, 'mid': 50, 'small': 100}
                          如果为None，使用DEFAULT_POOL_SELECTION_COUNTS
        """
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        # 设置选股数量配置
        if top_n_config is None:
            self.pool_selection_counts = self.DEFAULT_POOL_SELECTION_COUNTS.copy()
        else:
            self.pool_selection_counts = top_n_config.copy()
            # 确保所有池都有配置
            for pool in ['large', 'mid', 'small']:
                if pool not in self.pool_selection_counts:
                    self.pool_selection_counts[pool] = self.DEFAULT_POOL_SELECTION_COUNTS[pool]

        logger.info(f"选股数量配置: {self.pool_selection_counts}")

        # 创建输出目录
        self.output_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'output'))
        os.makedirs(self.output_dir, exist_ok=True)
        logger.info(f"输出目录: {self.output_dir}")

        self.connection = None
        self.connect()

        # 加载因子方向配置
        self.factor_directions = self._load_factor_directions()

        # 初始化表
        self.create_tables()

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
            logger.info(f"数据库连接成功: {self.host}:{self.port}/{self.database}")
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            sys.exit(1)

    def _load_factor_directions(self) -> Dict[str, int]:
        """加载因子方向配置"""
        config_path = os.path.join(
            os.path.dirname(__file__), '..', 'configs', 'factor_direction.json'
        )
        try:
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    directions = json.load(f)
                logger.info(f"从 {config_path} 加载因子方向配置")
                return directions
            else:
                logger.error(f"因子方向配置文件不存在: {config_path}")
                # 返回默认配置（应与dynamic_factor_engine.py一致）
                return {
                    'value_ep': 1,
                    'value_bp': 1,
                    'value_sp': 1,
                    'growth_revenue': 1,
                    'growth_netprofit': 1,
                    'roe': 1,
                    'gross_margin': 1,
                    'cashflow_quality': 1,
                    'ltreversal': 1,
                    'leverage': 1,
                    'earningvar': -1,
                    'size': -1,
                    'beta_21d': -1,
                    'momentum_1m': -1,
                    'momentum_6m': -1,
                    'reversal_5d': 1,
                    'volatility_1m': -1,
                    'volatility_3m': -1,
                    'turnover_3m': -1,
                    'midcap': 1
                }
        except Exception as e:
            logger.error(f"加载因子方向配置失败: {e}")
            sys.exit(1)

    def create_tables(self):
        """创建必要的表（stock_score 和 stock_selection）"""
        if not self.connection:
            logger.error("数据库未连接，无法创建表")
            return

        try:
            with self.connection.cursor() as cursor:
                # 创建 stock_score 表（每期每股得分明细）
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_score (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        pool ENUM('large', 'mid', 'small') NOT NULL,
                        trade_date DATE NOT NULL,
                        code VARCHAR(20) NOT NULL,
                        code_name VARCHAR(100),
                        industry VARCHAR(50),
                        raw_score DECIMAL(10,6),
                        neutralized_score DECIMAL(10,6),
                        market_cap DECIMAL(18,2),
                        selected_factors TEXT,
                        missing_factor_count INT,
                        UNIQUE KEY uk_pool_date_code (pool, trade_date, code),
                        INDEX idx_date_pool (trade_date, pool),
                        INDEX idx_code_date (code, trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                # 创建 stock_selection 表（每期最终选股结果）
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS stock_selection (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        pool ENUM('large', 'mid', 'small') NOT NULL,
                        trade_date DATE NOT NULL,
                        code VARCHAR(20) NOT NULL,
                        code_name VARCHAR(100),
                        industry VARCHAR(50),
                        neutralized_score DECIMAL(10,6),
                        rank_in_pool INT,
                        market_cap DECIMAL(18,2),
                        is_selected TINYINT(1) DEFAULT 1,
                        UNIQUE KEY uk_pool_date_code (pool, trade_date, code),
                        INDEX idx_date_pool (trade_date, pool),
                        INDEX idx_selected (is_selected, trade_date, pool)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                self.connection.commit()
                logger.info("表创建完成：stock_score, stock_selection")

        except Exception as e:
            logger.error(f"创建表失败: {e}")
            if self.connection:
                self.connection.rollback()
            sys.exit(1)

    def get_dates_to_process(self, specific_date: Optional[str] = None) -> List[str]:
        """
        获取需要处理的截面日列表

        Args:
            specific_date: 指定处理单个日期，如果为None则处理所有未处理的日期

        Returns:
            日期字符串列表，格式：'YYYY-MM-DD'
        """
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                # 如果有指定日期，只处理该日期
                if specific_date:
                    # 验证日期格式
                    try:
                        datetime.strptime(specific_date, '%Y-%m-%d')
                    except ValueError:
                        logger.error(f"日期格式错误: {specific_date}，应为YYYY-MM-DD")
                        return []

                    # 检查该日期是否有因子选择数据
                    cursor.execute("""
                        SELECT COUNT(*) as cnt
                        FROM factor_selection
                        WHERE trade_date = %s
                    """, (specific_date,))
                    result = cursor.fetchone()

                    if result and result['cnt'] > 0:
                        logger.info(f"指定日期 {specific_date} 有因子选择数据")
                        return [specific_date]
                    else:
                        logger.warning(f"指定日期 {specific_date} 无因子选择数据")
                        return []

                # 获取所有有因子选择数据的日期
                cursor.execute("""
                    SELECT DISTINCT trade_date
                    FROM factor_selection
                    WHERE composite_score IS NOT NULL
                    ORDER BY trade_date
                """)
                results = cursor.fetchall()

                if not results:
                    logger.warning("factor_selection 表为空或无有效数据")
                    return []

                all_dates = [str(row['trade_date']) for row in results]
                logger.info(f"获取到 {len(all_dates)} 个有因子选择数据的截面日")

                # 获取已处理的日期
                cursor.execute("""
                    SELECT DISTINCT trade_date
                    FROM stock_score
                """)
                results = cursor.fetchall()
                processed_dates = {str(row['trade_date']) for row in results}
                logger.info(f"已处理 {len(processed_dates)} 个截面日的选股计算")

                # 过滤掉已处理的日期
                dates_to_process = [d for d in all_dates if d not in processed_dates]

                if not dates_to_process:
                    logger.info("所有截面日的选股计算已完成")
                    # 仍然打印验证摘要
                    self.print_validation_summary()
                    return []

                logger.info(f"需要处理 {len(dates_to_process)} 个截面日")
                return dates_to_process

        except Exception as e:
            logger.error(f"获取处理日期列表失败: {e}")
            return []

    def run_for_date(self, trade_date: str, show_results: bool = False) -> bool:
        """
        处理单个截面日的选股计算

        Args:
            trade_date: 截面日，格式：'YYYY-MM-DD'
            show_results: 是否在控制台打印选股结果

        Returns:
            成功返回True，失败返回False
        """
        logger.info(f"开始处理截面日: {trade_date}")

        # 获取该截面日的因子选择数据
        factor_selection_data = self._get_factor_selection_data(trade_date)
        if not factor_selection_data:
            logger.error(f"截面日 {trade_date} 无因子选择数据")
            return False

        # 获取该截面日的股票池数据
        stock_pool_data = self._get_stock_pool_data(trade_date)
        if not stock_pool_data:
            logger.error(f"截面日 {trade_date} 无股票池数据")
            return False

        # 获取该截面日的因子值数据
        factor_values_data = self._get_factor_values_data(trade_date, factor_selection_data)
        if not factor_values_data:
            logger.error(f"截面日 {trade_date} 无因子值数据")
            return False

        # 获取股票基本信息（行业、名称）
        stock_info_data = self._get_stock_info_data(stock_pool_data.keys())
        if not stock_info_data:
            logger.warning(f"无法获取股票基本信息，将影响ST股票过滤")
            # 继续执行，但ST过滤可能失效

        # 获取市值数据
        market_cap_data = self._get_market_cap_data(trade_date, stock_pool_data.keys())
        if not market_cap_data:
            logger.warning(f"无法获取市值数据，将影响市值过滤")
            # 继续执行，但市值过滤可能失效

        # 获取上市日期数据（用于过滤新上市股票）
        listing_date_data = self._get_listing_date_data(stock_pool_data.keys())

        # 按池子分组处理
        total_selected = 0
        total_scored = 0

        for pool in ['large', 'mid', 'small']:
            # 获取该池子的股票列表
            pool_stocks = [code for code, p in stock_pool_data.items() if p == pool]
            if not pool_stocks:
                logger.warning(f"池子 {pool} 无股票数据，跳过")
                continue

            # 获取该池子的因子选择数据
            if pool not in factor_selection_data:
                logger.warning(f"池子 {pool} 无因子选择数据，跳过")
                continue

            pool_factors = factor_selection_data[pool]

            # 计算个股得分
            stock_scores = self._calculate_stock_scores(
                pool, pool_stocks, pool_factors, factor_values_data,
                stock_info_data, market_cap_data
            )

            if not stock_scores:
                logger.warning(f"池子 {pool} 无有效股票得分，跳过")
                continue

            # 行业中性化处理
            neutralized_scores = self._apply_industry_neutralization(
                pool, stock_scores, stock_info_data
            )

            # 过滤条件
            filtered_stocks = self._apply_filters(
                pool, neutralized_scores, stock_info_data,
                market_cap_data, listing_date_data, trade_date
            )

            if not filtered_stocks:
                logger.warning(f"池子 {pool} 过滤后无有效股票，跳过")
                continue

            # 排序选股（加入换手率约束）
            selected_stocks = self._select_top_stocks(pool, trade_date, filtered_stocks)

            # 保存结果
            scored_saved = self._save_stock_scores(
                pool, trade_date, stock_scores, neutralized_scores,
                stock_info_data, market_cap_data
            )

            selected_saved = self._save_stock_selection(
                pool, trade_date, selected_stocks, stock_info_data, market_cap_data
            )

            total_scored += scored_saved
            total_selected += selected_saved

            logger.info(f"池子 {pool}: 计算 {scored_saved} 只股票得分，选中 {selected_saved} 只股票")

        logger.info(f"截面日 {trade_date} 处理完成: 总计 {total_scored} 只股票得分，{total_selected} 只选中股票")

        # 导出CSV文件
        csv_path = self._export_selection_to_csv(trade_date)
        if csv_path:
            logger.info(f"选股结果已导出至CSV文件: {csv_path}")

        # 如果指定了--show，打印选股结果
        if show_results:
            self._print_selection_results(trade_date)

        return total_selected > 0

    def _get_factor_selection_data(self, trade_date: str) -> Dict[str, List[Dict]]:
        """
        获取指定截面日的因子选择数据

        Returns:
            {
                'large': [
                    {'factor_name': 'value_bp', 'composite_score': 0.85, ...},
                    ...
                ],
                'mid': [...],
                'small': [...]
            }
        """
        if not self.connection:
            return {}

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("""
                    SELECT pool, factor_name, composite_score
                    FROM factor_selection
                    WHERE trade_date = %s
                    ORDER BY pool, composite_score DESC
                """, (trade_date,))
                results = cursor.fetchall()

                if not results:
                    return {}

                # 按池子分组
                pool_data = {}
                for row in results:
                    pool = row['pool']
                    if pool not in pool_data:
                        pool_data[pool] = []
                    pool_data[pool].append({
                        'factor_name': row['factor_name'],
                        'composite_score': float(row['composite_score']) if row['composite_score'] else 0.0
                    })

                # 计算权重（归一化composite_score）
                for pool, factors in pool_data.items():
                    total_score = sum(f['composite_score'] for f in factors)
                    if total_score > 0:
                        for factor in factors:
                            factor['weight'] = factor['composite_score'] / total_score
                    else:
                        # 如果所有composite_score都为0，平均分配权重
                        weight = 1.0 / len(factors) if factors else 0
                        for factor in factors:
                            factor['weight'] = weight

                logger.info(f"获取到因子选择数据: large={len(pool_data.get('large', []))}, "
                          f"mid={len(pool_data.get('mid', []))}, small={len(pool_data.get('small', []))}")
                return pool_data

        except Exception as e:
            logger.error(f"获取因子选择数据失败: {e}")
            return {}

    def _get_stock_pool_data(self, trade_date: str) -> Dict[str, str]:
        """
        获取指定截面日的股票池数据

        Returns:
            {code: pool, ...}
        """
        if not self.connection:
            return {}

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("""
                    SELECT code, pool
                    FROM stock_pool
                    WHERE trade_date = %s
                """, (trade_date,))
                results = cursor.fetchall()

                stock_pool_map = {}
                for row in results:
                    stock_pool_map[row['code']] = row['pool']

                logger.info(f"获取到 {len(stock_pool_map)} 只股票的池子数据")
                return stock_pool_map

        except Exception as e:
            logger.error(f"获取股票池数据失败: {e}")
            return {}

    def _get_factor_values_data(self, trade_date: str, factor_selection_data: Dict) -> Dict[str, Dict[str, float]]:
        """
        获取指定截面日的因子值数据

        Args:
            trade_date: 截面日
            factor_selection_data: 因子选择数据，用于确定需要哪些因子

        Returns:
            {
                'code1': {'factor1': value1, 'factor2': value2, ...},
                'code2': {...},
                ...
            }
        """
        if not self.connection:
            return {}

        # 收集所有需要的因子
        all_factors = set()
        for pool_factors in factor_selection_data.values():
            for factor_info in pool_factors:
                all_factors.add(factor_info['factor_name'])

        if not all_factors:
            logger.warning("无需要获取的因子")
            return {}

        try:
            with self.connection.cursor() as cursor:
                # 获取所有股票的因子值
                factor_list = list(all_factors)
                placeholders = ','.join(['%s'] * len(factor_list))
                sql = f"""
                    SELECT code, factor_name, factor_value
                    FROM factor_values
                    WHERE trade_date = %s
                    AND factor_name IN ({placeholders})
                """

                cursor.execute(sql, [trade_date] + factor_list)
                results = cursor.fetchall()

                if not results:
                    logger.warning(f"截面日 {trade_date} 无因子值数据")
                    return {}

                # 构建数据结构
                factor_data = {}
                for row in results:
                    code = row['code']
                    factor_name = row['factor_name']
                    factor_value = float(row['factor_value']) if row['factor_value'] is not None else None

                    if code not in factor_data:
                        factor_data[code] = {}

                    factor_data[code][factor_name] = factor_value

                logger.info(f"获取到 {len(factor_data)} 只股票的因子值数据，涵盖 {len(all_factors)} 个因子")
                return factor_data

        except Exception as e:
            logger.error(f"获取因子值数据失败: {e}")
            return {}

    def _get_stock_info_data(self, stock_codes: Set[str]) -> Dict[str, Dict]:
        """
        获取股票基本信息（行业、名称）

        Returns:
            {
                'code': {
                    'code_name': '股票名称',
                    'industry': '申万一级行业',
                    'is_st': True/False  # 是否为ST股票
                },
                ...
            }
        """
        if not self.connection or not stock_codes:
            return {}

        try:
            # 分批查询，避免SQL语句过长
            batch_size = 500
            stock_codes_list = list(stock_codes)
            all_results = {}

            for i in range(0, len(stock_codes_list), batch_size):
                batch = stock_codes_list[i:i + batch_size]
                placeholders = ','.join(['%s'] * len(batch))

                with self.connection.cursor() as cursor:
                    cursor.execute(f"""
                        SELECT code, code_name, industry
                        FROM stock_industry
                        WHERE code IN ({placeholders})
                    """, batch)

                    results = cursor.fetchall()

                    for row in results:
                        code = row['code']
                        code_name = row['code_name'] or ''
                        industry = row['industry'] or ''

                        # 判断是否为ST股票（code_name包含*ST或ST）
                        is_st = False
                        if code_name:
                            is_st = ('*ST' in code_name) or ('ST' in code_name)

                        all_results[code] = {
                            'code_name': code_name,
                            'industry': industry,
                            'is_st': is_st
                        }

            # 处理未找到行业信息的股票
            missing_codes = set(stock_codes) - set(all_results.keys())
            if missing_codes:
                logger.warning(f"{len(missing_codes)} 只股票无行业信息")
                for code in missing_codes:
                    all_results[code] = {
                        'code_name': code,
                        'industry': '未知',
                        'is_st': False  # 无法判断，默认非ST
                    }

            logger.info(f"获取到 {len(all_results)} 只股票的行业信息")
            return all_results

        except Exception as e:
            logger.error(f"获取股票行业信息失败: {e}")
            return {}

    def _get_market_cap_data(self, trade_date: str, stock_codes: Set[str]) -> Dict[str, float]:
        """
        获取指定截面日的市值数据

        Returns:
            {code: market_cap, ...}
        """
        if not self.connection or not stock_codes:
            return {}

        try:
            # 获取最新市值数据（trade_date <= 截面日）
            batch_size = 500
            stock_codes_list = list(stock_codes)
            market_cap_data = {}

            for i in range(0, len(stock_codes_list), batch_size):
                batch = stock_codes_list[i:i + batch_size]
                placeholders = ','.join(['%s'] * len(batch))

                with self.connection.cursor() as cursor:
                    # 对于每只股票，获取trade_date <= 截面日的最新市值记录
                    sql = f"""
                        SELECT smc1.code, smc1.total_market_cap
                        FROM stock_market_cap smc1
                        INNER JOIN (
                            SELECT code, MAX(trade_date) as max_date
                            FROM stock_market_cap
                            WHERE code IN ({placeholders})
                            AND trade_date <= %s
                            GROUP BY code
                        ) smc2 ON smc1.code = smc2.code AND smc1.trade_date = smc2.max_date
                    """

                    cursor.execute(sql, batch + [trade_date])
                    results = cursor.fetchall()

                    for row in results:
                        code = row['code']
                        market_cap = float(row['total_market_cap']) if row['total_market_cap'] else 0.0
                        market_cap_data[code] = market_cap

            # 处理未找到市值数据的股票
            missing_codes = set(stock_codes) - set(market_cap_data.keys())
            if missing_codes:
                logger.warning(f"{len(missing_codes)} 只股票无市值数据")
                for code in missing_codes:
                    market_cap_data[code] = 0.0

            logger.info(f"获取到 {len(market_cap_data)} 只股票的市值数据")
            return market_cap_data

        except Exception as e:
            logger.error(f"获取市值数据失败: {e}")
            return {}

    def _get_listing_date_data(self, stock_codes: Set[str]) -> Dict[str, str]:
        """
        获取股票上市日期（从stock_daily表推断）

        Returns:
            {code: listing_date, ...}  # listing_date格式: 'YYYY-MM-DD'
        """
        if not self.connection or not stock_codes:
            return {}

        try:
            # 从stock_daily表获取每只股票的最早交易日期作为近似上市日期
            batch_size = 500
            stock_codes_list = list(stock_codes)
            listing_dates = {}

            for i in range(0, len(stock_codes_list), batch_size):
                batch = stock_codes_list[i:i + batch_size]
                placeholders = ','.join(['%s'] * len(batch))

                with self.connection.cursor() as cursor:
                    cursor.execute(f"""
                        SELECT symbol, MIN(trade_date) as first_date
                        FROM stock_daily
                        WHERE symbol IN ({placeholders})
                        GROUP BY symbol
                    """, batch)

                    results = cursor.fetchall()

                    for row in results:
                        code = row['symbol']
                        first_date = str(row['first_date']) if row['first_date'] else None
                        if first_date:
                            listing_dates[code] = first_date

            logger.info(f"获取到 {len(listing_dates)} 只股票的近似上市日期")
            return listing_dates

        except Exception as e:
            logger.warning(f"获取上市日期数据失败: {e}（不影响主要功能）")
            return {}

    def _calculate_stock_scores(self, pool: str, stock_codes: List[str],
                               pool_factors: List[Dict], factor_values_data: Dict,
                               stock_info_data: Dict, market_cap_data: Dict) -> Dict[str, Dict]:
        """
        计算个股综合得分

        Returns:
            {
                'code': {
                    'raw_score': 原始得分,
                    'missing_count': 缺失因子数,
                    'selected_factors': 使用的因子列表
                },
                ...
            }
        """
        if not pool_factors:
            return {}

        # 获取该池子的因子权重映射
        factor_weights = {f['factor_name']: f['weight'] for f in pool_factors}
        factor_names = list(factor_weights.keys())

        # 预先计算每个因子的中位数（用于填充缺失值）
        factor_medians = {}
        for factor_name in factor_names:
            values = []
            for code in stock_codes:
                stock_factors = factor_values_data.get(code, {})
                factor_value = stock_factors.get(factor_name)
                if factor_value is not None and not np.isnan(factor_value):
                    values.append(factor_value)
            if values:
                factor_medians[factor_name] = float(np.median(values))
            else:
                factor_medians[factor_name] = 0.0

        stock_scores = {}

        for code in stock_codes:
            # 获取该股票的因子值
            stock_factors = factor_values_data.get(code, {})

            # 检查缺失因子
            missing_factors = []
            available_factors = []

            for factor_name in factor_names:
                factor_value = stock_factors.get(factor_name)
                if factor_value is None or np.isnan(factor_value):
                    missing_factors.append(factor_name)
                else:
                    available_factors.append(factor_name)

            missing_count = len(missing_factors)

            # 如果缺失因子数超过阈值，跳过该股票
            if missing_count > self.MAX_MISSING_FACTORS:
                continue

            # 用中位数填充缺失值
            filled_factors = {}
            for factor_name in factor_names:
                if factor_name in missing_factors:
                    filled_factors[factor_name] = factor_medians[factor_name]
                else:
                    filled_factors[factor_name] = stock_factors[factor_name]

            # 计算原始得分
            raw_score = 0.0
            for factor_name in factor_names:
                factor_value = filled_factors[factor_name]
                weight = factor_weights[factor_name]
                direction = self.factor_directions.get(factor_name, 1)

                # 得分 = 因子值 × 方向 × 权重
                raw_score += factor_value * direction * weight

            stock_scores[code] = {
                'raw_score': raw_score,
                'missing_count': missing_count,
                'selected_factors': factor_names,
                'available_factors': available_factors,
                'missing_factors': missing_factors
            }

        logger.debug(f"池子 {pool}: 计算了 {len(stock_scores)} 只股票的得分")
        return stock_scores


    def _apply_industry_neutralization(self, pool: str, stock_scores: Dict[str, Dict],
                                      stock_info_data: Dict) -> Dict[str, float]:
        """
        行业中性化处理

        在每个申万一级行业内对score做z-score标准化：
        score_neutralized = (score - industry_mean) / industry_std
        行业内股票数 < 5时，不做中性化，保留原始得分

        Returns:
            {code: neutralized_score, ...}
        """
        # 按行业分组
        industry_groups = {}
        for code, score_info in stock_scores.items():
            industry = stock_info_data.get(code, {}).get('industry', '未知')
            if industry not in industry_groups:
                industry_groups[industry] = []
            industry_groups[industry].append((code, score_info['raw_score']))

        neutralized_scores = {}

        for industry, stocks in industry_groups.items():
            if len(stocks) < 5:
                # 行业内股票数 < 5，不做中性化
                for code, raw_score in stocks:
                    neutralized_scores[code] = raw_score
                continue

            # 计算行业内的均值和标准差
            scores = [score for _, score in stocks]
            industry_mean = np.mean(scores)
            industry_std = np.std(scores, ddof=1) if len(scores) > 1 else 1.0

            # 标准化
            for code, raw_score in stocks:
                if industry_std > 0:
                    neutralized_score = (raw_score - industry_mean) / industry_std
                else:
                    neutralized_score = 0.0
                neutralized_scores[code] = neutralized_score

        return neutralized_scores

    def _apply_filters(self, pool: str, neutralized_scores: Dict[str, float],
                      stock_info_data: Dict, market_cap_data: Dict,
                      listing_date_data: Dict, trade_date: str) -> Dict[str, float]:
        """
        应用过滤条件

        过滤顺序：
        1. 排除ST股票（code_name含*ST或ST）
        2. 排除市值 < 5亿的股票
        3. 排除当月新上市股票（上市不足3个月）
        """
        filtered_scores = {}

        trade_date_dt = datetime.strptime(trade_date, '%Y-%m-%d')

        for code, score in neutralized_scores.items():
            # 1. 排除ST股票
            if stock_info_data.get(code, {}).get('is_st', False):
                continue

            # 2. 排除市值 < 5亿
            market_cap = market_cap_data.get(code, 0.0)
            if market_cap < self.MIN_MARKET_CAP:
                continue

            # 3. 排除上市不足3个月的股票
            listing_date_str = listing_date_data.get(code)
            if listing_date_str:
                try:
                    listing_date = datetime.strptime(listing_date_str, '%Y-%m-%d')
                    months_diff = (trade_date_dt.year - listing_date.year) * 12 + \
                                 (trade_date_dt.month - listing_date.month)
                    if months_diff < self.MIN_LISTING_MONTHS:
                        continue
                except (ValueError, TypeError):
                    # 日期解析失败，跳过该检查
                    pass

            filtered_scores[code] = score

        logger.debug(f"池子 {pool}: 过滤后剩余 {len(filtered_scores)} 只股票")
        return filtered_scores

    def _get_previous_holdings(self, pool: str, trade_date: str) -> Set[str]:
        """
        获取上期持仓列表

        Args:
            pool: 池子名称
            trade_date: 当前截面日

        Returns:
            上期持仓股票代码集合，如果无上期数据则返回空集
        """
        if not self.connection:
            return set()

        try:
            with self.connection.cursor() as cursor:
                # 找到当前日期之前最近的一个截面日
                cursor.execute("""
                    SELECT MAX(trade_date) as prev_date
                    FROM stock_selection
                    WHERE pool = %s AND trade_date < %s AND is_selected = 1
                """, (pool, trade_date))
                result = cursor.fetchone()

                if not result or not result['prev_date']:
                    logger.debug(f"池子 {pool}: 无上期持仓数据（首期）")
                    return set()

                prev_date = str(result['prev_date'])

                # 获取该日期的持仓股票代码
                cursor.execute("""
                    SELECT code
                    FROM stock_selection
                    WHERE pool = %s AND trade_date = %s AND is_selected = 1
                """, (pool, prev_date))
                results = cursor.fetchall()

                holdings = {row['code'] for row in results}
                logger.debug(f"池子 {pool}: 上期持仓日期 {prev_date}，共 {len(holdings)} 只股票")
                return holdings

        except Exception as e:
            logger.error(f"获取上期持仓失败: {e}")
            return set()

    def _select_top_stocks(self, pool: str, trade_date: str, filtered_scores: Dict[str, float]) -> List[Tuple[str, float]]:
        """
        按得分降序排列，选出Top N只股票，加入换手率约束

        约束逻辑：
        1. 上期持仓中的股票，如果本期得分在Top N×TURNOVER_BUFFER内，则优先保留
        2. 新进入股票得分必须高于被替换股票得分 × REPLACE_THRESHOLD
        3. 最终持仓数量保持为Top N
        """
        # 获取该池子的选股数量
        top_n = self.pool_selection_counts.get(pool, 0)
        if top_n <= 0:
            return []

        # 按得分降序排序
        sorted_stocks = sorted(filtered_scores.items(), key=lambda x: x[1], reverse=True)

        # 获取上期持仓
        prev_holdings = self._get_previous_holdings(pool, trade_date)

        # 如果没有上期持仓（首期），直接返回Top N
        if not prev_holdings:
            logger.debug(f"池子 {pool}: 首期选股，无换手约束")
            return sorted_stocks[:top_n]

        # 保护范围：前N×TURNOVER_BUFFER名
        protected_rank = int(top_n * self.TURNOVER_BUFFER)
        protected_candidates = sorted_stocks[:protected_rank]
        protected_codes = set(code for code, _ in protected_candidates)

        # 老股票留任：上期持仓且在保护范围内
        retained_stocks = []
        for code, score in sorted_stocks:
            if code in prev_holdings and code in protected_codes:
                retained_stocks.append((code, score))

        # 如果保留股票数已达目标数量，直接返回（按得分排序）
        if len(retained_stocks) >= top_n:
            logger.debug(f"池子 {pool}: 保留股票数已达目标，直接返回")
            return retained_stocks[:top_n]

        # 需要补充的新股票数量
        needed = top_n - len(retained_stocks)

        # 构建候选新股票列表（不在保留列表中且不在上期持仓中）
        candidate_new_stocks = []
        for code, score in sorted_stocks:
            if code in prev_holdings:
                continue  # 已经是老股票，已在retained_stocks中或不在保护范围
            if code in [c for c, _ in retained_stocks]:
                continue  # 已经在保留列表中
            candidate_new_stocks.append((code, score))

        # 确定被替换的老股票（上期持仓但不在保护范围内）
        replaced_old_stocks = []
        for code in prev_holdings:
            if code not in protected_codes:
                # 找到该老股票的得分
                old_score = next((score for c, score in sorted_stocks if c == code), None)
                if old_score is not None:
                    replaced_old_stocks.append((code, old_score))

        # 按得分降序排列被替换股票（得分最低的先被替换）
        replaced_old_stocks.sort(key=lambda x: x[1])

        # 选择新股票：新股票得分必须高于被替换股票得分 × REPLACE_THRESHOLD
        selected_new_stocks = []
        replacement_idx = 0

        for code, score in candidate_new_stocks:
            if len(selected_new_stocks) >= needed:
                break

            if replacement_idx >= len(replaced_old_stocks):
                # 没有更多被替换股票，但还需要新股票，则直接加入
                selected_new_stocks.append((code, score))
                logger.debug(f"池子 {pool}: 新股票 {code} 得分 {score:.4f} 直接加入（无对应被替换股票）")
                continue

            # 获取当前被替换股票的得分
            replaced_code, replaced_score = replaced_old_stocks[replacement_idx]
            threshold_score = replaced_score * self.REPLACE_THRESHOLD

            if score > threshold_score:
                selected_new_stocks.append((code, score))
                logger.debug(f"池子 {pool}: 新股票 {code} 得分 {score:.4f} > 被替换股票 {replaced_code} 得分 {replaced_score:.4f} × {self.REPLACE_THRESHOLD} = {threshold_score:.4f}")
                replacement_idx += 1
            else:
                logger.debug(f"池子 {pool}: 新股票 {code} 得分 {score:.4f} 未超过阈值 {threshold_score:.4f}，跳过")

        # 合并保留股票和新股票
        final_selection = retained_stocks + selected_new_stocks

        # 按得分重新排序（确保顺序一致）
        final_selection.sort(key=lambda x: x[1], reverse=True)

        # 如果最终数量不足（可能因为阈值限制），从候选新股票中补足（不设阈值）
        if len(final_selection) < top_n:
            remaining_needed = top_n - len(final_selection)
            # 从还未选中的候选新股票中选取（跳过已经选中的）
            selected_codes = set(code for code, _ in final_selection)
            for code, score in candidate_new_stocks:
                if code in selected_codes:
                    continue
                final_selection.append((code, score))
                selected_codes.add(code)
                remaining_needed -= 1
                if remaining_needed <= 0:
                    break

            # 重新排序
            final_selection.sort(key=lambda x: x[1], reverse=True)

        logger.info(f"池子 {pool}: 换手约束后选股 {len(final_selection)} 只，保留 {len(retained_stocks)} 只，新增 {len(selected_new_stocks)} 只")
        return final_selection

    def _save_stock_scores(self, pool: str, trade_date: str,
                          stock_scores: Dict[str, Dict], neutralized_scores: Dict[str, float],
                          stock_info_data: Dict, market_cap_data: Dict) -> int:
        """保存股票得分明细到stock_score表"""
        if not self.connection:
            return 0

        records = []

        for code, score_info in stock_scores.items():
            neutralized_score = neutralized_scores.get(code, score_info['raw_score'])
            market_cap = market_cap_data.get(code, 0.0)

            stock_info = stock_info_data.get(code, {})
            code_name = stock_info.get('code_name', code)
            industry = stock_info.get('industry', '未知')

            # 将选中的因子列表转为JSON字符串
            selected_factors = score_info.get('selected_factors', [])
            selected_factors_str = json.dumps(selected_factors, ensure_ascii=False)

            records.append((
                pool, trade_date, code, code_name, industry,
                float(score_info['raw_score']), float(neutralized_score),
                float(market_cap), selected_factors_str,
                int(score_info.get('missing_count', 0))
            ))

        if not records:
            return 0

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_score (
                        pool, trade_date, code, code_name, industry,
                        raw_score, neutralized_score, market_cap,
                        selected_factors, missing_factor_count
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    code_name = VALUES(code_name),
                    industry = VALUES(industry),
                    raw_score = VALUES(raw_score),
                    neutralized_score = VALUES(neutralized_score),
                    market_cap = VALUES(market_cap),
                    selected_factors = VALUES(selected_factors),
                    missing_factor_count = VALUES(missing_factor_count)
                """
                cursor.executemany(sql, records)
                self.connection.commit()

                saved = len(records)
                logger.debug(f"保存 {saved} 条股票得分记录到stock_score表")
                return saved

        except Exception as e:
            logger.error(f"保存股票得分失败: {e}")
            if self.connection:
                self.connection.rollback()
            return 0

    def _save_stock_selection(self, pool: str, trade_date: str,
                             selected_stocks: List[Tuple[str, float]],
                             stock_info_data: Dict, market_cap_data: Dict) -> int:
        """保存最终选股结果到stock_selection表"""
        if not self.connection or not selected_stocks:
            return 0

        records = []

        for rank, (code, score) in enumerate(selected_stocks, 1):
            market_cap = market_cap_data.get(code, 0.0)
            stock_info = stock_info_data.get(code, {})
            code_name = stock_info.get('code_name', code)
            industry = stock_info.get('industry', '未知')

            records.append((
                pool, trade_date, code, code_name, industry,
                float(score), int(rank), float(market_cap), 1  # is_selected=1
            ))

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_selection (
                        pool, trade_date, code, code_name, industry,
                        neutralized_score, rank_in_pool, market_cap, is_selected
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    code_name = VALUES(code_name),
                    industry = VALUES(industry),
                    neutralized_score = VALUES(neutralized_score),
                    rank_in_pool = VALUES(rank_in_pool),
                    market_cap = VALUES(market_cap),
                    is_selected = VALUES(is_selected)
                """
                cursor.executemany(sql, records)
                self.connection.commit()

                saved = len(records)
                logger.debug(f"保存 {saved} 条选股记录到stock_selection表")
                return saved

        except Exception as e:
            logger.error(f"保存选股结果失败: {e}")
            if self.connection:
                self.connection.rollback()
            return 0

    def _export_selection_to_csv(self, trade_date: str) -> Optional[str]:
        """
        将指定截面日的选股结果导出为CSV文件

        Args:
            trade_date: 截面日，格式: 'YYYY-MM-DD'

        Returns:
            CSV文件路径，如果导出失败则返回None
        """
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                # 查询该截面日的所有选股结果
                cursor.execute("""
                    SELECT pool, trade_date, code, code_name, industry,
                           neutralized_score, rank_in_pool, market_cap
                    FROM stock_selection
                    WHERE trade_date = %s AND is_selected = 1
                    ORDER BY pool, rank_in_pool
                """, (trade_date,))

                results = cursor.fetchall()

                if not results:
                    logger.warning(f"截面日 {trade_date} 无选股结果，跳过CSV导出")
                    return None

                # 创建DataFrame
                df_data = []
                for row in results:
                    df_data.append({
                        'calc_date': row['trade_date'],
                        'pool': row['pool'],
                        'code': row['code'],
                        'code_name': row['code_name'] or '',
                        'industry': row['industry'] or '',
                        'total_score': float(row['neutralized_score']) if row['neutralized_score'] is not None else 0.0,
                        'market_cap': float(row['market_cap']) if row['market_cap'] is not None else 0.0,
                        'rank_in_pool': int(row['rank_in_pool']) if row['rank_in_pool'] is not None else 0
                    })

                df = pd.DataFrame(df_data)

                # 按日期单独保存CSV文件
                csv_filename = f"selection_{trade_date}.csv"
                csv_path = os.path.join(self.output_dir, csv_filename)

                df.to_csv(csv_path, index=False, encoding='utf-8-sig')

                logger.info(f"CSV文件已保存: {csv_path}")
                return csv_path

        except Exception as e:
            logger.error(f"导出CSV文件失败: {e}")
            return None

    def _print_selection_results(self, trade_date: str):
        """打印指定截面日的选股结果"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                print(f"\n{'='*80}")
                print(f"=== {trade_date} 选股结果 ===")
                print(f"{'='*80}")

                for pool in ['large', 'mid', 'small']:
                    cursor.execute("""
                        SELECT code, code_name, industry, neutralized_score,
                               market_cap, rank_in_pool
                        FROM stock_selection
                        WHERE trade_date = %s AND pool = %s AND is_selected = 1
                        ORDER BY rank_in_pool
                        LIMIT 20  # 只显示前20只
                    """, (trade_date, pool))

                    results = cursor.fetchall()

                    if not results:
                        print(f"\n{pool.upper()}池: 无选股结果")
                        continue

                    print(f"\n{pool.upper()}池 (Top {len(results)}):")
                    print("-" * 80)

                    # 统计行业分布
                    industry_dist = {}
                    market_cap_dist = {'>1000亿': 0, '500-1000亿': 0, '<500亿': 0}

                    for row in results:
                        industry = row['industry'] or '未知'
                        industry_dist[industry] = industry_dist.get(industry, 0) + 1

                        market_cap = float(row['market_cap']) if row['market_cap'] else 0
                        if market_cap >= 1e11:  # 1000亿
                            market_cap_dist['>1000亿'] += 1
                        elif market_cap >= 5e10:  # 500亿
                            market_cap_dist['500-1000亿'] += 1
                        else:
                            market_cap_dist['<500亿'] += 1

                    # 打印行业分布
                    print(f"行业分布: ", end="")
                    industry_items = sorted(industry_dist.items(), key=lambda x: x[1], reverse=True)[:5]
                    industry_str = " / ".join([f"{ind}{count}只" for ind, count in industry_items])
                    print(industry_str)

                    # 打印市值分布
                    print(f"市值分布: ", end="")
                    market_str = f"1000亿以上{market_cap_dist['>1000亿']}只 / "
                    market_str += f"500-1000亿{market_cap_dist['500-1000亿']}只 / "
                    market_str += f"500亿以下{market_cap_dist['<500亿']}只"
                    print(market_str)

                    # 打印Top 5预览
                    print(f"Top 5预览:")
                    for i, row in enumerate(results[:5], 1):
                        code = row['code']
                        name = row['code_name'] or code
                        industry = row['industry'] or '未知'
                        score = float(row['neutralized_score']) if row['neutralized_score'] else 0
                        market_cap_val = float(row['market_cap']) if row['market_cap'] else 0
                        market_cap_str = f"{market_cap_val/1e8:.0f}亿" if market_cap_val > 0 else "N/A"

                        print(f"  {i}. {code} {name} [{industry}] 得分={score:.3f} 市值={market_cap_str}")

                    print()  # 空行分隔

        except Exception as e:
            logger.error(f"打印选股结果失败: {e}")

    def print_validation_summary(self):
        """打印验证摘要"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                print(f"\n{'='*80}")
                print("=== 选股引擎验证摘要 ===")
                print(f"{'='*80}")

                # 1. 数据统计
                cursor.execute("""
                    SELECT
                        COUNT(DISTINCT trade_date) as date_count,
                        COUNT(DISTINCT code) as stock_count,
                        COUNT(*) as record_count
                    FROM stock_selection
                    WHERE is_selected = 1
                """)
                stats = cursor.fetchone()

                if stats and stats['date_count'] > 0:
                    print(f"1. 数据统计:")
                    print(f"   - 已计算截面日: {stats['date_count']} 个")
                    print(f"   - 入选股票总数: {stats['stock_count']} 只")
                    print(f"   - 入选记录总数: {stats['record_count']} 条")
                else:
                    print("1. 数据统计: 无选股数据")

                # 2. 各池选股统计
                cursor.execute("""
                    SELECT pool, COUNT(DISTINCT trade_date) as date_count,
                           COUNT(*) as selection_count,
                           COUNT(DISTINCT code) as unique_stocks
                    FROM stock_selection
                    WHERE is_selected = 1
                    GROUP BY pool
                    ORDER BY pool
                """)
                pool_stats = cursor.fetchall()

                if pool_stats:
                    print(f"\n2. 各池选股统计:")
                    for row in pool_stats:
                        pool = row['pool']
                        dates = row['date_count']
                        selections = row['selection_count']
                        unique = row['unique_stocks']
                        avg_per_date = selections / dates if dates > 0 else 0

                        expected = self.pool_selection_counts.get(pool, 0)
                        print(f"   {pool.upper()}池: {dates}个截面日，"
                              f"平均每期{avg_per_date:.1f}只（预期{expected}只），"
                              f"共{unique}只不同股票")

                # 3. 最新截面选股结果
                cursor.execute("""
                    SELECT MAX(trade_date) as latest_date
                    FROM stock_selection
                    WHERE is_selected = 1
                """)
                latest_result = cursor.fetchone()

                if latest_result and latest_result['latest_date']:
                    latest_date = str(latest_result['latest_date'])
                    self._print_selection_results(latest_date)

                # 4. 历史统计
                cursor.execute("""
                    SELECT pool, trade_date,
                           COUNT(*) as selection_count
                    FROM stock_selection
                    WHERE is_selected = 1
                    GROUP BY pool, trade_date
                    ORDER BY pool, trade_date
                """)
                history_results = cursor.fetchall()

                if history_results and len(history_results) >= 24:  # 至少2年数据
                    # 计算各池平均换手率（每月新进入股票比例）
                    print(f"\n4. 历史统计:")

                    for pool in ['large', 'mid', 'small']:
                        pool_data = [r for r in history_results if r['pool'] == pool]
                        if len(pool_data) < 12:
                            continue

                        # 按时间排序
                        pool_data.sort(key=lambda x: x['trade_date'])

                        # 计算换手率（需要股票级别的数据，这里简化计算）
                        # 实际应该计算每月新进入的股票比例
                        cursor.execute("""
                            SELECT s1.trade_date,
                                   COUNT(DISTINCT s1.code) as total,
                                   COUNT(DISTINCT CASE WHEN s2.code IS NULL THEN s1.code END) as new_stocks
                            FROM stock_selection s1
                            LEFT JOIN stock_selection s2 ON
                                s2.pool = s1.pool AND
                                s2.code = s1.code AND
                                s2.trade_date = DATE_SUB(s1.trade_date, INTERVAL 1 MONTH)
                            WHERE s1.pool = %s AND s1.is_selected = 1
                            GROUP BY s1.trade_date
                            ORDER BY s1.trade_date
                        """, (pool,))

                        turnover_results = cursor.fetchall()

                        if turnover_results and len(turnover_results) >= 12:
                            recent_turnover = turnover_results[-12:]  # 最近12个月
                            turnover_rates = []
                            for row in recent_turnover:
                                total = row['total']
                                new_stocks = row['new_stocks']
                                if total > 0:
                                    turnover_rate = new_stocks / total * 100
                                    turnover_rates.append(turnover_rate)

                            if turnover_rates:
                                avg_turnover = np.mean(turnover_rates)
                                print(f"   {pool.upper()}池最近12个月平均换手率: {avg_turnover:.1f}%")

                print(f"\n{'='*80}")

        except Exception as e:
            logger.error(f"打印验证摘要失败: {e}")

    def run_all(self, show_latest: bool = False) -> bool:
        """处理所有未处理的截面日"""
        dates_to_process = self.get_dates_to_process()

        if not dates_to_process:
            logger.info("无需要处理的截面日")
            return True

        total_dates = len(dates_to_process)
        logger.info(f"开始处理 {total_dates} 个截面日")

        success_count = 0
        for i, trade_date in enumerate(dates_to_process, 1):
            logger.info(f"处理进度: {i}/{total_dates} ({trade_date})")

            try:
                success = self.run_for_date(trade_date, show_results=False)
                if success:
                    success_count += 1
            except Exception as e:
                logger.error(f"处理截面日 {trade_date} 失败: {e}")
                # 继续处理下一个日期

        logger.info(f"处理完成: {success_count}/{total_dates} 个截面日成功")

        # 打印验证摘要
        self.print_validation_summary()

        return success_count > 0


def main():
    """主函数：CLI接口"""
    parser = argparse.ArgumentParser(description='选股引擎')
    parser.add_argument('--all', action='store_true', help='计算所有历史截面')
    parser.add_argument('--date', type=str, help='计算单个截面日，格式: YYYY-MM-DD')
    parser.add_argument('--show', action='store_true', help='计算并在控制台打印选股结果')
    parser.add_argument('--top-n-large', type=int, default=30,
                       help='LARGE池选股数量 (默认: 30)')
    parser.add_argument('--top-n-mid', type=int, default=50,
                       help='MID池选股数量 (默认: 50)')
    parser.add_argument('--top-n-small', type=int, default=100,
                       help='SMALL池选股数量 (默认: 100)')

    args = parser.parse_args()

    if not (args.all or args.date):
        parser.print_help()
        return

    # 构建选股数量配置
    top_n_config = {
        'large': args.top_n_large,
        'mid': args.top_n_mid,
        'small': args.top_n_small
    }

    # 初始化选股引擎
    selector = StockSelector(top_n_config=top_n_config)

    if args.date:
        # 处理单个日期
        success = selector.run_for_date(args.date, show_results=args.show)
        if not success:
            logger.error(f"处理日期 {args.date} 失败")
            sys.exit(1)
    elif args.all:
        # 处理所有日期
        success = selector.run_all(show_latest=True)
        if not success:
            logger.error("处理所有日期失败")
            sys.exit(1)


if __name__ == '__main__':
    main()