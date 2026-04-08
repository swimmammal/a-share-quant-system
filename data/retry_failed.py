#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
失败股票重试脚本 - 带断点续传功能

功能：
1. 读取 data/failed_stocks.log，提取股票代码
2. 读取 data/retry_success.log（已成功列表），避免重复处理
3. 检查数据库已有数据量，决定是否删除重抓
4. 实现真正的断点续传：每成功一只立即记录
"""

import os
import re
import time
import sys
from datetime import datetime
from typing import Set, List, Dict, Tuple

# 导入批量抓取模块
try:
    # 相对导入（当作为模块运行时）
    from .batch_fetcher import BatchFetcher, BatchDataStorage
except ImportError:
    # 绝对导入（当直接运行时）
    from batch_fetcher import BatchFetcher, BatchDataStorage


class RetryFetcher(BatchFetcher):
    """失败股票重试抓取器（带断点续传）"""

    def __init__(self, storage=None):
        """初始化重试抓取器"""
        super().__init__(storage)

        # 重试配置
        self.retry_config = {
            'request_interval': 2.0,      # 每次请求间隔（秒）
            'max_retries': 5,             # 最大重试次数
            'batch_size': 500,            # 每批次大小
            'batch_pause': 60,            # 批次间隔（秒）
        }

        # 统计信息
        self.stats = {
            'total': 0,                   # 总待处理股票数
            'success': 0,                 # 本次成功数
            'failed': 0,                  # 本次失败数
            'skipped': 0,                 # 跳过（已有2000+条数据）
            'deleted_and_retried': 0,     # 删除后重试
            'start_time': None,
            'already_done': 0,            # 之前已成功的数量
        }

    def extract_symbols_from_log(self, log_file: str) -> Set[str]:
        """
        从失败日志文件中提取股票代码集合

        Returns:
        --------
        Set[str]
            股票代码集合，如 {'sh.600000', 'sh.600006', ...}
        """
        symbols = set()

        if not os.path.exists(log_file):
            print(f"[错误] 失败日志文件不存在: {log_file}")
            return symbols

        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue

                    # 解析日志行格式: [timestamp] symbol name | 错误: error
                    if '|' in line:
                        # 分割股票信息和错误信息
                        parts = line.split('|', 1)
                        stock_info = parts[0].strip()

                        # 提取时间戳和股票信息
                        # 格式: [2026-03-17 12:18:25] sh.600000 浦发银行
                        match = re.match(r'^\[.*?\]\s+(.+)$', stock_info)
                        if match:
                            content = match.group(1).strip()
                            # 按空格分割，第一个是symbol
                            tokens = content.split(' ', 1)
                            if tokens:
                                symbol = tokens[0]
                                symbols.add(symbol)

            print(f"[列表] 从失败日志中提取到 {len(symbols)} 只股票代码")
            return symbols

        except Exception as e:
            print(f"[错误] 解析失败日志文件异常: {e}")
            import traceback
            traceback.print_exc()
            return set()

    def load_success_symbols(self, success_log: str) -> Set[str]:
        """
        加载已成功处理的股票代码集合

        Returns:
        --------
        Set[str]
            已成功处理的股票代码集合
        """
        symbols = set()

        if not os.path.exists(success_log):
            print(f"[信息] 成功日志文件不存在，将创建: {success_log}")
            return symbols

        try:
            with open(success_log, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        symbols.add(line)

            print(f"[列表] 从成功日志中加载 {len(symbols)} 只已处理股票")
            return symbols

        except Exception as e:
            print(f"[错误] 读取成功日志异常: {e}")
            return set()

    def log_success(self, symbol: str, success_log: str = 'data/retry_success.log'):
        """
        记录成功处理的股票代码
        立即写入文件，确保断点续传
        """
        try:
            # 确保目录存在
            os.makedirs(os.path.dirname(success_log), exist_ok=True)

            with open(success_log, 'a', encoding='utf-8') as f:
                f.write(f"{symbol}\n")

        except Exception as e:
            print(f"[错误] 记录成功日志失败: {e}")

    def log_still_failed(self, symbol: str, name: str, error: str):
        """
        记录仍然失败的股票到日志文件
        """
        try:
            log_file = 'data/still_failed.log'
            os.makedirs('data', exist_ok=True)

            with open(log_file, 'a', encoding='utf-8') as f:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"[{timestamp}] {symbol} {name} | 错误: {error}\n")
        except Exception as e:
            print(f"[错误] 记录失败股票日志失败: {e}")

    def get_stock_name(self, symbol: str, failed_log: str = 'data/failed_stocks.log') -> str:
        """
        从失败日志中获取股票名称
        """
        try:
            if not os.path.exists(failed_log):
                return symbol

            with open(failed_log, 'r', encoding='utf-8') as f:
                for line in f:
                    if symbol in line:
                        # 格式: [timestamp] symbol name | 错误: error
                        match = re.match(r'^\[.*?\]\s+(.+?)\s+(.+?)\s+\|', line)
                        if match:
                            return match.group(2)
            return symbol
        except Exception as e:
            print(f"[警告] 获取股票名称失败: {e}")
            return symbol

    def delete_stock_data(self, symbol: str) -> bool:
        """
        删除指定股票的所有数据
        用于数据不完整（1-1999条）的情况
        """
        if not self.storage.connection:
            return False

        try:
            with self.storage.connection.cursor() as cursor:
                # 删除stock_daily表中的数据
                cursor.execute("DELETE FROM stock_daily WHERE symbol = %s", (symbol,))
                deleted_count = cursor.rowcount
                self.storage.connection.commit()
                print(f"[删除] 已删除 {symbol} 的 {deleted_count} 条旧数据")
                return True
        except Exception as e:
            print(f"[错误] 删除股票数据失败: {e}")
            return False

    def process_stock(self, symbol: str, stock_name: str) -> Tuple[bool, str]:
        """
        处理单只股票
        返回: (是否成功, 错误信息)
        """
        # 1. 检查数据库已有数据量
        count = self.storage.get_stock_count(symbol)

        # 2. 根据数据量决定处理策略
        if count >= 2000:
            # 已有2000+条数据，视为已完整，直接跳过并记录成功
            print(f"[跳过] {symbol} {stock_name} 已有 {count} 条数据，跳过")
            self.stats['skipped'] += 1
            return True, f"已有{count}条数据"

        elif 1 <= count <= 1999:
            # 数据不完整，删除后重新抓取
            print(f"[重抓] {symbol} {stock_name} 有 {count} 条数据，删除后重新抓取")
            if self.delete_stock_data(symbol):
                self.stats['deleted_and_retried'] += 1
            else:
                return False, "删除旧数据失败"

        else:
            # 0条数据，直接抓取
            print(f"[抓取] {symbol} {stock_name} 无数据，开始抓取")

        # 3. 抓取数据（使用5次重试）
        success, fetched_rows, error_msg = super().fetch_single_stock(
            symbol, stock_name, max_retries=self.retry_config['max_retries']
        )

        return success, error_msg

    def run_retry(self):
        """运行重试程序（主逻辑）"""
        print("=" * 80)
        print("=== 失败股票重试工具（带断点续传）===")
        print("=" * 80)

        # 1. 加载失败股票列表
        failed_symbols = self.extract_symbols_from_log('data/failed_stocks.log')
        if not failed_symbols:
            print("[错误] 没有失败股票需要处理")
            return

        # 2. 加载已成功股票列表
        success_log = 'data/retry_success.log'
        already_done = self.load_success_symbols(success_log)
        self.stats['already_done'] = len(already_done)

        # 3. 计算待处理股票
        todo_symbols = failed_symbols - already_done
        self.stats['total'] = len(todo_symbols)

        print(f"[统计] 总失败股票: {len(failed_symbols)} 只")
        print(f"[统计] 已处理完成: {len(already_done)} 只")
        print(f"[统计] 待处理: {len(todo_symbols)} 只")
        print()

        if not todo_symbols:
            print("[完成] 所有失败股票已处理完成！")
            return

        # 4. 询问确认
        print(f"[配置] 请求间隔: {self.retry_config['request_interval']}秒")
        print(f"[配置] 最大重试次数: {self.retry_config['max_retries']}次")
        print(f"[配置] 预计耗时: {len(todo_symbols) * 2 / 60:.1f} 分钟")
        print()

        # 5. 登录baostock
        if not self.login_baostock():
            print("[错误] baostock登录失败，程序退出")
            return

        try:
            # 6. 处理待处理股票
            self.stats['start_time'] = time.time()
            processed = 0

            for i, symbol in enumerate(todo_symbols):
                processed += 1
                stock_name = self.get_stock_name(symbol)

                # 显示进度
                progress = (processed / len(todo_symbols)) * 100
                print(f"\n[{processed}/{len(todo_symbols)}] {progress:.1f}% - {symbol} {stock_name}")

                # 处理股票
                success, error_msg = self.process_stock(symbol, stock_name)

                # 更新统计
                if success:
                    self.stats['success'] += 1
                    # 立即记录成功（关键：断点续传）
                    self.log_success(symbol, success_log)
                    print(f"[成功] {symbol} 处理完成")
                else:
                    self.stats['failed'] += 1
                    self.log_still_failed(symbol, stock_name, error_msg)
                    print(f"[失败] {symbol}: {error_msg}")

                # 频率控制
                if processed < len(todo_symbols):  # 最后一只股票不需要等待
                    time.sleep(self.retry_config['request_interval'])

                # 批次暂停
                if processed % self.retry_config['batch_size'] == 0 and processed < len(todo_symbols):
                    print(f"[暂停] 已处理 {processed} 只股票，休息{self.retry_config['batch_pause']}秒...")
                    time.sleep(self.retry_config['batch_pause'])

            # 7. 打印统计摘要
            self._print_summary()

        finally:
            # 8. 登出baostock
            self.logout_baostock()

    def _print_summary(self):
        """打印汇总统计"""
        elapsed = time.time() - self.stats['start_time']
        elapsed_str = self._format_time(elapsed)

        print("\n" + "=" * 80)
        print("[统计] 失败股票重试完成!")
        print("=" * 80)
        print(f"[总计] 本次处理: {self.stats['total']} 只")
        print(f"[成功] 成功处理: {self.stats['success']} 只")
        print(f"[失败] 仍然失败: {self.stats['failed']} 只")
        print(f"[跳过] 数据完整跳过: {self.stats['skipped']} 只")
        print(f"[重抓] 删除重抓: {self.stats['deleted_and_retried']} 只")
        print(f"[累计] 之前已成功: {self.stats['already_done']} 只")

        success_rate = (self.stats['success'] / self.stats['total'] * 100) if self.stats['total'] > 0 else 0
        print(f"[成功率] 本次成功率: {success_rate:.2f}%")

        total_processed = self.stats['already_done'] + self.stats['success'] + self.stats['skipped']
        total_failed = len(self.extract_symbols_from_log('data/failed_stocks.log'))
        overall_progress = (total_processed / total_failed * 100) if total_failed > 0 else 0
        print(f"[进度] 总体进度: {overall_progress:.1f}% ({total_processed}/{total_failed})")

        print(f"[时间] 本次耗时: {elapsed_str}")
        print("=" * 80)

        if self.stats['failed'] > 0:
            print(f"[日志] 仍然失败列表详见: data/still_failed.log")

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


def main():
    """主函数"""
    try:
        # 初始化重试抓取器
        retry_fetcher = RetryFetcher()

        # 注册Ctrl+C中断处理
        import signal
        def signal_handler(sig, frame):
            print("\n\n[警告] 用户中断，正在退出...")
            retry_fetcher.logout_baostock()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)

        # 运行重试程序
        retry_fetcher.run_retry()

        print("\n[完成] 失败股票重试程序执行完毕")

    except Exception as e:
        print(f"[错误] 程序异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()