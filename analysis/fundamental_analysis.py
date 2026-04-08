#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
基本面分析模块 - 分析财务数据、估值指标等
"""

import pandas as pd
import akshare as ak

class FundamentalAnalysis:
    """基本面分析"""

    def __init__(self):
        """初始化基本面分析器"""
        pass

    def get_financial_statements(self, symbol):
        """
        获取财务报表数据

        Parameters:
        -----------
        symbol : str
            股票代码，如: '600519'

        Returns:
        --------
        dict
            包含财务报表的数据字典
        """
        try:
            # 转换为akshare需要的格式
            if symbol.startswith('sh') or symbol.startswith('sz'):
                symbol = symbol[2:]

            # 获取利润表
            income_df = ak.stock_financial_report_sina(symbol, symbol="利润表")
            # 获取资产负债表
            balance_df = ak.stock_financial_report_sina(symbol, symbol="资产负债表")
            # 获取现金流量表
            cashflow_df = ak.stock_financial_report_sina(symbol, symbol="现金流量表")

            return {
                'income_statement': income_df,
                'balance_sheet': balance_df,
                'cashflow_statement': cashflow_df
            }
        except Exception as e:
            print(f"获取财务报表失败: {e}")
            return None

    def calculate_financial_ratios(self, financial_data):
        """
        计算财务比率

        Parameters:
        -----------
        financial_data : dict
            财务报表数据

        Returns:
        --------
        pandas.DataFrame
            财务比率数据
        """
        if financial_data is None:
            return None

        ratios = {}

        try:
            income_df = financial_data.get('income_statement')
            balance_df = financial_data.get('balance_sheet')

            if income_df is not None and not income_df.empty:
                # 盈利能力比率
                if '净利润' in income_df.columns and '营业收入' in income_df.columns:
                    # 净利润率 = 净利润 / 营业收入
                    ratios['net_profit_margin'] = income_df['净利润'] / income_df['营业收入']

                # 毛利率
                if '营业收入' in income_df.columns and '营业成本' in income_df.columns:
                    ratios['gross_profit_margin'] = (income_df['营业收入'] - income_df['营业成本']) / income_df['营业收入']

            if balance_df is not None and not balance_df.empty:
                # 偿债能力比率
                if '资产总计' in balance_df.columns and '负债合计' in balance_df.columns:
                    # 资产负债率 = 负债合计 / 资产总计
                    ratios['debt_to_asset_ratio'] = balance_df['负债合计'] / balance_df['资产总计']

                # 流动比率
                if '流动资产合计' in balance_df.columns and '流动负债合计' in balance_df.columns:
                    ratios['current_ratio'] = balance_df['流动资产合计'] / balance_df['流动负债合计']

            # 转换为DataFrame
            ratios_df = pd.DataFrame(ratios)
            return ratios_df

        except Exception as e:
            print(f"计算财务比率失败: {e}")
            return None

    def get_valuation_indicators(self, symbol):
        """
        获取估值指标

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        dict
            估值指标
        """
        try:
            # 转换为akshare需要的格式
            if symbol.startswith('sh') or symbol.startswith('sz'):
                symbol = symbol[2:]

            # 获取估值指标
            valuation_df = ak.stock_a_indicator_lg(symbol)

            if valuation_df is not None and not valuation_df.empty:
                # 获取最新估值数据
                latest = valuation_df.iloc[-1]

                valuation = {
                    'pe_ratio': latest.get('市盈率', None),  # 市盈率
                    'pb_ratio': latest.get('市净率', None),  # 市净率
                    'ps_ratio': latest.get('市销率', None),  # 市销率
                    'dividend_yield': latest.get('股息率', None),  # 股息率
                    'market_cap': latest.get('总市值', None),  # 总市值
                    'circulating_market_cap': latest.get('流通市值', None),  # 流通市值
                }
                return valuation
            else:
                return None

        except Exception as e:
            print(f"获取估值指标失败: {e}")
            return None

    def analyze_profitability(self, symbol):
        """
        分析盈利能力

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        dict
            盈利能力分析结果
        """
        try:
            financial_data = self.get_financial_statements(symbol)
            if financial_data is None:
                return None

            income_df = financial_data.get('income_statement')
            if income_df is None or income_df.empty:
                return None

            # 提取关键盈利能力指标
            analysis = {}

            # 净利润增长
            if '净利润' in income_df.columns:
                net_profit = income_df['净利润']
                if len(net_profit) >= 2:
                    growth = (net_profit.iloc[-1] - net_profit.iloc[-2]) / abs(net_profit.iloc[-2]) * 100
                    analysis['net_profit_growth'] = growth

            # 营业收入增长
            if '营业收入' in income_df.columns:
                revenue = income_df['营业收入']
                if len(revenue) >= 2:
                    growth = (revenue.iloc[-1] - revenue.iloc[-2]) / abs(revenue.iloc[-2]) * 100
                    analysis['revenue_growth'] = growth

            # 净资产收益率 (ROE)
            if '净利润' in income_df.columns and '净资产' in income_df.columns:
                roe = income_df['净利润'] / income_df['净资产'] * 100
                analysis['roe'] = roe.iloc[-1] if not roe.empty else None

            # 总资产收益率 (ROA)
            if '净利润' in income_df.columns and '资产总计' in income_df.columns:
                roa = income_df['净利润'] / income_df['资产总计'] * 100
                analysis['roa'] = roa.iloc[-1] if not roa.empty else None

            return analysis

        except Exception as e:
            print(f"分析盈利能力失败: {e}")
            return None

    def analyze_solvency(self, symbol):
        """
        分析偿债能力

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        dict
            偿债能力分析结果
        """
        try:
            financial_data = self.get_financial_statements(symbol)
            if financial_data is None:
                return None

            balance_df = financial_data.get('balance_sheet')
            if balance_df is None or balance_df.empty:
                return None

            analysis = {}

            # 资产负债率
            if '负债合计' in balance_df.columns and '资产总计' in balance_df.columns:
                debt_ratio = balance_df['负债合计'] / balance_df['资产总计'] * 100
                analysis['debt_ratio'] = debt_ratio.iloc[-1] if not debt_ratio.empty else None

            # 流动比率
            if '流动资产合计' in balance_df.columns and '流动负债合计' in balance_df.columns:
                current_ratio = balance_df['流动资产合计'] / balance_df['流动负债合计']
                analysis['current_ratio'] = current_ratio.iloc[-1] if not current_ratio.empty else None

            # 速动比率
            if '流动资产合计' in balance_df.columns and '存货' in balance_df.columns and '流动负债合计' in balance_df.columns:
                quick_assets = balance_df['流动资产合计'] - balance_df['存货']
                quick_ratio = quick_assets / balance_df['流动负债合计']
                analysis['quick_ratio'] = quick_ratio.iloc[-1] if not quick_ratio.empty else None

            return analysis

        except Exception as e:
            print(f"分析偿债能力失败: {e}")
            return None

    def get_industry_comparison(self, symbol):
        """
        获取行业对比数据

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        dict
            行业对比数据
        """
        try:
            # 获取股票所属行业
            stock_info = ak.stock_individual_info_em(symbol=symbol)
            if stock_info is not None and '行业' in stock_info.columns:
                industry = stock_info['行业'].iloc[0]

                # 获取行业数据（简化处理）
                industry_data = {
                    'industry': industry,
                    'avg_pe': None,
                    'avg_pb': None,
                    'avg_dividend_yield': None
                }

                # TODO: 实现获取行业平均估值数据
                # 这里返回占位数据
                return industry_data
            else:
                return None

        except Exception as e:
            print(f"获取行业对比数据失败: {e}")
            return None

    def generate_fundamental_score(self, symbol):
        """
        生成基本面综合评分

        Parameters:
        -----------
        symbol : str
            股票代码

        Returns:
        --------
        dict
            基本面评分结果
        """
        score = {
            'symbol': symbol,
            'profitability_score': 0,
            'solvency_score': 0,
            'valuation_score': 0,
            'growth_score': 0,
            'total_score': 0
        }

        try:
            # 1. 盈利能力评分
            profitability = self.analyze_profitability(symbol)
            if profitability:
                roe = profitability.get('roe', 0)
                roa = profitability.get('roa', 0)
                growth = profitability.get('net_profit_growth', 0)

                # 简化评分逻辑
                if roe > 15:
                    score['profitability_score'] += 30
                elif roe > 10:
                    score['profitability_score'] += 20
                elif roe > 5:
                    score['profitability_score'] += 10

                if growth > 20:
                    score['profitability_score'] += 20
                elif growth > 10:
                    score['profitability_score'] += 10

            # 2. 偿债能力评分
            solvency = self.analyze_solvency(symbol)
            if solvency:
                debt_ratio = solvency.get('debt_ratio', 50)
                current_ratio = solvency.get('current_ratio', 1)

                if debt_ratio < 30:
                    score['solvency_score'] += 25
                elif debt_ratio < 50:
                    score['solvency_score'] += 15

                if current_ratio > 2:
                    score['solvency_score'] += 25
                elif current_ratio > 1.5:
                    score['solvency_score'] += 15

            # 3. 估值评分
            valuation = self.get_valuation_indicators(symbol)
            if valuation:
                pe = valuation.get('pe_ratio', 20)
                pb = valuation.get('pb_ratio', 2)

                if pe < 15:
                    score['valuation_score'] += 25
                elif pe < 25:
                    score['valuation_score'] += 15

                if pb < 1.5:
                    score['valuation_score'] += 25
                elif pb < 3:
                    score['valuation_score'] += 15

            # 计算总分
            score['total_score'] = sum([
                score['profitability_score'],
                score['solvency_score'],
                score['valuation_score'],
                score['growth_score']
            ]) / 100 * 100  # 归一化到0-100分

            return score

        except Exception as e:
            print(f"生成基本面评分失败: {e}")
            return score


# 使用示例
if __name__ == '__main__':
    fa = FundamentalAnalysis()

    # 示例股票
    test_symbol = '600519'  # 贵州茅台

    print(f"分析股票: {test_symbol}")

    # 获取估值指标
    valuation = fa.get_valuation_indicators(test_symbol)
    if valuation:
        print("\n估值指标:")
        for key, value in valuation.items():
            print(f"  {key}: {value}")

    # 分析盈利能力
    profitability = fa.analyze_profitability(test_symbol)
    if profitability:
        print("\n盈利能力分析:")
        for key, value in profitability.items():
            print(f"  {key}: {value}")

    # 分析偿债能力
    solvency = fa.analyze_solvency(test_symbol)
    if solvency:
        print("\n偿债能力分析:")
        for key, value in solvency.items():
            print(f"  {key}: {value}")

    # 生成基本面评分
    score = fa.generate_fundamental_score(test_symbol)
    if score:
        print("\n基本面评分:")
        for key, value in score.items():
            print(f"  {key}: {value}")