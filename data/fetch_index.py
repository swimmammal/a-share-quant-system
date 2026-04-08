#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
指数数据抓取脚本
使用baostock抓取全量指数历史数据，存入stock_daily表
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

# 指数列表
INDEX_CODES = [
    # 综合指数
    'sh.000001', 'sz.399106', 'sz.399107', 'sh.000003',

    # 规模指数
    'sh.000016', 'sh.000300', 'sh.000905', 'sh.000906', 'sh.000985',
    'sz.399001', 'sz.399005', 'sz.399006', 'sz.399300', 'sz.399673',

    # 一级行业指数（上证）
    'sh.000037', 'sh.000038', 'sh.000039', 'sh.000040', 'sh.000041',
    'sh.000042', 'sh.000043', 'sh.000044', 'sh.000045', 'sh.000046',
    'sh.000047', 'sh.000048', 'sh.000049', 'sh.000050',

    # 一级行业指数（国证）
    'sz.399433', 'sz.399434', 'sz.399435', 'sz.399436', 'sz.399437',
    'sz.399438', 'sz.399439', 'sz.399440', 'sz.399441', 'sz.399442',
    'sz.399443', 'sz.399444', 'sz.399445', 'sz.399446', 'sz.399447',

    # 二级行业指数
    'sh.000952', 'sz.399951', 'sz.399952', 'sz.399953', 'sz.399954',
    'sz.399955', 'sz.399956', 'sz.399957', 'sz.399958', 'sz.399959',

    # 策略指数
    'sh.000050', 'sh.000982', 'sh.000978', 'sz.399550', 'sz.399551',

    # 成长/价值指数
    'sz.399376', 'sz.399377', 'sz.399372', 'sz.399373',
    'sh.000029', 'sh.000030', 'sh.000031', 'sh.000032',

    # 主题指数
    'sh.000015', 'sh.000063', 'sh.000064', 'sh.000065',
    'sz.399808', 'sz.399812',

    # 基金指数
    'sh.000011', 'sh.000013',

    # 债券指数
    'sh.000012', 'sh.000013', 'sh.000061'
]

# 去除重复（sh.000050 在策略指数和上证行业指数中都出现）
INDEX_CODES = list(dict.fromkeys(INDEX_CODES))

