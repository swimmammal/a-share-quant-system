#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
信号监控模块 - 实现四类监控信号

四类监控信号：
1. 月末调仓信号（每月最后交易日运行）
   - 新进股票、退出股票、持续持有列表
   - 换手率统计

2. 因子失效预警
   - ICIR绝对值 < 0.3 且连续2期为负 → 红色警告
   - ICIR相比过去6个月均值下降超过40% → 黄色提示

3. 持仓中途异常预警（每日可运行）
   - 单日跌幅 > 9%（接近跌停）
   - 5日累计跌幅 > 15%
   - 股票名称包含 "ST" 或 "*ST"
   - 最近5日无成交量（可能停牌）

4. 行业暴露监控
   - 单一行业持仓数量超过该池总数的 25% → 黄色警告，超过35% → 红色警告
   - 行业市值加权占比

运行模式：
  python signal_monitor.py          # 全量检查（信号1+2+3+4）
  python signal_monitor.py --daily  # 每日盘后：只跑信号3（持仓异常）
  python signal_monitor.py --pool small  # 指定池子全量检查

作者：Claude Code
日期：2026-03-29
"""

import pymysql
import pandas as pd
import numpy as np
import os
import sys
import argparse
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 编码处理：在Windows上设置UTF-8输出
if sys.platform == "win32":
    try:
        # 尝试设置控制台编码为UTF-8
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    except Exception:
        pass

# 平台检测：Windows上使用ASCII符号避免编码问题
IS_WINDOWS = sys.platform == "win32"

# 尝试导入 colorama，如果失败则使用无彩色输出
try:
    from colorama import init, Fore, Back, Style
    init(autoreset=True)
    HAS_COLORAMA = True
    logger.info("彩色终端支持已启用")
except ImportError:
    HAS_COLORAMA = False
    logger.warning("colorama未安装，将使用无彩色输出。安装命令: pip install colorama")
    # 创建虚拟颜色类
    class DummyColor:
        def __getattr__(self, name):
            return ""
    Fore = Back = Style = DummyColor()


class SignalMonitor:
    """信号监控器"""

    def __init__(self, pool: Optional[str] = None):
        """
        初始化信号监控器

        Args:
            pool: 指定池子（large/mid/small），None表示全部池子
        """
        # 数据库配置
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        # 监控配置
        self.pool = pool.lower() if pool else None

        # 信号统计
        self.signal_stats = {
            '正常': 0,
            '警告': 0,
            '严重': 0
        }

        # 数据库连接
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

    def execute_query(self, query: str, params: tuple = None) -> List[Dict]:
        """执行查询并返回结果列表"""
        if not self.connection:
            logger.error("数据库未连接")
            return []

        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query, params or ())
                return cursor.fetchall()
        except Exception as e:
            logger.error(f"查询执行失败: {e}\n查询: {query}\n参数: {params}")
            return []

    def print_section(self, title: str, color: str = Fore.CYAN):
        """打印信号区块标题"""
        separator = "=" * 80
        if HAS_COLORAMA:
            print(f"\n{color}{separator}")
            print(f"{title.center(80)}")
            print(f"{separator}{Style.RESET_ALL}")
        else:
            print(f"\n{separator}")
            print(f"{title.center(80)}")
            print(f"{separator}")

    def print_status(self, message: str, status: str = "正常"):
        """打印状态信息（带颜色）"""
        if status == "正常":
            color = Fore.GREEN
            symbol = "✓" if not IS_WINDOWS else "[OK]"
            self.signal_stats['正常'] += 1
        elif status == "警告":
            color = Fore.YELLOW
            symbol = "⚠" if not IS_WINDOWS else "[WARN]"
            self.signal_stats['警告'] += 1
        elif status == "严重":
            color = Fore.RED
            symbol = "✗" if not IS_WINDOWS else "[ERR]"
            self.signal_stats['严重'] += 1
        else:
            color = ""
            symbol = "•" if not IS_WINDOWS else "[INFO]"

        if HAS_COLORAMA:
            print(f"  {color}{symbol} {message}{Style.RESET_ALL}")
        else:
            print(f"  {symbol} {message}")

    def print_table(self, headers: List[str], rows: List[List], max_width: int = 80):
        """打印表格"""
        if not rows:
            print("  无数据")
            return

        # 计算列宽
        col_widths = []
        for i, header in enumerate(headers):
            max_len = len(str(header))
            for row in rows:
                max_len = max(max_len, len(str(row[i] if i < len(row) else "")))
            col_widths.append(min(max_len, 30))

        # 调整总宽度
        total_width = sum(col_widths) + len(col_widths) * 3 - 1
        if total_width > max_width:
            scale = max_width / total_width
            col_widths = [int(w * scale) for w in col_widths]

        # 打印表头
        header_line = ""
        for i, header in enumerate(headers):
            header_line += f" {str(header).ljust(col_widths[i])} |"
        print(f"  {header_line[:-1]}")

        # 打印分隔线
        sep_line = ""
        for width in col_widths:
            sep_line += f"-{'-' * width}-|"
        print(f"  {sep_line[:-1]}")

        # 打印数据行
        for row in rows:
            row_line = ""
            for i, cell in enumerate(row):
                cell_str = str(cell)
                if len(cell_str) > col_widths[i]:
                    cell_str = cell_str[:col_widths[i]-3] + "..."
                row_line += f" {cell_str.ljust(col_widths[i])} |"
            print(f"  {row_line[:-1]}")

    def signal1_portfolio_turnover(self):
        """信号1：月末调仓信号"""
        self.print_section("信号1：月末调仓信号（新进/退出/持续持有）")

        try:
            # 获取最新两期持仓日期
            date_query = """
                SELECT DISTINCT trade_date
                FROM stock_selection
                WHERE is_selected = 1
                ORDER BY trade_date DESC
                LIMIT 2
            """
            dates = self.execute_query(date_query)

            if len(dates) < 2:
                self.print_status("至少需要两期持仓数据才能计算调仓信号", "警告")
                return

            current_date = dates[0]['trade_date']
            previous_date = dates[1]['trade_date']

            self.print_status(f"当期持仓日: {current_date}, 上期持仓日: {previous_date}")

            # 获取各池持仓数据
            pools = [self.pool] if self.pool else ['large', 'mid', 'small']

            for pool in pools:
                # 获取当期持仓
                current_query = """
                    SELECT s.code, s.code_name, s.industry, s.neutralized_score, s.market_cap
                    FROM stock_selection s
                    WHERE s.trade_date = %s AND s.pool = %s AND s.is_selected = 1
                    ORDER BY s.rank_in_pool
                """
                current_stocks = self.execute_query(current_query, (current_date, pool))

                # 获取上期持仓
                previous_query = """
                    SELECT s.code, s.code_name, s.industry, s.neutralized_score, s.market_cap
                    FROM stock_selection s
                    WHERE s.trade_date = %s AND s.pool = %s AND s.is_selected = 1
                    ORDER BY s.rank_in_pool
                """
                previous_stocks = self.execute_query(previous_query, (previous_date, pool))

                current_set = {stock['code'] for stock in current_stocks}
                previous_set = {stock['code'] for stock in previous_stocks}

                # 计算调仓情况
                new_stocks = current_set - previous_set
                exit_stocks = previous_set - current_set
                hold_stocks = current_set & previous_set

                total_count = len(current_stocks)
                turnover_rate = len(new_stocks) / total_count if total_count > 0 else 0

                self.print_section(f"  池子: {pool.upper()}", Fore.WHITE)

                # 新进股票
                if new_stocks:
                    new_rows = []
                    for stock in current_stocks:
                        if stock['code'] in new_stocks:
                            new_rows.append([
                                stock['code'],
                                stock['code_name'][:10] if stock['code_name'] else '',
                                stock['industry'][:8] if stock['industry'] else '',
                                f"{stock['neutralized_score']:.3f}",
                                f"{float(stock['market_cap'])/1e8:.1f}亿"
                            ])
                    self.print_status(f"新进股票 ({len(new_stocks)}只):")
                    self.print_table(['代码', '名称', '行业', '得分', '市值'], new_rows)
                else:
                    self.print_status("无新进股票", "正常")

                # 退出股票
                if exit_stocks:
                    exit_rows = []
                    for stock in previous_stocks:
                        if stock['code'] in exit_stocks:
                            exit_rows.append([
                                stock['code'],
                                stock['code_name'][:10] if stock['code_name'] else '',
                                stock['industry'][:8] if stock['industry'] else '',
                                f"{stock['neutralized_score']:.3f}",
                                f"{float(stock['market_cap'])/1e8:.1f}亿"
                            ])
                    self.print_status(f"退出股票 ({len(exit_stocks)}只):")
                    self.print_table(['代码', '名称', '行业', '得分', '市值'], exit_rows)
                else:
                    self.print_status("无退出股票", "正常")

                # 持续持有
                if hold_stocks:
                    hold_rows = []
                    for stock in current_stocks:
                        if stock['code'] in hold_stocks:
                            hold_rows.append([
                                stock['code'],
                                stock['code_name'][:10] if stock['code_name'] else '',
                                stock['industry'][:8] if stock['industry'] else '',
                                f"{stock['neutralized_score']:.3f}",
                                f"{float(stock['market_cap'])/1e8:.1f}亿"
                            ])
                    self.print_status(f"持续持有 ({len(hold_stocks)}只):")
                    self.print_table(['代码', '名称', '行业', '得分', '市值'], hold_rows)

                # 换手率统计 - 按池子设置不同阈值
                if pool == 'small':
                    # 小盘池：换手率 > 35% → ERR（小盘流动性差、成本高，更严格）
                    status = "正常" if turnover_rate < 0.2 else "警告" if turnover_rate < 0.35 else "严重"
                else:
                    # 大盘和中盘池：换手率 > 50% → ERR
                    status = "正常" if turnover_rate < 0.3 else "警告" if turnover_rate < 0.5 else "严重"
                self.print_status(
                    f"换手率: {turnover_rate:.1%} (新进{len(new_stocks)}只/持仓{total_count}只)",
                    status
                )

        except Exception as e:
            logger.error(f"信号1执行失败: {e}")
            self.print_status(f"信号1执行失败: {e}", "严重")

    def signal2_factor_decay(self):
        """信号2：因子失效预警"""
        self.print_section("信号2：因子失效预警（ICIR监测）")

        try:
            pools = [self.pool] if self.pool else ['large', 'mid', 'small']

            for pool in pools:
                # 获取最近7个月的因子ICIR数据（本月+过去6个月）
                query = """
                    SELECT factor_name, trade_date, icir
                    FROM factor_icir
                    WHERE pool = %s
                    ORDER BY factor_name, trade_date DESC
                """
                results = self.execute_query(query, (pool,))

                if not results:
                    self.print_status(f"池子 {pool} 无因子ICIR数据", "警告")
                    continue

                # 按因子分组，并确保按时间倒序排列
                factor_data = {}
                for row in results:
                    factor = row['factor_name']
                    if factor not in factor_data:
                        factor_data[factor] = []
                    factor_data[factor].append(row)

                # 确保每个因子的数据按时间倒序排列
                for factor in factor_data:
                    factor_data[factor].sort(key=lambda x: x['trade_date'], reverse=True)

                self.print_section(f"  池子: {pool.upper()}", Fore.WHITE)

                # 分析每个因子
                rows = []
                for factor, data in factor_data.items():
                    if len(data) < 3:
                        continue

                    # 最近3个月的ICIR（本月、上月、上上月）
                    recent_data = data[:3]
                    recent_icirs = [row['icir'] for row in recent_data]

                    # 过去6个月的均值（排除本月，取第1到第6个月）
                    # data[0] 是本月，data[1:7] 是过去6个月（如果有足够数据）
                    historical_data = data[1:7] if len(data) >= 7 else []
                    if historical_data:
                        historical_icirs = [row['icir'] for row in historical_data]
                        historical_mean = np.mean(historical_icirs)
                    else:
                        historical_mean = 0

                    # 判断状态
                    status = "正常"
                    reason = ""

                    # 检查连续负值：ICIR绝对值<0.3且连续2期为负
                    negative_count = sum(1 for icir in recent_icirs if icir < 0)
                    if negative_count >= 2 and all(abs(icir) < 0.3 for icir in recent_icirs):
                        status = "严重"
                        reason = "连续2期ICIR<0且绝对值<0.3"

                    # 补充：检查高绝对值但持续同向为负的情况（连续3期ICIR均为负值且绝对值均>0.3）
                    if len(recent_icirs) >= 3:
                        all_negative_high = all(icir < -0.3 for icir in recent_icirs[:3])
                        if all_negative_high:
                            status = "严重"
                            reason = "连续3期高绝对值负ICIR，因子方向可能反转"

                    # 检查衰减：本月ICIR比过去6个月均值下降超过40%
                    if historical_data and abs(historical_mean) > 0.01:
                        current_icir = recent_icirs[0]  # 本月ICIR
                        # 方向要一致：检查符号是否相同
                        if historical_mean * current_icir > 0:  # 同号
                            # 计算衰减率：比较绝对值的下降
                            historical_abs = abs(historical_mean)
                            current_abs = abs(current_icir)
                            if historical_abs > 0:
                                decline_rate = (historical_abs - current_abs) / historical_abs
                                if decline_rate > 0.4:  # 下降超过40%
                                    if status == "正常":
                                        status = "警告"
                                    reason = f"ICIR衰减{decline_rate:.1%}"
                        # 如果符号不同，说明方向反转，可能更严重
                        elif historical_mean * current_icir < 0:
                            if status == "正常":
                                status = "警告"
                            reason = f"ICIR方向反转（{historical_mean:.3f} → {current_icir:.3f}）"

                    rows.append([
                        factor[:15],
                        f"{recent_icirs[0]:.3f}",
                        f"{recent_icirs[1]:.3f}" if len(recent_icirs) > 1 else "N/A",
                        f"{recent_icirs[2]:.3f}" if len(recent_icirs) > 2 else "N/A",
                        f"{historical_mean:.3f}" if historical_data else "N/A",
                        status,
                        reason
                    ])

                if rows:
                    self.print_status(f"因子状态分析 ({len(rows)}个因子):")
                    self.print_table(
                        ['因子', '本月ICIR', '上月ICIR', '上上月ICIR', '6月均值', '状态', '原因'],
                        rows
                    )
                else:
                    self.print_status("无足够数据进行因子状态分析", "警告")

        except Exception as e:
            logger.error(f"信号2执行失败: {e}")
            self.print_status(f"信号2执行失败: {e}", "严重")

    def signal3_position_alert(self):
        """信号3：持仓中途异常预警"""
        self.print_section("信号3：持仓中途异常预警（日频检查）")

        try:
            # 获取最新持仓日期
            date_query = """
                SELECT MAX(trade_date) as latest_date
                FROM stock_selection
                WHERE is_selected = 1
            """
            latest_date_result = self.execute_query(date_query)

            if not latest_date_result or not latest_date_result[0]['latest_date']:
                self.print_status("无持仓数据", "警告")
                return

            latest_date = latest_date_result[0]['latest_date']
            self.print_status(f"最新持仓日: {latest_date}")

            # 获取持仓股票
            positions_query = """
                SELECT DISTINCT s.code, s.code_name, s.pool
                FROM stock_selection s
                WHERE s.trade_date = %s AND s.is_selected = 1
            """
            positions = self.execute_query(positions_query, (latest_date,))

            if not positions:
                self.print_status("无持仓股票", "警告")
                return

            # 检查每个持仓股票
            alerts = []
            for pos in positions:
                code = pos['code']
                name = pos['code_name'] or ""
                pool = pos['pool']

                # 获取最近20个交易日行情
                price_query = """
                    SELECT trade_date, close, volume
                    FROM stock_daily
                    WHERE symbol = %s AND trade_date <= %s
                    ORDER BY trade_date DESC
                    LIMIT 20
                """
                price_data = self.execute_query(price_query, (code, latest_date))

                if len(price_data) < 5:
                    continue

                # 计算价格变化
                closes = [row['close'] for row in price_data]
                dates = [row['trade_date'] for row in price_data]

                # 1. 单日跌幅 > 9%
                daily_returns = []
                for i in range(min(5, len(closes)-1)):
                    if closes[i+1] > 0:
                        ret = (closes[i] - closes[i+1]) / closes[i+1]
                        daily_returns.append(ret)

                large_drop = any(ret < -0.09 for ret in daily_returns)

                # 2. 5日累计跌幅 > 15%
                if len(closes) >= 6:
                    five_day_return = (closes[0] - closes[5]) / closes[5]
                else:
                    five_day_return = 0

                # 3. ST股票检查
                is_st = "ST" in name or "*ST" in name

                # 4. 最近5日无成交量（可能停牌）
                volumes = [row['volume'] for row in price_data[:5]]
                no_volume = all(v == 0 for v in volumes)

                # 收集警报
                alert_reasons = []
                if large_drop:
                    alert_reasons.append("单日跌幅>9%")
                if five_day_return < -0.15:
                    alert_reasons.append(f"5日跌{abs(five_day_return):.1%}")
                if is_st:
                    alert_reasons.append("ST/*ST股票")
                if no_volume:
                    alert_reasons.append("连续5日无成交量")

                if alert_reasons:
                    alerts.append({
                        'code': code,
                        'name': name[:10],
                        'pool': pool,
                        'reasons': "、".join(alert_reasons),
                        '5日涨跌幅': f"{five_day_return:.1%}"
                    })

            if alerts:
                self.print_status(f"发现 {len(alerts)} 个异常持仓:", "严重")

                rows = []
                for alert in alerts:
                    rows.append([
                        alert['code'],
                        alert['name'],
                        alert['pool'],
                        alert['reasons'],
                        alert['5日涨跌幅']
                    ])

                self.print_table(['代码', '名称', '池子', '异常原因', '5日涨跌幅'], rows)

                # 建议
                self.print_status("建议:", "严重")
                self.print_status("1. 对于单日跌幅>9%的股票，检查是否有重大利空消息", "严重")
                self.print_status("2. ST/*ST股票考虑止损或调出持仓", "严重")
                self.print_status("3. 连续无成交量股票检查是否停牌", "严重")
            else:
                self.print_status("所有持仓股票状态正常", "正常")

        except Exception as e:
            logger.error(f"信号3执行失败: {e}")
            self.print_status(f"信号3执行失败: {e}", "严重")

    def signal4_industry_exposure(self):
        """信号4：行业暴露监控"""
        self.print_section("信号4：行业暴露监控")

        try:
            # 获取最新持仓日期
            date_query = """
                SELECT MAX(trade_date) as latest_date
                FROM stock_selection
                WHERE is_selected = 1
            """
            latest_date_result = self.execute_query(date_query)

            if not latest_date_result or not latest_date_result[0]['latest_date']:
                self.print_status("无持仓数据", "警告")
                return

            latest_date = latest_date_result[0]['latest_date']

            pools = [self.pool] if self.pool else ['large', 'mid', 'small']

            for pool in pools:
                # 获取持仓股票行业分布
                query = """
                    SELECT
                        s.industry,
                        COUNT(*) as stock_count,
                        SUM(s.market_cap) as total_cap,
                        GROUP_CONCAT(s.code_name ORDER BY s.rank_in_pool SEPARATOR ', ') as stock_names
                    FROM stock_selection s
                    WHERE s.trade_date = %s AND s.pool = %s AND s.is_selected = 1
                    GROUP BY s.industry
                    ORDER BY COUNT(*) DESC
                """
                industry_data = self.execute_query(query, (latest_date, pool))

                if not industry_data:
                    continue

                total_stocks = sum(row['stock_count'] for row in industry_data)
                total_cap = sum(row['total_cap'] or 0 for row in industry_data)

                self.print_section(f"  池子: {pool.upper()} (共{total_stocks}只股票)", Fore.WHITE)

                rows = []
                for row in industry_data:
                    industry = row['industry'] or "未知行业"
                    stock_count = row['stock_count']
                    cap = row['total_cap'] or 0

                    # 计算占比
                    count_pct = stock_count / total_stocks
                    cap_pct = float(cap) / float(total_cap) if total_cap > 0 else 0

                    # 判断状态
                    status = "正常"
                    if count_pct > 0.35:
                        status = "严重"
                    elif count_pct > 0.25:
                        status = "警告"

                    rows.append([
                        industry[:12],
                        stock_count,
                        f"{count_pct:.1%}",
                        f"{float(cap)/1e8:.1f}亿",
                        f"{cap_pct:.1%}",
                        status
                    ])

                if rows:
                    self.print_status(f"行业分布 (共{total_stocks}只股票):")
                    self.print_table(
                        ['行业', '股票数', '数量占比', '市值合计', '市值占比', '状态'],
                        rows
                    )

                    # 检查超限行业
                    severe_industries = [row[0] for row in rows if row[5] == "严重"]
                    warning_industries = [row[0] for row in rows if row[5] == "警告"]

                    if severe_industries:
                        self.print_status(
                            f"⚠ 行业过度集中: {', '.join(severe_industries)} 占比超过35%",
                            "严重"
                        )
                    if warning_industries:
                        self.print_status(
                            f"⚠ 行业集中度偏高: {', '.join(warning_industries)} 占比超过25%",
                            "警告"
                        )
                else:
                    self.print_status("无行业分布数据", "警告")

        except Exception as e:
            logger.error(f"信号4执行失败: {e}")
            self.print_status(f"信号4执行失败: {e}", "严重")

    def print_summary(self):
        """打印监控总结"""
        self.print_section("监控总结", Fore.MAGENTA)

        total = sum(self.signal_stats.values())
        if total == 0:
            print("  未执行任何监控信号")
            return

        if HAS_COLORAMA:
            normal_symbol = "✓" if not IS_WINDOWS else "[OK]"
            warn_symbol = "⚠" if not IS_WINDOWS else "[WARN]"
            error_symbol = "✗" if not IS_WINDOWS else "[ERR]"
            print(f"  {Fore.GREEN}{normal_symbol} 正常: {self.signal_stats['正常']} 项{Style.RESET_ALL}")
            print(f"  {Fore.YELLOW}{warn_symbol} 警告: {self.signal_stats['警告']} 项{Style.RESET_ALL}")
            print(f"  {Fore.RED}{error_symbol} 严重: {self.signal_stats['严重']} 项{Style.RESET_ALL}")
        else:
            normal_symbol = "✓" if not IS_WINDOWS else "[OK]"
            warn_symbol = "⚠" if not IS_WINDOWS else "[WARN]"
            error_symbol = "✗" if not IS_WINDOWS else "[ERR]"
            print(f"  {normal_symbol} 正常: {self.signal_stats['正常']} 项")
            print(f"  {warn_symbol} 警告: {self.signal_stats['警告']} 项")
            print(f"  {error_symbol} 严重: {self.signal_stats['严重']} 项")

        # 总体评估
        if self.signal_stats['严重'] > 0:
            overall = "严重"
            color = Fore.RED
        elif self.signal_stats['警告'] > 0:
            overall = "警告"
            color = Fore.YELLOW
        else:
            overall = "正常"
            color = Fore.GREEN

        if HAS_COLORAMA:
            print(f"\n  {color}总体评估: {overall}{Style.RESET_ALL}")
        else:
            print(f"\n  总体评估: {overall}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='股票信号监控系统')
    parser.add_argument('--pool', choices=['large', 'mid', 'small'],
                       help='指定池子检查（large/mid/small）')
    parser.add_argument('--daily', action='store_true',
                       help='每日盘后模式：只运行信号3（持仓异常预警）')
    parser.add_argument('--no-color', action='store_true',
                       help='禁用彩色输出')

    args = parser.parse_args()

    # 禁用彩色输出
    if args.no_color:
        global HAS_COLORAMA
        HAS_COLORAMA = False

    # 创建监控器
    monitor = SignalMonitor(pool=args.pool)

    if not monitor.connection:
        logger.error("数据库连接失败，无法进行监控")
        return 1

    try:
        if args.daily:
            # 每日盘后模式：只运行信号3
            monitor.signal3_position_alert()
        else:
            # 全量模式：运行所有信号
            monitor.signal1_portfolio_turnover()
            monitor.signal2_factor_decay()
            monitor.signal3_position_alert()
            monitor.signal4_industry_exposure()

        # 打印总结
        monitor.print_summary()

        return 0 if monitor.signal_stats['严重'] == 0 else 1

    except KeyboardInterrupt:
        logger.info("监控被用户中断")
        return 130
    except Exception as e:
        logger.error(f"监控执行失败: {e}")
        return 1
    finally:
        monitor.close()


if __name__ == '__main__':
    sys.exit(main())