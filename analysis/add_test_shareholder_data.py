#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
添加测试股东数据用于验证inst_holding因子计算

说明：
1. 添加历史股东数据（报告日期：2024-12-31）
2. 使用真实股票代码（贵州茅台、万科A等）
3. 包含各种机构类型（公募基金、社会保障、保险资金、券商自营）
4. 总持股比例在合理范围内（10%-40%）
"""

import pymysql
import os
import sys
import random
from datetime import datetime
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

def add_test_data():
    """添加测试股东数据"""

    # 数据库配置
    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    # 测试股票代码（沪深300成分股示例）
    test_stocks = [
        'sh.600519',  # 贵州茅台
        'sz.000002',  # 万科A
        'sh.600036',  # 招商银行
        'sz.000858',  # 五粮液
        'sh.601318',  # 中国平安
        'sh.600276',  # 恒瑞医药
        'sh.601888',  # 中国中免
        'sz.300750',  # 宁德时代
        'sh.600887',  # 伊利股份
        'sz.002415',  # 海康威视
    ]

    # 机构类型（与factor_calculator.py中的INSTITUTIONAL_TYPES一致）
    institutional_types = ['公募基金', '社会保障', '保险资金', '券商自营']

    # 报告日期（历史日期，用于验证因子计算）
    report_date = '2024-12-31'

    try:
        connection = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 检查是否已有该日期的数据
            cursor.execute(
                "SELECT COUNT(*) as cnt FROM stock_shareholder WHERE report_date = %s",
                (report_date,)
            )
            existing_count = cursor.fetchone()['cnt']

            if existing_count > 0:
                print(f"报告日期 {report_date} 已有 {existing_count} 条记录")
                # 自动继续添加，使用ON DUPLICATE KEY UPDATE覆盖重复数据
                print("自动继续添加，使用ON DUPLICATE KEY UPDATE覆盖重复数据")

            test_data = []

            for stock_code in test_stocks:
                # 每只股票有3-6个机构股东
                num_institutions = random.randint(3, 6)

                # 机构持股比例总和（在合理范围内：10%-40%）
                total_ratio = random.uniform(0.10, 0.40)

                # 按比例分配各个机构的持股比例
                remaining_ratio = total_ratio
                for i in range(num_institutions):
                    if i == num_institutions - 1:
                        # 最后一个机构获取剩余比例
                        ratio = remaining_ratio
                    else:
                        # 随机分配比例（不超过剩余比例的70%）
                        max_ratio = remaining_ratio * 0.7
                        ratio = random.uniform(0.01, max_ratio) if max_ratio > 0.01 else remaining_ratio
                        remaining_ratio -= ratio

                    # 确保比例在合理范围内
                    ratio = max(0.001, min(0.20, ratio))

                    # 选择机构类型
                    holder_type = random.choice(institutional_types)

                    # 生成股东名称
                    if holder_type == '公募基金':
                        fund_names = ['易方达', '华夏', '嘉实', '南方', '博时', '广发', '富国', '汇添富']
                        holder_name = f"{random.choice(fund_names)}基金"
                    elif holder_type == '社会保障':
                        holder_name = '全国社会保障基金理事会'
                    elif holder_type == '保险资金':
                        insurance_names = ['中国人寿', '中国平安', '太平洋保险', '新华保险', '泰康保险']
                        holder_name = f"{random.choice(insurance_names)}"
                    elif holder_type == '券商自营':
                        broker_names = ['中信证券', '国泰君安', '海通证券', '华泰证券', '广发证券']
                        holder_name = f"{random.choice(broker_names)}自营"
                    else:
                        holder_name = f"{holder_type}机构{i+1}"

                    # 计算持股数量（假设股价在合理范围内）
                    # 简化为：持股比例 * 随机股本数（1亿-10亿）
                    shares_outstanding = random.uniform(1e8, 1e9)
                    hold_amount = ratio * shares_outstanding

                    test_data.append({
                        'code': stock_code,
                        'report_date': report_date,
                        'holder_rank': i + 1,
                        'holder_name': holder_name,
                        'holder_type': holder_type,
                        'hold_amount': round(hold_amount, 2),
                        'hold_ratio': round(ratio * 100, 4),  # 转换为百分比
                        'hold_change': '不变',
                        'hold_change_amount': 0.00
                    })

            # 插入测试数据
            inserted_count = 0
            for data in test_data:
                sql = """
                    INSERT INTO stock_shareholder
                    (code, report_date, holder_rank, holder_name, holder_type,
                     hold_amount, hold_ratio, hold_change, hold_change_amount)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    holder_name = VALUES(holder_name),
                    holder_type = VALUES(holder_type),
                    hold_amount = VALUES(hold_amount),
                    hold_ratio = VALUES(hold_ratio),
                    hold_change = VALUES(hold_change),
                    hold_change_amount = VALUES(hold_change_amount)
                """

                cursor.execute(sql, (
                    data['code'],
                    data['report_date'],
                    data['holder_rank'],
                    data['holder_name'],
                    data['holder_type'],
                    data['hold_amount'],
                    data['hold_ratio'],
                    data['hold_change'],
                    data['hold_change_amount']
                ))
                inserted_count += 1

            connection.commit()
            print(f"[成功] 成功添加 {inserted_count} 条测试股东数据")
            print(f"[报告日期] 报告日期: {report_date}")
            print(f"[覆盖股票] 覆盖股票: {len(test_stocks)} 只")
            print(f"[机构类型] 机构类型: {', '.join(institutional_types)}")

            # 显示统计信息
            cursor.execute("""
                SELECT
                    COUNT(DISTINCT code) as stock_count,
                    COUNT(DISTINCT holder_type) as holder_type_count,
                    AVG(hold_ratio) as avg_hold_ratio,
                    MIN(hold_ratio) as min_hold_ratio,
                    MAX(hold_ratio) as max_hold_ratio
                FROM stock_shareholder
                WHERE report_date = %s
            """, (report_date,))
            stats = cursor.fetchone()

            print(f"\n[统计信息] 统计信息:")
            print(f"  股票数量: {stats['stock_count']}")
            print(f"  机构类型数: {stats['holder_type_count']}")
            print(f"  平均持股比例: {stats['avg_hold_ratio']:.4f}%")
            print(f"  最小持股比例: {stats['min_hold_ratio']:.4f}%")
            print(f"  最大持股比例: {stats['max_hold_ratio']:.4f}%")

        connection.close()
        return True

    except Exception as e:
        print(f"[失败] 添加测试数据失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def verify_data():
    """验证测试数据"""

    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', 3306))
    user = os.getenv('DB_USER', 'root')
    password = os.getenv('DB_PASSWORD', '')
    database = os.getenv('DB_NAME', 'stock_db')

    try:
        connection = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection.cursor() as cursor:
            # 检查2024-12-31的数据
            cursor.execute("""
                SELECT report_date, COUNT(*) as cnt
                FROM stock_shareholder
                WHERE report_date = '2024-12-31'
                GROUP BY report_date
            """)
            result = cursor.fetchone()

            if result:
                print(f"\n[验证结果] 验证结果:")
                print(f"  报告日期 {result['report_date']} 有 {result['cnt']} 条记录")

                # 检查机构类型分布
                cursor.execute("""
                    SELECT holder_type, COUNT(*) as cnt, AVG(hold_ratio) as avg_ratio
                    FROM stock_shareholder
                    WHERE report_date = '2024-12-31'
                    GROUP BY holder_type
                """)
                type_dist = cursor.fetchall()

                print(f"  机构类型分布:")
                for item in type_dist:
                    print(f"    {item['holder_type']}: {item['cnt']} 条，平均持股 {item['avg_ratio']:.4f}%")

                # 检查股票覆盖率
                cursor.execute("""
                    SELECT COUNT(DISTINCT code) as stock_count
                    FROM stock_shareholder
                    WHERE report_date = '2024-12-31'
                """)
                stock_count = cursor.fetchone()['stock_count']
                print(f"  覆盖股票数量: {stock_count}")

                # 检查各股票机构持股比例总和
                cursor.execute("""
                    SELECT code, SUM(hold_ratio) as total_ratio
                    FROM stock_shareholder
                    WHERE report_date = '2024-12-31'
                    GROUP BY code
                    LIMIT 5
                """)
                stock_ratios = cursor.fetchall()

                print(f"\n  示例股票机构持股比例总和:")
                for item in stock_ratios:
                    print(f"    {item['code']}: {item['total_ratio']:.2f}%")

                return True
            else:
                print("[失败] 未找到2024-12-31的测试数据")
                return False

        connection.close()

    except Exception as e:
        print(f"[失败] 验证失败: {e}")
        return False

def main():
    """主函数"""
    import argparse

    parser = argparse.ArgumentParser(description='添加测试股东数据')
    parser.add_argument('--add', action='store_true', help='添加测试数据')
    parser.add_argument('--verify', action='store_true', help='验证测试数据')
    parser.add_argument('--both', action='store_true', help='先添加后验证')

    args = parser.parse_args()

    if args.add or args.both:
        print("=" * 60)
        print("添加测试股东数据")
        print("=" * 60)
        success = add_test_data()
        if not success:
            return

    if args.verify or args.both:
        print("\n" + "=" * 60)
        print("验证测试股东数据")
        print("=" * 60)
        verify_data()

    if not (args.add or args.verify or args.both):
        parser.print_help()

if __name__ == '__main__':
    main()