#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据验证脚本 - 验证全量抓取结果

功能：
1. 连接MySQL的stock_daily表，打印统计信息
2. 找出异常数据（数据条数<100，最新数据非最近5个交易日）
3. 读取failed_stocks.log，分析失败情况
4. 给出总体评价和补抓建议
"""

import pymysql
import pandas as pd
import os
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv
from typing import List, Dict, Tuple, Optional

# 加载环境变量
load_dotenv()


class DataVerifier:
    """数据验证器"""

    def __init__(self):
        """初始化数据库连接"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 统计结果
        self.stats = {
            'total_records': 0,
            'unique_stocks': 0,
            'min_date': None,
            'max_date': None,
            'coverage_rate': 0.0,
            'expected_stocks': 5191,  # A股总数，可根据实际情况调整
            'stocks_with_data': 0,
            'incomplete_stocks': [],  # 数据条数<100的股票
            'stale_stocks': [],  # 最新数据非最近5个交易日的股票
            'failed_stocks_count': 0,
            'failed_stocks_list': []
        }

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
            print(f"[成功] 数据库连接成功: {self.database}")
        except Exception as e:
            print(f"[错误] 数据库连接失败: {e}")
            self.connection = None

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("[成功] 数据库连接已关闭")

    def run_verification(self):
        """运行完整验证流程"""
        print("=" * 80)
        print("=== A股全量数据验证报告 ===")
        print("=" * 80)

        # 1. 基本统计
        self.collect_basic_stats()

        # 2. 检测异常数据
        self.detect_anomalies()

        # 3. 分析失败日志
        self.analyze_failed_log()

        # 4. 生成报告
        self.generate_report()

        print("=" * 80)
        print("=== 验证完成 ===")
        print("=" * 80)

    def collect_basic_stats(self):
        """收集基本统计信息"""
        print("\n[1/4] 收集基本统计信息...")

        if not self.connection:
            print("[错误] 数据库未连接")
            return

        try:
            with self.connection.cursor() as cursor:
                # 总记录数
                cursor.execute("SELECT COUNT(*) as count FROM stock_daily")
                result = cursor.fetchone()
                self.stats['total_records'] = result['count'] if result else 0

                # 有数据的股票总数（去重）
                cursor.execute("SELECT COUNT(DISTINCT symbol) as count FROM stock_daily")
                result = cursor.fetchone()
                self.stats['unique_stocks'] = result['count'] if result else 0
                self.stats['stocks_with_data'] = self.stats['unique_stocks']

                # 数据最早日期和最新日期
                cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily")
                result = cursor.fetchone()
                self.stats['min_date'] = result['min_date'] if result else None
                self.stats['max_date'] = result['max_date'] if result else None

                # 覆盖率计算
                if self.stats['expected_stocks'] > 0:
                    self.stats['coverage_rate'] = self.stats['stocks_with_data'] / self.stats['expected_stocks'] * 100

                print(f"  总记录数: {self.stats['total_records']:,}")
                print(f"  有数据的股票总数: {self.stats['unique_stocks']:,}")
                print(f"  数据日期范围: {self.stats['min_date']} 至 {self.stats['max_date']}")
                print(f"  覆盖率: {self.stats['coverage_rate']:.2f}% ({self.stats['stocks_with_data']}/{self.stats['expected_stocks']})")

        except Exception as e:
            print(f"[错误] 收集统计信息失败: {e}")

    def detect_anomalies(self):
        """检测异常数据"""
        print("\n[2/4] 检测异常数据...")

        if not self.connection:
            print("[错误] 数据库未连接")
            return

        try:
            with self.connection.cursor() as cursor:
                # 1. 数据条数 < 100 的股票
                print("  检测数据条数 < 100 的股票...")
                cursor.execute("""
                    SELECT symbol, COUNT(*) as record_count
                    FROM stock_daily
                    GROUP BY symbol
                    HAVING record_count < 100
                    ORDER BY record_count ASC
                """)
                incomplete = cursor.fetchall()
                self.stats['incomplete_stocks'] = incomplete

                # 2. 最新数据非最近5个交易日的股票
                print("  检测最新数据非最近5个交易日的股票...")

                # 使用数据库中所有股票的最大日期作为基准
                if self.stats['max_date']:
                    # 计算5个交易日前的日期（简单减去5天）
                    # 注意：这假设交易日是连续的，但作为近似值可以接受
                    from datetime import datetime as dt
                    max_date = self.stats['max_date']
                    if isinstance(max_date, str):
                        max_date = dt.strptime(max_date, '%Y-%m-%d').date()

                    five_days_ago = max_date - timedelta(days=5)
                else:
                    # 如果没有数据，使用今天减去5天
                    today = datetime.now().date()
                    five_days_ago = today - timedelta(days=5)

                cursor.execute("""
                    SELECT symbol, MAX(trade_date) as latest_date
                    FROM stock_daily
                    GROUP BY symbol
                    HAVING latest_date < %s
                    ORDER BY latest_date ASC
                """, (five_days_ago,))
                stale = cursor.fetchall()
                self.stats['stale_stocks'] = stale

                print(f"  数据条数 < 100 的股票: {len(incomplete)} 只")
                print(f"  最新数据非最近5个交易日的股票: {len(stale)} 只")

        except Exception as e:
            print(f"[错误] 检测异常数据失败: {e}")

    def analyze_failed_log(self):
        """分析失败日志文件"""
        print("\n[3/4] 分析失败日志...")

        log_path = 'data/failed_stocks.log'
        if not os.path.exists(log_path):
            print(f"  失败日志文件不存在: {log_path}")
            return

        try:
            failed_stocks = []
            with open(log_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#'):
                        # 解析日志行格式: [timestamp] symbol name | 错误: error
                        if '|' in line:
                            parts = line.split('|', 1)
                            stock_info = parts[0].strip()
                            error_info = parts[1].strip() if len(parts) > 1 else ""

                            # 从stock_info中提取symbol和name
                            # 格式: [2024-01-01 12:00:00] sh.600519 贵州茅台
                            # 移除时间戳部分 [...]
                            import re
                            # 匹配时间戳并提取后面的内容
                            match = re.match(r'^\[.*?\]\s+(.+)$', stock_info)
                            if match:
                                content = match.group(1).strip()
                                # 按空格分割，第一个是symbol，其余是name
                                tokens = content.split(' ', 1)
                                if len(tokens) >= 2:
                                    symbol = tokens[0]
                                    name = tokens[1]
                                elif len(tokens) == 1:
                                    symbol = tokens[0]
                                    name = ""
                                else:
                                    symbol = ""
                                    name = ""

                                failed_stocks.append({
                                    'symbol': symbol,
                                    'name': name,
                                    'error': error_info
                                })

            self.stats['failed_stocks_count'] = len(failed_stocks)
            self.stats['failed_stocks_list'] = failed_stocks

            print(f"  失败股票数量: {len(failed_stocks)} 只")

        except Exception as e:
            print(f"[错误] 分析失败日志失败: {e}")

    def generate_report(self):
        """生成验证报告"""
        print("\n[4/4] 生成验证报告...")

        print("\n" + "=" * 80)
        print("=== 验证报告 ===")
        print("=" * 80)

        # 基本统计
        print("\n[基本统计]")
        print(f"  - 总记录数: {self.stats['total_records']:,}")
        print(f"  - 有数据股票数: {self.stats['stocks_with_data']:,}")
        print(f"  - 预期股票数: {self.stats['expected_stocks']:,}")
        print(f"  - 覆盖率: {self.stats['coverage_rate']:.2f}%")
        print(f"  - 数据日期范围: {self.stats['min_date']} 至 {self.stats['max_date']}")

        # 异常数据
        print("\n[异常数据]")
        incomplete_count = len(self.stats['incomplete_stocks'])
        stale_count = len(self.stats['stale_stocks'])
        print(f"  - 数据条数 < 100 的股票: {incomplete_count} 只")
        if incomplete_count > 0 and incomplete_count <= 10:
            for stock in self.stats['incomplete_stocks'][:10]:
                print(f"    - {stock['symbol']}: {stock['record_count']} 条")
        elif incomplete_count > 10:
            print(f"    (显示前10只)")
            for stock in self.stats['incomplete_stocks'][:10]:
                print(f"    - {stock['symbol']}: {stock['record_count']} 条")

        print(f"  - 最新数据非最近5个交易日的股票: {stale_count} 只")
        if stale_count > 0 and stale_count <= 10:
            for stock in self.stats['stale_stocks'][:10]:
                print(f"    - {stock['symbol']}: 最新日期 {stock['latest_date']}")
        elif stale_count > 10:
            print(f"    (显示前10只)")
            for stock in self.stats['stale_stocks'][:10]:
                print(f"    - {stock['symbol']}: 最新日期 {stock['latest_date']}")

        # 失败日志
        print("\n[失败日志]")
        failed_count = self.stats['failed_stocks_count']
        print(f"  - 失败股票数量: {failed_count} 只")
        if failed_count > 0 and failed_count <= 10:
            for stock in self.stats['failed_stocks_list'][:10]:
                print(f"    - {stock['symbol']} {stock['name']}: {stock['error']}")
        elif failed_count > 10:
            print(f"    (显示前10只)")
            for stock in self.stats['failed_stocks_list'][:10]:
                print(f"    - {stock['symbol']} {stock['name']}: {stock['error']}")

        # 总体评价
        print("\n[总体评价]")

        issues = []

        # 覆盖率评估
        if self.stats['coverage_rate'] < 90:
            issues.append(f"覆盖率较低 ({self.stats['coverage_rate']:.1f}%)")

        # 异常数据评估
        if incomplete_count > 0:
            issues.append(f"{incomplete_count}只股票数据不完整(<100条)")

        if stale_count > 0:
            issues.append(f"{stale_count}只股票数据过期(非最近5个交易日)")

        # 失败股票评估
        if failed_count > 0:
            issues.append(f"{failed_count}只股票抓取失败")

        if not issues:
            print("  [正常] 数据质量正常，无需补抓")
            print("  [正常] 覆盖率良好，异常数据少，失败股票少")
        else:
            print("  [警告] 存在以下问题，建议补抓:")
            for issue in issues:
                print(f"    - {issue}")

            # 补抓建议
            print("\n  [补抓建议]")
            if incomplete_count > 0:
                print(f"    - 重新抓取 {incomplete_count} 只数据不完整的股票")
                if incomplete_count <= 20:
                    symbols = [s['symbol'] for s in self.stats['incomplete_stocks']]
                    print(f"      股票代码: {', '.join(symbols)}")

            if stale_count > 0:
                print(f"    - 更新 {stale_count} 只数据过期的股票")
                if stale_count <= 20:
                    symbols = [s['symbol'] for s in self.stats['stale_stocks']]
                    print(f"      股票代码: {', '.join(symbols[:10])}" + ("..." if len(symbols) > 10 else ""))

            if failed_count > 0:
                print(f"    - 重试 {failed_count} 只抓取失败的股票")
                if failed_count <= 20:
                    symbols = [s['symbol'] for s in self.stats['failed_stocks_list']]
                    print(f"      股票代码: {', '.join(symbols[:10])}" + ("..." if len(symbols) > 10 else ""))

        # 数据完整性评分（简单计算）
        score = 100
        if self.stats['expected_stocks'] > 0:
            score -= (100 - self.stats['coverage_rate']) * 0.5

        score -= min(incomplete_count * 0.5, 20)
        score -= min(stale_count * 0.3, 15)
        score -= min(failed_count * 0.2, 10)

        score = max(score, 0)

        print(f"\n  [数据完整性评分] {score:.1f}/100")

        if score >= 90:
            print("  [优秀] 数据质量优秀")
        elif score >= 70:
            print("  [良好] 数据质量良好")
        elif score >= 50:
            print("  [警告] 数据质量一般，建议优化")
        else:
            print("  [严重] 数据质量较差，需要大量补抓")

    def export_results(self, output_file: str = 'data/verification_report.txt'):
        """导出验证结果到文件"""
        try:
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write("=" * 80 + "\n")
                f.write("=== A股全量数据验证报告 ===\n")
                f.write("=" * 80 + "\n\n")

                # 基本统计
                f.write("[基本统计]\n")
                f.write(f"  总记录数: {self.stats['total_records']:,}\n")
                f.write(f"  有数据股票数: {self.stats['stocks_with_data']:,}\n")
                f.write(f"  预期股票数: {self.stats['expected_stocks']:,}\n")
                f.write(f"  覆盖率: {self.stats['coverage_rate']:.2f}%\n")
                f.write(f"  数据日期范围: {self.stats['min_date']} 至 {self.stats['max_date']}\n\n")

                # 异常数据
                f.write("[异常数据]\n")
                incomplete_count = len(self.stats['incomplete_stocks'])
                stale_count = len(self.stats['stale_stocks'])
                f.write(f"  数据条数 < 100 的股票: {incomplete_count} 只\n")
                if incomplete_count > 0:
                    for stock in self.stats['incomplete_stocks']:
                        f.write(f"    - {stock['symbol']}: {stock['record_count']} 条\n")

                f.write(f"  最新数据非最近5个交易日的股票: {stale_count} 只\n")
                if stale_count > 0:
                    for stock in self.stats['stale_stocks']:
                        f.write(f"    - {stock['symbol']}: 最新日期 {stock['latest_date']}\n")

                # 失败日志
                f.write("\n[失败日志]\n")
                failed_count = self.stats['failed_stocks_count']
                f.write(f"  失败股票数量: {failed_count} 只\n")
                if failed_count > 0:
                    for stock in self.stats['failed_stocks_list']:
                        f.write(f"    - {stock['symbol']} {stock['name']}: {stock['error']}\n")

                f.write("\n" + "=" * 80 + "\n")
                f.write("报告生成时间: " + datetime.now().strftime('%Y-%m-%d %H:%M:%S') + "\n")
                f.write("=" * 80 + "\n")

            print(f"[成功] 验证报告已导出到: {output_file}")

        except Exception as e:
            print(f"[错误] 导出报告失败: {e}")


def main():
    """主函数"""
    try:
        verifier = DataVerifier()
        verifier.run_verification()
        verifier.export_results()
        verifier.close()

    except Exception as e:
        print(f"[错误] 验证过程异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()