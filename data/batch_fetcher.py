#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量数据抓取模块 - 全量A股数据抓取

实现断点续跑、频率控制、进度显示等功能
"""

import baostock as bs
import pandas as pd
import time
import sys
import os
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional
import warnings

# 导入现有数据存储模块
from data_storage import DataStorage


class BatchDataStorage(DataStorage):
    """批量数据存储，扩展支持turn字段"""

    def __init__(self):
        super().__init__()
        # 确保stock_daily表有turn字段
        self._ensure_turn_field()

    def _ensure_turn_field(self):
        """确保stock_daily表有turn字段"""
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                # 检查turn字段是否存在
                cursor.execute("""
                    SELECT COUNT(*) as count FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = %s
                    AND TABLE_NAME = 'stock_daily'
                    AND COLUMN_NAME = 'turn'
                """, (self.database,))
                result = cursor.fetchone()

                if result and result['count'] == 0:
                    # 添加turn字段
                    cursor.execute("""
                        ALTER TABLE stock_daily
                        ADD COLUMN turn DECIMAL(10, 4) NULL DEFAULT NULL AFTER volume
                    """)
                    self.connection.commit()
                    print("[成功] stock_daily表已添加turn字段")

        except Exception as e:
            print(f"检查/添加turn字段失败: {e}")

    def save_daily_data_with_turn(self, symbol: str, df: pd.DataFrame) -> Tuple[bool, int]:
        """
        保存日线数据（包含turn字段）

        Parameters:
        -----------
        symbol : str
            股票代码，格式如 'sh.600519'
        df : pandas.DataFrame
            日线数据，必须包含以下列:
            - open: 开盘价
            - high: 最高价
            - low: 最低价
            - close: 收盘价
            - volume: 成交量
            - turn: 换手率（可选）

        Returns:
        --------
        Tuple[bool, int]
            (是否保存成功, 保存的数据条数)
        """
        if not self.connection or df is None or df.empty:
            return False, 0

        try:
            saved_count = 0
            with self.connection.cursor() as cursor:
                # 检查df是否有turn列
                has_turn = 'turn' in df.columns

                if has_turn:
                    sql = """
                        INSERT INTO stock_daily (symbol, trade_date, open, high, low, close, volume, turn)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                        open = VALUES(open),
                        high = VALUES(high),
                        low = VALUES(low),
                        close = VALUES(close),
                        volume = VALUES(volume),
                        turn = VALUES(turn)
                    """
                else:
                    sql = """
                        INSERT INTO stock_daily (symbol, trade_date, open, high, low, close, volume)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                        open = VALUES(open),
                        high = VALUES(high),
                        low = VALUES(low),
                        close = VALUES(close),
                        volume = VALUES(volume)
                    """

                for idx, row in df.iterrows():
                    # 确保索引是日期格式
                    if isinstance(idx, pd.Timestamp):
                        trade_date = idx.date()
                    else:
                        trade_date = idx

                    if has_turn:
                        cursor.execute(sql, (
                            symbol,
                            trade_date,
                            float(row.get('open', 0)),
                            float(row.get('high', 0)),
                            float(row.get('low', 0)),
                            float(row.get('close', 0)),
                            int(row.get('volume', 0)),
                            float(row.get('turn', 0))
                        ))
                    else:
                        cursor.execute(sql, (
                            symbol,
                            trade_date,
                            float(row.get('open', 0)),
                            float(row.get('high', 0)),
                            float(row.get('low', 0)),
                            float(row.get('close', 0)),
                            int(row.get('volume', 0))
                        ))
                    saved_count += 1

                self.connection.commit()
                return True, saved_count

        except Exception as e:
            print(f"保存日线数据失败: {e}")
            return False, 0

    def get_stock_count(self, symbol: str) -> int:
        """获取指定股票在数据库中的数据条数"""
        if not self.connection:
            return 0

        try:
            with self.connection.cursor() as cursor:
                sql = "SELECT COUNT(*) as count FROM stock_daily WHERE symbol = %s"
                cursor.execute(sql, (symbol,))
                result = cursor.fetchone()
                return result['count'] if result else 0
        except Exception as e:
            print(f"查询股票数据条数失败: {e}")
            return 0


class BatchFetcher:
    """批量数据抓取器"""

    def __init__(self, storage: BatchDataStorage = None):
        """
        初始化批量抓取器

        Parameters:
        -----------
        storage : BatchDataStorage, optional
            数据存储实例，如果为None则创建新的
        """
        self.storage = storage or BatchDataStorage()
        self.baostock_logged_in = False

        # 统计信息
        self.stats = {
            'total': 0,
            'success': 0,
            'skipped': 0,
            'failed': 0,
            'start_time': None,
            'failed_stocks': []
        }

    def login_baostock(self) -> bool:
        """登录baostock"""
        if self.baostock_logged_in:
            return True

        try:
            lg = bs.login()
            if lg.error_code != '0':
                print(f"[错误] baostock登录失败: {lg.error_msg}")
                return False

            self.baostock_logged_in = True
            print("[成功] baostock登录成功")
            return True
        except Exception as e:
            print(f"[错误] baostock登录异常: {e}")
            return False

    def logout_baostock(self):
        """登出baostock"""
        if self.baostock_logged_in:
            try:
                bs.logout()
                self.baostock_logged_in = False
                print("[成功] baostock已登出")
            except Exception as e:
                print(f"[错误] baostock登出异常: {e}")

    def debug_stock_basic(self):
        """调试函数：打印bs.query_stock_basic()返回的原始字段名和前5条数据"""
        print("[调试] 调试模式：打印bs.query_stock_basic()原始数据")

        if not self.login_baostock():
            print("[错误] 无法登录baostock")
            return

        try:
            rs = bs.query_stock_basic()
            if rs.error_code != '0':
                print(f"[错误] 获取股票列表失败: {rs.error_msg}")
                return

            # 打印字段名
            print("[列表] 字段名列表:")
            for i, field in enumerate(rs.fields):
                print(f"  [{i}] {field}")

            print("\n[统计] 前5条原始数据:")
            count = 0
            while (rs.error_code == '0') & rs.next() and count < 5:
                stock = rs.get_row_data()
                print(f"\n记录 #{count + 1}:")
                for i, (field, value) in enumerate(zip(rs.fields, stock)):
                    print(f"  {field}: {value!r} (索引 {i})")
                count += 1

            print(f"\n[成功] 调试完成，共显示了 {count} 条记录")

        except Exception as e:
            print(f"[错误] 调试异常: {e}")
            import traceback
            traceback.print_exc()

    def get_all_stocks(self) -> List[Dict]:
        """
        获取全量A股列表

        Returns:
        --------
        List[Dict]
            股票列表，每个元素包含:
            - code: 股票代码，如 'sh.600519'
            - code_name: 股票名称，如 '贵州茅台'
            - type: 类型，'1'=A股
            - status: 状态，'1'=上市中
        """
        print("[列表] 正在获取全量A股列表...")

        if not self.login_baostock():
            return []

        try:
            # 获取股票基本信息
            rs = bs.query_stock_basic()
            if rs.error_code != '0':
                print(f"[错误] 获取股票列表失败: {rs.error_msg}")
                return []

            stocks = []
            while (rs.error_code == '0') & rs.next():
                stock = rs.get_row_data()

                # 根据实际字段索引获取数据
                # 字段顺序为: code, code_name, ipoDate, outDate, type, status
                stocks.append({
                    'code': stock[0],        # 证券代码
                    'code_name': stock[1],   # 证券名称
                    'type': stock[4],        # 类型（'1'=A股）
                    'status': stock[5]       # 状态（'1'=上市中）
                })

            # 筛选A股且上市中的股票
            a_stocks = [
                s for s in stocks
                if s['type'] == '1' and s['status'] == '1'
            ]

            print(f"[统计] 共获取 {len(stocks)} 只股票，其中A股上市中 {len(a_stocks)} 只")

            # 打印前5只A股信息
            if a_stocks:
                print("[调试] 前5只A股:")
                for i, s in enumerate(a_stocks[:5]):
                    print(f"  {i+1}. {s['code']} {s['code_name']}")

            return a_stocks

        except Exception as e:
            print(f"[错误] 获取股票列表异常: {e}")
            import traceback
            traceback.print_exc()
            return []

    def should_skip_stock(self, symbol: str) -> Tuple[bool, int]:
        """
        检查是否应该跳过该股票（断点续跑）

        Returns:
        --------
        Tuple[bool, int]
            (是否跳过, 已有数据条数)
        """
        count = self.storage.get_stock_count(symbol)

        # 如果已有2000条以上数据，视为已抓取完成
        # 2015年至今约2700个交易日，正常股票应有2000条以上
        if count >= 2000:
            return True, count

        return False, count

    def fetch_single_stock(self, symbol: str, stock_name: str = None, max_retries: int = 3) -> Tuple[bool, int, str]:
        """
        抓取单只股票数据

        Parameters:
        -----------
        symbol : str
            股票代码，如 'sh.600519'
        stock_name : str, optional
            股票名称，用于显示
        max_retries : int
            最大重试次数

        Returns:
        --------
        Tuple[bool, int, str]
            (是否成功, 获取数据条数, 错误信息)
        """
        if not self.login_baostock():
            return False, 0, "baostock未登录"

        stock_name_display = stock_name or symbol

        for attempt in range(max_retries):
            try:
                # 获取2015年至今的数据
                start_date = "2015-01-01"
                end_date = datetime.now().strftime("%Y-%m-%d")

                # 查询历史数据（包含换手率）
                rs = bs.query_history_k_data_plus(
                    symbol,
                    "date,open,high,low,close,volume,turn",
                    start_date=start_date,
                    end_date=end_date,
                    frequency="d",
                    adjustflag="2"  # 前复权
                )

                if rs.error_code != '0':
                    error_msg = f"查询失败: {rs.error_msg}"
                    if attempt < max_retries - 1:
                        time.sleep(2)
                        continue
                    return False, 0, error_msg

                # 转换为DataFrame
                data_list = []
                while (rs.error_code == '0') & rs.next():
                    data_list.append(rs.get_row_data())

                if not data_list:
                    return True, 0, "无数据"

                df = pd.DataFrame(data_list, columns=rs.fields)

                # 转换数据类型
                df['date'] = pd.to_datetime(df['date'])
                df['open'] = pd.to_numeric(df['open'])
                df['high'] = pd.to_numeric(df['high'])
                df['low'] = pd.to_numeric(df['low'])
                df['close'] = pd.to_numeric(df['close'])
                df['volume'] = pd.to_numeric(df['volume'])
                df['turn'] = pd.to_numeric(df['turn'])

                # 设置日期为索引
                df.set_index('date', inplace=True)
                df.sort_index(inplace=True)

                # 数据清洗 - 移除NaN值并转换类型
                df = df.dropna(subset=['open','high','low','close','volume'])
                df['turn'] = df['turn'].fillna(0)

                # 转换类型
                df['volume'] = df['volume'].astype(float).astype(int)
                df['turn'] = df['turn'].astype(float)

                # 保存数据
                success, saved_count = self.storage.save_daily_data_with_turn(symbol, df)
                if not success:
                    return False, 0, "保存数据失败"

                return True, saved_count, ""

            except Exception as e:
                error_msg = f"异常: {str(e)}"
                if attempt < max_retries - 1:
                    time.sleep(2)
                    continue
                return False, 0, error_msg

        return False, 0, "重试次数用尽"

    def format_progress(self, current: int, total: int, symbol: str,
                       stock_name: str, fetched_rows: int, elapsed: float) -> str:
        """
        格式化进度显示

        Returns:
        --------
        str
            进度字符串
        """
        percentage = (current / total) * 100 if total > 0 else 0

        # 已耗时
        elapsed_str = self._format_time(elapsed)

        # 预计剩余时间
        if current > 0:
            time_per_stock = elapsed / current
            remaining = time_per_stock * (total - current)
            remaining_str = self._format_time(remaining)
        else:
            remaining_str = "未知"

        # 进度条
        bar_length = 30
        filled_length = int(bar_length * current // total)
        bar = '█' * filled_length + '░' * (bar_length - filled_length)

        stock_display = stock_name if stock_name else symbol

        return (
            f"[{bar}] {percentage:5.1f}% | "
            f"{current}/{total} | "
            f"{symbol} {stock_display} | "
            f"获取{fetched_rows}条 | "
            f"已耗时: {elapsed_str} | "
            f"预计剩余: {remaining_str}"
        )

    def _format_time(self, seconds: float) -> str:
        """格式化时间（秒 -> 时分秒）"""
        if seconds < 60:
            return f"{int(seconds)}秒"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            secs = int(seconds % 60)
            return f"{minutes}分{secs}秒"
        else:
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            return f"{hours}时{minutes}分"

    def run_batch_fetch(self, start_from: int = 0, log_failed: bool = True):
        """
        运行批量抓取

        Parameters:
        -----------
        start_from : int
            从第几只股票开始（用于断点续跑）
        log_failed : bool
            是否记录失败股票到文件
        """
        # 获取股票列表
        stocks = self.get_all_stocks()
        if not stocks:
            print("[错误] 无法获取股票列表，程序退出")
            return

        total = len(stocks)
        self.stats['total'] = total
        self.stats['start_time'] = time.time()

        print(f"[开始] 开始批量抓取，共 {total} 只A股")
        print(f"[日期] 数据范围: 2015-01-01 至 {datetime.now().strftime('%Y-%m-%d')}")
        print(f"[时间]️  预计耗时: 4-8小时（每只股票间隔1.2秒）")
        print(f"[存储] 数据将存入: {self.storage.database}.stock_daily 表")
        print("-" * 80)

        # 创建失败日志目录
        if log_failed:
            os.makedirs('data', exist_ok=True)

        # 批量抓取
        for i, stock in enumerate(stocks[start_from:], start=start_from):
            symbol = stock['code']
            stock_name = stock['code_name']

            # 断点续跑检查
            skip, existing_count = self.should_skip_stock(symbol)
            if skip:
                self.stats['skipped'] += 1
                print(f"[跳过]️  跳过 {symbol} {stock_name}（已有{existing_count}条数据）")
                continue

            # 抓取数据
            success, fetched_rows, error_msg = self.fetch_single_stock(symbol, stock_name)

            # 更新统计
            if success:
                self.stats['success'] += 1
            else:
                self.stats['failed'] += 1
                self.stats['failed_stocks'].append({
                    'symbol': symbol,
                    'name': stock_name,
                    'error': error_msg
                })

                if log_failed:
                    self._log_failed_stock(symbol, stock_name, error_msg)

            # 进度显示
            elapsed = time.time() - self.stats['start_time']
            progress_str = self.format_progress(
                i + 1, total, symbol, stock_name, fetched_rows, elapsed
            )
            print(progress_str)

            # 频率控制
            # 1. 每只股票间隔1.2秒（遵守baostock频率限制）
            time.sleep(1.2)

            # 2. 每500只后额外休息30秒
            if (i + 1) % 500 == 0:
                print(f"[暂停]️  已处理 {i + 1} 只股票，休息30秒...")
                time.sleep(30)

        # 完成统计
        self._print_summary()

    def _log_failed_stock(self, symbol: str, name: str, error: str):
        """记录失败股票到日志文件"""
        try:
            with open('data/failed_stocks.log', 'a', encoding='utf-8') as f:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"[{timestamp}] {symbol} {name} | 错误: {error}\n")
        except Exception as e:
            print(f"[错误] 记录失败股票日志失败: {e}")

    def _print_summary(self):
        """打印汇总统计"""
        elapsed = time.time() - self.stats['start_time']
        elapsed_str = self._format_time(elapsed)

        print("\n" + "=" * 80)
        print("[统计] 批量抓取完成!")
        print("=" * 80)
        print(f"[成功] 成功: {self.stats['success']}只")
        print(f"[跳过]️  跳过: {self.stats['skipped']}只（已有数据）")
        print(f"[错误] 失败: {self.stats['failed']}只")

        if self.stats['failed'] > 0:
            print(f"[日志] 失败列表详见: data/failed_stocks.log")

        print(f"[时间]️  总耗时: {elapsed_str}")
        print("=" * 80)

        # 失败股票详情（最多显示10个）
        if self.stats['failed'] > 0 and self.stats['failed'] <= 10:
            print("失败详情:")
            for failed in self.stats['failed_stocks']:
                print(f"  {failed['symbol']} {failed['name']}: {failed['error']}")


def main():
    """主函数 - 批量抓取入口"""
    print("=" * 80)
    print("=== A股全量数据批量抓取工具 ===")
    print("=" * 80)

    try:
        fetcher = BatchFetcher()

        # 注册Ctrl+C中断处理
        import signal
        def signal_handler(sig, frame):
            print("\n\n[警告] 用户中断，正在退出...")
            fetcher.logout_baostock()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)

        # 运行批量抓取
        fetcher.run_batch_fetch()

        # 登出baostock
        fetcher.logout_baostock()

    except Exception as e:
        print(f"[错误] 程序异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()