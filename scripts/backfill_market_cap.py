#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
历史市值数据回填脚本

功能：
1. 查询stock_market_cap表中哪些日期数据量低于阈值（<3633条，即基准5000条的70%）
2. 对这些日期逐一调用calculate_market_cap_from_stock_daily计算市值
3. 支持--start/--end参数指定回填范围
4. 断点续传，安全重复运行

注意：需要先确保stock_daily表有total_share数据
"""

import pymysql
import os
import sys
import time
import json
import logging
import argparse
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

# 进度文件路径
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'market_cap_backfill_progress.json')
FAILED_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'market_cap_backfill_failed.log')

# 阈值配置
THRESHOLD_RATIO = 0.7  # 70%阈值
BASELINE_DAYS = 60     # 历史基准天数
BASELINE_MINIMUM = 5000  # 最小基准值（如果没有历史数据）

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class MarketCapBackfiller:
    """市值数据回填器"""

    def __init__(self):
        """初始化回填器"""
        self.conn = None
        self.total_dates = 0
        self.processed_dates = 0
        self.success_count = 0
        self.failed_count = 0
        self.start_time = None
        self.completed_dates = set()  # 已成功处理的日期
        self.start_date = None  # 回填开始日期
        self.end_date = None    # 回填结束日期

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

    def get_dates_with_low_data(self, start_date=None, end_date=None):
        """
        获取数据量低于阈值的日期

        Parameters:
        -----------
        start_date : str or None
            开始日期（YYYY-MM-DD）
        end_date : str or None
            结束日期（YYYY-MM-DD）

        Returns:
        --------
        list
            需要回填的日期列表
        """
        try:
            with self.conn.cursor() as cursor:
                # 构建查询条件
                where_clause = "1=1"
                params = []

                if start_date:
                    where_clause += " AND trade_date >= %s"
                    params.append(start_date)
                if end_date:
                    where_clause += " AND trade_date <= %s"
                    params.append(end_date)

                # 查询每个日期的数据量和基准
                sql = f"""
                SELECT
                    trade_date,
                    daily_count,
                    baseline,
                    threshold
                FROM (
                    SELECT
                        smc.trade_date,
                        COUNT(*) as daily_count,
                        COALESCE(
                            (
                                SELECT MAX(daily_count) as max_daily_count
                                FROM (
                                    SELECT COUNT(*) as daily_count
                                    FROM stock_market_cap
                                    WHERE trade_date >= DATE_SUB(smc.trade_date, INTERVAL %s DAY)
                                      AND trade_date < smc.trade_date
                                    GROUP BY trade_date
                                ) as t
                            ),
                            %s
                        ) as baseline,
                        COALESCE(
                            (
                                SELECT MAX(daily_count) as max_daily_count
                                FROM (
                                    SELECT COUNT(*) as daily_count
                                    FROM stock_market_cap
                                    WHERE trade_date >= DATE_SUB(smc.trade_date, INTERVAL %s DAY)
                                      AND trade_date < smc.trade_date
                                    GROUP BY trade_date
                                ) as t
                            ),
                            %s
                        ) * %s as threshold
                    FROM stock_market_cap smc
                    WHERE {where_clause}
                    GROUP BY smc.trade_date
                ) as t
                WHERE daily_count < threshold OR baseline = %s
                ORDER BY trade_date
                """

                # 参数：baseline_days, baseline_minimum（两次）, baseline_days, baseline_minimum, threshold_ratio, baseline_minimum
                params = [BASELINE_DAYS, BASELINE_MINIMUM, BASELINE_DAYS, BASELINE_MINIMUM, THRESHOLD_RATIO, BASELINE_MINIMUM] + params

                cursor.execute(sql, params)
                results = cursor.fetchall()

                dates = [str(row['trade_date']) for row in results]
                logger.info(f"找到 {len(dates)} 个日期数据量低于阈值")

                # 如果有结果，显示前几个
                if dates:
                    logger.info(f"前5个需要回填的日期: {dates[:5]}")

                    # 显示详细数据
                    for row in results[:3]:
                        logger.info(f"  日期 {row['trade_date']}: 现有 {row['daily_count']} 条，基准 {row['baseline']}，阈值 {row['threshold']:.0f}")

                return dates

        except Exception as e:
            logger.error(f"获取低数据量日期失败: {e}")
            return []

    def get_all_trading_dates_in_range(self, start_date, end_date):
        """
        获取指定日期范围内的所有交易日（从stock_daily表）

        Parameters:
        -----------
        start_date : str
            开始日期（YYYY-MM-DD）
        end_date : str
            结束日期（YYYY-MM-DD）

        Returns:
        --------
        list
            交易日列表
        """
        try:
            with self.conn.cursor() as cursor:
                sql = """
                SELECT DISTINCT trade_date
                FROM stock_daily
                WHERE trade_date BETWEEN %s AND %s
                  AND symbol NOT LIKE 'sh.000%%'
                  AND symbol NOT LIKE 'sz.399%%'
                ORDER BY trade_date
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                dates = [str(row['trade_date']) for row in results]
                logger.info(f"获取到 {len(dates)} 个交易日: {start_date} 到 {end_date}")
                return dates

        except Exception as e:
            logger.error(f"获取交易日列表失败: {e}")
            return []

    def get_dates_without_data(self, start_date, end_date):
        """
        获取完全没有市值数据的日期

        Parameters:
        -----------
        start_date : str
            开始日期（YYYY-MM-DD）
        end_date : str
            结束日期（YYYY-MM-DD）

        Returns:
        --------
        list
            没有市值数据的日期列表
        """
        try:
            with self.conn.cursor() as cursor:
                sql = """
                SELECT DISTINCT sd.trade_date
                FROM stock_daily sd
                LEFT JOIN stock_market_cap smc ON sd.trade_date = smc.trade_date
                WHERE sd.trade_date BETWEEN %s AND %s
                  AND sd.symbol NOT LIKE 'sh.000%%'
                  AND sd.symbol NOT LIKE 'sz.399%%'
                  AND smc.trade_date IS NULL
                ORDER BY sd.trade_date
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                dates = [str(row['trade_date']) for row in results]
                logger.info(f"找到 {len(dates)} 个日期完全没有市值数据")
                return dates

        except Exception as e:
            logger.error(f"获取无数据日期失败: {e}")
            return []

    def check_stock_daily_has_total_share(self, target_date):
        """
        检查指定日期的stock_daily表是否有足够的total_share数据

        Parameters:
        -----------
        target_date : str
            目标日期（YYYY-MM-DD）

        Returns:
        --------
        bool
            是否有足够的total_share数据
        """
        try:
            with self.conn.cursor() as cursor:
                sql = """
                SELECT COUNT(*) as cnt
                FROM stock_daily
                WHERE trade_date = %s
                  AND total_share IS NOT NULL
                  AND total_share > 0
                  AND close IS NOT NULL
                  AND close > 0
                """
                cursor.execute(sql, (target_date,))
                result = cursor.fetchone()
                count = result['cnt'] if result else 0

                has_data = count > 100  # 至少要有100条有效数据
                logger.debug(f"日期 {target_date}: 有 {count} 条有效stock_daily记录（total_share>0, close>0）")

                return has_data

        except Exception as e:
            logger.error(f"检查stock_daily数据失败: {e}")
            return False

    def load_progress(self):
        """加载进度记录"""
        if os.path.exists(PROGRESS_FILE):
            try:
                with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                    progress = json.load(f)
                    completed = set(progress.get('completed_dates', []))
                    logger.info(f"从进度文件加载 {len(completed)} 个已处理日期")
                    return completed
            except Exception as e:
                logger.error(f"加载进度文件失败: {e}")
                return set()
        else:
            logger.info("进度文件不存在，从头开始")
            return set()

    def save_progress(self):
        """保存进度记录"""
        try:
            progress_data = {
                'completed_dates': list(self.completed_dates),
                'total_dates': self.total_dates,
                'processed_dates': self.processed_dates,
                'success_count': self.success_count,
                'failed_count': self.failed_count,
                'start_date': self.start_date,
                'end_date': self.end_date,
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
            with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
                json.dump(progress_data, f, indent=2, ensure_ascii=False)
            logger.debug("进度文件已保存")
        except Exception as e:
            logger.error(f"保存进度文件失败: {e}")

    def save_failed_date(self, date_str, error_msg):
        """保存失败记录"""
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(FAILED_FILE, 'a', encoding='utf-8') as f:
                f.write(f"{date_str}|{error_msg}|{timestamp}\n")
        except Exception as e:
            logger.error(f"保存失败记录失败: {e}")

    def calculate_market_cap_for_date(self, target_date):
        """
        为指定日期计算市值（从stock_daily）

        Parameters:
        -----------
        target_date : str
            目标日期（YYYY-MM-DD）

        Returns:
        --------
        bool
            是否成功
        """
        try:
            logger.info(f"开始为日期 {target_date} 计算市值")

            # 导入fetch_market_cap模块
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'data'))
            from fetch_market_cap import MarketCapFetcher

            # 创建市值抓取器
            fetcher = MarketCapFetcher()

            # 连接数据库
            if not fetcher.connect_db():
                logger.error(f"日期 {target_date}: 市值抓取器连接数据库失败")
                return False

            try:
                # 调用calculate_market_cap_from_stock_daily函数
                success = fetcher.calculate_market_cap_from_stock_daily(target_date)

                if success:
                    logger.info(f"日期 {target_date}: 市值计算成功")
                    # 获取更新后的记录数
                    try:
                        with self.conn.cursor() as cursor:
                            cursor.execute(
                                "SELECT COUNT(*) as cnt FROM stock_market_cap WHERE trade_date = %s",
                                (target_date,)
                            )
                            result = cursor.fetchone()
                            count = result['cnt'] if result else 0
                            logger.info(f"日期 {target_date}: 现有 {count} 条市值记录")
                    except Exception as e:
                        logger.warning(f"日期 {target_date}: 获取记录数失败: {e}")

                    return True
                else:
                    logger.error(f"日期 {target_date}: 市值计算失败")
                    return False

            finally:
                # 关闭fetcher的数据库连接
                fetcher.close_db()

        except Exception as e:
            logger.error(f"日期 {target_date}: 市值计算异常: {e}")
            return False

    def format_progress_info(self):
        """格式化进度信息"""
        if self.total_dates == 0 or self.processed_dates == 0:
            return ""

        percentage = (self.processed_dates / self.total_dates) * 100

        # 计算预计剩余时间
        if self.start_time and self.processed_dates > 0:
            elapsed = time.time() - self.start_time
            time_per_date = elapsed / self.processed_dates
            remaining_dates = self.total_dates - self.processed_dates
            remaining_seconds = time_per_date * remaining_dates

            # 转换为可读格式
            if remaining_seconds < 60:
                remaining_str = f"{remaining_seconds:.0f}秒"
            elif remaining_seconds < 3600:
                remaining_str = f"{remaining_seconds/60:.0f}分"
            else:
                hours = remaining_seconds // 3600
                minutes = (remaining_seconds % 3600) // 60
                remaining_str = f"{hours}时{minutes}分"
        else:
            remaining_str = "计算中..."

        return f"[{percentage:.1f}%] {self.processed_dates}/{self.total_dates} | 成功: {self.success_count} | 失败: {self.failed_count} | 预计剩余: {remaining_str}"

    def verify_stock_daily_data_availability(self, start_date, end_date):
        """
        验证stock_daily表在指定日期范围内的数据可用性

        Returns:
        --------
        bool
            stock_daily表是否有足够的total_share数据
        """
        try:
            with self.conn.cursor() as cursor:
                # 检查总记录数
                sql_total = """
                SELECT COUNT(DISTINCT trade_date) as date_count
                FROM stock_daily
                WHERE trade_date BETWEEN %s AND %s
                  AND symbol NOT LIKE 'sh.000%%'
                  AND symbol NOT LIKE 'sz.399%%'
                """
                cursor.execute(sql_total, (start_date, end_date))
                total_result = cursor.fetchone()
                total_dates = total_result['date_count'] if total_result else 0

                # 检查有total_share的记录数
                sql_with_data = """
                SELECT COUNT(DISTINCT trade_date) as date_count
                FROM stock_daily
                WHERE trade_date BETWEEN %s AND %s
                  AND total_share IS NOT NULL
                  AND total_share > 0
                  AND close IS NOT NULL
                  AND close > 0
                  AND symbol NOT LIKE 'sh.000%%'
                  AND symbol NOT LIKE 'sz.399%%'
                """
                cursor.execute(sql_with_data, (start_date, end_date))
                data_result = cursor.fetchone()
                data_dates = data_result['date_count'] if data_result else 0

                if total_dates > 0:
                    ratio = (data_dates / total_dates) * 100
                    logger.info(f"stock_daily数据可用性: {data_dates}/{total_dates} 个日期有有效数据 ({ratio:.1f}%)")

                    if ratio < 50:
                        logger.warning(f"stock_daily表只有 {ratio:.1f}% 的日期有有效数据，可能需要先运行 update_total_share_from_akshare.py")
                        return False
                    else:
                        logger.info(f"stock_daily数据可用性良好")
                        return True
                else:
                    logger.warning("stock_daily表在指定日期范围内无数据")
                    return False

        except Exception as e:
            logger.error(f"验证stock_daily数据可用性失败: {e}")
            return False

    def run(self, start_date=None, end_date=None, mode='low', resume=False, reset=False):
        """
        运行回填任务

        Parameters:
        -----------
        start_date : str or None
            开始日期（YYYY-MM-DD），默认使用stock_daily表的最小日期
        end_date : str or None
            结束日期（YYYY-MM-DD），默认使用stock_daily表的最大日期
        mode : str
            回填模式：'low'只回填低数据量日期，'all'回填所有日期，'missing'回填完全缺失日期
        resume : bool
            是否从上次进度继续
        reset : bool
            是否重置进度（删除进度文件）
        """
        logger.info("=" * 60)
        logger.info(f"历史市值数据回填任务开始（模式: {mode}）")
        logger.info("=" * 60)

        self.start_time = time.time()
        self.start_date = start_date
        self.end_date = end_date

        # 1. 重置进度（如果指定）
        if reset:
            if os.path.exists(PROGRESS_FILE):
                try:
                    os.remove(PROGRESS_FILE)
                    logger.info("已删除进度文件")
                except Exception as e:
                    logger.error(f"删除进度文件失败: {e}")
            if os.path.exists(FAILED_FILE):
                try:
                    os.remove(FAILED_FILE)
                    logger.info("已删除失败记录文件")
                except Exception as e:
                    logger.error(f"删除失败记录文件失败: {e}")

        # 2. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 3. 获取日期范围（如果未指定）
            if not start_date or not end_date:
                try:
                    with self.conn.cursor() as cursor:
                        cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily")
                        result = cursor.fetchone()
                        if result and result['min_date'] and result['max_date']:
                            default_start = result['min_date'].strftime('%Y-%m-%d') if hasattr(result['min_date'], 'strftime') else str(result['min_date'])
                            default_end = result['max_date'].strftime('%Y-%m-%d') if hasattr(result['max_date'], 'strftime') else str(result['max_date'])

                            if not start_date:
                                self.start_date = default_start
                            if not end_date:
                                self.end_date = default_end

                            logger.info(f"使用默认日期范围: {self.start_date} 到 {self.end_date}")
                        else:
                            logger.error("无法获取stock_daily表日期范围")
                            return False
                except Exception as e:
                    logger.error(f"获取默认日期范围失败: {e}")
                    return False

            logger.info(f"回填日期范围: {self.start_date} 到 {self.end_date}")

            # 4. 验证stock_daily数据可用性
            if not self.verify_stock_daily_data_availability(self.start_date, self.end_date):
                logger.warning("stock_daily数据可用性不足，建议先运行 update_total_share_from_akshare.py")
                # 继续执行，但成功率可能较低

            # 5. 获取需要回填的日期（根据模式）
            if mode == 'low':
                dates_to_process = self.get_dates_with_low_data(self.start_date, self.end_date)
                logger.info(f"模式: low - 回填低数据量日期")
            elif mode == 'missing':
                dates_to_process = self.get_dates_without_data(self.start_date, self.end_date)
                logger.info(f"模式: missing - 回填完全缺失日期")
            elif mode == 'all':
                dates_to_process = self.get_all_trading_dates_in_range(self.start_date, self.end_date)
                logger.info(f"模式: all - 回填所有交易日")
            else:
                logger.error(f"未知模式: {mode}")
                return False

            if not dates_to_process:
                logger.info("无日期需要回填")
                return True

            # 6. 加载进度（如果启用断点续传）
            if resume:
                self.completed_dates = self.load_progress()
                logger.info(f"断点续传模式: 跳过 {len(self.completed_dates)} 个已处理日期")
            else:
                self.completed_dates = set()

            # 7. 确定待处理的日期
            dates_to_process = [d for d in dates_to_process if d not in self.completed_dates]
            logger.info(f"总日期数: {len(dates_to_process)}，待处理: {len(dates_to_process)}")

            if not dates_to_process:
                logger.info("所有日期已处理完成")
                return True

            self.total_dates = len(dates_to_process)
            self.processed_dates = 0
            self.success_count = 0
            self.failed_count = 0

            # 8. 逐个处理日期
            for i, date_str in enumerate(dates_to_process):
                # 显示进度
                progress_info = self.format_progress_info()
                if progress_info:
                    logger.info(progress_info)

                logger.info(f"处理日期 [{i+1}/{self.total_dates}]: {date_str}")

                # 检查stock_daily是否有足够数据
                if not self.check_stock_daily_has_total_share(date_str):
                    logger.warning(f"日期 {date_str}: stock_daily表数据不足，跳过")
                    self.completed_dates.add(date_str)
                    self.processed_dates += 1
                    continue

                # 计算市值
                success = self.calculate_market_cap_for_date(date_str)

                if success:
                    self.success_count += 1
                    self.completed_dates.add(date_str)
                else:
                    self.failed_count += 1
                    self.save_failed_date(date_str, "市值计算失败")

                self.processed_dates += 1

                # 定期保存进度
                if self.processed_dates % 10 == 0:
                    self.save_progress()

                # 频率控制（避免对数据库造成太大压力）
                if i < len(dates_to_process) - 1:
                    time.sleep(1)  # 每处理一个日期休息1秒

            # 9. 保存最终进度
            self.save_progress()

            # 10. 打印统计信息
            elapsed = time.time() - self.start_time
            logger.info(f"回填任务完成! 总耗时: {elapsed:.0f}秒 ({elapsed/60:.1f}分钟)")
            logger.info(f"成功: {self.success_count} 个日期，失败: {self.failed_count} 个日期")

            # 11. 打印失败统计
            if os.path.exists(FAILED_FILE):
                with open(FAILED_FILE, 'r', encoding='utf-8') as f:
                    failed_lines = [line.strip() for line in f if line.strip()]

                if failed_lines:
                    logger.warning(f"有 {len(failed_lines)} 个日期处理失败，请查看 {FAILED_FILE}")
                    logger.warning("失败日期列表（前10个）:")
                    for line in failed_lines[:10]:
                        logger.warning(f"  {line}")
                    if len(failed_lines) > 10:
                        logger.warning(f"  ... 还有 {len(failed_lines) - 10} 个失败记录")

            # 12. 验证最终数据完整性
            self.verify_final_data_integrity()

            return self.failed_count == 0

        finally:
            # 关闭数据库连接
            self.close_db()

    def verify_final_data_integrity(self):
        """验证最终数据完整性"""
        try:
            if not self.conn:
                if not self.connect_db():
                    return

            with self.conn.cursor() as cursor:
                # 1. 统计stock_market_cap表总体情况
                cursor.execute("SELECT COUNT(*) as total FROM stock_market_cap")
                total_result = cursor.fetchone()
                total_count = total_result['total'] if total_result else 0

                cursor.execute("SELECT COUNT(DISTINCT trade_date) as date_count FROM stock_market_cap")
                date_result = cursor.fetchone()
                date_count = date_result['date_count'] if date_result else 0

                cursor.execute("SELECT COUNT(DISTINCT code) as stock_count FROM stock_market_cap")
                stock_result = cursor.fetchone()
                stock_count = stock_result['stock_count'] if stock_result else 0

                logger.info(f"stock_market_cap表统计:")
                logger.info(f"  总记录数: {total_count:,} 条")
                logger.info(f"  覆盖日期数: {date_count} 天")
                logger.info(f"  覆盖股票数: {stock_count} 只")

                # 2. 按日期统计数据量
                if date_count > 0:
                    cursor.execute("""
                        SELECT trade_date, COUNT(*) as cnt
                        FROM stock_market_cap
                        GROUP BY trade_date
                        ORDER BY trade_date DESC
                        LIMIT 10
                    """)
                    recent_dates = cursor.fetchall()

                    logger.info(f"最近10个日期的数据量:")
                    for row in recent_dates:
                        logger.info(f"  日期 {row['trade_date']}: {row['cnt']} 条记录")

                # 3. 检查数据完整性（与stock_daily对比）
                cursor.execute("""
                    SELECT
                        COUNT(DISTINCT sd.trade_date) as total_trading_dates,
                        COUNT(DISTINCT smc.trade_date) as dates_with_market_cap,
                        ROUND(COUNT(DISTINCT smc.trade_date) * 100.0 / COUNT(DISTINCT sd.trade_date), 1) as coverage_rate
                    FROM stock_daily sd
                    LEFT JOIN stock_market_cap smc ON sd.trade_date = smc.trade_date
                    WHERE sd.trade_date BETWEEN %s AND %s
                      AND sd.symbol NOT LIKE 'sh.000%%'
                      AND sd.symbol NOT LIKE 'sz.399%%'
                """, (self.start_date, self.end_date))
                coverage_result = cursor.fetchone()

                if coverage_result and coverage_result['total_trading_dates'] > 0:
                    coverage_rate = coverage_result['coverage_rate'] if coverage_result['coverage_rate'] else 0
                    logger.info(f"市值数据覆盖率: {coverage_result['dates_with_market_cap']}/{coverage_result['total_trading_dates']} 天 ({coverage_rate}%)")

        except Exception as e:
            logger.error(f"验证最终数据完整性失败: {e}")

def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='历史市值数据回填脚本')
    parser.add_argument('--start', type=str, help='开始日期 (YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='结束日期 (YYYY-MM-DD)')
    parser.add_argument('--mode', type=str, choices=['low', 'missing', 'all'], default='low',
                       help='回填模式：low只回填低数据量日期，missing回填完全缺失日期，all回填所有日期（默认: low）')
    parser.add_argument('--resume', action='store_true', help='从上次进度继续（断点续传）')
    parser.add_argument('--reset', action='store_true', help='重置进度（删除进度文件，从头开始）')
    parser.add_argument('--test', type=str, help='测试单个日期 (YYYY-MM-DD)')

    args = parser.parse_args()

    # 验证日期格式
    if args.start:
        try:
            datetime.strptime(args.start, '%Y-%m-%d')
        except ValueError:
            logger.error(f"开始日期格式错误，应使用 YYYY-MM-DD 格式: {args.start}")
            return 1

    if args.end:
        try:
            datetime.strptime(args.end, '%Y-%m-%d')
        except ValueError:
            logger.error(f"结束日期格式错误，应使用 YYYY-MM-DD 格式: {args.end}")
            return 1

    # 测试单个日期
    if args.test:
        logger.info(f"测试模式: 日期 {args.test}")
        backfiller = MarketCapBackfiller()
        if not backfiller.connect_db():
            return 1

        try:
            # 检查数据
            has_data = backfiller.check_stock_daily_has_total_share(args.test)
            logger.info(f"日期 {args.test} 是否有足够stock_daily数据: {has_data}")

            if has_data:
                # 计算市值
                success = backfiller.calculate_market_cap_for_date(args.test)
                logger.info(f"日期 {args.test} 市值计算: {'成功' if success else '失败'}")
            else:
                logger.warning(f"日期 {args.test} stock_daily数据不足")

        finally:
            backfiller.close_db()

        return 0

    # 运行回填器
    backfiller = MarketCapBackfiller()
    success = backfiller.run(
        start_date=args.start,
        end_date=args.end,
        mode=args.mode,
        resume=args.resume,
        reset=args.reset
    )

    return 0 if success else 1

if __name__ == '__main__':
    sys.exit(main())