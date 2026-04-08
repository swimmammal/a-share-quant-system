# A-Share Multi-Factor Quantitative Stock Selection System

## Overview

This project is a production-oriented multi-factor quantitative stock selection system for the China A-share market. It integrates data ingestion, factor modeling, portfolio construction, and backtesting into a unified pipeline, with a focus on robustness, interpretability, and deployability.

The system is designed for small-to-mid-sized quantitative funds and research teams seeking a modular and extensible framework for equity selection.

---

## Key Features

### 1. Multi-Source Data Integration

* Market data: Tushare (OHLCV)
* Valuation & turnover: Baostock
* Market cap & fund flow: Akshare (Baidu API)
* Financial statements: income, balance sheet, cash flow

### 2. Factor Model (20 Factors)

Covers major factor families:

* Value: EP, BP, SP
* Growth: revenue, net profit
* Quality: ROE, gross margin, cashflow quality
* Risk: volatility, beta, leverage
* Momentum & Reversal
* Liquidity & Turnover

Dynamic factor selection is applied using:

* RankIC
* ICIR (rolling 12 months)
* Momentum-based scoring with failure probability adjustment

### 3. Cross-Sectional Stock Pooling

* Large Cap: Top 300 by market cap
* Mid Cap: 301–800
* Small Cap: 801+

Each pool uses:

* Independent factor validity filtering
* Blacklist mechanisms
* Adaptive factor selection

### 4. Portfolio Construction

* Score-based ranking within each pool
* Turnover constraints:

  * Buffer mechanism for existing holdings
  * Replacement threshold for new entries
* Risk filtering:

  * ST stocks excluded
  * Minimum market cap threshold
  * IPO seasoning filter

### 5. Backtesting Framework

* Monthly rebalancing
* Transaction cost modeling (0.04% round-trip)
* Benchmark comparison
* Metrics:

  * Annualized return
  * Sharpe ratio
  * Max drawdown
  * Information ratio

### 6. Visualization Dashboard (Dash + Plotly)

* Portfolio performance overview
* Factor analytics (in progress)
* Portfolio holdings (in progress)

---

## Backtest Performance (2021-01 to 2026-02)

| Metric             | Large  | Mid    | Small  | Combined |
| ------------------ | ------ | ------ | ------ | -------- |
| Annual Return      | 23.09% | 11.79% | 27.01% | 23.17%   |
| Excess Return      | 26.51% | 15.21% | 30.43% | 26.59%   |
| Sharpe Ratio       | 0.24   | 0.36   | 0.88   | 0.52     |
| Max Drawdown       | 29.17% | 22.30% | 33.49% | 21.13%   |
| Information Ratio  | 0.48   | 1.11   | 1.31   | 0.79     |
| Win Rate (Monthly) | 54.8%  | 54.8%  | 74.2%  | 66.1%    |

> Note: Large-cap portfolio volatility anomaly (~84%) is under investigation.

---

## System Architecture

```
data layer  →  factor engine  →  selection engine  →  backtest  →  dashboard
```

* **Data Layer**: ingestion, cleaning, validation
* **Factor Engine**: factor computation + evaluation
* **Selection Engine**: dynamic factor selection + stock scoring
* **Backtest Engine**: portfolio simulation
* **Dashboard**: visualization and monitoring

---

## Project Structure (Production-Oriented)

```
stock-quant-system/
│
├── data/                     # Data ingestion layer
│   ├── stock_daily_update.py
│   ├── fetch_market_cap.py
│   ├── fetch_financial.py
│   ├── fetch_margin_trading.py
│   ├── fetch_fund_flow.py
│   └── quality_monitor.py
│
├── analysis/                 # Core quantitative engine
│   ├── factor_calculator.py
│   ├── dynamic_factor_engine.py
│   ├── stock_selector.py
│   ├── backtest.py
│   └── signal_monitor.py
│
├── web/                      # Visualization layer (Dash)
│   ├── app.py
│   ├── layouts/
│   └── callbacks/
│
├── configs/                  # Configuration files
│   ├── factor_direction.json
│   └── repair_policy.json
│
├── scripts/                  # Task orchestration
│   └── run_month_end.bat
│
├── docs/                     # Documentation (recommended)
│   ├── architecture.md
│   └── factor_methodology.md
│
├── .env.example              # Environment variable template
├── requirements.txt
├── README.md
└── .gitignore
```

---

## Setup Instructions

### 1. Environment

* Python 3.9+
* MySQL

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Create `.env` file based on:

```
DB_HOST=
DB_PORT=
DB_USER=
DB_PASSWORD=
DB_NAME=
TUSHARE_TOKEN=
```

### 4. Run Core Pipeline (Month-End)

```bash
python analysis/factor_calculator.py --date YYYY-MM-DD
python analysis/dynamic_factor_engine.py --all
python analysis/stock_selector.py --all
python analysis/backtest.py
```

### 5. Launch Dashboard

```bash
python web/app.py
```

---

## Roadmap

### High Priority

* Fix large-cap volatility anomaly
* Complete dashboard (factor & portfolio views)

### Medium Priority

* Margin trading factor integration
* Northbound capital factor

### Low Priority

* Cloud deployment
* Authentication system

---

## Commercialization Notes

* Target users: small quantitative funds / research teams
* Deployment: cloud-based (Aliyun / Tencent Cloud)
* Pricing model: project-based + subscription
* Data compliance: Baostock licensing constraints must be addressed

---

## Disclaimer

This project is for research and educational purposes only. It does not constitute investment advice.

---

## Contact

For collaboration or deployment inquiries, please reach out via GitHub Issues or direct contact.
