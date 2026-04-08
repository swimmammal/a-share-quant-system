#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
回测框架 - 基于选股结果的月度回测

功能：
1. 从stock_selection取本期选中的股票（is_selected=1）
2. 构建调仓日历：信号日（月末）、成交日（下月初）、持有期（下月开盘到下下月开盘）
3. 分池回测：large/mid/small分别计算等权组合收益
4. 合并组合：三个池子等权合并
5. 计算业绩指标：年化收益、波动率、夏普比率、最大回撤、信息比率等
6. 存储结果：backtest_nav（净值时序）、backtest_metrics（业绩指标）
7. 可视化输出：净值曲线图、年度超额收益图

数据源：
- stock_selection：pool/trade_date/code/neutralized_score/rank_in_pool/is_selected
- stock_daily：symbol/trade_date/open/close（用open作为成交价）
- stock_pool：code/trade_date/pool（备用）
- 指数数据：sh.000300（沪深300）、sz.399905（中证500）、sh.000852（中证1000）

回测参数：
- 初始资金：100,000,000元（便于计算，实际可忽略绝对金额）
- 调仓频率：月度（每月第一个交易日开盘价成交）
- 持仓方式：等权
- 交易成本：单边0.02%（买卖各0.02%，总成本0.04%）
- 无风险利率：3%（年化）

CLI接口：
  python analysis/backtest.py              # 全量回测
  python analysis/backtest.py --pool large # 只回测large池
  python analysis/backtest.py --start 2022-01-01 --end 2024-12-31  # 指定时间范围

