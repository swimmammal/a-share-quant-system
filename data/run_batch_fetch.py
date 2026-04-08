#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量数据抓取启动脚本

功能：
1. 启动前显示预计信息
2. 询问用户确认
3. 支持Ctrl+C中断
4. 中断时保存进度，下次自动续跑
"""

import sys
import os
import time
from datetime import datetime

# 添加项目根目录到Python路径
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.batch_fetcher import BatchFetcher, BatchDataStorage


def get_database_info(storage: BatchDataStorage) -> str:
    """获取数据库信息字符串"""
    return f"{storage.host}:{storage.port}/{storage.database}.stock_daily"


def estimate_time(total_stocks: int) -> str:
    """
    估算抓取时间

    基于以下假设：
    - 每只股票平均处理时间：1.2秒（频率控制） + 数据处理时间
    - 每500只休息30秒
    - 网络波动和重试可能增加时间
    """
    # 基础处理时间（秒）
    base_time_per_stock = 1.2 + 0.3  # 1.2秒间隔 + 0.3秒数据处理
    base_total = total_stocks * base_time_per_stock

    # 休息时间（每500只休息30秒）
    rest_times = (total_stocks // 500) * 30

    total_seconds = base_total + rest_times

    # 转换为小时
    hours = total_seconds / 3600

    # 考虑网络波动和重试，给出范围
    min_hours = hours * 0.8
    max_hours = hours * 1.5

    return f"{min_hours:.1f}-{max_hours:.1f}"


def display_welcome_info(storage: BatchDataStorage, estimated_total: int):
    """显示欢迎信息和预计统计"""
    print("=" * 80)
    print("📈 A股全量数据批量抓取工具")
    print("=" * 80)
    print("")

    # 数据库信息
    db_info = get_database_info(storage)
    print(f"💾 数据存储位置: {db_info}")
    print(f"📅 数据时间范围: 2015-01-01 至 {datetime.now().strftime('%Y-%m-%d')}")
    print("")

    # 预计统计
    print("📊 预计统计:")
    print(f"  - 预计A股总数: {estimated_total:,} 只")

    time_range = estimate_time(estimated_total)
    print(f"  - 预计耗时范围: {time_range} 小时")

    # 计算大致完成时间
    start_time = time.time()
    avg_hours = (float(time_range.split('-')[0]) + float(time_range.split('-')[1])) / 2
    estimated_end = time.localtime(start_time + avg_hours * 3600)
    print(f"  - 预计完成时间: {time.strftime('%H:%M', estimated_end)}")
    print("")

    print("⚙️  配置说明:")
    print("  - 断点续跑: 自动跳过已有200条以上数据的股票")
    print("  - 频率控制: 每只股票间隔1.2秒，每500只休息30秒")
    print("  - 失败重试: 每只股票失败自动重试3次")
    print("  - 进度显示: 实时显示进度条、耗时、预计剩余时间")
    print("")
    print("⚠️  注意事项:")
    print("  - 确保网络连接稳定")
    print("  - 确保数据库连接正常")
    print("  - 程序运行期间请勿关闭终端")
    print("  - 支持Ctrl+C中断，中断后下次自动续跑")
    print("=" * 80)


def ask_confirmation() -> bool:
    """询问用户确认"""
    while True:
        response = input("\n确认开始批量抓取？(y/n): ").strip().lower()
        if response in ['y', 'yes', '是']:
            return True
        elif response in ['n', 'no', '否']:
            return False
        else:
            print("请输入 y 或 n")


def get_last_progress() -> int:
    """获取上次中断的进度（从进度日志中读取）"""
    progress_file = 'data/batch_progress.log'
    if not os.path.exists(progress_file):
        return 0

    try:
        with open(progress_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            if lines:
                # 读取最后一行
                last_line = lines[-1].strip()
                # 解析进度，格式如: [23.5%] 1175/5000 | sh.600519 贵州茅台
                import re
                match = re.search(r'\[.*?\]\s*(\d+)/\d+', last_line)
                if match:
                    return int(match.group(1))
    except Exception as e:
        print(f"读取进度日志失败: {e}")

    return 0


def save_progress(progress_line: str):
    """保存进度到日志文件"""
    try:
        os.makedirs('data', exist_ok=True)
        with open('data/batch_progress.log', 'a', encoding='utf-8') as f:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            f.write(f"[{timestamp}] {progress_line}\n")
    except Exception as e:
        print(f"保存进度日志失败: {e}")


def main():
    """主函数"""
    try:
        # 初始化存储（用于获取数据库信息）
        print("🔧 初始化数据库连接...")
        storage = BatchDataStorage()

        if not storage.connection:
            print("❌ 数据库连接失败，请检查环境变量配置")
            sys.exit(1)

        # 获取股票列表估计数量（实际运行时会重新获取）
        print("🔍 获取股票列表信息...")
        fetcher = BatchFetcher(storage)
        stocks = fetcher.get_all_stocks()

        if not stocks:
            print("❌ 无法获取股票列表，程序退出")
            sys.exit(1)

        estimated_total = len(stocks)

        # 显示欢迎信息
        display_welcome_info(storage, estimated_total)

        # 检查是否有中断进度
        last_progress = get_last_progress()
        if last_progress > 0:
            print(f"🔍 检测到上次中断进度: 已处理 {last_progress} 只股票")
            resume = input("是否从断点续跑？(y/n, 默认y): ").strip().lower()
            if resume in ['', 'y', 'yes', '是']:
                start_from = last_progress
                print(f"✅ 将从第 {start_from + 1} 只股票继续...")
            else:
                start_from = 0
                print("✅ 将从头开始重新抓取...")
        else:
            start_from = 0

        # 询问用户确认
        if not ask_confirmation():
            print("👋 用户取消，程序退出")
            fetcher.logout_baostock()
            sys.exit(0)

        print("")
        print("🚀 开始批量抓取...")
        print("📝 详细日志将实时显示，按 Ctrl+C 可中断")
        print("-" * 80)

        # 注册进度保存钩子（需要修改BatchFetcher以支持回调）
        # 由于BatchFetcher已经内置进度打印，我们可以通过包装器来保存进度
        original_print = print
        def print_with_save(*args, **kwargs):
            """包装print函数，保存进度日志"""
            message = ' '.join(str(arg) for arg in args)
            original_print(*args, **kwargs)

            # 如果消息包含进度信息，保存到日志
            if '█' in message or '%' in message:
                save_progress(message)

        # 替换print函数
        import builtins
        builtins.print = print_with_save

        # 运行批量抓取
        start_time = time.time()
        fetcher.run_batch_fetch(start_from=start_from, log_failed=True)
        end_time = time.time()

        # 恢复原来的print函数
        builtins.print = original_print

        # 打印总耗时
        total_seconds = end_time - start_time
        hours = int(total_seconds // 3600)
        minutes = int((total_seconds % 3600) // 60)
        seconds = int(total_seconds % 60)

        print("=" * 80)
        print(f"🎉 批量抓取完成！总耗时: {hours}时{minutes}分{seconds}秒")
        print("=" * 80)

        # 清理进度日志文件
        try:
            if os.path.exists('data/batch_progress.log'):
                os.remove('data/batch_progress.log')
                print("🗑️  已清理进度日志文件")
        except Exception as e:
            print(f"清理进度日志失败: {e}")

        # 登出baostock
        fetcher.logout_baostock()

    except KeyboardInterrupt:
        print("\n\n⚠️  用户中断操作")
        print("📊 进度已保存，下次运行将自动从断点续跑")
        print("👋 程序退出")
        sys.exit(0)

    except Exception as e:
        print(f"\n❌ 程序异常: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()