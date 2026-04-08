#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量因子计算脚本 - 计算指定日期范围内的所有交易日因子

功能：
1. 从MySQL stock_daily表获取交易日列表
2. 检查factor_values表中已计算的日期，跳过已计算日期
3. 逐个日期调用因子计算引擎
4. 记录成功/失败日志
5. 支持断点续传

用法：
python factor_batch_calculator.py --start 2020-01-01 --end 2026-03-24
"""

import pymysql
import pandas as pd
import numpy as np
import os
import sys
import argparse
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv

# 添加父目录到路径，以便导入factor_calculator
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 加载环境变量
load_dotenv()

# 配置日志
log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs')
os.makedirs(log_dir, exist_ok=True)

log_file = os.path.join(log_dir, 'factor_batch.log')
failed_dates_file = os.path.join(log_dir, 'failed_dates.txt')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class FactorBatchCalculator:
    """批量因子计算器"""

    def __init__(self):
        """初始化数据库连接"""
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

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
            logger.info(f"数据库连接成功: {self.database}")
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            logger.info("数据库连接已关闭")

    def get_trade_dates(self, start_date, end_date):
        """
        获取指定日期范围内的所有交易日

        Parameters:
        -----------
        start_date : str
            开始日期，格式: 'YYYY-MM-DD'
        end_date : str
            结束日期，格式: 'YYYY-MM-DD'

        Returns:
        --------
        list
            交易日列表，格式: ['YYYY-MM-DD', ...]
        """
        if not self.connection:
            logger.error("数据库连接无效")
            return []

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT DISTINCT trade_date
                    FROM stock_daily
                    WHERE trade_date BETWEEN %s AND %s
                    ORDER BY trade_date
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                if results:
                    # 转换为字符串列表
                    trade_dates = [str(row['trade_date']) for row in results]
                    logger.info(f"获取到 {len(trade_dates)} 个交易日: {start_date} 到 {end_date}")
                    return trade_dates
                else:
                    logger.warning(f"日期范围 {start_date} 到 {end_date} 无交易日数据")
                    return []

        except Exception as e:
            logger.error(f"获取交易日列表失败: {e}")
            return []

    def get_calculated_dates(self, start_date, end_date):
        """
        获取已计算因子的日期

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期

        Returns:
        --------
        set
            已计算日期的集合
        """
        if not self.connection:
            logger.error("数据库连接无效")
            return set()

        try:
            with self.connection.cursor() as cursor:
                # 方法1: 检查每个日期是否有足够的因子记录
                # 我们假设如果某个日期有至少1000条因子记录，则认为该日期已计算
                # （每个交易日通常有几千只股票，每只股票22个因子）
                sql = """
                    SELECT trade_date, COUNT(*) as factor_count
                    FROM factor_values
                    WHERE trade_date BETWEEN %s AND %s
                    GROUP BY trade_date
                    HAVING factor_count >= 1000
                """
                cursor.execute(sql, (start_date, end_date))
                results = cursor.fetchall()

                calculated_dates = {str(row['trade_date']) for row in results}
                logger.info(f"已计算因子日期: {len(calculated_dates)} 天")

                # 如果数量较少，也显示具体日期
                if len(calculated_dates) <= 10 and len(calculated_dates) > 0:
                    logger.info(f"已计算日期: {sorted(list(calculated_dates))}")

                return calculated_dates

        except Exception as e:
            # 如果factor_values表不存在，返回空集合
            if "Table" in str(e) and "doesn't exist" in str(e):
                logger.info("factor_values表不存在，将计算所有日期")
                return set()
            logger.error(f"获取已计算日期失败: {e}")
            return set()

    def save_failed_date(self, trade_date, error_msg):
        """
        保存失败日期到文件

        Parameters:
        -----------
        trade_date : str
            交易日
        error_msg : str
            错误信息
        """
        try:
            with open(failed_dates_file, 'a', encoding='utf-8') as f:
                f.write(f"{trade_date}: {error_msg}\n")
            logger.info(f"失败日期 {trade_date} 已记录到 {failed_dates_file}")
        except Exception as e:
            logger.error(f"保存失败日期失败: {e}")

    def load_failed_dates(self):
        """
        从文件加载失败日期

        Returns:
        --------
        list
            失败日期列表
        """
        if not os.path.exists(failed_dates_file):
            return []

        try:
            with open(failed_dates_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            failed_dates = []
            for line in lines:
                line = line.strip()
                if line:
                    # 提取日期部分（YYYY-MM-DD）
                    parts = line.split(':')
                    if parts:
                        date_str = parts[0].strip()
                        failed_dates.append(date_str)

            return failed_dates
        except Exception as e:
            logger.error(f"加载失败日期失败: {e}")
            return []

    def clear_failed_dates(self):
        """清空失败日期文件"""
        try:
            if os.path.exists(failed_dates_file):
                os.remove(failed_dates_file)
                logger.info(f"已清空失败日期文件: {failed_dates_file}")
        except Exception as e:
            logger.error(f"清空失败日期文件失败: {e}")

    def run_batch_calculation(self, start_date, end_date, force_recalc=False):
        """
        运行批量因子计算

        Parameters:
        -----------
        start_date : str
            开始日期
        end_date : str
            结束日期
        force_recalc : bool
            是否强制重新计算已计算的日期

        Returns:
        --------
        tuple
            (成功数量, 失败数量, 跳过数量)
        """
        # 获取所有交易日
        all_dates = self.get_trade_dates(start_date, end_date)
        if not all_dates:
            logger.error("无交易日数据，退出")
            return 0, 0, 0

        # 获取已计算的日期
        calculated_dates = self.get_calculated_dates(start_date, end_date)

        # 加载失败日期（用于重试）
        failed_dates = self.load_failed_dates()

        # 确定需要计算的日期
        if force_recalc:
            dates_to_calculate = all_dates
            logger.info(f"强制重新计算模式，将计算所有 {len(dates_to_calculate)} 个交易日")
        else:
            # 排除已计算的日期，但包含之前失败的日期
            dates_to_calculate = []
            for date in all_dates:
                if date in calculated_dates:
                    continue
                dates_to_calculate.append(date)

            # 添加失败的日期（可能已经存在于dates_to_calculate中，但确保包含）
            for date in failed_dates:
                if date not in dates_to_calculate and date in all_dates:
                    dates_to_calculate.append(date)

            dates_to_calculate.sort()

            logger.info(f"需要计算 {len(dates_to_calculate)} 个交易日 (已跳过 {len(calculated_dates)} 个已计算日期)")

        if not dates_to_calculate:
            logger.info("所有日期均已计算，无需执行")
            return 0, 0, len(all_dates)

        # 导入因子计算器
        try:
            from analysis.factor_calculator import FactorCalculator
        except ImportError:
            logger.error("无法导入FactorCalculator，请确保factor_calculator.py在同一目录下")
            return 0, 0, 0

        # 创建因子计算器实例
        calculator = FactorCalculator()

        success_count = 0
        fail_count = 0
        skip_count = len(all_dates) - len(dates_to_calculate)

        # 开始批量计算
        logger.info(f"开始批量计算，共 {len(dates_to_calculate)} 个交易日")

        # 清空之前的失败记录（开始新的运行）
        self.clear_failed_dates()

        for i, trade_date in enumerate(dates_to_calculate):
            # 每100天打印一次进度
            if (i + 1) % 100 == 0 or (i + 1) == len(dates_to_calculate):
                logger.info(f"进度: {i+1}/{len(dates_to_calculate)} ({(i+1)/len(dates_to_calculate)*100:.1f}%)")

            logger.info(f"计算交易日 [{i+1}/{len(dates_to_calculate)}]: {trade_date}")

            try:
                # 调用因子计算器
                success = calculator.run_for_date(trade_date)

                if success:
                    success_count += 1
                    logger.info(f"交易日 {trade_date} 计算成功")
                else:
                    fail_count += 1
                    error_msg = f"因子计算失败"
                    logger.error(f"交易日 {trade_date} 计算失败")
                    self.save_failed_date(trade_date, error_msg)

            except KeyboardInterrupt:
                logger.warning("用户中断操作")
                # 保存进度
                logger.info(f"已计算 {success_count} 个交易日，失败 {fail_count} 个，跳过 {skip_count} 个")
                return success_count, fail_count, skip_count

            except Exception as e:
                fail_count += 1
                error_msg = f"异常: {str(e)}"
                logger.error(f"交易日 {trade_date} 计算异常: {e}")
                self.save_failed_date(trade_date, error_msg)

        # 关闭因子计算器的数据库连接
        calculator.close()

        # 打印汇总
        total_dates = len(all_dates)
        logger.info("=" * 60)
        logger.info("批量计算完成")
        logger.info("=" * 60)
        logger.info(f"总交易日数: {total_dates}")
        logger.info(f"成功计算: {success_count} 天")
        logger.info(f"计算失败: {fail_count} 天")
        logger.info(f"跳过(已计算): {skip_count} 天")
        logger.info(f"完成进度: {(success_count + skip_count) / total_dates * 100:.1f}%")

        if fail_count > 0:
            logger.warning(f"有 {fail_count} 个交易日失败，详情请查看 {failed_dates_file}")

        return success_count, fail_count, skip_count

    def print_statistics(self):
        """打印统计数据"""
        if not self.connection:
            logger.error("数据库连接无效")
            return

        try:
            with self.connection.cursor() as cursor:
                # 总记录数
                cursor.execute("SELECT COUNT(*) as cnt FROM factor_values")
                result = cursor.fetchone()
                total_records = result['cnt'] if result else 0

                # 交易日统计
                cursor.execute("SELECT COUNT(DISTINCT trade_date) as date_cnt FROM factor_values")
                result = cursor.fetchone()
                date_count = result['date_cnt'] if result else 0

                # 股票统计
                cursor.execute("SELECT COUNT(DISTINCT code) as stock_cnt FROM factor_values")
                result = cursor.fetchone()
                stock_count = result['stock_cnt'] if result else 0

                # 因子统计
                cursor.execute("SELECT factor_name, COUNT(*) as cnt FROM factor_values GROUP BY factor_name ORDER BY cnt DESC")
                factor_stats = cursor.fetchall()

                print("=" * 60)
                print("因子数据统计报告")
                print("=" * 60)
                print(f"总记录数: {total_records:,} 条")
                print(f"交易日数: {date_count} 天")
                print(f"股票数量: {stock_count} 只")

                print("\n各因子记录数:")
                print("-" * 40)
                for stat in factor_stats:
                    print(f"  {stat['factor_name']:20s}: {stat['cnt']:8,} 条")

        except Exception as e:
            logger.error(f"获取统计数据失败: {e}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='批量因子计算器')
    parser.add_argument('--start', type=str, required=True, help='开始日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--end', type=str, required=True, help='结束日期 (格式: YYYY-MM-DD)')
    parser.add_argument('--force', action='store_true', help='强制重新计算已计算的日期')
    parser.add_argument('--stats', action='store_true', help='打印因子数据统计')

    args = parser.parse_args()

    # 验证日期格式
    try:
        datetime.strptime(args.start, '%Y-%m-%d')
        datetime.strptime(args.end, '%Y-%m-%d')
    except ValueError:
        print("错误: 日期格式应为 YYYY-MM-DD")
        return

    batch_calculator = FactorBatchCalculator()

    try:
        if args.stats:
            # 打印统计信息
            batch_calculator.print_statistics()
        else:
            # 运行批量计算
            logger.info(f"批量因子计算开始: {args.start} 到 {args.end}")
            success, fail, skip = batch_calculator.run_batch_calculation(
                args.start, args.end, force_recalc=args.force
            )

            print("\n批量计算完成")
            print(f"成功: {success} 天")
            print(f"失败: {fail} 天")
            print(f"跳过: {skip} 天")

    except KeyboardInterrupt:
        print("\n用户中断操作")
    except Exception as e:
        print(f"运行失败: {e}")
        import traceback
        traceback.print_exc()
    finally:
        batch_calculator.close()


if __name__ == '__main__':
    main()