作者：Claude Code
日期：2026-03-29
"""

import pymysql
import pandas as pd
import numpy as np
import os
import sys
import json
import argparse
import logging
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
from dotenv import load_dotenv
from typing import List, Dict, Tuple, Optional, Set, Any

# 尝试导入Plotly用于交互式图表
try:
    import plotly.graph_objects as go
    import plotly.express as px
    import plotly.subplots as sp
    PLOTLY_AVAILABLE = True
except ImportError:
    go = None
    px = None
    sp = None
    PLOTLY_AVAILABLE = False

# 加载环境变量
load_dotenv()

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class Backtest:
    """回测框架"""

    # 基准指数配置
    BENCHMARK_CODES = {
        'large': 'sh.000300',   # 沪深300
        'mid': 'sz.399905',     # 中证500
        'small': 'sh.000852'    # 中证1000
    }

    # 回测参数
    INITIAL_NAV = 100.0  # 起始净值100（便于计算百分比）
    COMMISSION_RATE = 0.0002  # 单边交易成本0.02%
    TOTAL_COMMISSION_RATE = 0.0004  # 总交易成本0.04%（买卖各0.02%）
    RISK_FREE_RATE = 0.03  # 无风险利率3%（年化）
    ANNUALIZATION_FACTOR = 12  # 月度数据年化因子
    MAX_STOCK_RETURN = 0.5  # 个股月度收益率上限（50%），超过此阈值的视为数据错误，排除

    def __init__(self, start_date: Optional[str] = None, end_date: Optional[str] = None):
        """
        初始化回测框架

        Args:
            start_date: 开始日期（YYYY-MM-DD），如为None则使用数据实际范围
            end_date: 结束日期（YYYY-MM-DD），如为None则使用数据实际范围
        """
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        # 日期范围
        self.start_date = start_date
        self.end_date = end_date

        # 创建输出目录
        self.output_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'output'))
        os.makedirs(self.output_dir, exist_ok=True)
        logger.info(f"输出目录: {self.output_dir}")

        # 初始化数据结构
        self.rebalance_calendar = []  # 调仓日历 [(signal_date, trade_date, hold_end_date), ...]
        self.nav_data = {}  # 净值数据 {pool: DataFrame}
        self.metrics_data = {}  # 绩效指标数据 {pool: dict}

        # 基准指数可用性检查结果
        self.benchmark_availability = {}

        self.connection = None
        self.connect()

        # 创建表（表已存在，跳过）
        # self.create_tables()

        # 检查基准指数可用性
        self.check_benchmark_availability()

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

    def check_benchmark_availability(self):
        """检查基准指数数据可用性"""
        logger.info("开始检查基准指数可用性")
        if not self.connection:
            logger.warning("数据库未连接，跳过基准指数检查")
            return

        try:
            with self.connection.cursor() as cursor:
                for pool, code in self.BENCHMARK_CODES.items():
                    cursor.execute("""
                        SELECT COUNT(*) as cnt
                        FROM stock_daily
                        WHERE symbol = %s
                    """, (code,))
                    result = cursor.fetchone()
                    available = result['cnt'] > 0 if result else False
                    self.benchmark_availability[pool] = available
                    logger.info(f"基准指数 {code} ({pool}池) 可用性: {'可用' if available else '不可用'}")

                    # 如果不可用，使用沪深300作为备选
                    if not available and code != 'sh.000300':
                        self.BENCHMARK_CODES[pool] = 'sh.000300'
                        logger.info(f"  -> 使用备选基准: sh.000300")
        except Exception as e:
            logger.error(f"检查基准指数可用性失败: {e}")
            # 默认全部使用沪深300
            for pool in ['large', 'mid', 'small']:
                self.BENCHMARK_CODES[pool] = 'sh.000300'
                self.benchmark_availability[pool] = True
        logger.info("基准指数可用性检查完成")

    def create_tables(self):
        """创建回测结果表"""
        logger.info("开始创建回测结果表")
        if not self.connection:
            logger.error("数据库未连接，无法创建表")
            return

        try:
            with self.connection.cursor() as cursor:
                # 创建 backtest_nav 表（净值时序）
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS backtest_nav (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        pool ENUM('large', 'mid', 'small', 'combined') NOT NULL,
                        trade_date DATE NOT NULL,
                        nav DECIMAL(12,6) NOT NULL COMMENT '净值',
                        benchmark_nav DECIMAL(12,6) NOT NULL COMMENT '基准净值',
                        excess_nav DECIMAL(12,6) NOT NULL COMMENT '超额净值',
                        monthly_return DECIMAL(8,6) COMMENT '月度收益率',
                        benchmark_return DECIMAL(8,6) COMMENT '基准月度收益率',
                        excess_return DECIMAL(8,6) COMMENT '超额收益率',
                        turnover_rate DECIMAL(8,6) COMMENT '换手率',
                        transaction_cost DECIMAL(8,6) COMMENT '交易成本',
                        holding_count INT COMMENT '持仓股票数',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        UNIQUE KEY uk_pool_date (pool, trade_date),
                        INDEX idx_date (trade_date),
                        INDEX idx_pool_date (pool, trade_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                # 创建 backtest_metrics 表（业绩指标汇总）
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS backtest_metrics (
                        id BIGINT AUTO_INCREMENT PRIMARY KEY,
                        pool ENUM('large', 'mid', 'small', 'combined') NOT NULL,
                        start_date DATE NOT NULL,
                        end_date DATE NOT NULL,
                        total_months INT NOT NULL,
                        annual_return DECIMAL(8,6) COMMENT '年化收益率',
                        annual_vol DECIMAL(8,6) COMMENT '年化波动率',
                        sharpe_ratio DECIMAL(8,4) COMMENT '夏普比率',
                        max_drawdown DECIMAL(8,6) COMMENT '最大回撤',
                        calmar_ratio DECIMAL(8,4) COMMENT '卡玛比率',
                        excess_annual_return DECIMAL(8,6) COMMENT '超额年化收益',
                        information_ratio DECIMAL(8,4) COMMENT '信息比率',
                        win_rate DECIMAL(8,6) COMMENT '月度胜率',
                        avg_turnover DECIMAL(8,6) COMMENT '平均换手率',
                        total_return DECIMAL(8,6) COMMENT '总收益率',
                        benchmark_total_return DECIMAL(8,6) COMMENT '基准总收益率',
                        best_month DECIMAL(8,6) COMMENT '最佳月度收益',
                        worst_month DECIMAL(8,6) COMMENT '最差月度收益',
                        positive_months INT COMMENT '正收益月数',
                        negative_months INT COMMENT '负收益月数',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        UNIQUE KEY uk_pool (pool),
                        INDEX idx_dates (start_date, end_date)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)

                self.connection.commit()
                logger.info("表创建完成：backtest_nav, backtest_metrics")
                logger.info("创建回测结果表完成")

        except Exception as e:
            logger.error(f"创建表失败: {e}")
            if self.connection:
                self.connection.rollback()
            sys.exit(1)

    def build_rebalance_calendar(self) -> List[Tuple[str, str, str]]:
        """
        构建调仓日历

        Returns:
            调仓日历列表，每个元素为 (signal_date, trade_date, hold_end_date)
            - signal_date: 信号日（T月最后一个交易日）
            - trade_date: 成交日（T+1月第一个交易日）
            - hold_end_date: 持有期结束日（T+2月第一个交易日）
        """
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                # 获取所有有选股结果的日期
                cursor.execute("""
                    SELECT DISTINCT trade_date
                    FROM stock_selection
                    WHERE is_selected = 1
                    ORDER BY trade_date
                """)
                results = cursor.fetchall()

                if not results:
                    logger.warning("无选股结果数据")
                    return []

                # 获取所有交易日
                cursor.execute("""
                    SELECT DISTINCT trade_date
                    FROM stock_daily
                    ORDER BY trade_date
                """)
                trading_days = [str(row['trade_date']) for row in cursor.fetchall()]

                if not trading_days:
                    logger.warning("无交易日数据")
                    return []

                # 将交易日转换为datetime对象，便于计算
                trading_dates = [datetime.strptime(d, '%Y-%m-%d') for d in trading_days]

                # 按年月分组，找到每月的第一个和最后一个交易日
                month_first_day = {}
                month_last_day = {}

                for date in trading_dates:
                    year_month = date.strftime('%Y-%m')
                    if year_month not in month_first_day or date < month_first_day[year_month]:
                        month_first_day[year_month] = date
                    if year_month not in month_last_day or date > month_last_day[year_month]:
                        month_last_day[year_month] = date

                # 构建调仓日历
                calendar = []
                signal_dates = sorted(set([str(row['trade_date']) for row in results]))

                for signal_date_str in signal_dates:
                    try:
                        signal_date = datetime.strptime(signal_date_str, '%Y-%m-%d')
                        signal_year_month = signal_date.strftime('%Y-%m')

                        # 找到下一个月的年月
                        next_month = signal_date.replace(day=28) + timedelta(days=4)  # 确保进入下个月
                        next_year_month = next_month.strftime('%Y-%m')

                        # 再下一个月
                        next_next_month = next_month.replace(day=28) + timedelta(days=4)
                        next_next_year_month = next_next_month.strftime('%Y-%m')

                        # 获取成交日和持有期结束日
                        if (next_year_month in month_first_day and
                            next_next_year_month in month_first_day):

                            trade_date = month_first_day[next_year_month]
                            hold_end_date = month_first_day[next_next_year_month]

                            # 确保日期顺序正确
                            if trade_date > signal_date and hold_end_date > trade_date:
                                calendar.append((
                                    signal_date_str,
                                    trade_date.strftime('%Y-%m-%d'),
                                    hold_end_date.strftime('%Y-%m-%d')
                                ))
                                logger.debug(f"调仓日历: 信号日={signal_date_str}, 成交日={trade_date.strftime('%Y-%m-%d')}, 结束日={hold_end_date.strftime('%Y-%m-%d')}")
                            else:
                                logger.warning(f"日期顺序错误: signal={signal_date_str}, trade={trade_date}, end={hold_end_date}")
                        else:
                            logger.warning(f"无法找到下月或下下月的交易日: signal={signal_date_str}")

                    except Exception as e:
                        logger.error(f"处理信号日 {signal_date_str} 失败: {e}")
                        continue

                logger.info(f"构建调仓日历完成，共 {len(calendar)} 个调仓周期")
                self.rebalance_calendar = calendar
                return calendar

        except Exception as e:
            logger.error(f"构建调仓日历失败: {e}")
            return []

    def run_pool_backtest(self, pool: str) -> bool:
        """
        运行单个池子的回测

        Args:
            pool: 股票池，'large', 'mid', 或 'small'

        Returns:
            成功返回True，失败返回False
        """
        logger.info(f"开始 {pool} 池回测")

        if not self.rebalance_calendar:
            logger.error("请先构建调仓日历")
            return False

        # 获取基准指数代码
        benchmark_code = self.BENCHMARK_CODES.get(pool, 'sh.000300')

        # 初始化净值数据
        nav = self.INITIAL_NAV
        benchmark_nav = self.INITIAL_NAV
        previous_holdings = set()

        # 存储月度数据
        monthly_data = []

        for i, (signal_date, trade_date, hold_end_date) in enumerate(self.rebalance_calendar):
            logger.debug(f"处理第 {i+1}/{len(self.rebalance_calendar)} 期: {signal_date}")

            # 1. 获取本期选股
            selected_stocks = self._get_selected_stocks(pool, signal_date)
            if not selected_stocks:
                logger.warning(f"{pool}池 {signal_date} 期无选股结果，组合收益为0")
                portfolio_return = 0.0
                turnover = 0.0
                holding_count = 0
            else:
                # 2. 获取价格数据
                start_prices = self._get_open_prices(selected_stocks, trade_date)
                end_prices = self._get_open_prices(selected_stocks, hold_end_date)

                # 3. 处理停牌/退市股票
                valid_stocks = self._filter_valid_stocks(start_prices, end_prices)
                holding_count = len(valid_stocks)

                if not valid_stocks:
                    logger.warning(f"{pool}池 {signal_date} 期无有效股票，组合收益为0")
                    portfolio_return = 0.0
                    turnover = 0.0
                else:
                    # 4. 计算个股收益
                    stock_returns = {}
                    excluded_stocks = 0
                    for code in valid_stocks:
                        start_price = start_prices.get(code)
                        end_price = end_prices.get(code)
                        if start_price and start_price > 0 and end_price and end_price > 0:
                            ret = end_price / start_price - 1
                            # 检查收益率是否超过合理范围（数据错误）
                            if abs(ret) > self.MAX_STOCK_RETURN:
                                logger.warning(f"股票 {code} 收益率异常: {ret:.4f} (start={start_price:.4f}, end={end_price:.4f})，从组合中排除")
                                excluded_stocks += 1
                                continue  # 跳过该股票，不加入组合
                            stock_returns[code] = ret
                        else:
                            # 价格无效，收益率为0（但为了组合稳定性，不加入）
                            logger.debug(f"股票 {code} 价格无效: start={start_price}, end={end_price}")
                            excluded_stocks += 1
                    if excluded_stocks > 0:
                        logger.info(f"{pool}池 {signal_date} 期排除 {excluded_stocks} 只异常股票，剩余 {len(stock_returns)} 只股票计算组合收益")

                    # 5. 等权组合收益
                    if stock_returns:
                        portfolio_return = np.mean(list(stock_returns.values()))
                    else:
                        portfolio_return = 0.0

                    # 6. 计算换手率
                    current_holdings = set(valid_stocks)
                    turnover = self._calculate_turnover(previous_holdings, current_holdings)

                    # 7. 计算交易成本
                    transaction_cost = turnover * self.TOTAL_COMMISSION_RATE

                    # 8. 净收益
                    portfolio_return -= transaction_cost

                    # 检测异常组合收益（用于诊断波动率异常问题）
                    if abs(portfolio_return) > 0.5:
                        # 计算个股收益统计
                        if stock_returns:
                            ret_values = list(stock_returns.values())
                            avg_ret = np.mean(ret_values)
                            min_ret = np.min(ret_values)
                            max_ret = np.max(ret_values)
                            # 找出极端收益的股票
                            extreme_stocks = [(code, ret) for code, ret in stock_returns.items() if abs(ret) > 0.5]
                            logger.warning(f"异常组合收益: {pool}池 {signal_date}, 组合收益={portfolio_return:.4f}, "
                                          f"股票数={holding_count}, 个股平均={avg_ret:.4f}, 最小={min_ret:.4f}, 最大={max_ret:.4f}")
                            if extreme_stocks:
                                for code, ret in extreme_stocks[:5]:  # 最多打印5只
                                    logger.warning(f"  极端个股: {code}, 收益={ret:.4f}")
                        else:
                            logger.warning(f"异常组合收益: {pool}池 {signal_date}, 收益={portfolio_return:.4f}, "
                                          f"股票数={holding_count}, 换手率={turnover:.4f}, 交易成本={transaction_cost:.6f}")

                    # 9. 更新持仓记录
                    previous_holdings = current_holdings

            # 10. 计算基准收益（用信号日收盘价计算基准月度收益：月末→月末）
            next_signal_date = self._get_next_signal_date(signal_date)
            if next_signal_date:
                benchmark_return = self._get_index_return(benchmark_code, signal_date, next_signal_date)
            else:
                benchmark_return = self._get_index_return(benchmark_code, trade_date, hold_end_date)

            # 11. 更新净值
            nav *= (1 + portfolio_return)
            benchmark_nav *= (1 + benchmark_return)
            excess_nav = nav - benchmark_nav

            # 12. 记录月度数据
            monthly_data.append({
                'trade_date': signal_date,  # 使用信号日作为记录日期
                'nav': nav,
                'benchmark_nav': benchmark_nav,
                'excess_nav': excess_nav,
                'monthly_return': portfolio_return,
                'benchmark_return': benchmark_return,
                'excess_return': portfolio_return - benchmark_return,
                'turnover_rate': turnover,
                'transaction_cost': turnover * self.TOTAL_COMMISSION_RATE,
                'holding_count': holding_count
            })

            # 每10期打印一次进度
            if (i + 1) % 10 == 0 or i + 1 == len(self.rebalance_calendar):
                logger.info(f"  {pool}池进度: {i+1}/{len(self.rebalance_calendar)}期, "
                          f"净值={nav:.2f}, 基准={benchmark_nav:.2f}")

        # 存储净值数据
        df = pd.DataFrame(monthly_data)
        self.nav_data[pool] = df

        logger.info(f"{pool}池回测完成: 最终净值={nav:.2f}, 基准净值={benchmark_nav:.2f}, "
                  f"总收益率={(nav - self.INITIAL_NAV)/self.INITIAL_NAV:.2%}")

        return True

    def run_combined_backtest(self) -> bool:
        """
        运行合并组合回测（三个池子等权合并）

        Returns:
            成功返回True，失败返回False
        """
        logger.info("开始合并组合回测")

        # 确保三个池子的回测已经完成
        for pool in ['large', 'mid', 'small']:
            if pool not in self.nav_data:
                logger.error(f"请先运行 {pool} 池回测")
                return False

        # 合并月度收益（等权平均）
        combined_data = []

        # 获取所有池子共有的日期
        common_dates = set(self.nav_data['large']['trade_date'])
        for pool in ['mid', 'small']:
            common_dates = common_dates.intersection(set(self.nav_data[pool]['trade_date']))

        common_dates = sorted(common_dates)

        # 初始化净值
        nav = self.INITIAL_NAV
        benchmark_nav = self.INITIAL_NAV  # 使用沪深300作为合并组合基准

        for date in common_dates:
            # 获取各池子该期的收益
            pool_returns = []
            pool_turnovers = []

            for pool in ['large', 'mid', 'small']:
                pool_df = self.nav_data[pool]
                row = pool_df[pool_df['trade_date'] == date].iloc[0] if not pool_df[pool_df['trade_date'] == date].empty else None
                if row is not None:
                    pool_returns.append(row['monthly_return'])
                    pool_turnovers.append(row['turnover_rate'])

            if len(pool_returns) == 3:
                # 等权合并收益
                combined_return = np.mean(pool_returns)
                avg_turnover = np.mean(pool_turnovers)

                # 获取基准收益（沪深300，用信号日收盘价计算基准月度收益：月末→月末）
                next_signal_date = self._get_next_signal_date(date)
                if next_signal_date:
                    benchmark_return = self._get_index_return('sh.000300', date, next_signal_date)
                else:
                    benchmark_return = self._get_index_return('sh.000300',
                                                             self._get_trade_date_from_signal(date),
                                                             self._get_hold_end_date_from_signal(date))

                # 更新净值
                nav *= (1 + combined_return)
                benchmark_nav *= (1 + benchmark_return)
                excess_nav = nav - benchmark_nav

                combined_data.append({
                    'trade_date': date,
                    'nav': nav,
                    'benchmark_nav': benchmark_nav,
                    'excess_nav': excess_nav,
                    'monthly_return': combined_return,
                    'benchmark_return': benchmark_return,
                    'excess_return': combined_return - benchmark_return,
                    'turnover_rate': avg_turnover,
                    'transaction_cost': avg_turnover * self.TOTAL_COMMISSION_RATE,
                    'holding_count': sum([self.nav_data[p][self.nav_data[p]['trade_date'] == date].iloc[0]['holding_count']
                                         for p in ['large', 'mid', 'small']])
                })

        # 存储合并组合数据
        df = pd.DataFrame(combined_data)
        self.nav_data['combined'] = df

        logger.info(f"合并组合回测完成: 最终净值={nav:.2f}, 基准净值={benchmark_nav:.2f}, "
                  f"总收益率={(nav - self.INITIAL_NAV)/self.INITIAL_NAV:.2%}")

        return True

    def _get_selected_stocks(self, pool: str, signal_date: str) -> List[str]:
        """获取指定池子和信号日的选股结果"""
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                cursor.execute("""
                    SELECT code
                    FROM stock_selection
                    WHERE pool = %s AND trade_date = %s AND is_selected = 1
                    ORDER BY rank_in_pool
                """, (pool, signal_date))
                results = cursor.fetchall()
                return [row['code'] for row in results]
        except Exception as e:
            logger.error(f"获取选股结果失败: pool={pool}, date={signal_date}, error={e}")
            return []

    def _get_open_prices(self, codes: List[str], date: str) -> Dict[str, float]:
        """获取指定日期股票的开盘价"""
        if not self.connection or not codes:
            return {}

        try:
            # 分批查询，避免SQL语句过长
            batch_size = 500
            price_dict = {}

            for i in range(0, len(codes), batch_size):
                batch = codes[i:i + batch_size]
                placeholders = ','.join(['%s'] * len(batch))

                with self.connection.cursor() as cursor:
                    cursor.execute(f"""
                        SELECT symbol, open
                        FROM stock_daily
                        WHERE symbol IN ({placeholders}) AND trade_date = %s
                    """, batch + [date])

                    for row in cursor.fetchall():
                        symbol = row['symbol']
                        price = float(row['open']) if row['open'] is not None else 0.0
                        price_dict[symbol] = price

            # 处理未找到价格数据的股票
            missing_codes = set(codes) - set(price_dict.keys())
            if missing_codes:
                logger.debug(f"{len(missing_codes)} 只股票在 {date} 无开盘价数据")
                # 尝试查找当月最早的有效开盘价
                for code in missing_codes:
                    alt_price = self._get_alternative_open_price(code, date)
                    price_dict[code] = alt_price

            return price_dict

        except Exception as e:
            logger.error(f"获取开盘价失败: date={date}, error={e}")
            return {}

    def _get_alternative_open_price(self, code: str, date: str) -> float:
        """获取替代开盘价（当月最早有效open价格）"""
        if not self.connection:
            return 0.0

        try:
            # 获取日期所在的年月
            date_dt = datetime.strptime(date, '%Y-%m-%d')
            year_month = date_dt.strftime('%Y-%m')

            with self.connection.cursor() as cursor:
                cursor.execute("""
                    SELECT open
                    FROM stock_daily
                    WHERE symbol = %s AND trade_date LIKE %s AND open IS NOT NULL AND open > 0
                    ORDER BY trade_date
                    LIMIT 1
                """, (code, f"{year_month}%"))
                result = cursor.fetchone()
                if result:
                    return float(result['open'])
                else:
                    # 如果整月都无有效价格，返回0
                    logger.warning(f"股票 {code} 在 {year_month} 月无有效开盘价")
                    return 0.0
        except Exception as e:
            logger.error(f"获取替代开盘价失败: code={code}, date={date}, error={e}")
            return 0.0

    def _filter_valid_stocks(self, start_prices: Dict[str, float], end_prices: Dict[str, float]) -> List[str]:
        """过滤有效股票（开盘价有效）"""
        valid_stocks = []
        for code in set(start_prices.keys()).intersection(set(end_prices.keys())):
            start_price = start_prices.get(code, 0)
            end_price = end_prices.get(code, 0)
            if start_price > 0 and end_price > 0:
                valid_stocks.append(code)
            elif start_price <= 0 and end_price > 0:
                # 成交日停牌，持有期结束日复牌，视为无效
                logger.debug(f"股票 {code} 成交日停牌（开盘价={start_price}），从持仓中剔除")
            elif start_price > 0 and end_price <= 0:
                # 持有期内退市，使用退市前最后有效收盘价（这里简化处理）
                logger.debug(f"股票 {code} 持有期内退市（结束开盘价={end_price}），从持仓中剔除")

        return valid_stocks

    @staticmethod
    def _calculate_turnover(prev_holdings: Set[str], curr_holdings: Set[str]) -> float:
        """计算换手率（等权假设下，单边买入侧）"""
        if not prev_holdings and not curr_holdings:
            return 0.0
        if not prev_holdings:
            return 1.0  # 首次建仓，100%换手
        if not curr_holdings:
            return 1.0  # 全部清仓，100%换手

        # 新进入股票比例（买入侧）
        new_stocks = len(curr_holdings - prev_holdings)
        total_stocks = len(curr_holdings)

        # 单边换手率：买入股票数 / 总持仓数
        turnover = new_stocks / total_stocks if total_stocks > 0 else 0.0

        return turnover

    def _get_index_return(self, index_code: str, start_date: str, end_date: str) -> float:
        """获取指数收益率（close to close，与市场通行基准计算口径一致）"""
        if not self.connection:
            return 0.0

        try:
            with self.connection.cursor() as cursor:
                # 获取起始日收盘价
                cursor.execute("""
                    SELECT close
                    FROM stock_daily
                    WHERE symbol = %s AND trade_date = %s
                """, (index_code, start_date))
                start_result = cursor.fetchone()

                # 获取结束日收盘价
                cursor.execute("""
                    SELECT close
                    FROM stock_daily
                    WHERE symbol = %s AND trade_date = %s
                """, (index_code, end_date))
                end_result = cursor.fetchone()

                if start_result and end_result and start_result['close'] and end_result['close']:
                    start_price = float(start_result['close'])
                    end_price = float(end_result['close'])
                    if start_price > 0:
                        return end_price / start_price - 1

                logger.warning(f"指数 {index_code} 收益率计算失败: start={start_date}, end={end_date}")
                return 0.0

        except Exception as e:
            logger.error(f"获取指数收益率失败: code={index_code}, start={start_date}, end={end_date}, error={e}")
            return 0.0

    def _get_next_signal_date(self, signal_date: str) -> Optional[str]:
        """获取下一个信号日（用于基准收益计算）"""
        signal_dates = [s for s, _, _ in self.rebalance_calendar]
        try:
            idx = signal_dates.index(signal_date)
            if idx + 1 < len(signal_dates):
                return signal_dates[idx + 1]
        except ValueError:
            pass
        return None

    def _get_trade_date_from_signal(self, signal_date: str) -> str:
        """从信号日获取成交日"""
        for signal, trade, _ in self.rebalance_calendar:
            if signal == signal_date:
                return trade
        return signal_date  # 找不到时返回信号日本身

    def _get_hold_end_date_from_signal(self, signal_date: str) -> str:
        """从信号日获取持有期结束日"""
        for signal, _, end in self.rebalance_calendar:
            if signal == signal_date:
                return end
        return signal_date  # 找不到时返回信号日本身

    def calculate_performance_metrics(self):
        """计算绩效指标"""
        logger.info("开始计算绩效指标")

        for pool, nav_df in self.nav_data.items():
            if nav_df.empty:
                logger.warning(f"{pool}池无净值数据，跳过绩效计算")
                continue

            # 计算基本指标
            total_months = len(nav_df)
            if total_months == 0:
                continue

            # 收益率序列
            monthly_returns = nav_df['monthly_return'].values
            benchmark_returns = nav_df['benchmark_return'].values
            excess_returns = nav_df['excess_return'].values

            # 月度收益统计和异常检测（用于诊断波动率异常问题）
            logger.info(f"{pool}池月度收益统计: mean={monthly_returns.mean():.4f}, "
                       f"std={monthly_returns.std():.4f}, "
                       f"min={monthly_returns.min():.4f}, "
                       f"max={monthly_returns.max():.4f}")

            # 检测异常月度收益（绝对值超过30%）
            abnormal_count = 0
            for date, ret in zip(nav_df['trade_date'], monthly_returns):
                if abs(ret) > 0.3:
                    logger.warning(f"异常月度收益: {pool}池 {date} = {ret:.4f}")
                    abnormal_count += 1
            if abnormal_count > 0:
                logger.warning(f"{pool}池检测到 {abnormal_count} 个异常月度收益（绝对值>30%）")

            # 总收益率
            total_return = (nav_df['nav'].iloc[-1] - self.INITIAL_NAV) / self.INITIAL_NAV
            benchmark_total_return = (nav_df['benchmark_nav'].iloc[-1] - self.INITIAL_NAV) / self.INITIAL_NAV

            # 年化收益率
            if total_months >= 12:
                annual_return = (1 + total_return) ** (12 / total_months) - 1
                benchmark_annual_return = (1 + benchmark_total_return) ** (12 / total_months) - 1
            else:
                annual_return = total_return * 12 / total_months if total_months > 0 else 0
                benchmark_annual_return = benchmark_total_return * 12 / total_months if total_months > 0 else 0

            # 年化波动率
            annual_vol = np.std(monthly_returns) * np.sqrt(self.ANNUALIZATION_FACTOR) if len(monthly_returns) > 1 else 0

            # 夏普比率
            sharpe = (annual_return - self.RISK_FREE_RATE) / annual_vol if annual_vol > 0 else 0

            # 最大回撤
            nav_series = nav_df['nav'].values
            max_drawdown = 0.0
            peak = nav_series[0]
            for value in nav_series:
                if value > peak:
                    peak = value
                drawdown = (peak - value) / peak
                if drawdown > max_drawdown:
                    max_drawdown = drawdown

            # 卡玛比率
            calmar = annual_return / max_drawdown if max_drawdown > 0 else 0

            # 信息比率
            excess_mean = np.mean(excess_returns) if len(excess_returns) > 0 else 0
            excess_std = np.std(excess_returns) if len(excess_returns) > 1 else 0
            information_ratio = excess_mean / excess_std * np.sqrt(self.ANNUALIZATION_FACTOR) if excess_std > 0 else 0

            # 月度胜率
            win_rate = np.sum(excess_returns > 0) / len(excess_returns) if len(excess_returns) > 0 else 0

            # 平均换手率
            avg_turnover = nav_df['turnover_rate'].mean() if len(nav_df) > 0 else 0

            # 最佳/最差月度收益
            best_month = np.max(monthly_returns) if len(monthly_returns) > 0 else 0
            worst_month = np.min(monthly_returns) if len(monthly_returns) > 0 else 0

            # 正/负收益月数
            positive_months = np.sum(monthly_returns > 0)
            negative_months = np.sum(monthly_returns <= 0)

            # 存储指标
            self.metrics_data[pool] = {
                'start_date': nav_df['trade_date'].iloc[0],
                'end_date': nav_df['trade_date'].iloc[-1],
                'total_months': total_months,
                'annual_return': annual_return,
                'annual_vol': annual_vol,
                'sharpe_ratio': sharpe,
                'max_drawdown': max_drawdown,
                'calmar_ratio': calmar,
                'excess_annual_return': annual_return - benchmark_annual_return,
                'information_ratio': information_ratio,
                'win_rate': win_rate,
                'avg_turnover': avg_turnover,
                'total_return': total_return,
                'benchmark_total_return': benchmark_total_return,
                'best_month': best_month,
                'worst_month': worst_month,
                'positive_months': positive_months,
                'negative_months': negative_months
            }

            logger.info(f"{pool}池绩效计算完成: 年化收益={annual_return:.2%}, 夏普={sharpe:.2f}, 最大回撤={max_drawdown:.2%}")

    def save_results(self):
        """保存回测结果到数据库"""
        if not self.connection:
            logger.error("数据库未连接，无法保存结果")
            return

        try:
            with self.connection.cursor() as cursor:
                # 保存净值时序数据
                for pool, nav_df in self.nav_data.items():
                    records = []
                    for _, row in nav_df.iterrows():
                        records.append((
                            pool,
                            row['trade_date'],
                            float(row['nav']),
                            float(row['benchmark_nav']),
                            float(row['excess_nav']),
                            float(row['monthly_return']) if pd.notna(row['monthly_return']) else 0.0,
                            float(row['benchmark_return']) if pd.notna(row['benchmark_return']) else 0.0,
                            float(row['excess_return']) if pd.notna(row['excess_return']) else 0.0,
                            float(row['turnover_rate']) if pd.notna(row['turnover_rate']) else 0.0,
                            float(row['transaction_cost']) if pd.notna(row['transaction_cost']) else 0.0,
                            int(row['holding_count']) if pd.notna(row['holding_count']) else 0
                        ))

                    if records:
                        sql = """
                            INSERT INTO backtest_nav (
                                pool, trade_date, nav, benchmark_nav, excess_nav,
                                monthly_return, benchmark_return, excess_return,
                                turnover_rate, transaction_cost, holding_count
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                            nav = VALUES(nav),
                            benchmark_nav = VALUES(benchmark_nav),
                            excess_nav = VALUES(excess_nav),
                            monthly_return = VALUES(monthly_return),
                            benchmark_return = VALUES(benchmark_return),
                            excess_return = VALUES(excess_return),
                            turnover_rate = VALUES(turnover_rate),
                            transaction_cost = VALUES(transaction_cost),
                            holding_count = VALUES(holding_count)
                        """
                        cursor.executemany(sql, records)
                        logger.info(f"保存 {len(records)} 条净值记录到 backtest_nav 表 ({pool}池)")

                # 保存绩效指标数据
                for pool, metrics in self.metrics_data.items():
                    sql = """
                        INSERT INTO backtest_metrics (
                            pool, start_date, end_date, total_months,
                            annual_return, annual_vol, sharpe_ratio, max_drawdown, calmar_ratio,
                            excess_annual_return, information_ratio, win_rate, avg_turnover,
                            total_return, benchmark_total_return,
                            best_month, worst_month, positive_months, negative_months
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                        start_date = VALUES(start_date),
                        end_date = VALUES(end_date),
                        total_months = VALUES(total_months),
                        annual_return = VALUES(annual_return),
                        annual_vol = VALUES(annual_vol),
                        sharpe_ratio = VALUES(sharpe_ratio),
                        max_drawdown = VALUES(max_drawdown),
                        calmar_ratio = VALUES(calmar_ratio),
                        excess_annual_return = VALUES(excess_annual_return),
                        information_ratio = VALUES(information_ratio),
                        win_rate = VALUES(win_rate),
                        avg_turnover = VALUES(avg_turnover),
                        total_return = VALUES(total_return),
                        benchmark_total_return = VALUES(benchmark_total_return),
                        best_month = VALUES(best_month),
                        worst_month = VALUES(worst_month),
                        positive_months = VALUES(positive_months),
                        negative_months = VALUES(negative_months)
                    """
                    cursor.execute(sql, (
                        pool,
                        metrics['start_date'],
                        metrics['end_date'],
                        metrics['total_months'],
                        float(metrics['annual_return']),
                        float(metrics['annual_vol']),
                        float(metrics['sharpe_ratio']),
                        float(metrics['max_drawdown']),
                        float(metrics['calmar_ratio']),
                        float(metrics['excess_annual_return']),
                        float(metrics['information_ratio']),
                        float(metrics['win_rate']),
                        float(metrics['avg_turnover']),
                        float(metrics['total_return']),
                        float(metrics['benchmark_total_return']),
                        float(metrics['best_month']),
                        float(metrics['worst_month']),
                        int(metrics['positive_months']),
                        int(metrics['negative_months'])
                    ))
                    logger.info(f"保存绩效指标到 backtest_metrics 表 ({pool}池)")

            self.connection.commit()
            logger.info("回测结果保存完成")

        except Exception as e:
            logger.error(f"保存回测结果失败: {e}")
            if self.connection:
                self.connection.rollback()

    def export_to_csv(self):
        """导出回测结果为CSV文件"""
        if not self.nav_data or not self.metrics_data:
            logger.warning("无回测数据，无法导出CSV")
            return

        try:
            # 导出净值时序数据
            nav_data_frames = {}
            for pool in ['large', 'mid', 'small', 'combined']:
                if pool in self.nav_data and not self.nav_data[pool].empty:
                    df = self.nav_data[pool].copy()
                    df['trade_date'] = pd.to_datetime(df['trade_date'])
                    # 只保留需要的列
                    df = df[['trade_date', 'nav', 'monthly_return', 'benchmark_nav', 'benchmark_return']]
                    df.columns = ['trade_date', f'{pool}_nav', f'{pool}_return', f'{pool}_benchmark_nav', f'{pool}_benchmark_return']
                    nav_data_frames[pool] = df

            # 合并所有池子的数据（以trade_date为键）
            merged_nav = None
            for pool, df in nav_data_frames.items():
                if merged_nav is None:
                    merged_nav = df
                else:
                    merged_nav = pd.merge(merged_nav, df, on='trade_date', how='outer')

            if merged_nav is not None:
                # 按日期排序
                merged_nav = merged_nav.sort_values('trade_date')
                # 填充缺失值
                merged_nav = merged_nav.fillna(0)
                # 保存为CSV
                nav_csv_path = os.path.join(self.output_dir, 'backtest_nav.csv')
                merged_nav.to_csv(nav_csv_path, index=False, encoding='utf-8-sig')
                logger.info(f"净值时序数据已导出: {nav_csv_path}")
            else:
                logger.warning("无净值数据可导出")

            # 导出绩效指标数据
            metrics_rows = []
            for pool in ['large', 'mid', 'small', 'combined']:
                if pool in self.metrics_data:
                    metrics = self.metrics_data[pool]
                    row = {
                        'pool': pool,
                        'start_date': metrics.get('start_date', ''),
                        'end_date': metrics.get('end_date', ''),
                        'total_months': metrics.get('total_months', 0),
                        'annual_return': metrics.get('annual_return', 0),
                        'annual_vol': metrics.get('annual_vol', 0),
                        'sharpe_ratio': metrics.get('sharpe_ratio', 0),
                        'max_drawdown': metrics.get('max_drawdown', 0),
                        'calmar_ratio': metrics.get('calmar_ratio', 0),
                        'excess_annual_return': metrics.get('excess_annual_return', 0),
                        'information_ratio': metrics.get('information_ratio', 0),
                        'win_rate': metrics.get('win_rate', 0),
                        'avg_turnover': metrics.get('avg_turnover', 0),
                        'total_return': metrics.get('total_return', 0),
                        'benchmark_total_return': metrics.get('benchmark_total_return', 0),
                        'best_month': metrics.get('best_month', 0),
                        'worst_month': metrics.get('worst_month', 0),
                        'positive_months': metrics.get('positive_months', 0),
                        'negative_months': metrics.get('negative_months', 0)
                    }
                    metrics_rows.append(row)

            if metrics_rows:
                metrics_df = pd.DataFrame(metrics_rows)
                metrics_csv_path = os.path.join(self.output_dir, 'backtest_metrics.csv')
                metrics_df.to_csv(metrics_csv_path, index=False, encoding='utf-8-sig')
                logger.info(f"绩效指标数据已导出: {metrics_csv_path}")
            else:
                logger.warning("无绩效指标数据可导出")

        except Exception as e:
            logger.error(f"导出CSV文件失败: {e}")

    def generate_visualizations(self):
        """生成可视化图表"""
        if not self.nav_data:
            logger.warning("无净值数据，无法生成可视化图表")
            return

        try:
            # 设置matplotlib样式和字体
            plt.style.use('seaborn-v0_8-darkgrid')
            plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
            plt.rcParams['axes.unicode_minus'] = False

            # 图1：净值曲线图
            plt.figure(figsize=(14, 10))

            # 子图1：净值曲线
            ax1 = plt.subplot(2, 1, 1)

            colors = {'large': 'blue', 'mid': 'green', 'small': 'red', 'combined': 'orange'}
            for pool, nav_df in self.nav_data.items():
                if not nav_df.empty:
                    dates = pd.to_datetime(nav_df['trade_date'])
                    ax1.plot(dates, nav_df['nav'], label=f'{pool.upper()}池',
                            color=colors.get(pool, 'gray'), linewidth=2)

            # 沪深300基准净值（使用large池的基准）
            if 'large' in self.nav_data and not self.nav_data['large'].empty:
                large_df = self.nav_data['large']
                dates = pd.to_datetime(large_df['trade_date'])
                ax1.plot(dates, large_df['benchmark_nav'], label='沪深300',
                        color='black', linestyle='--', linewidth=2)

            # 计算年份范围和最终净值信息
            all_dates = []
            final_navs = {}
            total_returns = {}
            for pool, nav_df in self.nav_data.items():
                if not nav_df.empty:
                    dates = pd.to_datetime(nav_df['trade_date'])
                    all_dates.extend(dates)
                    final_nav = nav_df['nav'].iloc[-1]
                    total_return = (final_nav - self.INITIAL_NAV) / self.INITIAL_NAV
                    final_navs[pool] = final_nav
                    total_returns[pool] = total_return
            # 沪深300基准的最终净值
            if 'large' in self.nav_data and not self.nav_data['large'].empty:
                large_df = self.nav_data['large']
                benchmark_final_nav = large_df['benchmark_nav'].iloc[-1]
                benchmark_total_return = (benchmark_final_nav - self.INITIAL_NAV) / self.INITIAL_NAV
                final_navs['benchmark'] = benchmark_final_nav
                total_returns['benchmark'] = benchmark_total_return

            # 确定年份范围
            if all_dates:
                min_year = min(all_dates).year
                max_year = max(all_dates).year
                year_range = f"{min_year}-{max_year}"
            else:
                year_range = "N/A"

            ax1.set_title(f'量化选股策略回测净值曲线 ({year_range})', fontsize=14, fontweight='bold')
            ax1.set_xlabel('日期')
            ax1.set_ylabel('净值')
            ax1.legend(loc='upper left', fontsize=10)
            ax1.grid(True, alpha=0.3)

            # 在右上角添加净值文本框
            text_lines = []
            for pool in ['large', 'mid', 'small', 'combined']:
                if pool in final_navs:
                    text_lines.append(f"{pool.upper()}: {final_navs[pool]:.2f} ({total_returns[pool]:.2%})")
            if 'benchmark' in final_navs:
                text_lines.append(f"沪深300: {final_navs['benchmark']:.2f} ({total_returns['benchmark']:.2%})")

            if text_lines:
                text_str = '\n'.join(text_lines)
                ax1.text(0.98, 0.98, text_str, transform=ax1.transAxes,
                        fontsize=9, verticalalignment='top', horizontalalignment='right',
                        bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

            # 子图2：月度超额收益柱状图
            ax2 = plt.subplot(2, 1, 2)

            # 使用合并组合的超额收益
            if 'combined' in self.nav_data and not self.nav_data['combined'].empty:
                combined_df = self.nav_data['combined']
                dates = pd.to_datetime(combined_df['trade_date'])
                excess_returns = combined_df['excess_return'] * 100  # 转换为百分比

                # 设置颜色：正收益为绿色，负收益为红色
                colors_bar = ['green' if x >= 0 else 'red' for x in excess_returns]
                ax2.bar(dates, excess_returns, color=colors_bar, alpha=0.7)

                # 添加零线
                ax2.axhline(y=0, color='black', linestyle='--', linewidth=0.5)

                ax2.set_title('月度超额收益（合并组合 vs 沪深300）', fontsize=14, fontweight='bold')
                ax2.set_xlabel('日期')
                ax2.set_ylabel('超额收益率 (%)')
                ax2.grid(True, alpha=0.3)

                # 添加统计信息文本框
                if len(excess_returns) > 0:
                    win_rate = np.sum(excess_returns > 0) / len(excess_returns) * 100  # 胜率百分比
                    max_excess = np.max(excess_returns)
                    min_excess = np.min(excess_returns)
                    avg_excess = np.mean(excess_returns)

                    stats_text = f'胜率: {win_rate:.1f}%\n最大: {max_excess:.2f}%\n最小: {min_excess:.2f}%\n平均: {avg_excess:.2f}%'

                    ax2.text(0.02, 0.98, stats_text, transform=ax2.transAxes,
                            fontsize=9, verticalalignment='top', horizontalalignment='left',
                            bbox=dict(boxstyle='round', facecolor='lightyellow', alpha=0.8))

            plt.tight_layout()
            nav_chart_path = os.path.join(self.output_dir, 'backtest_nav.png')
            plt.savefig(nav_chart_path, dpi=300, bbox_inches='tight')
            plt.close()
            logger.info(f"净值曲线图已保存: {nav_chart_path}")

            # 图2：分年度收益对比图（双Y轴）
            if 'combined' in self.nav_data and not self.nav_data['combined'].empty:
                plt.figure(figsize=(16, 10))

                # 计算每个池子每年的策略收益、基准收益和超额收益
                annual_data = {}
                years_set = set()

                for pool in ['large', 'mid', 'small', 'combined']:
                    if pool in self.nav_data and not self.nav_data[pool].empty:
                        df = self.nav_data[pool].copy()
                        df['trade_date'] = pd.to_datetime(df['trade_date'])
                        df['year'] = df['trade_date'].dt.year

                        # 按年分组计算
                        annual_stats = {}
                        for year, group in df.groupby('year'):
                            if len(group) > 1:
                                # 策略年度收益
                                strategy_return = (group['nav'].iloc[-1] / group['nav'].iloc[0] - 1) * 100  # 百分比
                                # 基准年度收益
                                benchmark_return = (group['benchmark_nav'].iloc[-1] / group['benchmark_nav'].iloc[0] - 1) * 100
                                # 超额收益
                                excess_return = strategy_return - benchmark_return
                            else:
                                # 只有一个月数据，直接使用该月收益
                                strategy_return = group['monthly_return'].iloc[0] * 100
                                benchmark_return = group['benchmark_return'].iloc[0] * 100
                                excess_return = group['excess_return'].iloc[0] * 100

                            annual_stats[year] = {
                                'strategy': strategy_return,
                                'benchmark': benchmark_return,
                                'excess': excess_return
                            }
                            years_set.add(year)

                        annual_data[pool] = annual_stats

                years = sorted(years_set)
                if not years:
                    logger.warning("无年度数据，跳过年度图表生成")
                    return

                x = np.arange(len(years))
                width = 0.1  # 每组柱子的宽度

                # 左Y轴：绝对收益率柱状图
                ax1 = plt.gca()
                ax1.set_xlabel('年份')
                ax1.set_ylabel('绝对收益率 (%)', color='black')
                ax1.tick_params(axis='y', labelcolor='black')

                # 池子颜色配置
                pool_colors = {
                    'large': {'strategy': 'blue', 'benchmark': 'lightblue'},
                    'mid': {'strategy': 'green', 'benchmark': 'lightgreen'},
                    'small': {'strategy': 'red', 'benchmark': 'lightcoral'},
                    'combined': {'strategy': 'orange', 'benchmark': 'gold'}
                }

                # 绘制柱状图
                bar_positions = []
                bar_labels = []

                # 每个池子有策略和基准两个柱子
                pools = ['large', 'mid', 'small', 'combined']
                for pool_idx, pool in enumerate(pools):
                    if pool in annual_data:
                        # 策略柱子
                        strategy_values = [annual_data[pool].get(year, {}).get('strategy', 0) for year in years]
                        offset = (pool_idx * 2 - 3) * width  # 策略柱子位置
                        bars1 = ax1.bar(x + offset, strategy_values, width,
                                       color=pool_colors[pool]['strategy'],
                                       label=f'{pool.upper()}策略' if pool_idx == 0 else "")
                        bar_positions.append(offset)
                        bar_labels.append(f'{pool.upper()}策略')

                        # 基准柱子
                        benchmark_values = [annual_data[pool].get(year, {}).get('benchmark', 0) for year in years]
                        offset = (pool_idx * 2 - 2) * width  # 基准柱子位置
                        bars2 = ax1.bar(x + offset, benchmark_values, width,
                                       color=pool_colors[pool]['benchmark'],
                                       label=f'{pool.upper()}基准' if pool_idx == 0 else "")
                        bar_positions.append(offset)
                        bar_labels.append(f'{pool.upper()}基准')

                # 右Y轴：超额收益折线图
                ax2 = ax1.twinx()
                ax2.set_ylabel('超额收益 (%)', color='purple')
                ax2.tick_params(axis='y', labelcolor='purple')

                # 绘制超额收益折线（使用合并组合的超额收益）
                if 'combined' in annual_data:
                    excess_values = [annual_data['combined'].get(year, {}).get('excess', 0) for year in years]
                    line = ax2.plot(x, excess_values, 'o-', color='purple', linewidth=2, markersize=8,
                                   label='超额收益 (合并组合)')

                # 设置X轴刻度
                ax1.set_xticks(x)
                ax1.set_xticklabels(years)

                # 添加标题
                min_year = min(years)
                max_year = max(years)
                ax1.set_title(f'分年度收益对比 ({min_year}-{max_year})', fontsize=16, fontweight='bold', pad=20)

                # 添加图例
                handles1, labels1 = ax1.get_legend_handles_labels()
                handles2, labels2 = ax2.get_legend_handles_labels()
                ax1.legend(handles1 + handles2, labels1 + labels2, loc='upper left', fontsize=10, ncol=2)

                # 添加零线
                ax1.axhline(y=0, color='black', linestyle='--', linewidth=0.5)
                ax2.axhline(y=0, color='purple', linestyle='--', linewidth=0.5, alpha=0.5)

                # 添加数据标签（柱子顶部显示百分比）
                for bars in ax1.containers:
                    for bar in bars:
                        height = bar.get_height()
                        if abs(height) > 0.1:  # 只显示有意义的数值
                            va = 'bottom' if height >= 0 else 'top'
                            ax1.text(bar.get_x() + bar.get_width() / 2, height,
                                    f'{height:.1f}%', ha='center', va=va, fontsize=7)

                # 添加网格
                ax1.grid(True, alpha=0.3, axis='y')

                # 添加年均收益汇总文本
                summary_lines = []
                for pool in ['large', 'mid', 'small', 'combined']:
                    if pool in annual_data and years:
                        # 计算策略年均收益（各年平均值）
                        strategy_annual_avg = np.mean([annual_data[pool].get(year, {}).get('strategy', 0) for year in years])
                        # 计算基准年均收益
                        benchmark_annual_avg = np.mean([annual_data[pool].get(year, {}).get('benchmark', 0) for year in years])
                        # 计算年均超额收益
                        excess_annual_avg = np.mean([annual_data[pool].get(year, {}).get('excess', 0) for year in years])

                        summary_lines.append(f"{pool.upper()}: 策略{strategy_annual_avg:+.1f}%, 基准{benchmark_annual_avg:+.1f}%, 超额{excess_annual_avg:+.1f}%")

                if summary_lines:
                    summary_text = '年均收益汇总:\n' + '\n'.join(summary_lines)
                    plt.figtext(0.02, 0.02, summary_text, fontsize=9,
                               verticalalignment='bottom', horizontalalignment='left',
                               bbox=dict(boxstyle='round', facecolor='lightgray', alpha=0.8))

                plt.tight_layout()
                annual_chart_path = os.path.join(self.output_dir, 'backtest_annual.png')
                plt.savefig(annual_chart_path, dpi=300, bbox_inches='tight')
                plt.close()
                logger.info(f"年度收益对比图已保存: {annual_chart_path}")

        except Exception as e:
            logger.error(f"生成可视化图表失败: {e}")

    def generate_interactive_charts(self):
        """生成交互式图表（Plotly）"""
        if not PLOTLY_AVAILABLE:
            logger.warning("Plotly库未安装，跳过交互式图表生成。请安装: pip install plotly")
            return

        if not self.nav_data:
            logger.warning("无净值数据，无法生成交互式图表")
            return

        try:
            # 新增综合交互式净值图（最重要的主图）
            self._generate_interactive_nav_chart()

            # 为每个池子生成单独图表
            for pool in ['large', 'mid', 'small', 'combined']:
                self._generate_pool_interactive_chart(pool)

            # 生成综合交互式净值曲线图（所有池子+基准）
            self._generate_interactive_nav_chart()

        except Exception as e:
            logger.error(f"生成交互式图表失败: {e}")

    def _generate_pool_interactive_chart(self, pool: str):
        """为单个池子生成交互式净值曲线图"""
        if pool not in self.nav_data or self.nav_data[pool].empty:
            return

        nav_df = self.nav_data[pool]

        # 准备数据
        dates = pd.to_datetime(nav_df['trade_date'])

        # 获取基准指数代码和名称
        benchmark_code = self.BENCHMARK_CODES.get(pool, 'sh.000300')
        benchmark_name = self._get_benchmark_name(benchmark_code)

        # 获取绩效指标
        metrics = self.metrics_data.get(pool, {})

        # 创建净值曲线图
        fig = go.Figure()

        # 策略净值曲线
        fig.add_trace(go.Scatter(
            x=dates,
            y=nav_df['nav'],
            mode='lines',
            name=f'{pool.upper()}池策略净值',
            line=dict(width=2, color='blue'),
            hovertemplate=(
                '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                '<b>策略净值</b>: %{y:.3f}<br>' +
                '<b>基准净值</b>: %{customdata[0]:.3f}<br>' +
                '<b>超额净值</b>: %{customdata[1]:.3f}<br>' +
                '<b>超额收益</b>: %{customdata[2]:.3%}<extra></extra>'
            ),
            customdata=np.column_stack((
                nav_df['benchmark_nav'],
                nav_df['excess_nav'],
                nav_df['excess_return']
            ))
        ))

        # 基准净值曲线
        fig.add_trace(go.Scatter(
            x=dates,
            y=nav_df['benchmark_nav'],
            mode='lines',
            name=f'{benchmark_name}基准净值',
            line=dict(width=2, color='red', dash='dash'),
            hovertemplate=(
                '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                '<b>基准净值</b>: %{y:.3f}<br>' +
                '<extra></extra>'
            )
        ))

        # 设置图表标题和布局
        title = f"{pool.upper()}池 动态多因子组合回测净值曲线 vs {benchmark_name}"

        # 绩效指标文本
        metrics_text = self._format_metrics_text(metrics, pool)

        fig.update_layout(
            title=dict(
                text=title,
                font=dict(size=20, family="Arial, sans-serif"),
                x=0.5,
                xanchor='center'
            ),
            xaxis_title="日期",
            yaxis_title="累计净值",
            hovermode='x unified',
            legend=dict(
                yanchor="top",
                y=0.99,
                xanchor="left",
                x=0.01,
                bgcolor='rgba(255, 255, 255, 0.8)'
            ),
            annotations=[
                dict(
                    x=0.02,
                    y=0.98,
                    xref="paper",
                    yref="paper",
                    text=metrics_text,
                    showarrow=False,
                    align="left",
                    bgcolor="rgba(255, 255, 255, 0.8)",
                    bordercolor="black",
                    borderwidth=1,
                    font=dict(size=10, family="Courier New, monospace")
                )
            ],
            template="plotly_white",
            height=600
        )

        # 保存HTML文件
        html_path = os.path.join(self.output_dir, f'backtest_nav_{pool}.html')
        fig.write_html(html_path, include_plotlyjs='cdn')
        logger.info(f"交互式净值曲线图已保存: {html_path}")

        # 生成超额收益图
        self._generate_excess_return_chart(pool, nav_df, benchmark_name)

    def _get_benchmark_name(self, benchmark_code: str) -> str:
        """获取基准指数名称"""
        name_map = {
            'sh.000300': '沪深300',
            'sz.399905': '中证500',
            'sh.000852': '中证1000'
        }
        return name_map.get(benchmark_code, benchmark_code)

    def _format_metrics_text(self, metrics: Dict[str, Any], pool: str) -> str:
        """格式化绩效指标文本"""
        if not metrics:
            return f"{pool.upper()}池: 无绩效数据"

        # 获取基准指数代码和名称
        benchmark_code = self.BENCHMARK_CODES.get(pool, 'sh.000300')
        benchmark_name = self._get_benchmark_name(benchmark_code)

        text_lines = [
            f"<b>{pool.upper()}池 绩效指标</b>",
            f"基准指数: {benchmark_name} ({benchmark_code})",
            f"回测区间: {metrics.get('start_date', 'N/A')} 至 {metrics.get('end_date', 'N/A')}",
            f"总月数: {metrics.get('total_months', 0)} 个月",
            "",
            f"年化收益率: {metrics.get('annual_return', 0):.2%}",
            f"{benchmark_name}年化: {self._calculate_benchmark_annual_return(metrics):.2%}",
            f"年化超额收益: {metrics.get('excess_annual_return', 0):.2%}",
            f"年化波动率: {metrics.get('annual_vol', 0):.2%}",
            f"夏普比率: {metrics.get('sharpe_ratio', 0):.2f}",
            f"最大回撤: {metrics.get('max_drawdown', 0):.2%}",
            f"卡玛比率: {metrics.get('calmar_ratio', 0):.2f}",
            f"信息比率: {metrics.get('information_ratio', 0):.2f}",
            f"月度胜率: {metrics.get('win_rate', 0):.1%}",
            f"平均换手率: {metrics.get('avg_turnover', 0):.1%}"
        ]

        return "<br>".join(text_lines)

    def _calculate_benchmark_annual_return(self, metrics: Dict[str, Any]) -> float:
        """计算基准年化收益率"""
        total_return = metrics.get('benchmark_total_return', 0)
        total_months = metrics.get('total_months', 1)

        if total_months >= 12:
            benchmark_annual = (1 + total_return) ** (12 / total_months) - 1
        else:
            benchmark_annual = total_return * 12 / total_months if total_months > 0 else 0

        return benchmark_annual

    def _generate_excess_return_chart(self, pool: str, nav_df: pd.DataFrame, benchmark_name: str):
        """生成超额收益图"""
        try:
            dates = pd.to_datetime(nav_df['trade_date'])
            excess_returns = nav_df['excess_return'] * 100  # 转换为百分比

            # 创建超额收益柱状图
            fig = go.Figure()

            # 根据正负收益设置颜色
            colors = ['green' if x >= 0 else 'red' for x in excess_returns]

            fig.add_trace(go.Bar(
                x=dates,
                y=excess_returns,
                name='月度超额收益',
                marker_color=colors,
                hovertemplate=(
                    '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                    '<b>超额收益</b>: %{y:.3f}%<br>' +
                    '<b>策略收益</b>: %{customdata[0]:.3%}<br>' +
                    '<b>基准收益</b>: %{customdata[1]:.3%}<extra></extra>'
                ),
                customdata=np.column_stack((
                    nav_df['monthly_return'],
                    nav_df['benchmark_return']
                ))
            ))

            # 添加零线
            fig.add_hline(y=0, line_width=1, line_dash="solid", line_color="black")

            # 计算平均超额收益
            avg_excess = excess_returns.mean()

            # 设置图表布局
            title = f"{pool.upper()}池 月度超额收益 vs {benchmark_name}"

            fig.update_layout(
                title=dict(
                    text=title,
                    font=dict(size=18, family="Arial, sans-serif"),
                    x=0.5,
                    xanchor='center'
                ),
                xaxis_title="日期",
                yaxis_title="超额收益 (%)",
                hovermode='x unified',
                showlegend=False,
                annotations=[
                    dict(
                        x=0.02,
                        y=0.98,
                        xref="paper",
                        yref="paper",
                        text=f"平均超额收益: {avg_excess:.3f}%",
                        showarrow=False,
                        align="left",
                        bgcolor="rgba(255, 255, 255, 0.8)",
                        bordercolor="black",
                        borderwidth=1,
                        font=dict(size=12, family="Arial, sans-serif")
                    )
                ],
                template="plotly_white",
                height=500
            )

            # 保存HTML文件
            html_path = os.path.join(self.output_dir, f'backtest_excess_{pool}.html')
            fig.write_html(html_path, include_plotlyjs='cdn')
            logger.info(f"交互式超额收益图已保存: {html_path}")

        except Exception as e:
            logger.error(f"生成超额收益图失败 ({pool}): {e}")

    def _generate_interactive_nav_chart(self):
        """生成综合交互式净值曲线图（所有池子+基准）"""
        if not PLOTLY_AVAILABLE:
            return

        # 检查必要数据
        required_pools = ['large', 'mid', 'small', 'combined']
        for pool in required_pools:
            if pool not in self.nav_data or self.nav_data[pool].empty:
                logger.warning(f"缺少{pool}池数据，无法生成综合净值曲线图")
                return

        try:
            # 准备数据：使用合并组合的日期作为基准日期轴
            combined_df = self.nav_data['combined'].copy()
            combined_df['trade_date'] = pd.to_datetime(combined_df['trade_date'])

            # 创建主图（净值曲线）
            fig = sp.make_subplots(
                rows=2, cols=1,
                shared_xaxes=True,
                vertical_spacing=0.1,
                row_heights=[0.7, 0.3],
                subplot_titles=('净值曲线', '月度超额收益')
            )

            # 颜色配置
            colors = {
                'large': 'blue',
                'mid': 'green',
                'small': 'red',
                'combined': 'orange',
                'benchmark': 'black'
            }

            # 添加各池子净值曲线
            for pool in ['large', 'mid', 'small', 'combined']:
                df = self.nav_data[pool].copy()
                df['trade_date'] = pd.to_datetime(df['trade_date'])

                # 计算当日收益率（相对于前一日）
                df['daily_return'] = df['nav'].pct_change()
                df['daily_return'] = df['daily_return'].fillna(0)

                # 计算累计收益率（从起始净值）
                df['cumulative_return'] = (df['nav'] - self.INITIAL_NAV) / self.INITIAL_NAV

                # 计算相对基准超额（使用该池子自己的基准）
                df['vs_benchmark'] = df['nav'] - df['benchmark_nav']

                # 添加净值曲线
                fig.add_trace(
                    go.Scatter(
                        x=df['trade_date'],
                        y=df['nav'],
                        mode='lines',
                        name=f'{pool.upper()}池',
                        line=dict(width=2, color=colors[pool]),
                        hovertemplate=(
                            '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                            '<b>策略净值</b>: %{y:.3f}<br>' +
                            '<b>当日收益率</b>: %{customdata[0]:.3%}<br>' +
                            '<b>累计收益率</b>: %{customdata[1]:.3%}<br>' +
                            '<b>相对基准超额</b>: %{customdata[2]:.3f}<extra></extra>'
                        ),
                        customdata=np.column_stack((
                            df['daily_return'],
                            df['cumulative_return'],
                            df['vs_benchmark']
                        ))
                    ),
                    row=1, col=1
                )

            # 添加沪深300基准净值曲线（使用large池的基准）
            large_df = self.nav_data['large'].copy()
            large_df['trade_date'] = pd.to_datetime(large_df['trade_date'])
            fig.add_trace(
                go.Scatter(
                    x=large_df['trade_date'],
                    y=large_df['benchmark_nav'],
                    mode='lines',
                    name='沪深300',
                    line=dict(width=2, color=colors['benchmark'], dash='dash'),
                    hovertemplate=(
                        '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                        '<b>基准净值</b>: %{y:.3f}<br>' +
                        '<extra></extra>'
                    )
                ),
                row=1, col=1
            )

            # 添加月度超额收益柱状图（合并组合）
            combined_df['excess_pct'] = combined_df['excess_return'] * 100  # 转换为百分比
            colors_bar = ['green' if x >= 0 else 'red' for x in combined_df['excess_pct']]

            fig.add_trace(
                go.Bar(
                    x=combined_df['trade_date'],
                    y=combined_df['excess_pct'],
                    name='月度超额收益',
                    marker_color=colors_bar,
                    hovertemplate=(
                        '<b>日期</b>: %{x|%Y-%m-%d}<br>' +
                        '<b>超额收益</b>: %{y:.3f}%<br>' +
                        '<b>策略收益</b>: %{customdata[0]:.3%}<br>' +
                        '<b>基准收益</b>: %{customdata[1]:.3%}<extra></extra>'
                    ),
                    customdata=np.column_stack((
                        combined_df['monthly_return'],
                        combined_df['benchmark_return']
                    ))
                ),
                row=2, col=1
            )

            # 添加零线
            fig.add_hline(y=0, line_dash="solid", line_color="black", row=2, col=1)

            # 更新布局
            min_date = combined_df['trade_date'].min()
            max_date = combined_df['trade_date'].max()
            year_range = f"{min_date.year}-{max_date.year}"

            # 获取绩效指标
            combined_metrics = self.metrics_data.get('combined', {})
            if combined_metrics:
                metrics_text = (
                    f"年化收益: {combined_metrics.get('annual_return', 0):.2%}\n"
                    f"夏普比率: {combined_metrics.get('sharpe_ratio', 0):.2f}\n"
                    f"最大回撤: {combined_metrics.get('max_drawdown', 0):.2%}\n"
                    f"信息比率: {combined_metrics.get('information_ratio', 0):.2f}"
                )
            else:
                metrics_text = "无绩效数据"

            fig.update_layout(
                title=dict(
                    text=f"量化选股策略回测净值曲线 ({year_range})",
                    font=dict(size=24, family="Arial, sans-serif"),
                    x=0.5,
                    xanchor='center'
                ),
                hovermode='x unified',
                legend=dict(
                    yanchor="top",
                    y=0.99,
                    xanchor="left",
                    x=0.01,
                    bgcolor='rgba(255, 255, 255, 0.8)',
                    font=dict(size=12)
                ),
                annotations=[
                    dict(
                        x=0.02,
                        y=0.98,
                        xref="paper",
                        yref="paper",
                        text=metrics_text,
                        showarrow=False,
                        align="left",
                        bgcolor="rgba(255, 255, 255, 0.8)",
                        bordercolor="black",
                        borderwidth=1,
                        font=dict(size=11, family="Courier New, monospace")
                    )
                ],
                template="plotly_white",
                height=800,
                showlegend=True
            )

            # 更新X轴（添加rangeslider）
            fig.update_xaxes(
                title_text="日期",
                rangeslider=dict(visible=True),
                row=2, col=1
            )
            fig.update_xaxes(
                title_text="",
                row=1, col=1
            )

            # 更新Y轴标签
            fig.update_yaxes(title_text="净值", row=1, col=1)
            fig.update_yaxes(title_text="超额收益率 (%)", row=2, col=1)

            # 添加按钮组：显示全部/仅策略/仅基准/仅合并组合
            fig.update_layout(
                updatemenus=[
                    dict(
                        type="buttons",
                        direction="right",
                        x=0.99,
                        xanchor="right",
                        y=1.15,
                        yanchor="top",
                        buttons=[
                            dict(
                                label="显示全部",
                                method="update",
                                args=[{"visible": [True] * len(fig.data)}]
                            ),
                            dict(
                                label="仅策略",
                                method="update",
                                args=[{"visible": [True, True, True, True, False, False]}]
                            ),
                            dict(
                                label="仅基准",
                                method="update",
                                args=[{"visible": [False, False, False, False, True, False]}]
                            ),
                            dict(
                                label="仅合并组合",
                                method="update",
                                args=[{"visible": [False, False, False, True, False, True]}]
                            )
                        ]
                    )
                ]
            )

            # 保存HTML文件
            html_path = os.path.join(self.output_dir, 'backtest_nav_interactive.html')
            fig.write_html(html_path, include_plotlyjs='cdn')
            logger.info(f"综合交互式净值曲线图已保存: {html_path}")

        except Exception as e:
            logger.error(f"生成综合交互式净值曲线图失败: {e}")

    def print_summary(self):
        """打印回测汇总报告"""
        if not self.metrics_data:
            logger.warning("无绩效数据，无法打印汇总报告")
            return

        print("\n" + "="*80)
        print("回测结果汇总")
        print("="*80)

        # 打印基准指数使用情况
        print("\n基准指数配置:")
        for pool in ['large', 'mid', 'small']:
            code = self.BENCHMARK_CODES.get(pool, 'sh.000300')
            available = self.benchmark_availability.get(pool, False)
            print(f"  {pool.upper()}池: {code} ({'可用' if available else '不可用，使用沪深300'})")

        # 打印绩效指标表格
        print("\n绩效指标汇总:")
        print("-"*80)
        print(f"{'指标':<20} {'LARGE':<10} {'MID':<10} {'SMALL':<10} {'合并':<10}")
        print("-"*80)

        # 定义要显示的指标
        metrics_to_show = [
            ('年化收益率', 'annual_return', '{:.2%}'),
            ('基准年化', 'benchmark_annual_return', '{:.2%}'),
            ('超额年化', 'excess_annual_return', '{:.2%}'),
            ('年化波动率', 'annual_vol', '{:.2%}'),
            ('夏普比率', 'sharpe_ratio', '{:.2f}'),
            ('最大回撤', 'max_drawdown', '{:.2%}'),
            ('卡玛比率', 'calmar_ratio', '{:.2f}'),
            ('信息比率', 'information_ratio', '{:.2f}'),
            ('月度胜率', 'win_rate', '{:.1%}'),
            ('平均换手率', 'avg_turnover', '{:.1%}')
        ]

        # 先计算基准年化收益率（需要从large池获取）
        benchmark_annual_returns = {}
        for pool in ['large', 'mid', 'small', 'combined']:
            if pool in self.metrics_data:
                metrics = self.metrics_data[pool]
                total_return = metrics.get('benchmark_total_return', 0)
                total_months = metrics.get('total_months', 1)
                if total_months >= 12:
                    benchmark_annual = (1 + total_return) ** (12 / total_months) - 1
                else:
                    benchmark_annual = total_return * 12 / total_months if total_months > 0 else 0
                benchmark_annual_returns[pool] = benchmark_annual

        for label, key, fmt in metrics_to_show:
            row = [label]
            for pool in ['large', 'mid', 'small', 'combined']:
                if pool in self.metrics_data:
                    if key == 'benchmark_annual_return':
                        value = benchmark_annual_returns.get(pool, 0)
                    else:
                        value = self.metrics_data[pool].get(key, 0)
                    row.append(fmt.format(value))
                else:
                    row.append('N/A')
            print(f"{row[0]:<20} {row[1]:<10} {row[2]:<10} {row[3]:<10} {row[4]:<10}")

        print("-"*80)

        # 打印分年度明细
        if 'combined' in self.nav_data and not self.nav_data['combined'].empty:
            print("\n分年度明细 (合并组合):")
            print("-"*80)
            print(f"{'年份':<8} {'策略收益':<10} {'基准收益':<10} {'超额收益':<10} {'最大回撤':<10} {'月度胜率':<10}")
            print("-"*80)

            combined_df = self.nav_data['combined']
            combined_df['trade_date'] = pd.to_datetime(combined_df['trade_date'])
            combined_df['year'] = combined_df['trade_date'].dt.year

            for year, group in combined_df.groupby('year'):
                if len(group) > 0:
                    # 年度策略收益
                    year_return = (group['nav'].iloc[-1] / group['nav'].iloc[0] - 1) if len(group) > 1 else 0

                    # 年度基准收益
                    year_bench_return = (group['benchmark_nav'].iloc[-1] / group['benchmark_nav'].iloc[0] - 1) if len(group) > 1 else 0

                    # 年度超额收益
                    year_excess = year_return - year_bench_return

                    # 年度最大回撤
                    year_nav = group['nav'].values
                    year_max_dd = 0.0
                    peak = year_nav[0]
                    for value in year_nav:
                        if value > peak:
                            peak = value
                        drawdown = (peak - value) / peak
                        if drawdown > year_max_dd:
                            year_max_dd = drawdown

                    # 年度月度胜率
                    year_win_rate = np.sum(group['excess_return'] > 0) / len(group) if len(group) > 0 else 0

                    print(f"{year:<8} {year_return:>9.2%} {year_bench_return:>9.2%} "
                          f"{year_excess:>9.2%} {year_max_dd:>9.2%} {year_win_rate:>9.1%}")

            print("-"*80)

        print(f"\n回测区间: {self.metrics_data.get('large', {}).get('start_date', 'N/A')} 至 "
              f"{self.metrics_data.get('large', {}).get('end_date', 'N/A')}")
        print(f"总月数: {self.metrics_data.get('large', {}).get('total_months', 0)} 个月")
        print("="*80)

    def run_all(self, pools: List[str] = None) -> bool:
        """
        运行完整回测流程

        Args:
            pools: 要回测的池子列表，如为None则回测所有池子

        Returns:
            成功返回True，失败返回False
        """
        if pools is None:
            pools = ['large', 'mid', 'small']

        logger.info(f"开始完整回测流程，池子: {pools}")

        # 1. 构建调仓日历
        calendar = self.build_rebalance_calendar()
        if not calendar:
            logger.error("构建调仓日历失败")
            return False

        # 2. 运行各池子回测
        success_pools = []
        for pool in pools:
            if self.run_pool_backtest(pool):
                success_pools.append(pool)

        if not success_pools:
            logger.error("所有池子回测失败")
            return False

        # 3. 运行合并组合回测（如果至少有两个池子成功）
        if len(success_pools) >= 2:
            self.run_combined_backtest()
            success_pools.append('combined')

        # 4. 计算绩效指标
        self.calculate_performance_metrics()

        # 5. 保存结果到数据库
        self.save_results()

        # 6. 导出CSV文件
        self.export_to_csv()

        # 7. 生成可视化图表
        self.generate_visualizations()

        # 8. 生成交互式图表（Plotly）
        self.generate_interactive_charts()

        # 9. 打印汇总报告
        self.print_summary()

        logger.info(f"回测完成，成功池子: {success_pools}")
        return True


def main():
    """主函数：CLI接口"""
    parser = argparse.ArgumentParser(description='选股策略回测框架')
    parser.add_argument('--pool', choices=['large', 'mid', 'small', 'all', 'combined'],
                       default='all', help='回测池子 (默认: all)')
    parser.add_argument('--start', type=str, help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', type=str, help='结束日期 YYYY-MM-DD')
    parser.add_argument('--force-recalc', action='store_true',
                       help='强制重新计算（忽略已有结果）')
    parser.add_argument('--verbose', '-v', action='store_true',
                       help='详细输出模式')

    args = parser.parse_args()

    # 设置日志级别
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # 初始化回测框架
    backtest = Backtest(start_date=args.start, end_date=args.end)

    # 确定要回测的池子
    if args.pool == 'all':
        pools = ['large', 'mid', 'small']
    elif args.pool == 'combined':
        pools = ['large', 'mid', 'small']  # 需要先回测三个池子才能合并
    else:
        pools = [args.pool]

    # 运行回测
    success = backtest.run_all(pools)

    if not success:
        logger.error("回测失败")
        sys.exit(1)


if __name__ == '__main__':
    main()