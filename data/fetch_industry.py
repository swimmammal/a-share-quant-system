#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取全量A股行业分类数据
使用 baostock 抓取申万一级行业分类
"""

import baostock as bs
import pymysql
import pandas as pd
import os
import sys
from datetime import datetime
from dotenv import load_dotenv
import logging

# 加载环境变量
load_dotenv()

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class IndustryFetcher:
    """行业分类数据抓取器"""

    def __init__(self):
        """初始化抓取器"""
        self.conn = None
        self.baostock_logged_in = False

    def connect_db(self):
        """连接数据库"""
        try:
            self.conn = pymysql.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor
            )
            logger.info(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            return False

    def close_db(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")

    def login_baostock(self):
        """登录 baostock"""
        try:
            lg = bs.login()
            if lg.error_code != '0':
                logger.error(f"baostock登录失败: {lg.error_msg}")
                return False

            self.baostock_logged_in = True
            logger.info("baostock登录成功")
            return True
        except Exception as e:
            logger.error(f"baostock登录异常: {e}")
            return False

    def logout_baostock(self):
        """登出 baostock"""
        if self.baostock_logged_in:
            try:
                bs.logout()
                logger.info("baostock登出成功")
            except Exception as e:
                logger.error(f"baostock登出异常: {e}")
            self.baostock_logged_in = False

    def fetch_industry_data(self):
        """抓取行业分类数据"""
        try:
            logger.info("开始抓取行业分类数据...")
            rs = bs.query_stock_industry()
            if rs.error_code != '0':
                logger.error(f"查询行业分类失败: {rs.error_msg}")
                return None

            # 获取数据
            df = rs.get_data()
            logger.info(f"原始数据量: {len(df)} 条")
            return df
        except Exception as e:
            logger.error(f"抓取行业数据异常: {e}")
            return None

    def clean_data(self, df):
        """清洗数据"""
        if df is None or df.empty:
            return pd.DataFrame()

        # 复制一份，避免警告
        df_clean = df.copy()

        # 过滤掉 code 为空的行
        df_clean = df_clean[df_clean['code'].notna() & (df_clean['code'] != '')]
        # 过滤掉 industry 为空的行
        df_clean = df_clean[df_clean['industry'].notna() & (df_clean['industry'] != '')]

        # 只保留 A 股（code 以 sh. 或 sz. 开头）
        df_clean = df_clean[df_clean['code'].str.startswith(('sh.', 'sz.'))]

        logger.info(f"清洗后数据量: {len(df_clean)} 条")
        return df_clean

    def save_to_database(self, df):
        """保存数据到数据库"""
        if df.empty:
            logger.warning("没有数据需要保存")
            return 0

        try:
            with self.conn.cursor() as cursor:
                # 准备插入语句
                sql = """
                INSERT INTO stock_industry (
                    code, code_name, industry,
                    industry_classification, updated_date
                ) VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    code_name = VALUES(code_name),
                    industry = VALUES(industry),
                    industry_classification = VALUES(industry_classification),
                    updated_date = VALUES(updated_date)
                """

                # 准备数据
                records = []
                for _, row in df.iterrows():
                    # 处理更新日期，如果 updateDate 为空则用当前日期
                    update_date = row.get('updateDate')
                    if pd.isna(update_date) or update_date == '':
                        update_date = datetime.now().strftime('%Y-%m-%d')
                    else:
                        # 尝试转换日期格式
                        try:
                            # 假设 updateDate 是字符串，格式可能是 '2025-12-31'，直接使用
                            update_date = str(update_date)
                        except:
                            update_date = datetime.now().strftime('%Y-%m-%d')

                    records.append((
                        row['code'],
                        row['code_name'] if pd.notna(row['code_name']) else None,
                        row['industry'],
                        row.get('industryClassification', 'SW'),
                        update_date
                    ))

                # 批量插入
                cursor.executemany(sql, records)
                self.conn.commit()

                affected_rows = cursor.rowcount
                logger.info(f"成功保存 {affected_rows} 条记录到数据库")
                return affected_rows

        except Exception as e:
            logger.error(f"保存数据到数据库失败: {e}")
            self.conn.rollback()
            return 0

    def print_statistics(self, df):
        """打印统计信息"""
        if df.empty:
            logger.warning("没有数据可统计")
            return

        # 总股票数
        total_stocks = len(df)
        print(f"\n{'='*50}")
        print(f"行业分类数据统计")
        print(f"{'='*50}")
        print(f"总股票数: {total_stocks} 只")

        # 行业分布统计
        industry_counts = df['industry'].value_counts().reset_index()
        industry_counts.columns = ['行业', '股票数量']
        industry_counts = industry_counts.sort_values('股票数量', ascending=False)

        print(f"\n行业分布统计（前20个行业）:")
        for i, row in industry_counts.head(20).iterrows():
            print(f"  {row['行业']}: {row['股票数量']}只")

        # 随机显示5条数据样本
        print(f"\n随机样本数据（5条）:")
        sample = df.sample(min(5, len(df)))
        for _, row in sample.iterrows():
            print(f"  {row['code']} - {row['code_name']} - {row['industry']}")

    def verify_coverage(self):
        """验证行业分类与量价数据的关联情况"""
        try:
            with self.conn.cursor() as cursor:
                sql = """
                SELECT
                    COUNT(DISTINCT sd.symbol) as 有量价数据,
                    COUNT(DISTINCT si.code) as 有行业分类,
                    COUNT(DISTINCT sd.symbol) - COUNT(DISTINCT si.code) as 缺少行业分类
                FROM stock_daily sd
                LEFT JOIN stock_industry si ON sd.symbol = si.code
                """
                cursor.execute(sql)
                result = cursor.fetchone()

                print(f"\n{'='*50}")
                print(f"行业分类覆盖率验证")
                print(f"{'='*50}")
                print(f"有量价数据的股票数: {result['有量价数据']}")
                print(f"有行业分类的股票数: {result['有行业分类']}")
                print(f"缺少行业分类的股票数: {result['缺少行业分类']}")

                if result['缺少行业分类'] > 0:
                    print(f"注意: 有 {result['缺少行业分类']} 只有量价数据的股票缺少行业分类")
                else:
                    print(f"完美: 所有有量价数据的股票都有行业分类")

                return result
        except Exception as e:
            logger.error(f"验证覆盖率失败: {e}")
            return None

    def run(self):
        """运行抓取任务"""
        logger.info("开始抓取A股行业分类数据")
        logger.info("=" * 50)

        # 1. 连接数据库
        if not self.connect_db():
            return False

        try:
            # 2. 登录 baostock
            if not self.login_baostock():
                return False

            try:
                # 3. 抓取数据
                df_raw = self.fetch_industry_data()
                if df_raw is None:
                    logger.error("抓取数据失败")
                    return False

                # 4. 清洗数据
                df_clean = self.clean_data(df_raw)
                if df_clean.empty:
                    logger.error("清洗后数据为空，可能没有符合条件的数据")
                    return False

                # 5. 保存到数据库
                saved_count = self.save_to_database(df_clean)
                if saved_count == 0:
                    logger.warning("没有数据被保存")
                    # 继续执行，可能数据已存在

                # 6. 打印统计信息
                self.print_statistics(df_clean)

                # 7. 验证覆盖率
                self.verify_coverage()

                logger.info("行业分类数据抓取完成!")
                return True

            finally:
                # 登出 baostock
                self.logout_baostock()

        finally:
            # 关闭数据库连接
            self.close_db()


def main():
    """主函数"""
    fetcher = IndustryFetcher()
    success = fetcher.run()
    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())