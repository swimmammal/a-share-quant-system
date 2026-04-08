#!/usr/bin/env python3
"""
测试调仓日历构建
"""

import pymysql
import os
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

host = os.getenv('DB_HOST', 'localhost')
port = int(os.getenv('DB_PORT', 3306))
user = os.getenv('DB_USER', 'root')
password = os.getenv('DB_PASSWORD', '')
database = os.getenv('DB_NAME', 'stock_db')

def build_rebalance_calendar(connection):
    """构建调仓日历"""
    try:
        with connection.cursor() as cursor:
            # 获取所有有选股结果的日期
            cursor.execute("""
                SELECT DISTINCT trade_date
                FROM stock_selection
                WHERE is_selected = 1
                ORDER BY trade_date
            """)
            results = cursor.fetchall()

            print(f"选股结果日期数: {len(results)}")
            if results:
                for row in results[:5]:
                    print(f"  选股日期: {row['trade_date']}")

            if not results:
                print("无选股结果数据")
                return []

            # 获取所有交易日
            cursor.execute("""
                SELECT DISTINCT trade_date
                FROM stock_daily
                ORDER BY trade_date
            """)
            trading_days = [str(row['trade_date']) for row in cursor.fetchall()]

            print(f"交易日总数: {len(trading_days)}")

            if not trading_days:
                print("无交易日数据")
                return []

            # 将交易日转换为datetime对象
            trading_dates = [datetime.strptime(d, '%Y-%m-%d') for d in trading_days]

            # 按年月分组，找到每月的第一个和最后一个交易日
            month_first_day = {}
            month_last_day = {}

            for date in trading_dates:
                year_month = date.strftime('%Y-%m')
                if year_month not in month_first_day or date < month_first_day[year_month]:
                    month_first_day[year_month] = date
                if year_month not in month_last_day or date > month_last_day[year_month]:
                    month_last_day[year_month] = date

            # 构建调仓日历
            calendar = []
            signal_dates = sorted(set([str(row['trade_date']) for row in results]))

            print(f"信号日数量: {len(signal_dates)}")

            for signal_date_str in signal_dates[:10]:  # 只处理前10个
                try:
                    signal_date = datetime.strptime(signal_date_str, '%Y-%m-%d')
                    signal_year_month = signal_date.strftime('%Y-%m')

                    # 找到下一个月的年月
                    next_month = signal_date.replace(day=28) + timedelta(days=4)
                    next_year_month = next_month.strftime('%Y-%m')

                    # 再下一个月
                    next_next_month = next_month.replace(day=28) + timedelta(days=4)
                    next_next_year_month = next_next_month.strftime('%Y-%m')

                    # 获取成交日和持有期结束日
                    if (next_year_month in month_first_day and
                        next_next_year_month in month_first_day):

                        trade_date = month_first_day[next_year_month]
                        hold_end_date = month_first_day[next_next_year_month]

                        # 确保日期顺序正确
                        if trade_date > signal_date and hold_end_date > trade_date:
                            calendar.append((
                                signal_date_str,
                                trade_date.strftime('%Y-%m-%d'),
                                hold_end_date.strftime('%Y-%m-%d')
                            ))
                            print(f"调仓日历: 信号日={signal_date_str}, 成交日={trade_date.strftime('%Y-%m-%d')}, 结束日={hold_end_date.strftime('%Y-%m-%d')}")
                        else:
                            print(f"日期顺序错误: signal={signal_date_str}, trade={trade_date}, end={hold_end_date}")
                    else:
                        print(f"无法找到下月或下下月的交易日: signal={signal_date_str}")

                except Exception as e:
                    print(f"处理信号日 {signal_date_str} 失败: {e}")
                    continue

            print(f"构建调仓日历完成，共 {len(calendar)} 个调仓周期")
            return calendar

    except Exception as e:
        print(f"构建调仓日历失败: {e}")
        return []

def main():
    try:
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )
        print(f"数据库连接成功: {host}:{port}/{database}")

        calendar = build_rebalance_calendar(connection)

        connection.close()

        if calendar:
            print("测试成功")
        else:
            print("测试失败：无调仓日历")

    except Exception as e:
        print(f"测试失败: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()