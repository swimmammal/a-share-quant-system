#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
定时任务模块
"""

from .data_update import (
    update_stock_data,
    update_index_data,
    update_intraday_data,
    update_fundamental_data
)

from .analysis_tasks import (
    run_daily_analysis,
    run_technical_analysis,
    run_fundamental_analysis,
    run_risk_analysis,
    run_screening_analysis,
    generate_reports,
    generate_daily_report,
    generate_weekly_report,
    generate_monthly_report
)

from .cleanup_tasks import (
    cleanup_old_data,
    cleanup_temp_files,
    cleanup_database,
    cleanup_old_price_data,
    cleanup_old_indicators_data,
    cleanup_old_reports,
    cleanup_cache_files
)

__all__ = [
    # 数据更新任务
    'update_stock_data',
    'update_index_data',
    'update_intraday_data',
    'update_fundamental_data',

    # 分析任务
    'run_daily_analysis',
    'run_technical_analysis',
    'run_fundamental_analysis',
    'run_risk_analysis',
    'run_screening_analysis',
    'generate_reports',
    'generate_daily_report',
    'generate_weekly_report',
    'generate_monthly_report',

    # 清理任务
    'cleanup_old_data',
    'cleanup_temp_files',
    'cleanup_database',
    'cleanup_old_price_data',
    'cleanup_old_indicators_data',
    'cleanup_old_reports',
    'cleanup_cache_files'
]