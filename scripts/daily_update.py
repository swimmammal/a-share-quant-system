#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
每日更新脚本 - 完整的链条式数据管道（支持增量更新）

功能（4步链条式数据管道）：
Step1: 检查并更新行情数据（stock_daily）- 增量逻辑，已有数据则跳过
Step2: 检查并更新市值数据（stock_market_cap）- 增量逻辑，已有足够数据则跳过
Step3: 检查并计算20个特定因子（factor_values）- 增量逻辑，已有足够数据则跳过
Step4: 检查并更新分池+RankIC（stock_pool + factor_rankic）- 仅月末交易日执行

核心设计：
- 增量更新：每一步检查数据是否存在，已有则跳过（避免重复计算）
- 容错机制：某一步失败可继续或跳过后续步骤（Step2失败不影响Step3）
- 日期范围支持：支持 --start/--end 参数进行历史数据回填
- 执行报告：详细报告带emoji指示器（✅成功, ⏭️跳过, ❌失败, ⚠️警告）

使用方式：
单日模式：
python scripts/daily_update.py                   # 更新今天的数据
python scripts/daily_update.py --date 2026-03-27  # 更新指定日期

范围模式（历史回填）：
python scripts/daily_update.py --start 2024-01-01 --end 2024-12-31

Windows 任务计划程序设置：
- 程序：python
- 参数：E:\vice_work\4-stock-analyzer\scripts\daily_update.py
- 起始位置：E:\vice_work\4-stock-analyzer
- 触发器：每天 15:30（收盘后，建议比原17:00提前）
"""

import baostock as bs
import akshare as ak
import pymysql
import pandas as pd
import os
import sys
import time
import argparse
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 日志配置
LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, 'daily_update.log')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# 要计算的因子列表（排除 turnover_1m 和 inst_holding）
FACTORS_TO_CALC = [
    'size', 'beta_21d', 'momentum_1m', 'momentum_6m',
    'reversal_5d', 'volatility_1m', 'volatility_3m', 'turnover_3m',
    'value_ep', 'value_bp', 'value_sp',
    'growth_revenue', 'growth_netprofit',
    'roe', 'gross_margin', 'cashflow_quality',
    'leverage', 'midcap', 'ltreversal', 'earningvar'
]


class DailyUpdateScript:
    """每日更新脚本主类"""

    def __init__(self):
        self.target_date = None
        self.conn = None
        self.baostock_logged_in = False

    def connect_db(self):
        """连接数据库"""
        try:
            self.conn = pymysql.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            logger.info(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            return False

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")

    def login_baostock(self):
        """登录 baostock"""
        try:
            lg = bs.login()
            if lg.error_code != '0':
                logger.error(f"baostock登录失败: {lg.error_msg}")
                return False

            self.baostock_logged_in = True
            logger.info("baostock登录成功")
            return True
        except Exception as e:
            logger.error(f"baostock登录异常: {e}")
            return False

    def logout_baostock(self):
        """登出 baostock"""
        if self.baostock_logged_in:
            try:
                bs.logout()
                logger.info("baostock登出成功")
            except Exception as e:
                logger.error(f"baostock登出异常: {e}")
            self.baostock_logged_in = False

    def check_trading_day(self, date_str):
        """
        检查指定日期是否为交易日

        Parameters:
        -----------
        date_str : str
            日期字符串，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否为交易日
        """
        try:
            if not self.baostock_logged_in:
                if not self.login_baostock():
                    return False

            rs = bs.query_trade_dates(start_date=date_str, end_date=date_str)
            if rs.error_code != '0':
                logger.error(f"查询交易日历失败: {rs.error_msg}")
                return False

            rs.next()
            row = rs.get_row_data()
            is_trading_day = int(row[1])

            return is_trading_day == 1
        except Exception as e:
            logger.error(f"检查交易日失败: {e}")
            return False

    def get_latest_trade_date(self):
        """获取stock_daily表中最新的交易日期"""
        try:
            if not self.conn:
                if not self.connect_db():
                    return None

            with self.conn.cursor() as cursor:
                cursor.execute("SELECT MAX(trade_date) as last_date FROM stock_daily")
                result = cursor.fetchone()
                return result['last_date'] if result else None
        except Exception as e:
            logger.error(f"获取最新交易日期失败: {e}")
            return None

    def should_update_stock_daily(self, target_date):
        """
        判断是否需要更新stock_daily数据

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否需要更新
        """
        try:
            latest_date = self.get_latest_trade_date()
            if not latest_date:
                logger.info("stock_daily表为空，需要更新")
                return True

            # 如果目标日期大于最新日期，需要更新
            target_dt = datetime.strptime(target_date, '%Y-%m-%d').date()
            # 尝试获取日期部分（支持datetime, date, pandas Timestamp等）
            if hasattr(latest_date, 'date'):
                latest_dt = latest_date.date()
            else:
                # 如果不是日期对象，尝试解析字符串
                latest_dt = datetime.strptime(str(latest_date), '%Y-%m-%d').date()

            if target_dt > latest_dt:
                logger.info(f"目标日期 {target_date} 晚于最新日期 {latest_date}，需要更新")
                return True
            else:
                logger.info(f"目标日期 {target_date} 已存在于数据库中，跳过更新")
                return False
        except Exception as e:
            import traceback
            logger.error(f"判断是否需要更新失败: {e}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            return True  # 出错时默认更新

    def check_stock_daily_exists(self, target_date):
        """
        检查stock_daily表中是否存在指定日期的足够数据

        判断逻辑：当日数量 >= 历史最大单日记录数 × 0.7 则认为数据足够，可以跳过
        历史基准：查询过去60个交易日的最大单日记录数作为"正常数量"基准

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否存在足够数据
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return False

            with self.conn.cursor() as cursor:
                # 1. 查询当日数据量
                cursor.execute(
                    "SELECT COUNT(*) as cnt FROM stock_daily WHERE trade_date = %s",
                    (target_date,)
                )
                result = cursor.fetchone()
                current_count = result['cnt'] if result else 0

                # 2. 查询历史基准：过去60个交易日的最大单日记录数
                # 首先获取60天前的日期（假设交易日大致连续）
                cursor.execute("""
                    SELECT MAX(daily_count) as max_daily_count
                    FROM (
                        SELECT COUNT(*) as daily_count
                        FROM stock_daily
                        WHERE trade_date >= DATE_SUB(%s, INTERVAL 60 DAY)
                          AND trade_date < %s
                        GROUP BY trade_date
                    ) as t
                """, (target_date, target_date))
                baseline_result = cursor.fetchone()
                baseline = baseline_result['max_daily_count'] if baseline_result and baseline_result['max_daily_count'] else 0

                # 如果查不到历史基准，使用默认兜底值（stock_daily 预期约 5000 条）
                if baseline <= 0:
                    baseline = 5000  # 兜底基准

                # 计算阈值（70%）
                threshold = int(baseline * 0.7)
                exists = current_count >= threshold

                # 详细日志
                if exists:
                    logger.info(f"stock_daily表 {target_date} 已有 {current_count} 条（基准: {baseline}，阈值: {threshold}），数据充足，跳过更新")
                else:
                    logger.info(f"stock_daily表 {target_date} 仅有 {current_count} 条（基准: {baseline}，阈值: {threshold}），数据不足，继续补全")

                return exists
        except Exception as e:
            logger.error(f"检查stock_daily数据存在性失败: {e}")
            return False  # 出错时假定不存在

    def step1_update_stock_daily_with_check(self, target_date):
        """
        Step1: 检查并更新行情数据（增量逻辑）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        tuple (bool, int, float)
            (是否成功, 更新记录数, 耗时秒数)
        """
        logger.info(f"Step1: 检查并更新行情数据，日期: {target_date}")
        start_time = time.time()

        # 检查是否已有当日数据
        if self.check_stock_daily_exists(target_date):
            logger.info(f"Step1: stock_daily表已有 {target_date} 数据（数据充足），跳过更新")
            elapsed = time.time() - start_time
            return True, 0, elapsed

        # 调用现有更新逻辑
        success = self.update_stock_daily(target_date)
        elapsed = time.time() - start_time

        if success:
            # 获取更新后的记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_daily WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    logger.info(f"Step1: 行情数据更新完成，共 {count} 条记录，耗时: {elapsed:.1f}秒")
                    return True, count, elapsed
            except Exception as e:
                logger.error(f"Step1: 获取更新记录数失败: {e}")
                return True, 0, elapsed  # 更新成功但无法获取计数
        else:
            logger.error(f"Step1: 行情数据更新失败，耗时: {elapsed:.1f}秒")
            return False, 0, elapsed

    def update_stock_daily(self, target_date):
        """
        更新stock_daily数据（调用现有脚本）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否成功
        """
        logger.info(f"开始更新stock_daily数据，日期: {target_date}")
        start_time = time.time()

        try:
            # 导入现有的DailyUpdater类
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'data'))
            from stock_daily_update import DailyUpdater

            updater = DailyUpdater()
            success = updater.run(target_date_str=target_date)

            elapsed = time.time() - start_time
            if success:
                logger.info(f"stock_daily更新成功，耗时: {elapsed:.1f}秒")
                return True
            else:
                logger.error(f"stock_daily更新失败，耗时: {elapsed:.1f}秒")
                return False
        except Exception as e:
            elapsed = time.time() - start_time
            logger.error(f"stock_daily更新异常: {e}，耗时: {elapsed:.1f}秒")
            return False

    def update_market_cap(self, target_date):
        """
        更新市值数据（使用fetch_market_cap.py的横截面模式）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否成功
        """
        logger.info(f"开始更新市值数据（横截面模式），日期: {target_date}")
        start_time = time.time()

        try:
            # 使用横截面模式后，可以每天更新市值数据（速度快）
            # 如果仍想限制更新频率，可以取消注释下面的代码
            # target_dt = datetime.strptime(target_date, '%Y-%m-%d')
            # if target_dt.weekday() != 0:  # 0 = Monday
            #     logger.info(f"{target_date} 不是周一，跳过市值更新（周一策略）")
            #     return True

            logger.info(f"使用横截面模式每天更新市值数据")

            # 导入fetch_market_cap模块
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'data'))
            from fetch_market_cap import MarketCapFetcher

            # 创建市值抓取器
            fetcher = MarketCapFetcher()

            # 连接数据库（fetcher内部会连接自己的数据库，这里也确保连接）
            if not fetcher.connect_db():
                logger.error("市值抓取器连接数据库失败")
                return False

            try:
                # 使用横截面模式抓取当日市值数据
                logger.info(f"调用横截面模式抓取市值数据，目标日期: {target_date}")
                success = fetcher.fetch_cross_section_market_cap(target_date)

                if success:
                    # 获取实际插入的记录数
                    try:
                        if not self.conn:
                            if not self.connect_db():
                                logger.warning("无法连接主数据库获取记录数")
                                elapsed = time.time() - start_time
                                logger.info(f"市值数据更新完成，耗时: {elapsed:.1f}秒")
                                return True

                        with self.conn.cursor() as cursor:
                            cursor.execute(
                                "SELECT COUNT(*) as cnt FROM stock_market_cap WHERE trade_date = %s",
                                (target_date,)
                            )
                            result = cursor.fetchone()
                            count = result['cnt'] if result else 0
                            elapsed = time.time() - start_time
                            logger.info(f"市值数据更新完成，共 {count} 条记录，耗时: {elapsed:.1f}秒")
                            return True
                    except Exception as e:
                        logger.warning(f"获取市值记录数失败: {e}")
                        elapsed = time.time() - start_time
                        logger.info(f"市值数据更新完成，耗时: {elapsed:.1f}秒")
                        return True
                else:
                    elapsed = time.time() - start_time
                    logger.error(f"市值数据更新失败，耗时: {elapsed:.1f}秒")
                    return False

            finally:
                # 关闭fetcher的数据库连接
                fetcher.close_db()

        except Exception as e:
            elapsed = time.time() - start_time
            logger.error(f"市值数据更新异常: {e}，耗时: {elapsed:.1f}秒")
            return False

    def check_market_cap_exists(self, target_date, threshold=100):
        """
        检查stock_market_cap表中是否存在指定日期的足够数据

        判断逻辑：当日数量 >= 历史最大单日记录数 × 0.7 则认为数据足够，可以跳过
        历史基准：查询过去60个交易日的最大单日记录数作为"正常数量"基准
        如果查不到历史基准，则使用传入的 threshold 作为兜底阈值

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD
        threshold : int
            兜底阈值，当查不到历史基准时使用（默认100）

        Returns:
        --------
        bool
            是否存在足够数据
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return False

            with self.conn.cursor() as cursor:
                # 1. 查询当日数据量
                cursor.execute(
                    "SELECT COUNT(*) as cnt FROM stock_market_cap WHERE trade_date = %s",
                    (target_date,)
                )
                result = cursor.fetchone()
                current_count = result['cnt'] if result else 0

                # 2. 查询历史基准：过去60个交易日的最大单日记录数
                # 首先获取60天前的日期（假设交易日大致连续）
                cursor.execute("""
                    SELECT MAX(daily_count) as max_daily_count
                    FROM (
                        SELECT COUNT(*) as daily_count
                        FROM stock_market_cap
                        WHERE trade_date >= DATE_SUB(%s, INTERVAL 60 DAY)
                          AND trade_date < %s
                        GROUP BY trade_date
                    ) as t
                """, (target_date, target_date))
                baseline_result = cursor.fetchone()
                baseline = baseline_result['max_daily_count'] if baseline_result and baseline_result['max_daily_count'] else 0

                # 确定阈值：如果有历史基准，使用基准×70%；否则使用兜底阈值
                if baseline > 0:
                    threshold = int(baseline * 0.7)
                    using_baseline = True
                else:
                    # 使用传入的兜底阈值（默认100）
                    using_baseline = False

                exists = current_count >= threshold

                # 详细日志
                if using_baseline:
                    if exists:
                        logger.info(f"stock_market_cap表 {target_date} 已有 {current_count} 条（基准: {baseline}，阈值: {threshold}），数据充足，跳过更新")
                    else:
                        logger.info(f"stock_market_cap表 {target_date} 仅有 {current_count} 条（基准: {baseline}，阈值: {threshold}），数据不足，继续补全")
                else:
                    # 使用兜底阈值的情况
                    if exists:
                        logger.info(f"stock_market_cap表 {target_date} 已有 {current_count} 条（使用兜底阈值: {threshold}），数据充足，跳过更新")
                    else:
                        logger.info(f"stock_market_cap表 {target_date} 仅有 {current_count} 条（使用兜底阈值: {threshold}），数据不足，继续补全")

                return exists
        except Exception as e:
            logger.error(f"检查市值数据存在性失败: {e}")
            return False  # 出错时假定不存在

    def step2_update_market_cap_with_check(self, target_date):
        """
        Step2: 检查并更新市值数据（增量逻辑）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        tuple (bool, int, float)
            (是否成功, 更新记录数, 耗时秒数)
        """
        logger.info(f"Step2: 检查并更新市值数据，日期: {target_date}")
        start_time = time.time()

        # 检查是否已有足够当日数据
        if self.check_market_cap_exists(target_date):
            logger.info(f"Step2: stock_market_cap表已有 {target_date} 数据（数据充足），跳过更新")
            elapsed = time.time() - start_time
            # 获取现有记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_market_cap WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    return True, count, elapsed
            except Exception as e:
                logger.error(f"Step2: 获取市值记录数失败: {e}")
                return True, 0, elapsed

        # 调用现有更新逻辑
        success = self.update_market_cap(target_date)
        elapsed = time.time() - start_time

        if success:
            # 获取更新后的记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_market_cap WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    logger.info(f"Step2: 市值数据更新完成，共 {count} 条记录，耗时: {elapsed:.1f}秒")
                    return True, count, elapsed
            except Exception as e:
                logger.error(f"Step2: 获取更新记录数失败: {e}")
                return True, 0, elapsed  # 更新成功但无法获取计数
        else:
            logger.error(f"Step2: 市值数据更新失败，耗时: {elapsed:.1f}秒")
            return False, 0, elapsed

    def calculate_factors(self, target_date):
        """
        计算当日因子（排除 turnover_1m 和 inst_holding）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否成功
        """
        logger.info(f"开始计算因子数据，日期: {target_date}")
        start_time = time.time()

        try:
            # 导入因子计算器
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'analysis'))
            from factor_calculator import FactorCalculator

            calculator = FactorCalculator()

            # 调用单日计算模式，只计算指定的因子
            success = calculator.run_for_date(target_date, factors=FACTORS_TO_CALC)

            elapsed = time.time() - start_time
            if success:
                logger.info(f"因子计算成功，耗时: {elapsed:.1f}秒")
                return True
            else:
                logger.error(f"因子计算失败，耗时: {elapsed:.1f}秒")
                return False

        except Exception as e:
            elapsed = time.time() - start_time
            logger.error(f"因子计算异常: {e}，耗时: {elapsed:.1f}秒")
            return False

    def check_factor_values_exists(self, target_date, threshold=1000):
        """
        检查factor_values表中是否存在指定日期的足够数据

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD
        threshold : int
            存在阈值，记录数 > threshold 则认为已存在

        Returns:
        --------
        bool
            是否存在足够数据
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return False

            with self.conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = %s",
                    (target_date,)
                )
                result = cursor.fetchone()
                count = result['cnt'] if result else 0
                exists = count > threshold
                logger.debug(f"factor_values表日期 {target_date} 记录数: {count}, 阈值: {threshold}, 存在: {exists}")
                return exists
        except Exception as e:
            logger.error(f"检查因子数据存在性失败: {e}")
            return False  # 出错时假定不存在

    def step3_calculate_factors_with_check(self, target_date):
        """
        Step3: 检查并计算因子（增量逻辑）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        tuple (bool, int, float)
            (是否成功, 更新记录数, 耗时秒数)
        """
        logger.info(f"Step3: 检查并计算因子，日期: {target_date}")
        start_time = time.time()

        # 检查是否已有足够当日数据
        if self.check_factor_values_exists(target_date, threshold=1000):
            logger.info(f"Step3: factor_values表已有 {target_date} 数据（超过1000条），跳过计算")
            elapsed = time.time() - start_time
            # 获取现有记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    return True, count, elapsed
            except Exception as e:
                logger.error(f"Step3: 获取因子记录数失败: {e}")
                return True, 0, elapsed

        # 调用现有计算逻辑
        success = self.calculate_factors(target_date)
        elapsed = time.time() - start_time

        if success:
            # 获取更新后的记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM factor_values WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    logger.info(f"Step3: 因子计算完成，共 {count} 条记录，耗时: {elapsed:.1f}秒")
                    return True, count, elapsed
            except Exception as e:
                logger.error(f"Step3: 获取计算记录数失败: {e}")
                return True, 0, elapsed  # 计算成功但无法获取计数
        else:
            logger.error(f"Step3: 因子计算失败，耗时: {elapsed:.1f}秒")
            return False, 0, elapsed

    def check_month_end(self, target_date):
        """
        检查指定日期是否为当月最后一个交易日

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否为月末交易日
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return False

            with self.conn.cursor() as cursor:
                # 获取该月的最大交易日
                cursor.execute("""
                    SELECT MAX(trade_date) as max_date
                    FROM stock_daily
                    WHERE YEAR(trade_date) = YEAR(%s)
                    AND MONTH(trade_date) = MONTH(%s)
                """, (target_date, target_date))
                result = cursor.fetchone()
                if result and result['max_date']:
                    max_date_str = str(result['max_date'])
                    is_month_end = (max_date_str == target_date)
                    logger.debug(f"日期 {target_date} 是否为月末交易日: {is_month_end} (本月最大交易日: {max_date_str})")
                    return is_month_end
                else:
                    logger.warning(f"无法确定 {target_date} 是否为月末交易日（无数据）")
                    return False
        except Exception as e:
            logger.error(f"检查月末交易日失败: {e}")
            return False

    def check_stock_pool_exists(self, target_date):
        """
        检查stock_pool表中是否存在指定日期的数据

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否存在数据（count > 0）
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return False

            with self.conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) as cnt FROM stock_pool WHERE trade_date = %s",
                    (target_date,)
                )
                result = cursor.fetchone()
                count = result['cnt'] if result else 0
                exists = count > 0
                logger.debug(f"stock_pool表日期 {target_date} 记录数: {count}, 存在: {exists}")
                return exists
        except Exception as e:
            logger.error(f"检查分池数据存在性失败: {e}")
            return False  # 出错时假定不存在

    def step4_update_pool_rankic_with_check(self, target_date):
        """
        Step4: 检查并更新分池+RankIC（月末逻辑）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        tuple (bool, int, float, str)
            (是否成功, 更新记录数, 耗时秒数, 状态描述)
        """
        logger.info(f"Step4: 检查并更新分池+RankIC，日期: {target_date}")
        start_time = time.time()

        # 检查是否为月末交易日
        if not self.check_month_end(target_date):
            logger.info(f"Step4: {target_date} 不是月末交易日，跳过分池和RankIC更新")
            elapsed = time.time() - start_time
            return True, 0, elapsed, "非月末交易日，跳过"

        # 检查分池数据是否已存在
        if self.check_stock_pool_exists(target_date):
            logger.info(f"Step4: stock_pool表已有 {target_date} 数据，跳过更新")
            elapsed = time.time() - start_time
            # 获取分池记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_pool WHERE trade_date = %s",
                        (target_date,)
                    )
                    result = cursor.fetchone()
                    count = result['cnt'] if result else 0
                    return True, count, elapsed, "分池数据已存在，跳过"
            except Exception as e:
                logger.error(f"Step4: 获取分池记录数失败: {e}")
                return True, 0, elapsed, "分池数据已存在，跳过"

        # 导入动态因子引擎并执行分池和RankIC计算
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'analysis'))
            from dynamic_factor_engine import DynamicFactorEngine

            engine = DynamicFactorEngine()

            # 执行第1步：股票分池
            logger.info(f"Step4: 开始执行股票分池（第1步）")
            step1_success = engine.step1_create_pools()
            if not step1_success:
                logger.error(f"Step4: 股票分池失败")
                elapsed = time.time() - start_time
                return False, 0, elapsed, "股票分池失败"

            # 执行第2步：计算RankIC
            logger.info(f"Step4: 开始计算RankIC（第2步）")
            step2_success = engine.step2_calculate_rankic()
            if not step2_success:
                logger.error(f"Step4: RankIC计算失败")
                elapsed = time.time() - start_time
                return False, 0, elapsed, "RankIC计算失败"

            # 获取更新后的记录数
            try:
                if not self.conn:
                    self.connect_db()
                with self.conn.cursor() as cursor:
                    # 分池记录数
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM stock_pool WHERE trade_date = %s",
                        (target_date,)
                    )
                    pool_result = cursor.fetchone()
                    pool_count = pool_result['cnt'] if pool_result else 0

                    # RankIC记录数
                    cursor.execute(
                        "SELECT COUNT(*) as cnt FROM factor_rankic WHERE trade_date = %s",
                        (target_date,)
                    )
                    rankic_result = cursor.fetchone()
                    rankic_count = rankic_result['cnt'] if rankic_result else 0

                    total_count = pool_count + rankic_count
                    elapsed = time.time() - start_time
                    logger.info(f"Step4: 分池+RankIC更新完成，分池记录: {pool_count}，RankIC记录: {rankic_count}，总记录: {total_count}，耗时: {elapsed:.1f}秒")
                    return True, total_count, elapsed, "分池和RankIC更新成功"
            except Exception as e:
                logger.error(f"Step4: 获取更新记录数失败: {e}")
                elapsed = time.time() - start_time
                return True, 0, elapsed, "分池和RankIC更新成功但无法获取记录数"

        except Exception as e:
            logger.error(f"Step4: 分池+RankIC更新异常: {e}")
            elapsed = time.time() - start_time
            return False, 0, elapsed, f"分池+RankIC更新异常: {e}"

    def get_trading_dates_in_range(self, start_date, end_date):
        """
        获取stock_daily表中指定日期范围内的所有交易日

        Parameters:
        -----------
        start_date : str
            开始日期，格式: YYYY-MM-DD
        end_date : str
            结束日期，格式: YYYY-MM-DD

        Returns:
        --------
        list
            交易日列表，格式: YYYY-MM-DD
        """
        try:
            if not self.conn:
                if not self.connect_db():
                    return []

            with self.conn.cursor() as cursor:
                cursor.execute("""
                    SELECT DISTINCT trade_date
                    FROM stock_daily
                    WHERE trade_date BETWEEN %s AND %s
                    ORDER BY trade_date
                """, (start_date, end_date))
                results = cursor.fetchall()
                if results:
                    dates = [str(row['trade_date']) for row in results]
                    logger.info(f"获取到 {len(dates)} 个交易日: {start_date} 到 {end_date}")
                    return dates
                else:
                    logger.warning(f"日期范围 {start_date} 到 {end_date} 无交易日数据")
                    return []
        except Exception as e:
            logger.error(f"获取交易日列表失败: {e}")
            return []

    def run_for_date_range(self, start_date_str, end_date_str):
        """
        运行日期范围更新任务

        Parameters:
        -----------
        start_date_str : str
            开始日期，格式: YYYY-MM-DD
        end_date_str : str
            结束日期，格式: YYYY-MM-DD

        Returns:
        --------
        bool
            是否成功
        """
        logger.info("=" * 60)
        logger.info("日期范围更新脚本开始运行")
        logger.info("=" * 60)

        # 验证日期格式
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').strftime('%Y-%m-%d')
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').strftime('%Y-%m-%d')
        except ValueError:
            logger.error("日期格式错误，应使用 YYYY-MM-DD 格式")
            return False

        if start_date > end_date:
            logger.error(f"开始日期 {start_date} 晚于结束日期 {end_date}")
            return False

        logger.info(f"日期范围: {start_date} 到 {end_date}")

        # 获取范围内的所有交易日
        trading_dates = self.get_trading_dates_in_range(start_date, end_date)
        if not trading_dates:
            logger.warning("无交易日数据，任务结束")
            return True  # 不是错误

        total_dates = len(trading_dates)
        logger.info(f"共 {total_dates} 个交易日需要处理")

        # 逐日处理
        success_count = 0
        fail_count = 0
        skip_count = 0

        for i, trade_date in enumerate(trading_dates):
            logger.info(f"处理交易日 [{i+1}/{total_dates}]: {trade_date}")

            # 执行单日更新（链条式数据管道）
            try:
                # 连接数据库（每处理一个日期时确保连接）
                if not self.conn:
                    if not self.connect_db():
                        fail_count += 1
                        logger.error(f"交易日 {trade_date}: 数据库连接失败")
                        continue

                # 检查是否为交易日（虽然从stock_daily获取的应该是交易日，但再确认一次）
                if not self.check_trading_day(trade_date):
                    logger.info(f"交易日 {trade_date}: 不是交易日（数据可能异常），跳过")
                    skip_count += 1
                    continue

                # 调用单日更新逻辑
                success, step_reports = self._run_single_date(trade_date)
                if success:
                    success_count += 1
                    logger.info(f"交易日 {trade_date}: 处理成功")
                else:
                    fail_count += 1
                    logger.error(f"交易日 {trade_date}: 处理失败")
            except Exception as e:
                logger.error(f"交易日 {trade_date}: 处理异常: {e}")
                fail_count += 1

        # 汇总报告
        logger.info("=" * 60)
        logger.info(f"日期范围更新完成: 成功 {success_count} 天，失败 {fail_count} 天，跳过 {skip_count} 天")
        logger.info("=" * 60)

        return fail_count == 0

    def _print_step_report(self, step_reports):
        """
        打印步骤执行报告（带emoji指示器）

        Parameters:
        -----------
        step_reports : dict
            步骤报告字典
        """
        date_str = step_reports.get('date', '未知日期')
        steps = step_reports.get('steps', {})

        print(f"\n{'='*60}")
        print(f"📊 单日执行报告: {date_str}")
        print(f"{'='*60}")

        for step_name, step_data in steps.items():
            success = step_data.get('success', False)
            count = step_data.get('count', 0)
            elapsed = step_data.get('elapsed', 0)
            description = step_data.get('description', '')
            status = step_data.get('status', '')

            # 选择emoji
            if success:
                if count == 0:
                    emoji = "⏭️"  # 跳过
                else:
                    emoji = "✅"  # 成功
            else:
                emoji = "❌"  # 失败

            # 打印步骤信息
            step_display_name = {
                'step1': '1. 行情数据',
                'step2': '2. 市值数据',
                'step3': '3. 因子计算',
                'step4': '4. 分池+RankIC'
            }.get(step_name, step_name)

            print(f"{emoji} {step_display_name}: {description}")
            if status:
                print(f"   📝 状态: {status}")

        # 总体评估
        all_success = all(step.get('success', False) for step in steps.values())
        overall_emoji = "✅" if all_success else "⚠️"
        overall_status = "所有步骤成功完成" if all_success else "部分步骤失败或跳过"

        print(f"{'='*60}")
        print(f"{overall_emoji} 总体结果: {overall_status}")
        print(f"{'='*60}")

    def _run_single_date(self, target_date):
        """
        执行单日更新（内部方法，假设已登录baostock和数据库）

        Parameters:
        -----------
        target_date : str
            目标日期，格式: YYYY-MM-DD

        Returns:
        --------
        tuple (bool, dict)
            (是否成功, 步骤报告字典)
        """
        logger.info(f"开始执行单日更新: {target_date}")

        # 收集步骤报告
        step_reports = {
            'date': target_date,
            'steps': {}
        }

        overall_success = True

        # Step1: 行情数据
        step1_success, step1_count, step1_elapsed = self.step1_update_stock_daily_with_check(target_date)
        step_reports['steps']['step1'] = {
            'success': step1_success,
            'count': step1_count,
            'elapsed': step1_elapsed,
            'description': f"行情数据: 已更新 {step1_count} 条 (耗时 {step1_elapsed:.1f}s)"
        }
        if not step1_success:
            overall_success = False
            logger.error(f"Step1失败，跳过后续步骤")
            return overall_success, step_reports

        # Step2: 市值数据
        step2_success, step2_count, step2_elapsed = self.step2_update_market_cap_with_check(target_date)
        step_reports['steps']['step2'] = {
            'success': step2_success,
            'count': step2_count,
            'elapsed': step2_elapsed,
            'description': f"市值数据: 已更新 {step2_count} 条 (耗时 {step2_elapsed:.1f}s)"
        }
        if not step2_success:
            overall_success = False
            logger.warning(f"Step2失败，继续执行后续步骤")  # 市值失败不阻断

        # Step3: 因子计算
        step3_success, step3_count, step3_elapsed = self.step3_calculate_factors_with_check(target_date)
        step_reports['steps']['step3'] = {
            'success': step3_success,
            'count': step3_count,
            'elapsed': step3_elapsed,
            'description': f"因子计算: 已更新 {step3_count} 条 (耗时 {step3_elapsed:.1f}s)"
        }
        if not step3_success:
            overall_success = False
            logger.error(f"Step3失败，跳过Step4")
            # 因子计算失败时跳过Step4
            step_reports['steps']['step4'] = {
                'success': False,
                'count': 0,
                'elapsed': 0,
                'description': "因子计算失败，跳过分池RankIC"
            }
            return overall_success, step_reports

        # Step4: 分池+RankIC
        step4_success, step4_count, step4_elapsed, step4_status = self.step4_update_pool_rankic_with_check(target_date)
        step_reports['steps']['step4'] = {
            'success': step4_success,
            'count': step4_count,
            'elapsed': step4_elapsed,
            'status': step4_status,
            'description': f"分池RankIC: {step4_status} (耗时 {step4_elapsed:.1f}s)"
        }
        if not step4_success:
            overall_success = False
            logger.warning(f"Step4失败")

        # 打印执行报告
        self._print_step_report(step_reports)

        return overall_success, step_reports

    def run(self, target_date_str=None):
        """
        运行每日更新任务（单日模式）

        Parameters:
        -----------
        target_date_str : str, optional
            指定日期字符串，格式: YYYY-MM-DD，默认今天

        Returns:
        --------
        bool
            是否成功
        """
        logger.info("=" * 60)
        logger.info("每日更新脚本开始运行")
        logger.info("=" * 60)

        # 确定目标日期
        if target_date_str:
            try:
                target_date = datetime.strptime(target_date_str, '%Y-%m-%d').strftime('%Y-%m-%d')
            except ValueError:
                logger.error(f"日期格式错误，应使用 YYYY-MM-DD 格式")
                return False
        else:
            target_date = datetime.now().strftime('%Y-%m-%d')

        logger.info(f"目标日期: {target_date}")

        # 登录baostock（用于交易日检查）
        if not self.login_baostock():
            logger.error("baostock登录失败")
            return False

        try:
            # 检查是否为交易日
            if not self.check_trading_day(target_date):
                logger.info(f"{target_date} 不是交易日，任务结束")
                return True  # 非交易日不是错误

            # 连接数据库
            if not self.connect_db():
                return False

            try:
                # 执行单日更新（链条式数据管道）
                success, step_reports = self._run_single_date(target_date)

                # 最终状态打印
                if success:
                    logger.info(f"🎉 单日更新任务完成: {target_date}")
                else:
                    logger.error(f"❌ 单日更新任务失败: {target_date}")

                return success

            finally:
                self.close_db()

        finally:
            self.logout_baostock()


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='每日更新脚本 - 自动完成数据更新和因子计算')
    parser.add_argument('--date', type=str, help='指定单日，格式: YYYY-MM-DD（默认今天）')
    parser.add_argument('--start', type=str, help='开始日期，格式: YYYY-MM-DD（用于范围更新）')
    parser.add_argument('--end', type=str, help='结束日期，格式: YYYY-MM-DD（用于范围更新）')

    args = parser.parse_args()

    # 参数验证
    if args.start and not args.end:
        print("错误: 使用 --start 时必须同时指定 --end")
        return 1
    if args.end and not args.start:
        print("错误: 使用 --end 时必须同时指定 --start")
        return 1
    if args.start and args.end and args.date:
        print("错误: --date 与 --start/--end 不能同时使用")
        return 1

    # 运行更新脚本
    script = DailyUpdateScript()

    if args.start and args.end:
        # 范围模式
        success = script.run_for_date_range(args.start, args.end)
    else:
        # 单日模式
        success = script.run(args.date)

    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())