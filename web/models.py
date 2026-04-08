#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据模型模块 - 定义数据结构和数据库模型
"""

from datetime import datetime
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

@dataclass
class StockInfo:
    """股票基本信息"""
    symbol: str
    name: str
    market: str
    industry: Optional[str] = None
    listing_date: Optional[str] = None
    created_at: Optional[datetime] = None

@dataclass
class StockPrice:
    """股票价格数据"""
    symbol: str
    trade_date: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    amount: Optional[float] = None
    created_at: Optional[datetime] = None

@dataclass
class TechnicalIndicator:
    """技术指标数据"""
    symbol: str
    trade_date: str
    ma5: Optional[float] = None
    ma10: Optional[float] = None
    ma20: Optional[float] = None
    ma60: Optional[float] = None
    rsi: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_hist: Optional[float] = None
    k: Optional[float] = None
    d: Optional[float] = None
    j: Optional[float] = None
    boll_upper: Optional[float] = None
    boll_middle: Optional[float] = None
    boll_lower: Optional[float] = None
    created_at: Optional[datetime] = None

@dataclass
class BacktestResult:
    """回测结果"""
    id: Optional[int] = None
    symbol: Optional[str] = None
    strategy_name: Optional[str] = None
    strategy_params: Optional[Dict[str, Any]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    initial_capital: Optional[float] = None
    final_value: Optional[float] = None
    total_return: Optional[float] = None
    annualized_return: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown: Optional[float] = None
    win_rate: Optional[float] = None
    total_trades: Optional[int] = None
    trades: Optional[List[Dict]] = None
    portfolio_values: Optional[List[float]] = None
    created_at: Optional[datetime] = None

@dataclass
class Strategy:
    """交易策略"""
    name: str
    description: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    category: Optional[str] = None  # 'trend', 'mean_reversion', 'breakout', etc.
    created_at: Optional[datetime] = None

@dataclass
class Portfolio:
    """投资组合"""
    id: Optional[int] = None
    name: str
    description: Optional[str] = None
    symbols: List[str]
    weights: Optional[List[float]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

@dataclass
class TradeSignal:
    """交易信号"""
    symbol: str
    signal_type: str  # 'buy', 'sell', 'hold'
    signal_strength: float  # 0-1
    reason: Optional[str] = None
    price: Optional[float] = None
    timestamp: Optional[datetime] = None
    strategy: Optional[str] = None

@dataclass
class RiskMetrics:
    """风险指标"""
    symbol: Optional[str] = None
    period: Optional[str] = None
    volatility: Optional[float] = None
    beta: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    max_drawdown: Optional[float] = None
    var_95: Optional[float] = None
    cvar_95: Optional[float] = None
    calculated_at: Optional[datetime] = None

@dataclass
class FundamentalMetrics:
    """基本面指标"""
    symbol: str
    period: str  # '2023', '2023Q4', etc.
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    ps_ratio: Optional[float] = None
    dividend_yield: Optional[float] = None
    roe: Optional[float] = None
    roa: Optional[float] = None
    debt_ratio: Optional[float] = None
    current_ratio: Optional[float] = None
    revenue_growth: Optional[float] = None
    profit_growth: Optional[float] = None
    calculated_at: Optional[datetime] = None

class DatabaseModels:
    """数据库模型转换工具类"""

    @staticmethod
    def stock_info_to_dict(stock_info: StockInfo) -> Dict[str, Any]:
        """StockInfo转换为字典"""
        return {
            'symbol': stock_info.symbol,
            'name': stock_info.name,
            'market': stock_info.market,
            'industry': stock_info.industry,
            'listing_date': stock_info.listing_date,
            'created_at': stock_info.created_at.isoformat() if stock_info.created_at else None
        }

    @staticmethod
    def stock_price_to_dict(stock_price: StockPrice) -> Dict[str, Any]:
        """StockPrice转换为字典"""
        return {
            'symbol': stock_price.symbol,
            'trade_date': stock_price.trade_date,
            'open': stock_price.open,
            'high': stock_price.high,
            'low': stock_price.low,
            'close': stock_price.close,
            'volume': stock_price.volume,
            'amount': stock_price.amount,
            'created_at': stock_price.created_at.isoformat() if stock_price.created_at else None
        }

    @staticmethod
    def backtest_result_to_dict(result: BacktestResult) -> Dict[str, Any]:
        """BacktestResult转换为字典"""
        return {
            'id': result.id,
            'symbol': result.symbol,
            'strategy_name': result.strategy_name,
            'strategy_params': result.strategy_params,
            'start_date': result.start_date,
            'end_date': result.end_date,
            'initial_capital': result.initial_capital,
            'final_value': result.final_value,
            'total_return': result.total_return,
            'annualized_return': result.annualized_return,
            'sharpe_ratio': result.sharpe_ratio,
            'max_drawdown': result.max_drawdown,
            'win_rate': result.win_rate,
            'total_trades': result.total_trades,
            'trades': result.trades,
            'portfolio_values': result.portfolio_values,
            'created_at': result.created_at.isoformat() if result.created_at else None
        }

    @staticmethod
    def dict_to_stock_info(data: Dict[str, Any]) -> StockInfo:
        """字典转换为StockInfo"""
        return StockInfo(
            symbol=data.get('symbol'),
            name=data.get('name'),
            market=data.get('market'),
            industry=data.get('industry'),
            listing_date=data.get('listing_date'),
            created_at=datetime.fromisoformat(data['created_at']) if data.get('created_at') else None
        )

    @staticmethod
    def dict_to_stock_price(data: Dict[str, Any]) -> StockPrice:
        """字典转换为StockPrice"""
        return StockPrice(
            symbol=data.get('symbol'),
            trade_date=data.get('trade_date'),
            open=float(data.get('open', 0)),
            high=float(data.get('high', 0)),
            low=float(data.get('low', 0)),
            close=float(data.get('close', 0)),
            volume=int(data.get('volume', 0)),
            amount=float(data.get('amount', 0)) if data.get('amount') else None,
            created_at=datetime.fromisoformat(data['created_at']) if data.get('created_at') else None
        )


# 使用示例
if __name__ == '__main__':
    # 示例数据模型使用
    stock = StockInfo(
        symbol='600519',
        name='贵州茅台',
        market='SH',
        industry='白酒',
        listing_date='2001-08-27'
    )
    print(f"股票信息: {stock}")

    price = StockPrice(
        symbol='600519',
        trade_date='2024-01-15',
        open=100.0,
        high=102.5,
        low=99.5,
        close=101.2,
        volume=1000000
    )
    print(f"价格数据: {price}")

    # 转换为字典
    db_models = DatabaseModels()
    stock_dict = db_models.stock_info_to_dict(stock)
    print(f"股票信息字典: {stock_dict}")

    price_dict = db_models.stock_price_to_dict(price)
    print(f"价格数据字典: {price_dict}")