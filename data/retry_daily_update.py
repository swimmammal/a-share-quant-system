#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重试日线数据更新脚本
读取 daily_update_failed.log，对失败的股票重新抓取最近30天数据
"""

import baostock as bs
import pymysql
import pandas as pd
from datetime import datetime, timedelta
import time
import os
import sys
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

class DailyUpdateRetry:
    """日线数据更新重试器"""

    def __init__(self):
        """初始化"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 日志文件
        self.failed_log = 'daily_update_failed.log'
        self.success_log = 'retry_success.log'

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
            print(f"数据库连接成功: {self.database}")
            return True
        except Exception as e:
            print(f"数据库连接失败: {e}")
            self.connection = None
            return False

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            self.connection.close()
            print("数据库连接已关闭")

    def read_failed_stocks(self):
        """
        读取失败股票列表

        Returns:
        --------
        list
            股票代码列表，如 ['sz.000665', 'sz.000668', ...]
        """
        if not os.path.exists(self.failed_log):
            print(f"失败日志文件不存在: {self.failed_log}")
            return []

        stocks = []
        try:
            with open(self.failed_log, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        # 格式: sz.000665|2026-03-20|数据抓取或更新失败|2026-03-22 19:00:05
                        parts = line.split('|')
                        if len(parts) >= 1:
                            symbol = parts[0]
                            stocks.append(symbol)
        except Exception as e:
            print(f"读取失败日志文件失败: {e}")

        # 去重
        stocks = list(dict.fromkeys(stocks))
        print(f"读取到 {len(stocks)} 只失败股票")
        return stocks

    def fetch_stock_data(self, symbol, days=30):
        """
        抓取股票最近N天的日线数据（包含估值指标）

        Parameters:
        -----------
        symbol : str
            股票代码，如 'sz.000665'
        days : int
            天数，默认30天

        Returns:
        --------
        pandas.DataFrame or None
            股票数据，包含列：date, open, high, low, close, volume, turn, peTTM, pbMRQ, psTTM
            如果没有数据返回None
        """
        try:
            # 计算日期范围
            end_date = datetime.now()
            start_date = end_date - timedelta(days=days)

            start_date_str = start_date.strftime('%Y-%m-%d')
            end_date_str = end_date.strftime('%Y-%m-%d')

            # 获取数据
            rs = bs.query_history_k_data_plus(
                symbol,
                "date,open,high,low,close,volume,turn,peTTM,pbMRQ,psTTM",
                start_date=start_date_str,
                end_date=end_date_str,
                frequency='d',
                adjustflag="2"  # 前复权
            )

            if rs.error_code != '0':
                print(f"查询数据失败 {symbol}: {rs.error_msg}")
                return None

            # 转换为DataFrame
            data_list = []
            while (rs.error_code == '0') & rs.next():
                data_list.append(rs.get_row_data())

            if not data_list:
                print(f"未获取到数据: {symbol}")
                return None

            df = pd.DataFrame(data_list, columns=rs.fields)

            # 转换数据类型
            df['date'] = pd.to_datetime(df['date'])
            numeric_columns = ['open', 'high', 'low', 'close', 'volume', 'turn', 'peTTM', 'pbMRQ', 'psTTM']
            for col in numeric_columns:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors='coerce')

            # 设置日期为索引
            df.set_index('date', inplace=True)
            df.sort_index(inplace=True)

            return df

        except Exception as e:
            print(f"抓取数据失败 {symbol}: {e}")
            return None

    def update_stock_daily(self, symbol, df):
        """
        更新股票日线数据到数据库

        Parameters:
        -----------
        symbol : str
            股票代码
        df : pandas.DataFrame
            股票数据

        Returns:
        --------
        bool
            是否成功
        int
            更新的记录数
        """
        if not self.connection or df is None or df.empty:
            return False, 0

        try:
            updated_count = 0
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT INTO stock_daily
                    (symbol, trade_date, open, high, low, close, volume, turn, pe_ttm, pb_mrq, ps_ttm, amount)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
                    ON DUPLICATE KEY UPDATE
                    open = VALUES(open),
                    high = VALUES(high),
                    low = VALUES(low),
                    close = VALUES(close),
                    volume = VALUES(volume),
                    turn = VALUES(turn),
                    pe_ttm = VALUES(pe_ttm),
                    pb_mrq = VALUES(pb_mrq),
                    ps_ttm = VALUES(ps_ttm)
                """

                # 批量插入数据
                data_to_insert = []
                for date_idx, row in df.iterrows():
                    # 确保索引是日期格式
                    if isinstance(date_idx, pd.Timestamp):
                        trade_date = date_idx.date()
                    else:
                        trade_date = date_idx

                    data_to_insert.append((
                        symbol,
                        trade_date,
                        float(row.get('open', 0)) if pd.notna(row.get('open')) else None,
                        float(row.get('high', 0)) if pd.notna(row.get('high')) else None,
                        float(row.get('low', 0)) if pd.notna(row.get('low')) else None,
                        float(row.get('close', 0)) if pd.notna(row.get('close')) else None,
                        int(row.get('volume', 0)) if pd.notna(row.get('volume')) else None,
                        float(row.get('turn', 0)) if pd.notna(row.get('turn')) else None,
                        float(row.get('peTTM', 0)) if pd.notna(row.get('peTTM')) else None,
                        float(row.get('pbMRQ', 0)) if pd.notna(row.get('pbMRQ')) else None,
                        float(row.get('psTTM', 0)) if pd.notna(row.get('psTTM')) else None
                    ))

                if data_to_insert:
                    cursor.executemany(sql, data_to_insert)
                    updated_count = cursor.rowcount
                    self.connection.commit()

            return True, updated_count

        except Exception as e:
            print(f"更新数据失败 {symbol}: {e}")
            self.connection.rollback()
            return False, 0

    def log_success(self, symbol, updated_count):
        """记录成功重试到日志文件"""
        try:
            with open(self.success_log, 'a', encoding='utf-8') as f:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"{timestamp} - {symbol} - 更新{updated_count}条\n")
        except Exception as e:
            print(f"写入成功日志文件失败: {e}")

    def remove_from_failed_log(self, symbol):
        """从失败日志中移除股票"""
        if not os.path.exists(self.failed_log):
            return False

        try:
            # 读取所有行
            with open(self.failed_log, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            # 过滤掉包含该股票代码的行
            new_lines = []
            for line in lines:
                if line.strip() and not line.startswith(f"{symbol}|"):
                    new_lines.append(line)

            # 写回文件
            with open(self.failed_log, 'w', encoding='utf-8') as f:
                f.writelines(new_lines)

            return True
        except Exception as e:
            print(f"从失败日志移除股票失败 {symbol}: {e}")
            return False

    def run(self, limit=None):
        """运行重试任务

        Parameters:
        -----------
        limit : int or None
            限制重试的股票数量，用于测试
        """
        # 读取失败股票列表
        failed_stocks = self.read_failed_stocks()
        if not failed_stocks:
            print("没有需要重试的失败股票")
            return

        # 如果有限制，只处理前N只股票
        if limit is not None and limit > 0:
            failed_stocks = failed_stocks[:limit]
            print(f"测试模式: 只处理前 {limit} 只失败股票")

        total_stocks = len(failed_stocks)
        print(f"开始重试 {total_stocks} 只失败股票...")

        # 登录baostock
        print("登录baostock...")
        lg = bs.login()
        if lg.error_code != '0':
            print(f"baostock登录失败: {lg.error_msg}")
            return

        success_count = 0
        still_failed_count = 0

        try:
            for i, symbol in enumerate(failed_stocks, 1):
                print(f"[{i}/{total_stocks}] 重试 {symbol}...")

                # 抓取最近30天数据
                df = self.fetch_stock_data(symbol, days=30)

                if df is None or df.empty:
                    print(f"  警告: {symbol} 无数据，保持失败状态")
                    still_failed_count += 1
                    continue

                print(f"  获取到 {len(df)} 条数据")

                # 更新数据库
                success, updated = self.update_stock_daily(symbol, df)

                if success:
                    print(f"  更新成功: {updated} 条记录")
                    success_count += 1

                    # 记录成功日志
                    self.log_success(symbol, updated)

                    # 从失败日志中移除
                    if self.remove_from_failed_log(symbol):
                        print(f"  已从失败日志移除")
                else:
                    print(f"  更新失败，保持失败状态")
                    still_failed_count += 1

                # 间隔0.5秒，避免请求过快
                time.sleep(0.5)

        finally:
            # 登出baostock
            print("\n登出baostock...")
            bs.logout()

        # 打印总结
        print("\n" + "="*50)
        print("重试任务完成!")
        print(f"总失败股票: {total_stocks}")
        print(f"成功补抓: {success_count}")
        print(f"仍失败: {still_failed_count}")

        if success_count > 0:
            print(f"成功记录已保存到: {self.success_log}")

def analyze_failed_log():
    """分析失败日志"""
    failed_log = 'daily_update_failed.log'

    if not os.path.exists(failed_log):
        print(f"失败日志文件不存在: {failed_log}")
        return

    try:
        # 统计失败原因
        print("分析失败日志...")
        print("="*50)

        with open(failed_log, 'r', encoding='utf-8') as f:
            lines = f.readlines()

        total_lines = len(lines)
        print(f"总失败记录数: {total_lines}")

        # 统计失败原因分布
        reasons = {}
        stocks = []

        for line in lines:
            line = line.strip()
            if line:
                parts = line.split('|')
                if len(parts) >= 3:
                    symbol = parts[0]
                    reason = parts[2]
                    reasons[reason] = reasons.get(reason, 0) + 1
                    stocks.append(symbol)

        # 去重股票数
        unique_stocks = len(set(stocks))
        print(f"失败股票数（去重）: {unique_stocks}")

        print("\n失败原因分布:")
        for reason, count in reasons.items():
            percentage = (count / total_lines) * 100
            print(f"  {reason}: {count} 条 ({percentage:.1f}%)")

        # 显示部分失败股票
        if unique_stocks > 0:
            print(f"\n部分失败股票示例（前10只）:")
            for i, symbol in enumerate(list(set(stocks))[:10], 1):
                print(f"  {i}. {symbol}")

    except Exception as e:
        print(f"分析失败日志出错: {e}")

def main():
    """主函数"""
    print("日线数据更新重试工具")
    print("="*50)

    # 首先分析失败日志
    analyze_failed_log()

    if len(sys.argv) > 1:
        command = sys.argv[1].lower()

        # 解析可选参数 --limit
        limit = None
        if '--limit' in sys.argv:
            try:
                limit_idx = sys.argv.index('--limit')
                if limit_idx + 1 < len(sys.argv):
                    limit = int(sys.argv[limit_idx + 1])
            except (ValueError, IndexError):
                print("警告: --limit 参数值无效，忽略")
        elif '-l' in sys.argv:
            try:
                limit_idx = sys.argv.index('-l')
                if limit_idx + 1 < len(sys.argv):
                    limit = int(sys.argv[limit_idx + 1])
            except (ValueError, IndexError):
                print("警告: -l 参数值无效，忽略")

        retry = DailyUpdateRetry()

        if command == 'retry':
            # 运行重试
            retry.run(limit=limit)

        elif command == 'analyze':
            # 只分析，不重试（已在上方分析过）
            pass

        elif command == 'help':
            print("\n可用命令:")
            print("  python retry_daily_update.py retry [--limit N]  - 运行重试任务")
            print("  python retry_daily_update.py analyze            - 分析失败日志")
            print("  python retry_daily_update.py help               - 显示帮助")
            print("\n可选参数:")
            print("  --limit N 或 -l N  限制重试前N只股票（用于测试）")

        else:
            print(f"未知命令: {command}")
            print("使用 'python retry_daily_update.py help' 查看可用命令")

        retry.close()

    else:
        print("\n请指定命令:")
        print("  python retry_daily_update.py retry [--limit N]  - 运行重试任务")
        print("  python retry_daily_update.py analyze            - 分析失败日志")
        print("  python retry_daily_update.py help               - 显示帮助")
        print("\n可选参数:")
        print("  --limit N 或 -l N  限制重试前N只股票（用于测试）")

if __name__ == '__main__':
    main()