class IndexFetcher:
    """指数数据抓取器"""

    def __init__(self):
        """初始化数据库连接"""
        self.host = os.getenv('DB_HOST', 'localhost')
        self.port = int(os.getenv('DB_PORT', 3306))
        self.user = os.getenv('DB_USER', 'root')
        self.password = os.getenv('DB_PASSWORD', '')
        self.database = os.getenv('DB_NAME', 'stock_db')

        self.connection = None
        self.connect()

        # 日志文件
        self.log_file = 'index_no_data.log'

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

    def get_latest_date(self, symbol):
        """获取指数在数据库中的最新日期"""
        if not self.connection:
            return None

        try:
            with self.connection.cursor() as cursor:
                sql = """
                    SELECT MAX(trade_date) as latest_date
                    FROM stock_daily
                    WHERE symbol = %s
                """
                cursor.execute(sql, (symbol,))
                result = cursor.fetchone()

                if result and result['latest_date']:
                    return result['latest_date']
                else:
                    return None
        except Exception as e:
            print(f"查询最新日期失败 {symbol}: {e}")
            return None

    def fetch_index_data(self, symbol, start_date='2010-01-01'):
        """
        从baostock抓取指数数据

        Parameters:
        -----------
        symbol : str
            指数代码，如 'sh.000001'
        start_date : str
            开始日期，格式 'YYYY-MM-DD'

        Returns:
        --------
        pandas.DataFrame or None
            指数数据，包含列：date, open, high, low, close, volume
            如果没有数据返回None
        """
        try:
            # 登录baostock（在外部统一管理）
            # 这里假设已经登录

            # 结束日期为今天
            end_date = datetime.now().strftime('%Y-%m-%d')

            # 获取数据
            rs = bs.query_history_k_data_plus(
                symbol,
                "date,open,high,low,close,volume",
                start_date=start_date,
                end_date=end_date,
                frequency='d',
                adjustflag="3"  # 不复权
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
            df['open'] = pd.to_numeric(df['open'])
            df['high'] = pd.to_numeric(df['high'])
            df['low'] = pd.to_numeric(df['low'])
            df['close'] = pd.to_numeric(df['close'])
            df['volume'] = pd.to_numeric(df['volume'])

            # 设置日期为索引
            df.set_index('date', inplace=True)
            df.sort_index(inplace=True)

            return df

        except Exception as e:
            print(f"抓取数据失败 {symbol}: {e}")
            return None

    def save_index_data(self, symbol, df):
        """
        保存指数数据到数据库

        Parameters:
        -----------
        symbol : str
            指数代码
        df : pandas.DataFrame
            指数数据，包含open, high, low, close, volume列
        """
        if not self.connection or df is None or df.empty:
            return False, 0

        try:
            saved_count = 0
            with self.connection.cursor() as cursor:
                sql = """
                    INSERT IGNORE INTO stock_daily
                    (symbol, trade_date, open, high, low, close, volume, amount)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, NULL)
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
                        float(row.get('open', 0)),
                        float(row.get('high', 0)),
                        float(row.get('low', 0)),
                        float(row.get('close', 0)),
                        int(row.get('volume', 0))
                    ))

                if data_to_insert:
                    cursor.executemany(sql, data_to_insert)
                    saved_count = cursor.rowcount
                    self.connection.commit()

            return True, saved_count

        except Exception as e:
            print(f"保存数据失败 {symbol}: {e}")
            self.connection.rollback()
            return False, 0

    def log_no_data(self, symbol):
        """记录无数据的指数到日志文件"""
        try:
            with open(self.log_file, 'a', encoding='utf-8') as f:
                timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"{timestamp} - {symbol}\n")
        except Exception as e:
            print(f"写入日志文件失败: {e}")

    def run(self, limit=None):
        """运行指数数据抓取

        Parameters:
        -----------
        limit : int or None
            限制抓取的指数数量，用于测试
        """
        if not self.connection:
            print("数据库连接失败，无法继续")
            return

        # 登录baostock
        print("登录baostock...")
        lg = bs.login()
        if lg.error_code != '0':
            print(f"baostock登录失败: {lg.error_msg}")
            return

        try:
            # 如果有限制，只处理前N个指数
            index_codes = INDEX_CODES
            if limit is not None and limit > 0:
                index_codes = INDEX_CODES[:limit]
                print(f"测试模式: 只处理前 {limit} 个指数")

            total_indexes = len(index_codes)
            success_count = 0
            no_data_count = 0

            print(f"开始抓取 {total_indexes} 个指数数据...")

            for i, symbol in enumerate(index_codes, 1):
                print(f"[{i}/{total_indexes}] 正在抓取 {symbol}...")

                # 检查最新日期
                latest_date = self.get_latest_date(symbol)

                # 获取今天日期
                today = datetime.now().date()

                if latest_date:
                    # 增量抓取：从最新日期的下一天开始
                    if isinstance(latest_date, str):
                        latest_date_dt = datetime.strptime(latest_date, '%Y-%m-%d')
                    else:
                        latest_date_dt = latest_date

                    start_date_dt = latest_date_dt + timedelta(days=1)

                    # 如果开始日期大于今天，说明数据已经是最新的
                    start_date_date = start_date_dt.date() if isinstance(start_date_dt, datetime) else start_date_dt
                    if start_date_date > today:
                        print(f"  数据已是最新，跳过")
                        success_count += 1
                        continue

                    start_date = start_date_dt.strftime('%Y-%m-%d')
                    print(f"  增量抓取: {start_date} 至今")
                else:
                    # 全量抓取：从2010-01-01开始
                    start_date = '2010-01-01'
                    print(f"  全量抓取: {start_date} 至今")

                # 抓取数据
                df = self.fetch_index_data(symbol, start_date)

                if df is None or df.empty:
                    # 如果没有数据，但之前有数据，可能是没有新数据
                    if latest_date:
                        print(f"  无新数据")
                        success_count += 1  # 视为成功，因为数据已存在
                    else:
                        print(f"  警告: {symbol} 无数据")
                        self.log_no_data(symbol)
                        no_data_count += 1
                    continue

                print(f"  获取到 {len(df)} 条数据")

                # 保存数据
                success, saved = self.save_index_data(symbol, df)
                if success:
                    print(f"  保存成功: {saved} 条新数据")
                    success_count += 1
                else:
                    print(f"  保存失败")
                    no_data_count += 1

                # 间隔0.5秒，避免请求过快
                time.sleep(0.5)

            # 打印总结
            print("\n" + "="*50)
            print("指数数据抓取完成!")
            print(f"总指数数量: {total_indexes}")
            print(f"成功抓取: {success_count}")
            print(f"无数据/失败: {no_data_count}")

            if no_data_count > 0:
                print(f"无数据指数已记录到: {self.log_file}")

            # 打印有数据的指数统计
            if success_count > 0:
                print("\n各指数数据条数:")
                for symbol in index_codes:
                    if self.connection:
                        try:
                            with self.connection.cursor() as cursor:
                                sql = "SELECT COUNT(*) as count FROM stock_daily WHERE symbol = %s"
                                cursor.execute(sql, (symbol,))
                                result = cursor.fetchone()
                                if result and result['count'] > 0:
                                    print(f"  {symbol}: {result['count']} 条")
                        except:
                            pass

        finally:
            # 登出baostock
            print("\n登出baostock...")
            bs.logout()

    def check_index_data(self):
        """检查指数数据状态"""
        if not self.connection:
            return

        print("指数数据状态检查:")
        print("="*50)

        total_count = 0
        for symbol in INDEX_CODES:
            try:
                with self.connection.cursor() as cursor:
                    sql = "SELECT COUNT(*) as count FROM stock_daily WHERE symbol = %s"
                    cursor.execute(sql, (symbol,))
                    result = cursor.fetchone()

                    if result:
                        count = result['count']
                        total_count += count
                        status = "有数据" if count > 0 else "无数据"
                        print(f"{symbol}: {count} 条 ({status})")
            except Exception as e:
                print(f"{symbol}: 查询失败 - {e}")

        print(f"\n总数据条数: {total_count}")

def main():
    """主函数"""
    print("指数数据抓取工具")
    print("="*50)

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

        fetcher = IndexFetcher()

        if command == 'fetch':
            # 抓取数据
            fetcher.run(limit=limit)

        elif command == 'status':
            # 检查状态
            fetcher.check_index_data()

        elif command == 'help':
            print("\n可用命令:")
            print("  python fetch_index.py fetch [--limit N]   - 抓取指数数据")
            print("  python fetch_index.py status              - 检查指数数据状态")
            print("  python fetch_index.py help                - 显示帮助")
            print("\n可选参数:")
            print("  --limit N 或 -l N  限制抓取前N个指数（用于测试）")

        else:
            print(f"未知命令: {command}")
            print("使用 'python fetch_index.py help' 查看可用命令")

        fetcher.close()

    else:
        print("\n请指定命令:")
        print("  python fetch_index.py fetch [--limit N]   - 抓取指数数据")
        print("  python fetch_index.py status              - 检查指数数据状态")
        print("  python fetch_index.py help                - 显示帮助")
        print("\n可选参数:")
        print("  --limit N 或 -l N  限制抓取前N个指数（用于测试）")

if __name__ == '__main__':
    main()