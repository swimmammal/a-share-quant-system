#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inst_holding 因子修复报告
"""

import sys
import os
import pymysql
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

def print_header(text):
    print("\n" + "=" * 80)
    print(text)
    print("=" * 80)

def check_database():
    """检查数据库状态"""
    print_header("1. 数据库状态检查")

    # 数据库配置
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
            # 检查因子表
            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding';")
            inst_count = cursor.fetchone()['cnt']

            cursor.execute("SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = 'inst_holding' AND factor_value IS NOT NULL;")
            inst_non_null = cursor.fetchone()['cnt']

            print(f"因子表统计:")
            print(f"  inst_holding 总记录数: {inst_count}")
            print(f"  inst_holding 非NULL值: {inst_non_null}")

            if inst_count == 0:
                print(f"  [状态] inst_holding 因子无记录")
            elif inst_non_null == 0:
                print(f"  [状态] inst_holding 因子值全为NULL")
            else:
                print(f"  [状态] inst_holding 因子有 {inst_non_null} 个有效值")

            # 检查股东数据
            cursor.execute("SELECT COUNT(*) as cnt FROM stock_shareholder;")
            shareholder_count = cursor.fetchone()['cnt']

            cursor.execute("SELECT DISTINCT report_date FROM stock_shareholder ORDER BY report_date;")
            shareholder_dates = [row['report_date'] for row in cursor.fetchall()]

            cursor.execute("SELECT DISTINCT holder_type FROM stock_shareholder;")
            holder_types = [row['holder_type'] for row in cursor.fetchall()]

            print(f"\n股东数据统计:")
            print(f"  总记录数: {shareholder_count}")
            print(f"  报告日期: {', '.join(str(d) for d in shareholder_dates)}")
            print(f"  机构类型: {', '.join(holder_types)}")

            # 检查日线数据日期范围
            cursor.execute("SELECT MIN(trade_date) as min_date, MAX(trade_date) as max_date FROM stock_daily;")
            daily_range = cursor.fetchone()

            print(f"\n日线数据统计:")
            print(f"  日期范围: {daily_range['min_date']} 到 {daily_range['max_date']}")

        connection.close()
        return inst_count, inst_non_null, shareholder_count, shareholder_dates
    except Exception as e:
        print(f"数据库检查失败: {e}")
        return 0, 0, 0, []

def summarize_fixes():
    """总结修复内容"""
    print_header("2. 已实施的修复")

    print("修复1: 机构类型匹配问题")
    print("  - 问题: 代码中定义的机构类型与数据库实际值不匹配")
    print("  - 原代码: INSTITUTIONAL_TYPES = ['公募基金', '社保基金', '保险资金', '外资机构']")
    print("  - 数据库实际: '公募基金', '社会保障', '保险资金', '券商自营'")
    print("  - 修复: 更新为 ['公募基金', '社会保障', '保险资金', '券商自营']")
    print("  - 文件: analysis/factor_calculator.py 第86行")

    print("\n修复2: 数据类型转换问题")
    print("  - 问题: hold_ratio 字段为 decimal.Decimal 类型，求和后可能不是float")
    print("  - 原代码: inst_holding = stock_shareholder['hold_ratio'].sum()")
    print("  - 修复: 添加 float() 转换和错误处理")
    print("  - 文件: analysis/factor_calculator.py 第870-871行附近")

    print("\n修复3: 动态SQL构建")
    print("  - 问题: 硬编码机构类型条件")
    print("  - 修复: 使用 self.INSTITUTIONAL_TYPES 动态构建SQL条件")
    print("  - 文件: analysis/factor_calculator.py get_shareholder_data() 方法")

def identify_root_causes():
    """识别根本原因"""
    print_header("3. 根本原因分析")

    print("inst_holding 因子值全为 NaN/NULL 的根本原因:")

    print("\n原因1: 机构类型不匹配 (已修复)")
    print("  - 代码查询: holder_type IN ('公募基金', '社保基金', '保险资金', '外资机构')")
    print("  - 数据库实际: '社会保障' (非'社保基金'), 无'外资机构'但有'券商自营'")
    print("  - 结果: SQL查询返回0条记录")

    print("\n原因2: 数据日期不匹配 (主要问题)")
    print("  - 股东数据报告日期: 2026-03-31 (仅未来日期)")
    print("  - 日线数据最新日期: 2026-03-20")
    print("  - 日期过滤条件: report_date <= DATE_SUB(trade_date, INTERVAL 90 DAY)")
    print("  - 结果: 对于任何历史交易日，股东数据都被过滤排除")

    print("\n原因3: 数据量不足")
    print("  - 股东数据总记录: 10条")
    print("  - 覆盖股票: 仅 sh.600519 (贵州茅台)")
    print("  - 结果: 即使其他问题修复，因子覆盖范围有限")

def provide_solutions():
    """提供解决方案"""
    print_header("4. 解决方案建议")

    print("方案A: 采集历史股东数据 (推荐)")
    print("  步骤:")
    print("  1. 采集2020-2024年的股东持股数据")
    print("  2. 确保 report_date 与日线数据 trade_date 匹配")
    print("  3. 覆盖更多股票（至少沪深300成分股）")
    print("  4. 重新运行因子计算")
    print("  命令: python analysis/factor_calculator.py --start 2020-01-01 --end 2024-12-31")

    print("\n方案B: 调整日期过滤逻辑 (临时方案)")
    print("  步骤:")
    print("  1. 修改 get_shareholder_data() 方法中的日期过滤条件")
    print("  2. 考虑使用季度报告日期而非精确日期匹配")
    print("  3. 或放宽过滤窗口（如从90天改为30天）")
    print("  注意: 需避免未来数据偷看问题")

    print("\n方案C: 添加测试数据 (开发测试)")
    print("  步骤:")
    print("  1. 在 stock_shareholder 表中添加历史测试数据")
    print("  2. 使用现有股票代码（如 sh.600519）")
    print("  3. 设置历史报告日期（如 2024-12-31）")
    print("  4. 重新计算因子验证修复")

    print("\n方案D: 修改因子计算逻辑 (备选)")
    print("  步骤:")
    print("  1. 如果无法获取历史股东数据，考虑替代计算方案")
    print("  2. 如使用机构持股比例的季度平均值")
    print("  3. 或从其他数据源获取近似值")

def verification_steps():
    """验证步骤"""
    print_header("5. 验证步骤")

    print("步骤1: 检查修复是否生效")
    print("  运行: python analysis/factor_calculator.py --date 2024-12-31 --verify")
    print("  期望: inst_holding 因子有非NULL值")

    print("\n步骤2: 检查数据完整性")
    print("  SQL查询:")
    print("  SELECT factor_name, COUNT(*) as cnt")
    print("  FROM factor_values")
    print("  WHERE trade_date = '2024-12-31'")
    print("  GROUP BY factor_name;")
    print("  期望: inst_holding 记录数与其他因子相近")

    print("\n步骤3: 检查数值合理性")
    print("  SQL查询:")
    print("  SELECT code, factor_value")
    print("  FROM factor_values")
    print("  WHERE factor_name = 'inst_holding'")
    print("  AND trade_date = '2024-12-31'")
    print("  AND factor_value IS NOT NULL")
    print("  LIMIT 10;")
    print("  期望: 机构持股比例在合理范围内（通常0-100%）")

def final_summary():
    """最终总结"""
    print_header("6. 最终总结")

    print("✓ 已完成的修复:")
    print("  1. 机构类型匹配问题 - 代码与数据库一致")
    print("  2. 数据类型转换问题 - 确保float类型")
    print("  3. SQL查询动态构建 - 使用配置的机构类型列表")

    print("\n⚠️ 待解决的问题:")
    print("  1. 数据日期不匹配 - 股东数据只有未来日期")
    print("  2. 数据量不足 - 仅10条记录，1只股票")

    print("\n🔧 建议下一步:")
    print("  1. 立即执行: 采集历史股东数据（优先）")
    print("  2. 验证修复: 添加测试数据验证代码逻辑")
    print("  3. 生产部署: 修复日期过滤逻辑（如需要）")

    print("\n📊 当前状态:")
    print("  - 代码逻辑: 已修复")
    print("  - 数据问题: 待解决")
    print("  - 测试验证: 待完成（需补充历史数据）")

def main():
    print("inst_holding 因子计算问题排查与修复报告")
    print("=" * 80)

    # 检查数据库状态
    inst_count, inst_non_null, shareholder_count, shareholder_dates = check_database()

    # 总结修复
    summarize_fixes()

    # 分析根本原因
    identify_root_causes()

    # 提供解决方案
    provide_solutions()

    # 验证步骤
    verification_steps()

    # 最终总结
    final_summary()

    print("\n" + "=" * 80)
    print("报告生成完成")
    print("=" * 80)

    # 给出基于当前状态的建议
    if shareholder_count == 0:
        print("\n⚠️ 紧急: 股东数据表为空，需要立即采集数据")
    elif len(shareholder_dates) == 1 and str(shareholder_dates[0]) > '2024-12-31':
        print("\n⚠️ 警告: 股东数据只有未来日期，无法计算历史因子")
    elif inst_non_null > 0:
        print("\n✅ 成功: inst_holding 因子已有有效值")
    else:
        print("\n⏳ 待完成: 需要补充历史股东数据以验证修复")

if __name__ == '__main__':
    main()