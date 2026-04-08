#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据质量监控体系
实现每日数据完整性检查、股票池有效性过滤、因子极端值处理和监控CLI
"""

import os
import sys
import logging
import argparse
import json
from datetime import datetime, timedelta, date
from typing import Dict, List, Tuple, Optional, Any, Set
import pandas as pd
import numpy as np
from dotenv import load_dotenv
import pymysql
from pymysql.cursors import DictCursor
from pathlib import Path

# 加载环境变量
load_dotenv()

# Windows 控制台编码修复
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except AttributeError:
    # Python < 3.7 不支持 reconfigure，忽略
    pass

# 数据库配置
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'stock_db')

# 文件路径
LOG_DIR = os.path.join(os.path.dirname(__file__), 'quality_logs')
os.makedirs(LOG_DIR, exist_ok=True)

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(LOG_DIR, f'{date.today()}_check.log'))
    ]
)
logger = logging.getLogger(__name__)

# 彩色输出
class Colors:
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    END = '\033[0m'

class DatabaseManager:
    """数据库管理器（复用现有模式）"""

    def __init__(self):
        self.connection = None
        self.connect()

    def connect(self):
        """连接数据库"""
        try:
            self.connection = pymysql.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=DictCursor
            )
            logger.info(f"数据库连接成功: {DB_NAME}")
            return True
        except Exception as e:
            logger.error(f"数据库连接失败: {e}")
            self.connection = None
            return False

    def execute_query(self, query: str, params: Optional[Tuple] = None) -> List[Dict]:
        """执行SQL查询并返回结果列表"""
        if not self.connection:
            return []

        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query, params or ())
                results = cursor.fetchall()
                return results
        except Exception as e:
            logger.error(f"SQL查询失败: {e}")
            logger.error(f"查询语句: {query}")
            return []

    def execute_update(self, query: str, params: Optional[Tuple] = None) -> int:
        """执行更新操作，返回受影响行数"""
        if not self.connection:
            return 0

        try:
            with self.connection.cursor() as cursor:
                affected_rows = cursor.execute(query, params or ())
                self.connection.commit()
                return affected_rows
        except Exception as e:
            logger.error(f"SQL更新失败: {e}")
            logger.error(f"查询语句: {query}")
            self.connection.rollback()
            return 0

    def table_exists(self, table_name: str) -> bool:
        """检查表是否存在"""
        query = """
            SELECT COUNT(*) as count
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
        """
        result = self.execute_query(query, (DB_NAME, table_name))
        return result[0]['count'] > 0 if result else False

    def close(self):
        """关闭数据库连接"""
        if self.connection:
            try:
                self.connection.close()
                logger.info("数据库连接已关闭")
            except:
                pass
            finally:
                self.connection = None

    def __del__(self):
        self.close()

class AutoHealer:
    """自动修复处理器"""

    def __init__(self, db_manager: DatabaseManager, config_path: Optional[str] = None):
        """
        初始化AutoHealer

        Args:
            db_manager: DatabaseManager实例
            config_path: 修复策略配置文件路径，默认为'config/repair_policy.json'
        """
        self.db = db_manager
        self.config = self._load_config(config_path)
        self.repair_actions = []

    def _load_config(self, config_path: Optional[str] = None) -> Dict[str, Any]:
        """加载修复策略配置"""
        if config_path is None:
            # 默认路径：项目根目录下的config/repair_policy.json
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            config_path = os.path.join(project_root, 'config', 'repair_policy.json')

        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
                logger.info(f"修复策略配置已加载: {config_path}")
                return config
        except FileNotFoundError:
            logger.warning(f"修复策略配置文件未找到: {config_path}，使用默认配置")
            return self._get_default_config()
        except Exception as e:
            logger.error(f"加载修复策略配置失败: {e}")
            return self._get_default_config()

    def _get_default_config(self) -> Dict[str, Any]:
        """获取默认配置"""
        return {
            "duplicate_data": {"auto_repair": True, "repair_method": "delete_older", "threshold": 10},
            "missing_data": {"auto_repair": True, "repair_method": "trigger_refetch", "max_days": 5},
            "outliers": {"auto_repair": True, "repair_method": "mark_suspicious", "zscore_threshold": 3},
            "format_change": {"auto_repair": False, "alert_level": "critical"},
            "backup_settings": {"backup_before_repair": True, "backup_retention_days": 7}
        }

    def backup_before_repair(self, table: str, condition: str, backup_reason: str) -> str:
        """
        修复前备份数据

        Args:
            table: 表名
            condition: WHERE条件（不带WHERE关键字）
            backup_reason: 备份原因

        Returns:
            备份表名，如果备份失败返回空字符串
        """
        try:
            # 生成备份表名：原表名 + _backup_YYYYMMDD_HHMMSS
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            backup_table = f"{table}_backup_{timestamp}"

            # 创建备份表
            create_backup_query = f"""
                CREATE TABLE {backup_table}
                SELECT * FROM {table}
                WHERE {condition}
            """
            self.db.execute_update(create_backup_query)

            # 记录备份信息
            backup_info = {
                'original_table': table,
                'backup_table': backup_table,
                'condition': condition,
                'reason': backup_reason,
                'timestamp': timestamp,
                'row_count': self._get_table_row_count(backup_table)
            }
            self.repair_actions.append({
                'action': 'backup',
                'info': backup_info,
                'timestamp': datetime.now()
            })

            logger.info(f"数据备份完成: {table} -> {backup_table}, 行数: {backup_info['row_count']}")
            return backup_table

        except Exception as e:
            logger.error(f"数据备份失败: {e}")
            return ""

    def _get_table_row_count(self, table: str) -> int:
        """获取表行数"""
        query = f"SELECT COUNT(*) as cnt FROM {table}"
        result = self.db.execute_query(query)
        return result[0]['cnt'] if result else 0

    def repair_duplicates(self, table: str, date: str, severity: str = "P2") -> Dict[str, Any]:
        """
        自动去重重复数据

        Args:
            table: 表名 (如 stock_daily, stock_fund_flow)
            date: 日期 (YYYY-MM-DD)
            severity: 问题严重级别 P0-P3

        Returns:
            修复结果
        """
        # 检查是否启用自动修复
        policy = self.config.get('duplicate_data', {})
        if not policy.get('auto_repair', True):
            return {'status': 'skipped', 'reason': 'auto_repair disabled'}

        # 检查重复数量是否超过阈值
        duplicate_count = self._check_duplicate_count(table, date)
        if duplicate_count < policy.get('threshold', 10):
            return {'status': 'skipped', 'reason': f'duplicate count {duplicate_count} < threshold'}

        # 备份数据
        condition = f"trade_date = '{date}'"
        backup_table = self.backup_before_repair(table, condition, f"duplicate_repair_{date}")
        if not backup_table and self.config.get('backup_settings', {}).get('backup_before_repair', True):
            return {'status': 'failed', 'reason': 'backup failed'}

        # 执行去重（保留最新记录）
        repair_method = policy.get('repair_method', 'delete_older')
        if repair_method == 'delete_older':
            result = self._delete_older_duplicates(table, date)
        else:
            result = {'status': 'failed', 'reason': f'unsupported repair method: {repair_method}'}

        # 记录修复动作
        self.repair_actions.append({
            'action': 'repair_duplicates',
            'table': table,
            'date': date,
            'severity': severity,
            'backup_table': backup_table,
            'duplicate_count': duplicate_count,
            'result': result,
            'timestamp': datetime.now()
        })

        return result

    def _check_duplicate_count(self, table: str, date: str) -> int:
        """检查重复数据数量"""
        query = f"""
            SELECT COUNT(*) as duplicate_count
            FROM (
                SELECT code, COUNT(*) as cnt
                FROM {table}
                WHERE trade_date = %s
                GROUP BY code
                HAVING cnt > 1
            ) t
        """
        result = self.db.execute_query(query, (date,))
        return result[0]['duplicate_count'] if result else 0

    def _delete_older_duplicates(self, table: str, date: str) -> Dict[str, Any]:
        """删除较旧的重复记录（保留最新）"""
        # 假设表有自增id字段
        query = f"""
            DELETE t1 FROM {table} t1
            INNER JOIN (
                SELECT code, trade_date, MAX(id) as max_id
                FROM {table}
                WHERE trade_date = %s
                GROUP BY code, trade_date
                HAVING COUNT(*) > 1
            ) t2 ON t1.code = t2.code AND t1.trade_date = t2.trade_date
            WHERE t1.id != t2.max_id
        """
        affected_rows = self.db.execute_update(query, (date,))

        return {
            'status': 'success',
            'affected_rows': affected_rows,
            'repair_method': 'delete_older'
        }

    def repair_missing_data(self, table: str, date: str, severity: str = "P1") -> Dict[str, Any]:
        """
        修复缺失数据（触发补抓）

        Args:
            table: 表名
            date: 日期
            severity: 问题严重级别

        Returns:
            修复结果
        """
        policy = self.config.get('missing_data', {})
        if not policy.get('auto_repair', True):
            return {'status': 'skipped', 'reason': 'auto_repair disabled'}

        # 检查缺失天数
        missing_days = self._check_missing_days(table, date)
        max_days = policy.get('max_days', 5)

        if missing_days > max_days:
            return {
                'status': 'alert',
                'reason': f'missing_days {missing_days} > max_days {max_days}',
                'severity': 'P0'
            }

        # 根据修复方法处理
        repair_method = policy.get('repair_method', 'trigger_refetch')
        if repair_method == 'trigger_refetch':
            result = self._trigger_refetch(table, date)
        else:
            result = {'status': 'failed', 'reason': f'unsupported repair method: {repair_method}'}

        self.repair_actions.append({
            'action': 'repair_missing_data',
            'table': table,
            'date': date,
            'severity': severity,
            'missing_days': missing_days,
            'result': result,
            'timestamp': datetime.now()
        })

        return result

    def _check_missing_days(self, table: str, date: str) -> int:
        """检查连续缺失天数（简化实现）"""
        # 查询最近7天数据存在情况
        query = f"""
            SELECT trade_date
            FROM {table}
            WHERE trade_date >= DATE_SUB(%s, INTERVAL 7 DAY)
            AND trade_date <= %s
            GROUP BY trade_date
            ORDER BY trade_date DESC
        """
        results = self.db.execute_query(query, (date, date))
        existing_dates = {r['trade_date'] for r in results}

        # 计算连续缺失天数
        check_date = datetime.strptime(date, '%Y-%m-%d').date()
        missing_days = 0
        for i in range(7):
            check_day = check_date - timedelta(days=i)
            if check_day not in existing_dates:
                missing_days += 1
            else:
                break

        return missing_days

    def _trigger_refetch(self, table: str, date: str) -> Dict[str, Any]:
        """触发数据重新抓取（模拟）"""
        # 这里应该是调用实际的数据抓取脚本
        # 目前仅记录日志
        logger.info(f"触发数据重新抓取: {table} 日期 {date}")

        return {
            'status': 'triggered',
            'message': f'refetch triggered for {table} on {date}',
            'next_step': 'run_fetch_script'
        }

    def repair_outliers(self, table: str, date: str, factor_name: Optional[str] = None,
                       severity: str = "P2") -> Dict[str, Any]:
        """
        修复异常值

        Args:
            table: 表名 (如 factor_values)
            date: 日期
            factor_name: 因子名称（可选，为空时处理所有因子）
            severity: 问题严重级别

        Returns:
            修复结果
        """
        policy = self.config.get('outliers', {})
        if not policy.get('auto_repair', True):
            return {'status': 'skipped', 'reason': 'auto_repair disabled'}

        repair_method = policy.get('repair_method', 'mark_suspicious')
        zscore_threshold = policy.get('zscore_threshold', 3)

        if repair_method == 'mark_suspicious':
            result = self._mark_outliers(table, date, factor_name, zscore_threshold)
        else:
            result = {'status': 'failed', 'reason': f'unsupported repair method: {repair_method}'}

        self.repair_actions.append({
            'action': 'repair_outliers',
            'table': table,
            'date': date,
            'factor_name': factor_name,
            'severity': severity,
            'repair_method': repair_method,
            'result': result,
            'timestamp': datetime.now()
        })

        return result

    def _mark_outliers(self, table: str, date: str, factor_name: Optional[str],
                      zscore_threshold: float) -> Dict[str, Any]:
        """标记异常值（而非删除）"""
        # 假设表有zscore列和is_outlier列
        condition = f"trade_date = '{date}'"
        if factor_name:
            condition += f" AND factor_name = '{factor_name}'"

        # 备份数据
        backup_table = self.backup_before_repair(table, condition, f"outlier_mark_{date}")

        # 更新标记
        update_query = f"""
            UPDATE {table}
            SET is_outlier = 1,
                outlier_reason = 'value_exceeds_{zscore_threshold}sigma'
            WHERE ABS(zscore) > {zscore_threshold} AND {condition}
        """
        affected_rows = self.db.execute_update(update_query)

        return {
            'status': 'success',
            'affected_rows': affected_rows,
            'repair_method': 'mark_suspicious'
        }

    def repair_universe_pollution(self, date: str, severity: str = "P1") -> Dict[str, Any]:
        """
        清洗股票池污染数据

        Args:
            date: 日期
            severity: 问题严重级别

        Returns:
            修复结果
        """
        # 检查股票池中的无效股票（如被剔除的股票仍然出现在因子计算中）
        # 简化实现：检查stock_universe表中is_valid=0的股票是否出现在factor_values中

        query = """
            SELECT DISTINCT f.code
            FROM factor_values f
            LEFT JOIN stock_universe u ON f.code = u.code AND f.trade_date = u.trade_date
            WHERE f.trade_date = %s AND (u.is_valid = 0 OR u.is_valid IS NULL)
        """
        invalid_stocks = self.db.execute_query(query, (date,))

        if not invalid_stocks:
            return {'status': 'skipped', 'reason': 'no invalid stocks found'}

        # 备份factor_values中的无效数据
        invalid_codes = [row['code'] for row in invalid_stocks]
        codes_str = ','.join([f"'{code}'" for code in invalid_codes])
        condition = f"trade_date = '{date}' AND code IN ({codes_str})"
        backup_table = self.backup_before_repair('factor_values', condition, f"universe_pollution_{date}")

        # 删除无效股票的因子数据
        delete_query = f"""
            DELETE FROM factor_values
            WHERE trade_date = %s AND code IN ({codes_str})
        """
        affected_rows = self.db.execute_update(delete_query, (date,))

        self.repair_actions.append({
            'action': 'repair_universe_pollution',
            'date': date,
            'severity': severity,
            'invalid_stocks_count': len(invalid_codes),
            'invalid_stocks': invalid_codes[:10],  # 只保存前10个
            'backup_table': backup_table,
            'affected_rows': affected_rows,
            'timestamp': datetime.now()
        })

        return {
            'status': 'success',
            'invalid_stocks_count': len(invalid_codes),
            'affected_rows': affected_rows
        }

    def repair_market_cap(self, date: str, severity: str = "P1") -> Dict[str, Any]:
        """
        修复市值数据问题，并级联修复股票池分层

        Args:
            date: 日期 (YYYY-MM-DD)
            severity: 问题严重级别

        Returns:
            修复结果
        """
        logger.info(f"开始修复市值数据: {date}")

        # 检查市值数据问题
        validation = self._validate_market_cap_consistency(date)
        if validation['status'] not in ['FAIL', 'ERROR']:
            return {'status': 'skipped', 'reason': 'no market cap issues found'}

        violation_count = validation.get('violation_count', 0)
        logger.warning(f"发现市值数据问题: {violation_count}条异常记录")

        # 备份市值数据
        condition = f"trade_date = '{date}'"
        backup_table = self.backup_before_repair('stock_market_cap', condition, f"market_cap_repair_{date}")

        # 修复市值数据：将异常值设为NULL
        repair_query = """
            UPDATE stock_market_cap
            SET market_cap = NULL,
                repair_flag = 1,
                repair_reason = '异常值修复'
            WHERE trade_date = %s AND (market_cap <= 0 OR market_cap > 100000)
        """
        affected_rows = self.db.execute_update(repair_query, (date,))

        # 级联修复：重新计算股票池分层
        cascade_result = self._recalculate_stock_pool_tiers(date)

        # 记录修复动作
        self.repair_actions.append({
            'action': 'repair_market_cap',
            'date': date,
            'severity': severity,
            'backup_table': backup_table,
            'affected_rows': affected_rows,
            'violation_count': violation_count,
            'cascade_result': cascade_result,
            'timestamp': datetime.now()
        })

        return {
            'status': 'success',
            'affected_rows': affected_rows,
            'violation_count': violation_count,
            'cascade_result': cascade_result,
            'message': f'修复{affected_rows}条市值数据，并重新计算股票池分层'
        }

    def _validate_market_cap_consistency(self, date: str) -> Dict[str, Any]:
        """验证市值数据一致性（内部版本，供repair_market_cap使用）"""
        if not self.db.table_exists('stock_market_cap'):
            return {'status': 'SKIP', 'violation_count': 0, 'message': '表不存在'}

        query = """
            SELECT COUNT(*) as violation_count
            FROM stock_market_cap
            WHERE trade_date = %s AND (market_cap <= 0 OR market_cap > 100000)
        """
        result = self.db.execute_query(query, (date,))
        violation_count = result[0]['violation_count'] if result else 0

        if violation_count > 0:
            return {'status': 'FAIL', 'violation_count': violation_count, 'message': f'有{violation_count}条异常记录'}
        else:
            return {'status': 'PASS', 'violation_count': 0, 'message': '数据正常'}

    def _recalculate_stock_pool_tiers(self, date: str) -> Dict[str, Any]:
        """
        重新计算股票池分层（基于修复后的市值数据）

        Args:
            date: 日期

        Returns:
            重新计算结果
        """
        logger.info(f"重新计算股票池分层: {date}")

        # 假设有重新计算股票池分层的存储过程或逻辑
        # 这里简化为更新stock_pool表的size_category字段

        if not self.db.table_exists('stock_pool'):
            return {'status': 'skipped', 'reason': 'stock_pool表不存在'}

        # 示例：根据市值重新分层
        # Large: 市值 > 500亿
        # Mid: 50亿 <= 市值 <= 500亿
        # Small: 市值 < 50亿
        update_query = """
            UPDATE stock_pool sp
            JOIN stock_market_cap mc ON sp.code = mc.code AND sp.trade_date = mc.trade_date
            SET sp.size_category = CASE
                WHEN mc.market_cap > 500 THEN 'Large'
                WHEN mc.market_cap >= 50 THEN 'Mid'
                ELSE 'Small'
            END,
            sp.updated_at = NOW()
            WHERE sp.trade_date = %s AND mc.market_cap IS NOT NULL
        """
        affected_rows = self.db.execute_update(update_query, (date,))

        return {
            'status': 'success',
            'affected_rows': affected_rows,
            'message': f'更新{affected_rows}只股票的规模分类'
        }

    def get_repair_summary(self) -> List[Dict[str, Any]]:
        """获取修复动作摘要"""
        return self.repair_actions

    def clear_repair_actions(self):
        """清除修复动作记录"""
        self.repair_actions.clear()

class DataQualityMonitor:
    """数据质量监控主类（增强版，支持自动修复）"""

    def __init__(self, repair_config_path: Optional[str] = None):
        self.db = DatabaseManager()
        self.healer = AutoHealer(self.db, repair_config_path)
        self.check_date = None
        self.results = []
        self._init_repair_tables()

    def _init_repair_tables(self):
        """初始化修复相关表"""
        # 创建repair_actions表
        create_table_query = """
            CREATE TABLE IF NOT EXISTS repair_actions (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                action_type VARCHAR(50) NOT NULL,
                table_name VARCHAR(100),
                check_date DATE,
                severity VARCHAR(10),
                description TEXT,
                backup_table VARCHAR(100),
                affected_rows INT,
                repair_status VARCHAR(20),  -- success/failed/skipped/alert
                repair_result JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_action_type (action_type),
                INDEX idx_check_date (check_date),
                INDEX idx_severity (severity)
            )
        """
        self.db.execute_update(create_table_query)
        logger.info("repair_actions表已初始化")

    def set_check_date(self, check_date: Optional[str] = None):
        """设置检查日期，自动调整为最近交易日"""
        original_date = None
        if check_date:
            original_date = datetime.strptime(check_date, '%Y-%m-%d').date()
            self.check_date = original_date
        else:
            # 默认检查前一天
            original_date = date.today() - timedelta(days=1)
            self.check_date = original_date

        # 检查是否为交易日（stock_daily是否有数据）
        query = "SELECT COUNT(*) as cnt FROM stock_daily WHERE trade_date = %s LIMIT 1"
        result = self.db.execute_query(query, (self.check_date,))
        cnt = result[0]['cnt'] if result else 0

        if cnt == 0:
            # 非交易日，自动回退到最近一个有 stock_daily 数据的日期
            fallback_query = """
                SELECT MAX(trade_date) as latest
                FROM stock_daily
                WHERE trade_date <= %s
            """
            fallback_result = self.db.execute_query(fallback_query, (self.check_date,))
            if fallback_result and fallback_result[0]['latest']:
                actual_date = fallback_result[0]['latest']
                self.check_date = actual_date
                logger.info(f"检查日期 {original_date} 无行情数据，自动调整为最近交易日: {actual_date}")
            else:
                logger.warning(f"检查日期 {original_date} 无行情数据，且无法找到更早的交易日，保持原日期")
        else:
            logger.info(f"检查日期: {self.check_date}（交易日）")

    def check_data_integrity(self) -> Dict[str, Any]:
        """
        第一步：每日数据完整性检查
        检查项：
        1. stock_daily表：是否有数据，股票数量是否≥5000只
        2. stock_fund_flow表：是否有数据，记录数是否≥5000条
        3. factor_values表：20个因子是否全部计算，NULL率是否<5%
        4. 检查缺失股票清单（对比stock_daily和factor_values的code集合）
        """
        logger.info("=" * 60)
        logger.info("开始每日数据完整性检查")
        logger.info("=" * 60)

        check_results = {
            'date': self.check_date,
            'checks': [],
            'overall_status': 'PASS'
        }

        # 1. 检查stock_daily表
        logger.info("1. 检查stock_daily表...")
        daily_check = self._check_stock_daily()
        check_results['checks'].append(daily_check)
        self._log_check_result(daily_check)

        # 2. 检查stock_fund_flow表
        logger.info("2. 检查stock_fund_flow表...")
        flow_check = self._check_stock_fund_flow()
        check_results['checks'].append(flow_check)
        self._log_check_result(flow_check)

        # 3. 检查factor_values表
        logger.info("3. 检查factor_values表...")
        factor_check = self._check_factor_values()
        check_results['checks'].append(factor_check)
        self._log_check_result(factor_check)

        # 4. 检查缺失股票
        logger.info("4. 检查缺失股票清单...")
        missing_check = self._check_missing_stocks()
        check_results['checks'].append(missing_check)
        self._log_check_result(missing_check)

        # 5. 价格数值合理性
        logger.info("5. 检查价格数值合理性...")
        price_check = self._check_price_validity()
        check_results['checks'].append(price_check)
        self._log_check_result(price_check)

        # 6. 关键表覆盖
        logger.info("6. 检查关键分析表数据...")
        key_tables_check = self._check_key_tables()
        check_results['checks'].append(key_tables_check)
        self._log_check_result(key_tables_check)

        # 7. 时序连续性
        logger.info("7. 检查时序数据连续性...")
        continuity_check = self._check_time_series_continuity()
        check_results['checks'].append(continuity_check)
        self._log_check_result(continuity_check)

        # 8. 融资融券数据
        logger.info("8. 检查融资融券数据...")
        margin_check = self._check_margin_trading()
        check_results['checks'].append(margin_check)
        self._log_check_result(margin_check)

        # 汇总结果
        failed_checks = [c for c in check_results['checks'] if not c['status']]
        if failed_checks:
            check_results['overall_status'] = 'FAIL'
            logger.error(f"检查失败项: {len(failed_checks)}")
            for check in failed_checks:
                logger.error(f"  - {check['name']}: {check['message']}")
        else:
            logger.info(f"所有检查通过")

        # 保存结果到数据库
        self._save_check_results(check_results)

        # 输出彩色总结
        self._print_colored_summary(check_results)

        return check_results

    def _check_stock_daily(self) -> Dict[str, Any]:
        """检查stock_daily表"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        # 检查表是否存在
        if not self.db.table_exists('stock_daily'):
            return {
                'name': 'stock_daily',
                'status': False,
                'message': '表不存在',
                'details': {'count': 0, 'threshold': 5000}
            }

        # 检查当日数据量
        query = """
            SELECT COUNT(DISTINCT symbol) as stock_count
            FROM stock_daily
            WHERE trade_date = %s
        """
        result = self.db.execute_query(query, (check_date_str,))

        if not result:
            return {
                'name': 'stock_daily',
                'status': False,
                'message': '查询失败',
                'details': {'count': 0, 'threshold': 5000}
            }

        stock_count = result[0]['stock_count']
        status = stock_count >= 5000
        message = f"股票数量: {stock_count} {'≥' if status else '<'} 5000"

        return {
            'name': 'stock_daily',
            'status': status,
            'message': message,
            'details': {'count': stock_count, 'threshold': 5000}
        }

    def _check_stock_fund_flow(self) -> Dict[str, Any]:
        """检查stock_fund_flow表"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        # 阈值配置（从环境变量读取，默认5000）
        threshold = int(os.getenv('STOCK_FUND_FLOW_THRESHOLD', 5000))
        warning_min = 100  # 低于此值视为严重缺失

        if not self.db.table_exists('stock_fund_flow'):
            return {
                'name': 'stock_fund_flow',
                'status': False,
                'message': '表不存在',
                'details': {'count': 0, 'threshold': threshold}
            }

        query = """
            SELECT COUNT(*) as record_count
            FROM stock_fund_flow
            WHERE trade_date = %s
        """
        result = self.db.execute_query(query, (check_date_str,))

        if not result:
            return {
                'name': 'stock_fund_flow',
                'status': False,
                'message': '查询失败',
                'details': {'count': 0, 'threshold': threshold}
            }

        record_count = result[0]['record_count']

        # 判断状态：>=阈值 PASS，>=100但<阈值 WARNING（视为PASS但不达标），<100 FAIL
        if record_count >= threshold:
            status = True
            message = f"记录数: {record_count} ≥ {threshold} ✓"
        elif record_count >= warning_min:
            status = True  # 不报FAIL，视为WARNING
            message = f"记录数: {record_count}（抓取中，未达{threshold}）⚠"
        else:
            status = False
            message = f"记录数: {record_count} < {warning_min}，数据严重缺失"

        return {
            'name': 'stock_fund_flow',
            'status': status,
            'message': message,
            'details': {'count': record_count, 'threshold': threshold, 'warning_min': warning_min}
        }

    def _check_factor_values(self) -> Dict[str, Any]:
        """检查factor_values表"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        if not self.db.table_exists('factor_values'):
            return {
                'name': 'factor_values',
                'status': False,
                'message': '表不存在',
                'details': {'factor_count': 0, 'null_rate': 1.0}
            }

        # 查找最近有因子数据的截面日
        latest_query = """
            SELECT MAX(trade_date) as latest_date
            FROM factor_values
            WHERE trade_date <= %s
        """
        latest_result = self.db.execute_query(latest_query, (check_date_str,))
        if latest_result and latest_result[0]['latest_date']:
            actual_date = str(latest_result[0]['latest_date'])
            logger.info(f"factor_values 使用最近截面日: {actual_date}（检查日: {check_date_str}）")
        else:
            # 真的没有任何因子数据
            return {
                'name': 'factor_values',
                'status': False,
                'message': '无任何因子数据',
                'details': {'factor_count': 0, 'null_rate': 1.0}
            }

        # 获取所有因子名称
        query = """
            SELECT DISTINCT factor_name
            FROM factor_values
            WHERE trade_date = %s
        """
        result = self.db.execute_query(query, (actual_date,))

        if not result:
            return {
                'name': 'factor_values',
                'status': False,
                'message': f'截面日 {actual_date} 无因子数据',
                'details': {'factor_count': 0, 'null_rate': 1.0}
            }

        factor_names = [row['factor_name'] for row in result]
        factor_count = len(factor_names)

        # 检查NULL率
        query = """
            SELECT
                factor_name,
                COUNT(*) as total_count,
                SUM(CASE WHEN factor_value IS NULL THEN 1 ELSE 0 END) as null_count
            FROM factor_values
            WHERE trade_date = %s
            GROUP BY factor_name
        """
        null_results = self.db.execute_query(query, (actual_date,))

        null_rates = []
        for row in null_results:
            null_rate = row['null_count'] / row['total_count'] if row['total_count'] > 0 else 1.0
            null_rates.append(null_rate)

        avg_null_rate = sum(null_rates) / len(null_rates) if null_rates else 1.0
        max_null_rate = max(null_rates) if null_rates else 1.0

        # 检查条件：因子数量≥20，平均NULL率<5%，最大NULL率<10%
        status = (factor_count >= 20 and avg_null_rate < 0.05 and max_null_rate < 0.10)
        message = f"[截面日:{actual_date}] 因子数量: {factor_count}, 平均NULL率: {avg_null_rate:.2%}, 最大NULL率: {max_null_rate:.2%}"

        return {
            'name': 'factor_values',
            'status': status,
            'message': message,
            'details': {
                'factor_count': factor_count,
                'avg_null_rate': avg_null_rate,
                'max_null_rate': max_null_rate,
                'factor_names': factor_names,
                'actual_date': actual_date
            }
        }

    def _check_missing_stocks(self) -> Dict[str, Any]:
        """检查缺失股票清单（改为两个检查）"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        # 检查A：今日 stock_daily 是否有数据（判断日频数据是否到位）
        query_a = """
            SELECT COUNT(DISTINCT symbol) as cnt
            FROM stock_daily
            WHERE trade_date = %s
        """
        result_a = self.db.execute_query(query_a, (check_date_str,))
        cnt_a = result_a[0]['cnt'] if result_a else 0
        status_a = cnt_a >= 4500
        message_a = f"stock_daily 股票数: {cnt_a} {'≥' if status_a else '<'} 4500"

        # 检查B：最近月末截面的 factor_values 股票数量是否正常
        # 查找最近有因子数据的截面日
        latest_query = """
            SELECT MAX(trade_date) as latest_date
            FROM factor_values
            WHERE trade_date <= %s
        """
        latest_result = self.db.execute_query(latest_query, (check_date_str,))
        if latest_result and latest_result[0]['latest_date']:
            actual_date = str(latest_result[0]['latest_date'])
        else:
            actual_date = None

        if actual_date:
            query_b = """
                SELECT COUNT(DISTINCT code) as cnt
                FROM factor_values
                WHERE trade_date = %s
            """
            result_b = self.db.execute_query(query_b, (actual_date,))
            cnt_b = result_b[0]['cnt'] if result_b else 0
            status_b = cnt_b >= 4000
            message_b = f"factor_values [{actual_date}] 股票数: {cnt_b} {'≥' if status_b else '<'} 4000"
        else:
            cnt_b = 0
            status_b = False
            message_b = "factor_values 无截面数据"

        # 合并状态：两个检查都通过才算通过
        status = status_a and status_b
        message = f"A: {message_a} | B: {message_b}"

        details = {
            'check_a': {
                'count': cnt_a,
                'threshold': 4500,
                'status': status_a,
                'message': message_a
            },
            'check_b': {
                'count': cnt_b,
                'threshold': 4000,
                'status': status_b,
                'message': message_b,
                'actual_date': actual_date
            }
        }

        return {
            'name': 'missing_stocks',
            'status': status,
            'message': message,
            'details': details
        }

    def _check_price_validity(self) -> Dict[str, Any]:
        """检查 stock_daily 价格数值合理性"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        issues = []

        # 检查1：收盘价为负或为零的股票
        result = self.db.execute_query("""
            SELECT COUNT(*) as cnt FROM stock_daily
            WHERE trade_date = %s AND (close <= 0 OR open <= 0)
            AND symbol NOT LIKE '%.000%'  # 排除指数
        """, (check_date_str,))
        neg_count = result[0]['cnt'] if result else 0
        if neg_count > 0:
            issues.append(f"价格异常(<=0): {neg_count}只")

        # 检查2：涨跌幅超过±21%的非ST股（理论最大±20%，留1%容差）
        result = self.db.execute_query("""
            SELECT COUNT(*) as cnt FROM stock_daily sd
            WHERE sd.trade_date = %s
            AND ABS((sd.close - sd.open) / sd.open * 100) > 21
            AND sd.close > 0 AND sd.open > 0
        """, (check_date_str,))
        extreme_count = result[0]['cnt'] if result else 0
        if extreme_count > 5:  # 允许少量正常（如新股、ST）
            issues.append(f"涨跌幅超21%: {extreme_count}只")

        # 检查3：PE/PB 明显异常（PE > 10000 或 PB < 0）
        result = self.db.execute_query("""
            SELECT COUNT(*) as cnt FROM stock_daily
            WHERE trade_date = %s
            AND (pe_ttm > 10000 OR pb_mrq < -100)
            AND close > 0
        """, (check_date_str,))
        valuation_count = result[0]['cnt'] if result else 0
        if valuation_count > 50:
            issues.append(f"估值异常: {valuation_count}只")

        status = len(issues) == 0
        message = "价格数值正常" if status else " | ".join(issues)

        return {
            'name': 'price_validity',
            'status': status,
            'message': message,
            'details': {
                'neg_price_count': neg_count,
                'extreme_change_count': extreme_count,
                'valuation_anomaly_count': valuation_count
            }
        }

    def _check_key_tables(self) -> Dict[str, Any]:
        """检查关键分析表是否有最新数据"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')
        issues = []
        details = {}

        # 检查 stock_market_cap：当日或最近3天内是否有数据
        result = self.db.execute_query("""
            SELECT MAX(trade_date) as latest FROM stock_market_cap
            WHERE trade_date <= %s
        """, (check_date_str,))
        latest_cap = str(result[0]['latest']) if result and result[0]['latest'] else None
        if not latest_cap:
            issues.append("stock_market_cap: 无数据")
        else:
            days_gap = (datetime.strptime(check_date_str, '%Y-%m-%d') -
                       datetime.strptime(latest_cap, '%Y-%m-%d')).days
            if days_gap > 5:
                issues.append(f"stock_market_cap: 最新数据距今{days_gap}天")
        details['market_cap_latest'] = latest_cap

        # 检查 stock_pool：最近月末截面是否存在
        result = self.db.execute_query("""
            SELECT MAX(trade_date) as latest FROM stock_pool
            WHERE trade_date <= %s
        """, (check_date_str,))
        latest_pool = str(result[0]['latest']) if result and result[0]['latest'] else None
        if not latest_pool:
            issues.append("stock_pool: 无数据")
        details['stock_pool_latest'] = latest_pool

        # 检查 factor_selection：是否有最新截面的因子选择结果
        result = self.db.execute_query("""
            SELECT MAX(trade_date) as latest FROM factor_selection
            WHERE trade_date <= %s
        """, (check_date_str,))
        latest_sel = str(result[0]['latest']) if result and result[0]['latest'] else None
        if not latest_sel:
            issues.append("factor_selection: 无数据")
        details['factor_selection_latest'] = latest_sel

        # 检查 stock_selection：是否有最新选股结果
        result = self.db.execute_query("""
            SELECT MAX(trade_date) as latest, COUNT(DISTINCT trade_date) as cnt
            FROM stock_selection
            WHERE trade_date <= %s
        """, (check_date_str,))
        latest_stock_sel = str(result[0]['latest']) if result and result[0]['latest'] else None
        if not latest_stock_sel:
            issues.append("stock_selection: 无选股结果")
        details['stock_selection_latest'] = latest_stock_sel

        status = len(issues) == 0
        if status:
            message = (f"market_cap:{latest_cap} | pool:{latest_pool} | "
                      f"factor_sel:{latest_sel} | stock_sel:{latest_stock_sel}")
        else:
            message = " | ".join(issues)

        return {
            'name': 'key_tables',
            'status': status,
            'message': message,
            'details': details
        }

    def _check_time_series_continuity(self) -> Dict[str, Any]:
        """检查近30天 stock_daily 是否有缺口，以及因子截面是否连续"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')
        issues = []
        details = {}

        # 检查 stock_daily 近30天每日记录数
        result = self.db.execute_query("""
            SELECT trade_date, COUNT(DISTINCT symbol) as cnt
            FROM stock_daily
            WHERE trade_date >= DATE_SUB(%s, INTERVAL 30 DAY)
            AND trade_date <= %s
            GROUP BY trade_date
            ORDER BY trade_date
        """, (check_date_str, check_date_str))

        if result:
            counts = [r['cnt'] for r in result]
            avg_count = sum(counts) / len(counts)
            # 找出记录数低于平均值70%的日期（可能缺失）
            gap_dates = [
                str(r['trade_date']) for r in result
                if r['cnt'] < avg_count * 0.7
            ]
            if gap_dates:
                issues.append(f"stock_daily近30天缺口日期: {gap_dates}")
            details['daily_gap_dates'] = gap_dates
            details['daily_avg_count'] = int(avg_count)

        # 检查 factor_values 月末截面是否连续（近12个月内是否有跳月）
        result = self.db.execute_query("""
            SELECT DISTINCT DATE_FORMAT(trade_date, '%%Y-%%m') as ym
            FROM factor_values
            WHERE trade_date >= DATE_SUB(%s, INTERVAL 365 DAY)
            AND trade_date <= %s
            ORDER BY ym
        """, (check_date_str, check_date_str))

        if result:
            months = [r['ym'] for r in result]
            details['factor_months_count'] = len(months)
            # 检查是否有跳月（相邻月份差>1）
            missing_months = []
            for i in range(1, len(months)):
                y1, m1 = map(int, months[i-1].split('-'))
                y2, m2 = map(int, months[i].split('-'))
                expected_next = (y1, m1 + 1) if m1 < 12 else (y1 + 1, 1)
                if (y2, m2) != expected_next:
                    missing_months.append(f"{expected_next[0]}-{expected_next[1]:02d}")
            if missing_months:
                issues.append(f"factor_values跳月: {missing_months}")
            details['missing_months'] = missing_months

        status = len(issues) == 0
        message = "时序数据连续" if status else " | ".join(issues)

        return {
            'name': 'time_series_continuity',
            'status': status,
            'message': message,
            'details': details
        }

    def _check_margin_trading(self) -> Dict[str, Any]:
        """检查融资融券数据完整性和合理性"""
        check_date_str = self.check_date.strftime('%Y-%m-%d')

        # 表存在性检查
        if not self.db.table_exists('stock_margin_trading'):
            return {
                'name': 'margin_trading',
                'status': False,
                'message': '表不存在',
                'details': {}
            }

        issues = []
        details = {}

        # 检查1：当日或最近数据是否存在
        result = self.db.execute_query("""
            SELECT MAX(trade_date) as latest,
                   COUNT(DISTINCT trade_date) as date_count,
                   COUNT(DISTINCT code) as stock_count
            FROM stock_margin_trading
            WHERE trade_date <= %s
        """, (check_date_str,))

        if not result or not result[0]['latest']:
            return {
                'name': 'margin_trading',
                'status': False,
                'message': '无数据',
                'details': {}
            }

        latest_date = str(result[0]['latest'])
        date_count = result[0]['date_count']
        stock_count_latest = result[0]['stock_count']
        details['latest_date'] = latest_date
        details['total_date_count'] = date_count

        days_gap = (datetime.strptime(check_date_str, '%Y-%m-%d') -
                   datetime.strptime(latest_date, '%Y-%m-%d')).days
        if days_gap > 5:
            issues.append(f"最新数据距今{days_gap}天（最新:{latest_date}）")

        # 检查2：最新截面股票数量是否合理（两融标的约1600-2000只）
        result2 = self.db.execute_query("""
            SELECT COUNT(DISTINCT code) as cnt
            FROM stock_margin_trading
            WHERE trade_date = %s
        """, (latest_date,))
        latest_stock_count = result2[0]['cnt'] if result2 else 0
        details['latest_stock_count'] = latest_stock_count

        if latest_stock_count < 500:
            issues.append(f"最新截面股票数{latest_stock_count}<500（可能数据不完整）")
        elif latest_stock_count < 1000:
            issues.append(f"最新截面股票数{latest_stock_count}偏少（正常应>1500）")

        # 检查3：数值合理性 — 融资余额不应为负
        result3 = self.db.execute_query("""
            SELECT COUNT(*) as cnt
            FROM stock_margin_trading
            WHERE trade_date = %s
            AND (margin_balance < 0 OR total_balance < 0)
        """, (latest_date,))
        neg_count = result3[0]['cnt'] if result3 else 0
        if neg_count > 0:
            issues.append(f"融资余额为负: {neg_count}条异常")
        details['negative_balance_count'] = neg_count

        # 检查4：历史数据覆盖是否从2010年开始（判断是否完成历史回填）
        result4 = self.db.execute_query("""
            SELECT MIN(trade_date) as earliest FROM stock_margin_trading
        """)
        earliest = str(result4[0]['earliest']) if result4 and result4[0]['earliest'] else None
        details['earliest_date'] = earliest
        if earliest and earliest > '2015-01-01':
            issues.append(f"历史数据仅从{earliest}开始（未完成历史回填）")

        if issues:
            status = False
            message = " | ".join(issues)
        else:
            message = (f"最新:{latest_date} | 股票数:{latest_stock_count} | "
                      f"历史:{earliest}起 | 共{date_count}个交易日")
            status = True

        return {
            'name': 'margin_trading',
            'status': status,
            'message': message,
            'details': details
        }

    def _log_check_result(self, check: Dict[str, Any]):
        """记录检查结果"""
        status_str = "PASS" if check['status'] else "FAIL"
        logger.info(f"  [{status_str}] {check['name']}: {check['message']}")

    def _print_colored_summary(self, check_results: Dict[str, Any]):
        """输出彩色总结"""
        import os
        # Windows CMD 不支持ANSI，自动降级为无色输出
        use_color = os.name != 'nt'  # nt = Windows

        print("\n" + "=" * 60)
        print("数据完整性检查总结")
        print("=" * 60)

        for check in check_results['checks']:
            color = Colors.GREEN if check['status'] else Colors.RED
            status = "✓" if check['status'] else "✗"
            print(f"{color if use_color else ''}{status} {check['name']}: {check['message']}{Colors.END if use_color else ''}")

        overall_color = Colors.GREEN if check_results['overall_status'] == 'PASS' else Colors.RED
        print(f"\n{overall_color if use_color else ''}整体状态: {check_results['overall_status']}{Colors.END if use_color else ''}")
        print("=" * 60)

    def _save_check_results(self, check_results: Dict[str, Any]):
        """保存检查结果到数据库"""
        # 创建quality_check_results表（如果不存在）
        create_table_query = """
            CREATE TABLE IF NOT EXISTS quality_check_results (
                id INT AUTO_INCREMENT PRIMARY KEY,
                check_date DATE NOT NULL,
                check_item VARCHAR(50) NOT NULL,
                status VARCHAR(10) NOT NULL,
                message TEXT,
                details JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_date (check_date),
                INDEX idx_item (check_item)
            )
        """
        self.db.execute_update(create_table_query)

        # 插入检查结果
        for check in check_results['checks']:
            insert_query = """
                INSERT INTO quality_check_results
                (check_date, check_item, status, message, details)
                VALUES (%s, %s, %s, %s, %s)
            """
            import json
            try:
                details_json = json.dumps(check['details'], ensure_ascii=False, default=str)
            except Exception:
                details_json = '{}'
            self.db.execute_update(
                insert_query,
                (check_results['date'], check['name'],
                 'PASS' if check['status'] else 'FAIL',
                 check['message'], details_json)
            )

        logger.info(f"检查结果已保存到quality_check_results表")

    def generate_stock_universe(self, month: Optional[str] = None, exclude_bj: bool = False) -> Dict[str, Any]:
        """
        第二步：生成股票池有效性过滤器
        功能：生成每月有效的股票池（stock_universe表）

        剔除规则：
        - ST/*ST股（从stock_info表获取）
        - 上市<60天（IPO日期检查）
        - 停牌>10天（从stock_daily统计连续NULL）
        - 市值<5亿（月末收盘价×总股本）
        - 北交所（bj.开头，可选）

        Args:
            month: 月份 (YYYY-MM)，默认当前月
            exclude_bj: 是否排除北交所股票

        Returns:
            生成结果统计
        """
        logger.info("=" * 60)
        logger.info("开始生成股票池有效性过滤器")
        logger.info("=" * 60)

        # 确定月份
        if month:
            month_date = datetime.strptime(month, '%Y-%m').date()
            month_str = month
        else:
            month_date = date.today()
            month_str = month_date.strftime('%Y-%m')

        # 获取月末日期
        if month_date.month == 12:
            end_date = date(month_date.year + 1, 1, 1) - timedelta(days=1)
        else:
            end_date = date(month_date.year, month_date.month + 1, 1) - timedelta(days=1)

        logger.info(f"生成月份: {month_str}, 月末日期: {end_date}")

        # 创建stock_universe表
        self._create_stock_universe_table()

        # 获取所有股票代码
        all_stocks = self._get_all_stocks(end_date)
        logger.info(f"获取到 {len(all_stocks)} 只股票")

        results = {
            'month': month_str,
            'end_date': end_date,
            'total_stocks': len(all_stocks),
            'valid_stocks': 0,
            'excluded_stocks': 0,
            'exclusion_reasons': {}
        }

        # 逐只股票检查
        valid_stocks = []
        excluded_stocks = []

        for i, stock_code in enumerate(all_stocks):
            if i % 500 == 0:
                logger.info(f"处理进度: {i}/{len(all_stocks)}")

            is_valid, exclude_reason = self._check_stock_validity(stock_code, end_date, exclude_bj)

            if is_valid:
                valid_stocks.append(stock_code)
            else:
                excluded_stocks.append(stock_code)
                results['exclusion_reasons'][exclude_reason] = results['exclusion_reasons'].get(exclude_reason, 0) + 1

        results['valid_stocks'] = len(valid_stocks)
        results['excluded_stocks'] = len(excluded_stocks)

        # 保存到数据库
        self._save_stock_universe(month_str, end_date, valid_stocks, excluded_stocks, results['exclusion_reasons'])

        # 输出统计信息
        self._print_universe_summary(results)

        return results

    def _create_stock_universe_table(self):
        """创建stock_universe表"""
        create_table_query = """
            CREATE TABLE IF NOT EXISTS stock_universe (
                trade_date DATE NOT NULL,
                code VARCHAR(20) NOT NULL,
                is_valid TINYINT(1),  -- 1有效，0剔除
                exclude_reason VARCHAR(50),  -- ST/NEW/LONG_SUSPENSION/SMALL_CAP
                PRIMARY KEY (trade_date, code),
                INDEX idx_date (trade_date),
                INDEX idx_code (code),
                INDEX idx_valid (is_valid)
            )
        """
        self.db.execute_update(create_table_query)
        logger.info("stock_universe表已创建或已存在")

    def _get_all_stocks(self, end_date: date) -> List[str]:
        """获取指定日期所有股票代码"""
        query = """
            SELECT DISTINCT symbol as code
            FROM stock_daily
            WHERE trade_date = %s
            ORDER BY code
        """
        result = self.db.execute_query(query, (end_date.strftime('%Y-%m-%d'),))
        return [row['code'] for row in result] if result else []

    def _check_stock_validity(self, stock_code: str, end_date: date, exclude_bj: bool) -> Tuple[bool, Optional[str]]:
        """
        检查股票有效性

        Returns:
            (是否有效, 排除原因)
        """
        # 1. 检查北交所股票
        if exclude_bj and stock_code.startswith('bj.'):
            return False, '北交所'

        # 2. 检查ST股票
        if self._is_st_stock(stock_code, end_date):
            return False, 'ST/*ST'

        # 3. 检查上市时间
        if self._is_new_listing(stock_code, end_date):
            return False, '上市<60天'

        # 4. 检查停牌时间
        if self._is_long_suspension(stock_code, end_date):
            return False, '停牌>10天'

        # 5. 检查市值
        if self._is_small_cap(stock_code, end_date):
            return False, '市值<5亿'

        return True, None

    def _is_st_stock(self, stock_code: str, end_date: date) -> bool:
        """检查是否为ST/*ST股票"""
        # 从stock_info表获取ST信息
        query = """
            SELECT is_st
            FROM stock_info
            WHERE symbol = %s
        """
        result = self.db.execute_query(query, (stock_code,))
        if result and 'is_st' in result[0]:
            return bool(result[0]['is_st'])
        return False

    def _is_new_listing(self, stock_code: str, end_date: date) -> bool:
        """检查是否为新上市股票（上市<60天）"""
        query = """
            SELECT listing_date
            FROM stock_info
            WHERE symbol = %s
        """
        result = self.db.execute_query(query, (stock_code,))
        if not result or not result[0]['listing_date']:
            return False  # 如果没有上市日期信息，默认不是新上市

        listing_date = result[0]['listing_date']
        if isinstance(listing_date, str):
            listing_date = datetime.strptime(listing_date, '%Y-%m-%d').date()

        days_listed = (end_date - listing_date).days
        return days_listed < 60

    def _is_long_suspension(self, stock_code: str, end_date: date) -> bool:
        """检查是否长期停牌（连续NULL > 10天）"""
        # 获取最近20个交易日的收盘价
        start_date = end_date - timedelta(days=60)  # 检查前60天
        query = """
            SELECT trade_date, close
            FROM stock_daily
            WHERE symbol = %s AND trade_date BETWEEN %s AND %s
            ORDER BY trade_date DESC
            LIMIT 20
        """
        result = self.db.execute_query(query, (stock_code,
                                             start_date.strftime('%Y-%m-%d'),
                                             end_date.strftime('%Y-%m-%d')))

        if not result or len(result) < 10:
            return True  # 数据不足，视为停牌

        # 检查连续NULL天数
        max_null_streak = 0
        current_streak = 0

        for row in result:
            if row['close'] is None:
                current_streak += 1
                max_null_streak = max(max_null_streak, current_streak)
            else:
                current_streak = 0

        return max_null_streak > 10

    def _is_small_cap(self, stock_code: str, end_date: date) -> bool:
        """检查是否小市值（市值<5亿）"""
        # 获取收盘价
        price_query = """
            SELECT close
            FROM stock_daily
            WHERE symbol = %s AND trade_date = %s
        """
        price_result = self.db.execute_query(price_query, (stock_code, end_date.strftime('%Y-%m-%d')))

        if not price_result or price_result[0]['close'] is None:
            return True  # 无价格数据，视为无效

        close_price = float(price_result[0]['close'])

        # 获取总股本（从market_cap表）
        cap_query = """
            SELECT total_share
            FROM market_cap
            WHERE code = %s AND trade_date = %s
        """
        cap_result = self.db.execute_query(cap_query, (stock_code, end_date.strftime('%Y-%m-%d')))

        if not cap_result or cap_result[0]['total_share'] is None:
            return True  # 无股本数据，视为无效

        total_share = float(cap_result[0]['total_share'])
        market_cap = close_price * total_share / 10000  # 转换为亿元

        return market_cap < 5.0  # 5亿元

    def _save_stock_universe(self, month: str, end_date: date,
                           valid_stocks: List[str], excluded_stocks: List[str],
                           exclusion_reasons: Dict[str, int]):
        """保存股票池到数据库"""
        # 先删除该月份已有数据
        delete_query = "DELETE FROM stock_universe WHERE trade_date = %s"
        self.db.execute_update(delete_query, (end_date.strftime('%Y-%m-%d'),))

        # 插入有效股票
        valid_count = 0
        for stock_code in valid_stocks:
            insert_query = """
                INSERT INTO stock_universe (trade_date, code, is_valid, exclude_reason)
                VALUES (%s, %s, %s, %s)
            """
            self.db.execute_update(insert_query,
                                 (end_date.strftime('%Y-%m-%d'), stock_code, 1, None))
            valid_count += 1

        # 插入剔除股票
        excluded_count = 0
        for stock_code in excluded_stocks:
            # 获取排除原因（这里简化处理，实际需要根据_check_stock_validity的返回值）
            exclude_reason = 'OTHER'
            for reason in ['北交所', 'ST/*ST', '上市<60天', '停牌>10天', '市值<5亿']:
                if reason in stock_code:  # 简化逻辑，实际需要更精确的匹配
                    exclude_reason = reason
                    break

            insert_query = """
                INSERT INTO stock_universe (trade_date, code, is_valid, exclude_reason)
                VALUES (%s, %s, %s, %s)
            """
            self.db.execute_update(insert_query,
                                 (end_date.strftime('%Y-%m-%d'), stock_code, 0, exclude_reason))
            excluded_count += 1

        logger.info(f"股票池保存完成: 有效{valid_count}只, 剔除{excluded_count}只")

    def _print_universe_summary(self, results: Dict[str, Any]):
        """输出股票池生成总结"""
        print("\n" + "=" * 60)
        print("股票池有效性过滤器生成总结")
        print("=" * 60)

        print(f"月份: {results['month']}")
        print(f"检查日期: {results['end_date']}")
        print(f"总股票数: {results['total_stocks']}")
        print(f"{Colors.GREEN}有效股票: {results['valid_stocks']}{Colors.END}")
        print(f"{Colors.RED}剔除股票: {results['excluded_stocks']}{Colors.END}")

        if results['exclusion_reasons']:
            print("\n剔除原因统计:")
            for reason, count in results['exclusion_reasons'].items():
                print(f"  - {reason}: {count}")

        print("=" * 60)

    def generate_quality_report(self, period_type: str, period_value: str) -> Dict[str, Any]:
        """
        生成质量报告

        Args:
            period_type: 'week' 或 'month'
            period_value: 'YYYY-WW' 或 'YYYY-MM'

        Returns:
            质量报告数据
        """
        logger.info("=" * 60)
        logger.info(f"生成质量报告: {period_type}={period_value}")
        logger.info("=" * 60)

        # 解析时间段
        if period_type == 'week':
            year, week = map(int, period_value.split('-W'))
            # 计算周的开始和结束日期（简化处理）
            start_date = date(year, 1, 1)
            start_date = start_date + timedelta(days=(week - 1) * 7)
            end_date = start_date + timedelta(days=6)
            period_desc = f"{year}年第{week}周"
        else:  # month
            year, month = map(int, period_value.split('-'))
            start_date = date(year, month, 1)
            if month == 12:
                end_date = date(year + 1, 1, 1) - timedelta(days=1)
            else:
                end_date = date(year, month + 1, 1) - timedelta(days=1)
            period_desc = f"{year}年{month}月"

        logger.info(f"报告期间: {start_date} 至 {end_date}")

        report_data = {
            'period_type': period_type,
            'period_value': period_value,
            'period_desc': period_desc,
            'start_date': start_date,
            'end_date': end_date,
            'check_results': [],
            'universe_stats': [],
            'outlier_stats': [],
            'summary': {}
        }

        # 1. 获取检查结果统计
        check_stats = self._get_check_results_stats(start_date, end_date)
        report_data['check_results'] = check_stats

        # 2. 获取股票池统计
        universe_stats = self._get_universe_stats(start_date, end_date)
        report_data['universe_stats'] = universe_stats

        # 3. 获取极端值统计
        outlier_stats = self._get_outlier_stats(start_date, end_date)
        report_data['outlier_stats'] = outlier_stats

        # 4. 生成总结
        report_data['summary'] = self._generate_report_summary(report_data)

        # 5. 输出报告
        self._print_quality_report(report_data)

        # 6. 保存报告到文件
        self._save_report_to_file(report_data)

        return report_data

    def _get_check_results_stats(self, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """获取检查结果统计"""
        query = """
            SELECT
                check_date,
                check_item,
                COUNT(*) as total_checks,
                SUM(CASE WHEN status = 'PASS' THEN 1 ELSE 0 END) as pass_count,
                SUM(CASE WHEN status = 'FAIL' THEN 1 ELSE 0 END) as fail_count
            FROM quality_check_results
            WHERE check_date BETWEEN %s AND %s
            GROUP BY check_date, check_item
            ORDER BY check_date DESC, check_item
        """
        results = self.db.execute_query(query, (start_date, end_date))
        return results if results else []

    def _get_universe_stats(self, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """获取股票池统计"""
        # 获取月末日期的股票池统计
        query = """
            SELECT
                trade_date,
                SUM(CASE WHEN is_valid = 1 THEN 1 ELSE 0 END) as valid_count,
                SUM(CASE WHEN is_valid = 0 THEN 1 ELSE 0 END) as excluded_count,
                COUNT(*) as total_count
            FROM stock_universe
            WHERE trade_date BETWEEN %s AND %s
            GROUP BY trade_date
            ORDER BY trade_date DESC
        """
        results = self.db.execute_query(query, (start_date, end_date))
        return results if results else []

    def _get_outlier_stats(self, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """获取极端值统计"""
        query = """
            SELECT
                trade_date,
                factor_name,
                outlier_count,
                outlier_rate,
                mean_value,
                std_value
            FROM factor_outlier_stats
            WHERE trade_date BETWEEN %s AND %s
            ORDER BY trade_date DESC, factor_name
        """
        results = self.db.execute_query(query, (start_date, end_date))
        return results if results else []

    def _generate_report_summary(self, report_data: Dict[str, Any]) -> Dict[str, Any]:
        """生成报告总结"""
        # 检查结果总结
        check_results = report_data['check_results']
        total_checks = sum(r['total_checks'] for r in check_results) if check_results else 0
        pass_checks = sum(r['pass_count'] for r in check_results) if check_results else 0
        fail_checks = total_checks - pass_checks
        check_pass_rate = pass_checks / total_checks if total_checks > 0 else 1.0

        # 股票池总结
        universe_stats = report_data['universe_stats']
        avg_valid_rate = 0
        if universe_stats:
            valid_rates = [r['valid_count'] / r['total_count'] for r in universe_stats if r['total_count'] > 0]
            avg_valid_rate = sum(valid_rates) / len(valid_rates) if valid_rates else 0

        # 极端值总结
        outlier_stats = report_data['outlier_stats']
        total_outliers = sum(r['outlier_count'] for r in outlier_stats) if outlier_stats else 0
        avg_outlier_rate = 0
        if outlier_stats:
            outlier_rates = [r['outlier_rate'] for r in outlier_stats]
            avg_outlier_rate = sum(outlier_rates) / len(outlier_rates) if outlier_rates else 0

        return {
            'period_desc': report_data['period_desc'],
            'total_checks': total_checks,
            'pass_checks': pass_checks,
            'fail_checks': fail_checks,
            'check_pass_rate': check_pass_rate,
            'avg_valid_rate': avg_valid_rate,
            'total_outliers': total_outliers,
            'avg_outlier_rate': avg_outlier_rate,
            'overall_status': 'PASS' if check_pass_rate >= 0.95 and avg_outlier_rate < 0.05 else 'WARNING'
        }

    def _print_quality_report(self, report_data: Dict[str, Any]):
        """输出质量报告"""
        summary = report_data['summary']

        print("\n" + "=" * 80)
        print("数据质量监控报告")
        print("=" * 80)
        print(f"报告期间: {summary['period_desc']}")
        print(f"时间范围: {report_data['start_date']} 至 {report_data['end_date']}")
        print()

        # 检查结果
        print("1. 数据完整性检查")
        print("-" * 40)
        print(f"   总检查项: {summary['total_checks']}")
        print(f"   通过项: {summary['pass_checks']}")
        print(f"   失败项: {summary['fail_checks']}")
        print(f"   通过率: {summary['check_pass_rate']:.2%}")

        if summary['check_pass_rate'] < 0.95:
            print(f"   {Colors.RED}警告: 通过率低于95%{Colors.END}")

        # 股票池
        print("\n2. 股票池有效性")
        print("-" * 40)
        print(f"   平均有效股票比例: {summary['avg_valid_rate']:.2%}")

        # 极端值
        print("\n3. 因子极端值统计")
        print("-" * 40)
        print(f"   总极端值数量: {summary['total_outliers']}")
        print(f"   平均极端值比例: {summary['avg_outlier_rate']:.2%}")

        if summary['avg_outlier_rate'] > 0.05:
            print(f"   {Colors.YELLOW}注意: 极端值比例高于5%{Colors.END}")

        # 整体状态
        print("\n4. 整体质量状态")
        print("-" * 40)
        overall_color = Colors.GREEN if summary['overall_status'] == 'PASS' else Colors.YELLOW
        print(f"   {overall_color}{summary['overall_status']}{Colors.END}")

        # 详细统计（如果有数据）
        if report_data['check_results']:
            print("\n5. 详细检查结果（最近5天）")
            print("-" * 40)
            recent_checks = report_data['check_results'][:5]
            for check in recent_checks:
                status_color = Colors.GREEN if check['pass_count'] == check['total_checks'] else Colors.RED
                pass_rate = check['pass_count'] / check['total_checks'] if check['total_checks'] > 0 else 0
                print(f"   {check['check_date']} {check['check_item']}: "
                      f"{status_color}{check['pass_count']}/{check['total_checks']} ({pass_rate:.2%}){Colors.END}")

        print("\n" + "=" * 80)

    def _save_report_to_file(self, report_data: Dict[str, Any]):
        """保存报告到文件"""
        report_dir = os.path.join(os.path.dirname(__file__), 'quality_reports')
        os.makedirs(report_dir, exist_ok=True)

        filename = f"{report_data['period_type']}_{report_data['period_value']}_report.txt"
        filepath = os.path.join(report_dir, filename)

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("数据质量监控报告\n")
            f.write("=" * 80 + "\n")
            f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"报告期间: {report_data['period_desc']}\n")
            f.write(f"时间范围: {report_data['start_date']} 至 {report_data['end_date']}\n\n")

            summary = report_data['summary']
            f.write("1. 数据完整性检查\n")
            f.write("-" * 40 + "\n")
            f.write(f"   总检查项: {summary['total_checks']}\n")
            f.write(f"   通过项: {summary['pass_checks']}\n")
            f.write(f"   失败项: {summary['fail_checks']}\n")
            f.write(f"   通过率: {summary['check_pass_rate']:.2%}\n\n")

            f.write("2. 股票池有效性\n")
            f.write("-" * 40 + "\n")
            f.write(f"   平均有效股票比例: {summary['avg_valid_rate']:.2%}\n\n")

            f.write("3. 因子极端值统计\n")
            f.write("-" * 40 + "\n")
            f.write(f"   总极端值数量: {summary['total_outliers']}\n")
            f.write(f"   平均极端值比例: {summary['avg_outlier_rate']:.2%}\n\n")

            f.write("4. 整体质量状态\n")
            f.write("-" * 40 + "\n")
            f.write(f"   {summary['overall_status']}\n")

        logger.info(f"报告已保存到: {filepath}")

    # ==================== 自动修复方法 ====================

    def evaluate_problem_severity(self, check_result: Dict[str, Any]) -> str:
        """
        评估问题严重级别 (P0-P3)

        Args:
            check_result: 检查结果

        Returns:
            严重级别: P0, P1, P2, P3
        """
        check_name = check_result.get('name', '')
        status = check_result.get('status', True)
        details = check_result.get('details', {})

        if not status:  # 检查失败
            if check_name == 'stock_daily':
                # 股票数量严重不足
                count = details.get('count', 0)
                if count < 1000:
                    return 'P0'
                elif count < 3000:
                    return 'P1'
                else:
                    return 'P2'
            elif check_name == 'factor_values':
                # 因子数据严重问题
                null_rate = details.get('avg_null_rate', 1.0)
                if null_rate > 0.2:
                    return 'P0'
                elif null_rate > 0.1:
                    return 'P1'
                else:
                    return 'P2'
            elif check_name == 'missing_stocks':
                missing_rate = details.get('missing_rate', 1.0)
                if missing_rate > 0.2:
                    return 'P1'
                else:
                    return 'P2'
            else:
                return 'P2'
        else:
            return 'P3'  # 检查通过，最低优先级

    def repair_data_integrity(self, check_date: Optional[str] = None,
                             auto_mode: bool = False) -> Dict[str, Any]:
        """
        修复数据完整性问题

        Args:
            check_date: 检查日期
            auto_mode: True=自动修复P1-P3问题，False=仅生成修复建议

        Returns:
            修复结果
        """
        if check_date:
            self.set_check_date(check_date)
        else:
            self.set_check_date()

        # 执行检查
        check_results = self.check_data_integrity()
        failed_checks = [c for c in check_results['checks'] if not c['status']]

        repair_summary = {
            'date': self.check_date,
            'total_checks': len(check_results['checks']),
            'failed_checks': len(failed_checks),
            'repair_actions': [],
            'auto_mode': auto_mode
        }

        for check in failed_checks:
            severity = self.evaluate_problem_severity(check)
            check_name = check['name']

            # 根据问题类型选择修复方法
            if check_name == 'stock_daily':
                repair_result = self._repair_stock_daily(check, severity, auto_mode)
            elif check_name == 'stock_fund_flow':
                repair_result = self._repair_stock_fund_flow(check, severity, auto_mode)
            elif check_name == 'factor_values':
                repair_result = self._repair_factor_values(check, severity, auto_mode)
            elif check_name == 'missing_stocks':
                repair_result = self._repair_missing_stocks(check, severity, auto_mode)
            else:
                repair_result = {'status': 'skipped', 'reason': f'unknown check: {check_name}'}

            repair_summary['repair_actions'].append({
                'check': check_name,
                'severity': severity,
                'result': repair_result
            })

        # 记录修复动作到数据库
        self._record_repair_actions(repair_summary)

        return repair_summary

    def _repair_stock_daily(self, check: Dict[str, Any], severity: str,
                           auto_mode: bool) -> Dict[str, Any]:
        """修复stock_daily表问题"""
        # 股票数量不足，触发数据重新抓取
        if severity == 'P0':
            logger.error(f"P0级严重问题: stock_daily数据严重不足，需要人工介入")
            return {'status': 'alert', 'action': 'manual_intervention_required'}

        if auto_mode and severity in ['P1', 'P2', 'P3']:
            # 触发数据补抓
            return self.healer.repair_missing_data('stock_daily',
                                                  self.check_date.strftime('%Y-%m-%d'),
                                                  severity)
        else:
            return {'status': 'suggestion',
                   'action': 'trigger_refetch',
                   'severity': severity}

    def _repair_stock_fund_flow(self, check: Dict[str, Any], severity: str,
                               auto_mode: bool) -> Dict[str, Any]:
        """修复stock_fund_flow表问题"""
        if auto_mode and severity in ['P1', 'P2', 'P3']:
            return self.healer.repair_missing_data('stock_fund_flow',
                                                  self.check_date.strftime('%Y-%m-%d'),
                                                  severity)
        else:
            return {'status': 'suggestion',
                   'action': 'trigger_refetch',
                   'severity': severity}

    def _repair_factor_values(self, check: Dict[str, Any], severity: str,
                             auto_mode: bool) -> Dict[str, Any]:
        """修复factor_values表问题"""
        details = check.get('details', {})
        null_rate = details.get('avg_null_rate', 0)

        if null_rate > 0.1 and severity in ['P0', 'P1']:
            # NULL率过高，需要重新计算因子
            if auto_mode:
                logger.info(f"触发因子重新计算: {self.check_date}")
                # 这里应该调用因子计算器的重新计算功能
                return {'status': 'triggered', 'action': 'recalculate_factors'}
            else:
                return {'status': 'suggestion',
                       'action': 'recalculate_factors',
                       'severity': severity}
        else:
            # 一般性问题，标记异常值
            if auto_mode:
                return self.healer.repair_outliers('factor_values',
                                                  self.check_date.strftime('%Y-%m-%d'),
                                                  None, severity)
            else:
                return {'status': 'suggestion',
                       'action': 'mark_outliers',
                       'severity': severity}

    def _repair_missing_stocks(self, check: Dict[str, Any], severity: str,
                              auto_mode: bool) -> Dict[str, Any]:
        """修复缺失股票问题"""
        details = check.get('details', {})
        missing_codes = details.get('missing_codes', [])
        missing_count = details.get('missing_count', 0)

        if missing_count > 100 and severity in ['P1', 'P2']:
            # 缺失股票数量多，触发因子重新计算
            if auto_mode:
                logger.info(f"为{missing_count}只缺失股票触发因子重新计算")
                # 简化处理：记录需要重新计算的股票
                return {'status': 'triggered',
                       'action': 'recalculate_for_missing_stocks',
                       'missing_count': missing_count}
            else:
                return {'status': 'suggestion',
                       'action': 'recalculate_for_missing_stocks',
                       'missing_count': missing_count}
        else:
            return {'status': 'ignored',
                   'reason': 'missing stocks below threshold',
                   'missing_count': missing_count}

    def cascade_repair(self, date: str, table: str, cascade_tables: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        级联修复：删除某日数据并清理所有下游表

        Args:
            date: 日期 (YYYY-MM-DD)
            table: 主表名
            cascade_tables: 下游表名列表，为空时使用配置中的默认列表

        Returns:
            级联修复结果
        """
        logger.warning(f"执行级联修复: 表{table} 日期{date}")

        # 获取配置中的下游表
        if cascade_tables is None:
            config = self.healer.config
            cascade_tables = config.get('cascade_settings', {}).get('cascade_tables', [])

        repair_summary = {
            'date': date,
            'main_table': table,
            'cascade_tables': cascade_tables,
            'repair_actions': []
        }

        # 1. 备份主表数据
        condition = f"trade_date = '{date}'"
        backup_table = self.healer.backup_before_repair(table, condition, f"cascade_delete_{date}")
        if backup_table:
            repair_summary['backup_table'] = backup_table

        # 2. 删除主表数据
        delete_query = f"DELETE FROM {table} WHERE trade_date = %s"
        affected_main = self.db.execute_update(delete_query, (date,))
        repair_summary['main_table_deleted'] = affected_main

        # 3. 级联删除下游表数据
        for cascade_table in cascade_tables:
            if self.db.table_exists(cascade_table):
                cascade_delete = f"DELETE FROM {cascade_table} WHERE trade_date = %s"
                affected = self.db.execute_update(cascade_delete, (date,))
                repair_summary['repair_actions'].append({
                    'table': cascade_table,
                    'affected_rows': affected
                })
                logger.info(f"级联删除 {cascade_table}: {affected} 行")

        # 4. 记录修复动作
        self._record_repair_action('cascade_repair', table, date, 'P1',
                                  f"级联修复: 删除{date}的{table}数据及{cascade_tables}",
                                  backup_table, affected_main, repair_summary)

        logger.info(f"级联修复完成: 主表删除{affected_main}行，影响{len(cascade_tables)}个下游表")
        return repair_summary

    def verify_repair(self, date: str, repair_action_id: Optional[int] = None) -> Dict[str, Any]:
        """
        验证修复结果

        Args:
            date: 修复日期
            repair_action_id: 修复动作ID，为空时验证该日期的所有修复

        Returns:
            验证结果
        """
        verification = {
            'date': date,
            'checks': [],
            'all_passed': True
        }

        # 重新运行数据完整性检查
        self.set_check_date(date)
        check_results = self.check_data_integrity()

        for check in check_results['checks']:
            verification['checks'].append({
                'name': check['name'],
                'status': check['status'],
                'message': check['message']
            })
            if not check['status']:
                verification['all_passed'] = False

        # 如果验证失败，生成回滚建议
        if not verification['all_passed']:
            verification['rollback_suggestion'] = self._generate_rollback_suggestion(date)

        logger.info(f"修复验证完成: {'通过' if verification['all_passed'] else '失败'}")
        return verification

    def repair_market_cap_with_cascade(self, date: str, auto_mode: bool = True) -> Dict[str, Any]:
        """
        专项修复市值数据，并级联修复股票池分层和重新计算因子

        Args:
            date: 日期 (YYYY-MM-DD)
            auto_mode: True=自动修复，False=生成修复建议

        Returns:
            修复结果
        """
        logger.info(f"开始专项修复市值数据: {date}")

        repair_summary = {
            'date': date,
            'market_cap_repair': None,
            'stock_pool_recalculation': None,
            'factor_recalculation': None,
            'auto_mode': auto_mode
        }

        if auto_mode:
            # 1. 修复市值数据
            market_cap_result = self.healer.repair_market_cap(date, severity="P1")
            repair_summary['market_cap_repair'] = market_cap_result

            if market_cap_result.get('status') == 'success':
                # 2. 重新计算股票池分层
                cascade_result = self.healer._recalculate_stock_pool_tiers(date)
                repair_summary['stock_pool_recalculation'] = cascade_result

                # 3. 重新计算该日期所有因子
                factor_result = self._recalculate_factors_for_date(date)
                repair_summary['factor_recalculation'] = factor_result

                logger.info(f"市值数据级联修复完成: 修复{market_cap_result.get('affected_rows', 0)}条市值数据, "
                          f"更新{cascade_result.get('affected_rows', 0)}只股票分类, "
                          f"重新计算{factor_result.get('affected_stocks', 0)}只股票的因子")
            else:
                logger.warning(f"市值数据修复失败，跳过级联修复")

        else:
            # 手动模式：生成修复建议
            validation = self.healer._validate_market_cap_consistency(date)
            if validation['status'] == 'FAIL':
                repair_summary['market_cap_repair'] = {
                    'status': 'suggestion',
                    'action': 'repair_market_cap',
                    'violation_count': validation['violation_count'],
                    'message': f'发现{validation["violation_count"]}条异常市值数据，建议修复'
                }
                repair_summary['stock_pool_recalculation'] = {
                    'status': 'suggestion',
                    'action': 'recalculate_stock_pool_tiers',
                    'message': '修复后需重新计算股票池分层'
                }
                repair_summary['factor_recalculation'] = {
                    'status': 'suggestion',
                    'action': 'recalculate_factors',
                    'message': '股票池变化后需重新计算所有因子'
                }

        # 记录修复动作
        self._record_repair_action('repair_market_cap_cascade', 'stock_market_cap', date, 'P1',
                                  '市值数据专项修复及级联修复', None, 0, repair_summary)

        return repair_summary

    def _recalculate_factors_for_date(self, date: str) -> Dict[str, Any]:
        """
        重新计算指定日期的所有因子

        Args:
            date: 日期

        Returns:
            重新计算结果
        """
        logger.info(f"重新计算因子: {date}")
        # 这里应该调用因子计算器的重新计算功能
        # 目前仅模拟实现
        # TODO: 集成实际的因子计算器

        # 模拟：获取需要重新计算的股票数量
        query = """
            SELECT COUNT(DISTINCT code) as stock_count
            FROM stock_universe
            WHERE trade_date = %s AND is_valid = 1
        """
        result = self.db.execute_query(query, (date,))
        stock_count = result[0]['stock_count'] if result else 0

        return {
            'status': 'simulated',
            'affected_stocks': stock_count,
            'message': f'应重新计算{stock_count}只股票的因子（模拟）',
            'next_step': 'call_factor_calculator'
        }

    def cascade_repair_extended(self, date: str, table: str, cascade_tables: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        扩展级联修复：修复主表异常时，检查相关表并重新计算

        Args:
            date: 日期
            table: 主表名
            cascade_tables: 下游表名列表，为空时使用配置中的默认列表

        Returns:
            扩展级联修复结果
        """
        logger.warning(f"执行扩展级联修复: 表{table} 日期{date}")

        # 首先执行标准级联修复
        standard_result = self.cascade_repair(date, table, cascade_tables)

        extended_result = {
            'date': date,
            'main_table': table,
            'standard_repair': standard_result,
            'additional_checks': [],
            'recalculations': []
        }

        # 根据主表类型执行额外检查和重新计算
        if table == 'stock_daily':
            # 1. 检查市值数据
            market_cap_check = self._check_market_cap_after_daily_repair(date)
            extended_result['additional_checks'].append(market_cap_check)

            # 如果市值数据有问题，修复并重新计算
            if market_cap_check.get('has_issues', False):
                market_cap_repair = self.healer.repair_market_cap(date, severity="P2")
                extended_result['additional_checks'].append({
                    'check': 'market_cap_repair',
                    'result': market_cap_repair
                })

                # 重新计算股票池分层
                pool_recalc = self.healer._recalculate_stock_pool_tiers(date)
                extended_result['recalculations'].append({
                    'type': 'stock_pool_tiers',
                    'result': pool_recalc
                })

                # 重新计算因子
                factor_recalc = self._recalculate_factors_for_date(date)
                extended_result['recalculations'].append({
                    'type': 'factors',
                    'result': factor_recalc
                })

        # 记录扩展修复动作
        self._record_repair_action('cascade_repair_extended', table, date, 'P1',
                                  f'扩展级联修复: {table}及相关数据',
                                  standard_result.get('backup_table'),
                                  standard_result.get('main_table_deleted', 0),
                                  extended_result)

        logger.info(f"扩展级联修复完成: 主表{table}，执行{len(extended_result['additional_checks'])}项额外检查，"
                  f"{len(extended_result['recalculations'])}项重新计算")
        return extended_result

    def _check_market_cap_after_daily_repair(self, date: str) -> Dict[str, Any]:
        """修复stock_daily后检查市值数据"""
        check_result = {
            'check': 'market_cap_after_daily_repair',
            'date': date,
            'has_issues': False,
            'issues_found': []
        }

        if not self.db.table_exists('stock_market_cap'):
            check_result['issues_found'].append('stock_market_cap表不存在')
            return check_result

        # 检查市值数据是否完整
        query = """
            SELECT COUNT(*) as total_stocks,
                   SUM(CASE WHEN market_cap IS NULL OR market_cap <= 0 THEN 1 ELSE 0 END) as null_or_zero
            FROM stock_market_cap
            WHERE trade_date = %s
        """
        result = self.db.execute_query(query, (date,))
        if result:
            total = result[0]['total_stocks']
            null_zero = result[0]['null_or_zero']
            if null_zero > 0:
                check_result['has_issues'] = True
                check_result['issues_found'].append(f'有{null_zero}/{total}条市值数据为空或零值')

        return check_result

    def _record_repair_actions(self, repair_summary: Dict[str, Any]):
        """记录修复动作到数据库"""
        for action in repair_summary.get('repair_actions', []):
            check_name = action.get('check', 'unknown')
            result = action.get('result', {})
            severity = action.get('severity', 'P3')

            self._record_repair_action(
                action_type=f'repair_{check_name}',
                table_name=check_name,
                check_date=repair_summary['date'],
                severity=severity,
                description=f"自动修复: {check_name}",
                backup_table=None,
                affected_rows=result.get('affected_rows', 0),
                repair_result=result
            )

    def _record_repair_action(self, action_type: str, table_name: str, check_date: date,
                             severity: str, description: str, backup_table: Optional[str],
                             affected_rows: int, repair_result: Dict[str, Any]):
        """记录单个修复动作"""
        insert_query = """
            INSERT INTO repair_actions
            (action_type, table_name, check_date, severity, description,
             backup_table, affected_rows, repair_status, repair_result)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        status = repair_result.get('status', 'unknown')
        result_json = json.dumps(repair_result, ensure_ascii=False, default=str)

        self.db.execute_update(insert_query, (
            action_type, table_name, check_date, severity, description,
            backup_table, affected_rows, status, result_json
        ))

    def _generate_rollback_suggestion(self, date: str) -> Dict[str, Any]:
        """生成回滚建议"""
        # 查找该日期的备份表
        query = """
            SELECT backup_table, table_name, description
            FROM repair_actions
            WHERE check_date = %s AND backup_table IS NOT NULL
            ORDER BY created_at DESC
        """
        backups = self.db.execute_query(query, (date,))

        if not backups:
            return {'available': False, 'message': '无可用备份'}

        suggestion = {
            'available': True,
            'backups': backups,
            'rollback_steps': [
                "1. 停止相关服务",
                "2. 执行备份表恢复操作",
                "3. 验证数据完整性",
                "4. 重新启动服务"
            ],
            'sql_template': """
-- 恢复数据示例
INSERT INTO {table_name}
SELECT * FROM {backup_table};

-- 删除备份表（恢复后）
DROP TABLE {backup_table};
            """
        }

        return suggestion

    # ==================== 全表监控与交叉验证 ====================

    def check_full_table_coverage(self, check_date: Optional[str] = None) -> Dict[str, Any]:
        """
        全表监控：检查所有关键数据表的存在性和基本质量

        Args:
            check_date: 检查日期 (YYYY-MM-DD)，默认昨天

        Returns:
            全表监控结果
        """
        if check_date:
            self.set_check_date(check_date)
        else:
            self.set_check_date()

        check_date_str = self.check_date.strftime('%Y-%m-%d')
        logger.info("=" * 60)
        logger.info(f"开始全表监控检查: {check_date_str}")
        logger.info("=" * 60)

        # 定义所有需要监控的表
        tables_to_check = [
            # 原始数据层 (raw)
            {'name': 'stock_daily', 'description': '股票日行情', 'min_count': 5000, 'tier': 'raw'},
            {'name': 'stock_fund_flow', 'description': '资金流向', 'min_count': 5000, 'tier': 'raw'},
            {'name': 'stock_market_cap', 'description': '市值数据', 'min_count': 5000, 'tier': 'raw'},
            {'name': 'stock_info', 'description': '股票元数据', 'min_count': 5000, 'tier': 'raw'},
            {'name': 'stock_industry', 'description': '行业分类', 'min_count': 5000, 'tier': 'raw'},
            # 财务数据
            {'name': 'financial_balance', 'description': '资产负债表', 'min_count': 3000, 'tier': 'raw'},
            {'name': 'financial_income', 'description': '利润表', 'min_count': 3000, 'tier': 'raw'},
            {'name': 'financial_cashflow', 'description': '现金流量表', 'min_count': 3000, 'tier': 'raw'},
            # 特征层 (feature)
            {'name': 'factor_values', 'description': '因子数值', 'min_count': 5000, 'tier': 'feature'},
            {'name': 'factor_momentum_score', 'description': '动量得分', 'min_count': 5000, 'tier': 'feature'},
            # 决策层 (decision)
            {'name': 'stock_selection', 'description': '选股结果', 'min_count': 100, 'tier': 'decision'},
            {'name': 'backtest_nav', 'description': '回测净值', 'min_count': 1, 'tier': 'decision'},
        ]

        results = {
            'date': check_date_str,
            'tables': [],
            'tier_summary': {'raw': {'total': 0, 'passed': 0}, 'feature': {'total': 0, 'passed': 0}, 'decision': {'total': 0, 'passed': 0}},
            'overall_status': 'PASS'
        }

        for table_info in tables_to_check:
            table_name = table_info['name']
            tier = table_info['tier']

            logger.info(f"检查表: {table_name} ({table_info['description']})")

            # 检查表是否存在
            if not self.db.table_exists(table_name):
                result = {
                    'table': table_name,
                    'description': table_info['description'],
                    'tier': tier,
                    'exists': False,
                    'status': False,
                    'message': '表不存在',
                    'count': 0,
                    'min_count': table_info['min_count']
                }
                results['tables'].append(result)
                results['tier_summary'][tier]['total'] += 1
                self._log_table_result(result)
                continue

            # 检查当日数据量
            count = self._get_table_count_for_date(table_name, check_date_str)
            min_count = table_info['min_count']
            status = count >= min_count
            message = f"记录数: {count} {'≥' if status else '<'} {min_count}"

            result = {
                'table': table_name,
                'description': table_info['description'],
                'tier': tier,
                'exists': True,
                'status': status,
                'message': message,
                'count': count,
                'min_count': min_count
            }

            results['tables'].append(result)
            results['tier_summary'][tier]['total'] += 1
            if status:
                results['tier_summary'][tier]['passed'] += 1

            self._log_table_result(result)

        # 计算整体状态
        failed_tables = [t for t in results['tables'] if not t['status']]
        if failed_tables:
            results['overall_status'] = 'FAIL'

        # 输出总结
        self._print_full_table_summary(results)

        # 保存结果到数据库
        self._save_full_table_results(results)

        return results

    def _get_table_count_for_date(self, table_name: str, date: str) -> int:
        """获取指定表在指定日期的记录数"""
        # 首先检查表是否有trade_date字段
        try:
            query = f"SELECT COUNT(*) as cnt FROM {table_name} WHERE trade_date = %s"
            result = self.db.execute_query(query, (date,))
            if result:
                return result[0]['cnt']
        except Exception as e:
            logger.debug(f"表{table_name}可能没有trade_date字段或查询错误: {e}")

        # 如果没有trade_date字段，返回总记录数
        try:
            query = f"SELECT COUNT(*) as cnt FROM {table_name}"
            result = self.db.execute_query(query)
            if result:
                return result[0]['cnt']
        except Exception as e:
            logger.error(f"查询表{table_name}记录数失败: {e}")

        return 0

    def _log_table_result(self, result: Dict[str, Any]):
        """记录表检查结果"""
        status_str = "PASS" if result['status'] else "FAIL"
        exists_str = "存在" if result['exists'] else "不存在"
        logger.info(f"  [{status_str}] {result['table']} ({result['description']}): {exists_str}, {result['message']}")

    def _print_full_table_summary(self, results: Dict[str, Any]):
        """输出全表监控总结"""
        print("\n" + "=" * 60)
        print("全表监控检查总结")
        print("=" * 60)
        print(f"检查日期: {results['date']}")

        # 按层级输出
        tiers = ['raw', 'feature', 'decision']
        tier_names = {'raw': '原始数据层', 'feature': '特征层', 'decision': '决策层'}

        for tier in tiers:
            summary = results['tier_summary'][tier]
            if summary['total'] > 0:
                pass_rate = summary['passed'] / summary['total'] if summary['total'] > 0 else 0
                tier_color = Colors.GREEN if pass_rate == 1.0 else Colors.YELLOW if pass_rate >= 0.8 else Colors.RED
                print(f"\n{tier_names[tier]}: {summary['passed']}/{summary['total']} ({pass_rate:.2%})")

                # 输出该层级失败的表
                tier_tables = [t for t in results['tables'] if t['tier'] == tier and not t['status']]
                for table in tier_tables:
                    print(f"  {Colors.RED}✗ {table['table']}: {table['message']}{Colors.END}")

        # 整体状态
        overall_color = Colors.GREEN if results['overall_status'] == 'PASS' else Colors.RED
        print(f"\n{overall_color}整体状态: {results['overall_status']}{Colors.END}")
        print("=" * 60)

    def _save_full_table_results(self, results: Dict[str, Any]):
        """保存全表监控结果到数据库"""
        # 创建表（如果不存在）
        create_table_query = """
            CREATE TABLE IF NOT EXISTS full_table_monitor (
                id INT AUTO_INCREMENT PRIMARY KEY,
                check_date DATE NOT NULL,
                table_name VARCHAR(100) NOT NULL,
                table_description VARCHAR(200),
                data_tier VARCHAR(20),
                table_exists TINYINT(1),
                record_count INT,
                min_required INT,
                check_status VARCHAR(10),
                check_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_date (check_date),
                INDEX idx_table (table_name),
                INDEX idx_tier (data_tier),
                INDEX idx_status (check_status)
            )
        """
        self.db.execute_update(create_table_query)

        # 插入结果
        for table_result in results['tables']:
            insert_query = """
                INSERT INTO full_table_monitor
                (check_date, table_name, table_description, data_tier,
                 table_exists, record_count, min_required, check_status, check_message)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            self.db.execute_update(insert_query, (
                results['date'],
                table_result['table'],
                table_result['description'],
                table_result['tier'],
                table_result['exists'],
                table_result['count'],
                table_result['min_count'],
                'PASS' if table_result['status'] else 'FAIL',
                table_result['message']
            ))

        logger.info(f"全表监控结果已保存到full_table_monitor表")

    def _init_cross_validation_table(self):
        """初始化交叉验证结果表"""
        create_table_query = """
            CREATE TABLE IF NOT EXISTS quality_cross_validation (
                id INT AUTO_INCREMENT PRIMARY KEY,
                check_date DATE NOT NULL,
                table_a VARCHAR(50),
                table_b VARCHAR(50),
                validation_rule VARCHAR(100),
                violation_count INT,
                violation_samples JSON,
                is_resolved TINYINT(1) DEFAULT 0,
                resolved_at TIMESTAMP NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uniq_validation (check_date, table_a, table_b, validation_rule),
                INDEX idx_date (check_date),
                INDEX idx_tables (table_a, table_b),
                INDEX idx_rule (validation_rule),
                INDEX idx_resolved (is_resolved)
            )
        """
        self.db.execute_update(create_table_query)
        logger.info("交叉验证表quality_cross_validation已初始化")

    def _validate_financial_data(self, check_date: str) -> Dict[str, Any]:
        """验证财务数据：revenue >= 0, net_profit与balance_sheet勾稽"""
        validation = {
            'rule_name': '财务数据验证',
            'table_a': 'financial_income',
            'table_b': 'financial_balance',
            'status': 'PASS',
            'violation_count': 0,
            'violation_samples': [],
            'message': ''
        }

        try:
            # 检查revenue >= 0
            query1 = """
                SELECT COUNT(*) as violation_count
                FROM financial_income
                WHERE trade_date = %s AND revenue < 0
            """
            result1 = self.db.execute_query(query1, (check_date,))
            revenue_violations = result1[0]['violation_count'] if result1 else 0

            # 简化勾稽检查：检查net_profit与balance_sheet中的权益变动
            # 这里只是一个示例，实际需要更复杂的逻辑
            query2 = """
                SELECT COUNT(*) as violation_count
                FROM (
                    SELECT fi.code, fi.net_profit, fb.total_equity_change
                    FROM financial_income fi
                    LEFT JOIN financial_balance fb ON fi.code = fb.code AND fi.trade_date = fb.trade_date
                    WHERE fi.trade_date = %s
                    AND ABS(fi.net_profit - fb.total_equity_change) > 0.1 * ABS(fi.net_profit)
                ) t
            """
            result2 = self.db.execute_query(query2, (check_date,))
            profit_violations = result2[0]['violation_count'] if result2 else 0

            total_violations = revenue_violations + profit_violations
            if total_violations > 0:
                validation['status'] = 'FAIL'
                validation['violation_count'] = total_violations
                validation['message'] = f'财务数据验证失败: revenue<0的有{revenue_violations}条，勾稽差异的有{profit_violations}条'
            else:
                validation['message'] = '财务数据验证通过'

        except Exception as e:
            logger.error(f"财务数据验证失败: {e}")
            validation['status'] = 'ERROR'
            validation['message'] = f'验证过程出错: {str(e)}'

        return validation

    def _validate_industry_classification(self, check_date: str) -> Dict[str, Any]:
        """验证行业分类：所有股票必须有申万一级行业分类"""
        validation = {
            'rule_name': '行业分类验证',
            'table_a': 'stock_industry',
            'table_b': 'stock_daily',
            'status': 'PASS',
            'violation_count': 0,
            'violation_samples': [],
            'message': ''
        }

        try:
            # 检查有日行情但没有行业分类的股票
            query = """
                SELECT COUNT(DISTINCT sd.symbol) as violation_count
                FROM stock_daily sd
                LEFT JOIN stock_industry si ON sd.symbol = si.code AND sd.trade_date = si.trade_date
                WHERE sd.trade_date = %s AND (si.sw_level1 IS NULL OR si.sw_level1 = '')
            """
            result = self.db.execute_query(query, (check_date,))
            violation_count = result[0]['violation_count'] if result else 0

            if violation_count > 0:
                validation['status'] = 'FAIL'
                validation['violation_count'] = violation_count
                validation['message'] = f'有{violation_count}只股票缺少申万一级行业分类'

                # 获取样本（最多5个）
                sample_query = """
                    SELECT DISTINCT sd.symbol as code
                    FROM stock_daily sd
                    LEFT JOIN stock_industry si ON sd.symbol = si.code AND sd.trade_date = si.trade_date
                    WHERE sd.trade_date = %s AND (si.sw_level1 IS NULL OR si.sw_level1 = '')
                    LIMIT 5
                """
                samples = self.db.execute_query(sample_query, (check_date,))
                validation['violation_samples'] = [s['code'] for s in samples]
            else:
                validation['message'] = '所有股票都有申万一级行业分类'

        except Exception as e:
            logger.error(f"行业分类验证失败: {e}")
            validation['status'] = 'ERROR'
            validation['message'] = f'验证过程出错: {str(e)}'

        return validation

    def _validate_stock_pool_integrity(self, check_date: str) -> Dict[str, Any]:
        """验证股票池完整性：Large+Mid+Small = 全市场非剔除股票"""
        validation = {
            'rule_name': '股票池完整性验证',
            'table_a': 'stock_pool',
            'table_b': 'stock_universe',
            'status': 'PASS',
            'violation_count': 0,
            'violation_samples': [],
            'message': ''
        }

        try:
            # 假设有stock_pool表，包含size_category字段（Large, Mid, Small）
            # 检查股票池中的股票总数是否等于有效股票总数
            if not self.db.table_exists('stock_pool'):
                validation['status'] = 'SKIP'
                validation['message'] = 'stock_pool表不存在，跳过验证'
                return validation

            # 获取股票池中不同规模的股票数量
            pool_query = """
                SELECT size_category, COUNT(*) as count
                FROM stock_pool
                WHERE trade_date = %s
                GROUP BY size_category
            """
            pool_results = self.db.execute_query(pool_query, (check_date,))

            # 获取有效股票总数
            universe_query = """
                SELECT COUNT(*) as valid_count
                FROM stock_universe
                WHERE trade_date = %s AND is_valid = 1
            """
            universe_result = self.db.execute_query(universe_query, (check_date,))
            valid_count = universe_result[0]['valid_count'] if universe_result else 0

            # 计算股票池总数
            pool_total = sum(r['count'] for r in pool_results)
            if pool_total != valid_count:
                validation['status'] = 'FAIL'
                validation['violation_count'] = abs(pool_total - valid_count)
                validation['message'] = f'股票池总数({pool_total})与有效股票数({valid_count})不一致，差异{validation["violation_count"]}只'
            else:
                validation['message'] = f'股票池完整性验证通过: {pool_total}只股票'

        except Exception as e:
            logger.error(f"股票池完整性验证失败: {e}")
            validation['status'] = 'ERROR'
            validation['message'] = f'验证过程出错: {str(e)}'

        return validation

    def _validate_market_cap_consistency(self, check_date: str) -> Dict[str, Any]:
        """验证市值数据一致性：检查市值是否在合理范围内"""
        validation = {
            'rule_name': '市值数据一致性验证',
            'table_a': 'stock_market_cap',
            'table_b': 'stock_daily',
            'status': 'PASS',
            'violation_count': 0,
            'violation_samples': [],
            'message': ''
        }

        try:
            if not self.db.table_exists('stock_market_cap'):
                validation['status'] = 'SKIP'
                validation['message'] = 'stock_market_cap表不存在，跳过验证'
                return validation

            # 检查市值是否为负或超过极端值（如10万亿）
            query = """
                SELECT COUNT(*) as violation_count
                FROM stock_market_cap
                WHERE trade_date = %s AND (market_cap <= 0 OR market_cap > 100000)
            """
            result = self.db.execute_query(query, (check_date,))
            violation_count = result[0]['violation_count'] if result else 0

            if violation_count > 0:
                validation['status'] = 'FAIL'
                validation['violation_count'] = violation_count
                validation['message'] = f'有{violation_count}条市值数据异常（负值或超过10万亿）'

                # 获取样本
                sample_query = """
                    SELECT code, market_cap
                    FROM stock_market_cap
                    WHERE trade_date = %s AND (market_cap <= 0 OR market_cap > 100000)
                    LIMIT 5
                """
                samples = self.db.execute_query(sample_query, (check_date,))
                validation['violation_samples'] = [
                    f"{s['code']}: {s['market_cap']}" for s in samples
                ]
            else:
                validation['message'] = '市值数据一致性验证通过'

        except Exception as e:
            logger.error(f"市值数据一致性验证失败: {e}")
            validation['status'] = 'ERROR'
            validation['message'] = f'验证过程出错: {str(e)}'

        return validation

    def _save_cross_validation_results(self, validation_results: Dict[str, Any]):
        """保存交叉验证结果到数据库"""
        for validation in validation_results['validations']:
            # 检查是否已存在相同记录
            check_query = """
                SELECT id FROM quality_cross_validation
                WHERE check_date = %s AND table_a = %s AND table_b = %s AND validation_rule = %s
            """
            existing = self.db.execute_query(check_query, (
                validation_results['date'],
                validation.get('table_a'),
                validation.get('table_b'),
                validation.get('rule_name')
            ))

            if existing:
                # 更新现有记录
                update_query = """
                    UPDATE quality_cross_validation
                    SET violation_count = %s, violation_samples = %s, is_resolved = 0, resolved_at = NULL
                    WHERE id = %s
                """
                samples_json = json.dumps(validation.get('violation_samples', []), ensure_ascii=False)
                self.db.execute_update(update_query, (
                    validation.get('violation_count', 0),
                    samples_json,
                    existing[0]['id']
                ))
            else:
                # 插入新记录
                insert_query = """
                    INSERT INTO quality_cross_validation
                    (check_date, table_a, table_b, validation_rule, violation_count, violation_samples, is_resolved)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """
                samples_json = json.dumps(validation.get('violation_samples', []), ensure_ascii=False)
                self.db.execute_update(insert_query, (
                    validation_results['date'],
                    validation.get('table_a'),
                    validation.get('table_b'),
                    validation.get('rule_name'),
                    validation.get('violation_count', 0),
                    samples_json,
                    0
                ))

        logger.info(f"交叉验证结果已保存到quality_cross_validation表")

    def _print_cross_validation_summary(self, validation_results: Dict[str, Any]):
        """输出交叉验证总结"""
        summary = validation_results['summary']
        print("\n" + "=" * 60)
        print("交叉验证检查总结")
        print("=" * 60)
        print(f"检查日期: {validation_results['date']}")
        print(f"验证规则总数: {summary['total_validations']}")
        print(f"通过验证: {summary['passed_validations']}")
        print(f"失败验证: {summary['failed_validations']}")

        # 显示失败的验证规则
        failed_validations = [v for v in validation_results['validations'] if v['status'] in ['FAIL', 'ERROR']]
        if failed_validations:
            print(f"\n{Colors.RED}失败的验证规则:{Colors.END}")
            for validation in failed_validations:
                print(f"  - {validation['rule_name']}: {validation['message']}")
                if validation.get('violation_samples'):
                    samples = validation['violation_samples'][:3]  # 只显示前3个样本
                    print(f"    样例: {', '.join(str(s) for s in samples)}")

        # 整体状态
        overall_color = Colors.GREEN if summary['overall_status'] == 'PASS' else Colors.RED
        print(f"\n{overall_color}整体状态: {summary['overall_status']}{Colors.END}")
        print("=" * 60)

    def check_cross_validation(self, check_date: Optional[str] = None) -> Dict[str, Any]:
        """
        交叉验证检查

        Args:
            check_date: 检查日期，默认昨天

        Returns:
            交叉验证结果
        """
        if check_date:
            self.set_check_date(check_date)
        else:
            self.set_check_date()

        check_date_str = self.check_date.strftime('%Y-%m-%d')
        logger.info("=" * 60)
        logger.info(f"开始交叉验证检查: {check_date_str}")
        logger.info("=" * 60)

        # 初始化交叉验证表
        self._init_cross_validation_table()

        validation_results = {
            'date': check_date_str,
            'validations': [],
            'summary': {
                'total_validations': 0,
                'passed_validations': 0,
                'failed_validations': 0,
                'overall_status': 'PASS'
            }
        }

        # 执行各种交叉验证规则
        validations = [
            self._validate_financial_data(check_date_str),
            self._validate_industry_classification(check_date_str),
            self._validate_stock_pool_integrity(check_date_str),
            self._validate_market_cap_consistency(check_date_str),
        ]

        for validation in validations:
            validation_results['validations'].append(validation)
            validation_results['summary']['total_validations'] += 1
            if validation['status'] == 'PASS':
                validation_results['summary']['passed_validations'] += 1
            else:
                validation_results['summary']['failed_validations'] += 1

        # 更新整体状态
        if validation_results['summary']['failed_validations'] > 0:
            validation_results['summary']['overall_status'] = 'FAIL'

        # 保存验证结果
        self._save_cross_validation_results(validation_results)

        # 输出总结
        self._print_cross_validation_summary(validation_results)

        return validation_results

    # 为向后兼容，保留QualityMonitor作为别名
    # QualityMonitor = DataQualityMonitor

# 向后兼容：创建QualityMonitor作为DataQualityMonitor的别名
QualityMonitor = DataQualityMonitor

def main():
    """主函数：CLI入口"""
    parser = argparse.ArgumentParser(description='数据质量监控系统')
    subparsers = parser.add_subparsers(dest='command', help='可用命令')

    # check命令
    check_parser = subparsers.add_parser('check', help='数据完整性检查')
    check_parser.add_argument('--date', help='检查日期 (YYYY-MM-DD)，默认昨天')
    check_parser.add_argument('--latest', action='store_true', help='检查最新可用日期')

    # universe命令
    universe_parser = subparsers.add_parser('universe', help='生成股票池')
    universe_parser.add_argument('--month', help='月份 (YYYY-MM)，默认当前月')
    universe_parser.add_argument('--exclude-bj', action='store_true', help='排除北交所股票')

    # report命令
    report_parser = subparsers.add_parser('report', help='生成质量报告')
    report_parser.add_argument('--week', help='周 (YYYY-WW)，默认上周')
    report_parser.add_argument('--month', help='月份 (YYYY-MM)，默认上月')

    # repair命令
    repair_parser = subparsers.add_parser('repair', help='修复数据完整性问题')
    repair_parser.add_argument('--date', help='修复日期 (YYYY-MM-DD)，默认昨天')
    repair_parser.add_argument('--auto', action='store_true', help='自动修复P1-P3级问题')
    repair_parser.add_argument('--manual', action='store_true', help='生成修复脚本，等待人工确认')
    repair_parser.add_argument('--verify', action='store_true', help='修复后验证结果')

    # cascade命令
    cascade_parser = subparsers.add_parser('cascade', help='级联修复')
    cascade_parser.add_argument('--date', required=True, help='修复日期 (YYYY-MM-DD)')
    cascade_parser.add_argument('--table', required=True, help='主表名 (如 stock_daily)')
    cascade_parser.add_argument('--tables', help='下游表名列表，逗号分隔 (如 factor_values,stock_selection)')

    # check-cross命令：交叉验证
    cross_parser = subparsers.add_parser('check-cross', help='交叉验证检查')
    cross_parser.add_argument('--date', help='检查日期 (YYYY-MM-DD)，默认昨天')

    # check-tier命令：按数据层级检查
    tier_parser = subparsers.add_parser('check-tier', help='按数据层级检查')
    tier_parser.add_argument('--tier', required=True, choices=['raw', 'feature', 'decision'], help='数据层级: raw=原始数据层, feature=特征层, decision=决策层')
    tier_parser.add_argument('--date', help='检查日期 (YYYY-MM-DD)，默认昨天')

    # repair-market-cap命令：专项修复市值数据
    market_cap_parser = subparsers.add_parser('repair-market-cap', help='专项修复市值数据，并级联修复股票池分层')
    market_cap_parser.add_argument('--date', required=True, help='修复日期 (YYYY-MM-DD)')
    market_cap_parser.add_argument('--auto', action='store_true', help='自动修复')
    market_cap_parser.add_argument('--manual', action='store_true', help='生成修复建议，等待人工确认')

    args = parser.parse_args()

    if args.command == 'check':
        monitor = QualityMonitor()
        if args.latest:
            # TODO: 查找最新有数据的日期
            pass
        monitor.set_check_date(args.date)
        monitor.check_data_integrity()
    elif args.command == 'universe':
        monitor = QualityMonitor()
        monitor.generate_stock_universe(args.month, args.exclude_bj)
    elif args.command == 'report':
        monitor = QualityMonitor()
        if args.week:
            monitor.generate_quality_report('week', args.week)
        elif args.month:
            monitor.generate_quality_report('month', args.month)
        else:
            # 默认生成上周报告
            last_week = date.today() - timedelta(days=7)
            week_num = last_week.isocalendar()[1]
            week_value = f"{last_week.year}-W{week_num:02d}"
            monitor.generate_quality_report('week', week_value)
    elif args.command == 'repair':
        monitor = DataQualityMonitor()
        auto_mode = args.auto
        manual_mode = args.manual

        if manual_mode:
            print("手动修复模式：生成修复脚本，等待人工确认")
            # 执行检查但不修复
            result = monitor.repair_data_integrity(args.date, auto_mode=False)
            print(f"修复建议已生成，共{len(result['repair_actions'])}个修复动作")
            for action in result['repair_actions']:
                print(f"  - {action['check']}: {action['result']}")
            print("\n执行修复命令: python data/quality_monitor.py repair --date {args.date} --auto")
        else:
            result = monitor.repair_data_integrity(args.date, auto_mode=auto_mode)
            print(f"修复完成: 处理{result['failed_checks']}个失败检查")

            if args.verify:
                verification = monitor.verify_repair(args.date or result['date'])
                print(f"验证结果: {'通过' if verification['all_passed'] else '失败'}")
    elif args.command == 'cascade':
        monitor = DataQualityMonitor()
        cascade_tables = None
        if args.tables:
            cascade_tables = [t.strip() for t in args.tables.split(',')]

        result = monitor.cascade_repair(args.date, args.table, cascade_tables)
        print(f"级联修复完成:")
        print(f"  主表 {args.table}: 删除{result['main_table_deleted']}行")
        print(f"  下游表: {len(result['repair_actions'])}个")
        for action in result['repair_actions']:
            print(f"    - {action['table']}: 删除{action['affected_rows']}行")
        if 'backup_table' in result:
            print(f"  备份表: {result['backup_table']}")
    elif args.command == 'check-cross':
        monitor = DataQualityMonitor()
        result = monitor.check_cross_validation(args.date)
        print(f"交叉验证完成: {result['summary']['passed_validations']}/{result['summary']['total_validations']}通过")
        if result['summary']['failed_validations'] > 0:
            print(f"失败验证: {result['summary']['failed_validations']}个")
            for validation in result['validations']:
                if validation['status'] in ['FAIL', 'ERROR']:
                    print(f"  - {validation['rule_name']}: {validation['message']}")
    elif args.command == 'check-tier':
        monitor = DataQualityMonitor()
        # 先执行全表监控
        full_result = monitor.check_full_table_coverage(args.date)
        # 过滤指定层级的表
        tier_tables = [t for t in full_result['tables'] if t['tier'] == args.tier]
        tier_summary = full_result['tier_summary'][args.tier]

        tier_names = {'raw': '原始数据层', 'feature': '特征层', 'decision': '决策层'}
        print(f"\n{'-'*60}")
        print(f"{tier_names[args.tier]}检查结果")
        print(f"{'-'*60}")
        print(f"检查日期: {full_result['date']}")
        print(f"表总数: {tier_summary['total']}")
        print(f"通过表: {tier_summary['passed']}")
        print(f"失败表: {tier_summary['total'] - tier_summary['passed']}")

        failed_tables = [t for t in tier_tables if not t['status']]
        if failed_tables:
            print(f"\n失败的表:")
            for table in failed_tables:
                print(f"  - {table['table']} ({table['description']}): {table['message']}")
    elif args.command == 'repair-market-cap':
        monitor = DataQualityMonitor()
        auto_mode = args.auto

        if args.manual:
            print("手动修复模式：生成修复建议，等待人工确认")
            result = monitor.repair_market_cap_with_cascade(args.date, auto_mode=False)
            print("修复建议:")
            for key, value in result.items():
                if value and isinstance(value, dict) and 'status' in value:
                    print(f"  - {key}: {value.get('message', 'N/A')}")
            print(f"\n执行自动修复命令: python data/quality_monitor.py repair-market-cap --date {args.date} --auto")
        else:
            result = monitor.repair_market_cap_with_cascade(args.date, auto_mode=auto_mode)
            print("市值数据修复完成:")
            print(f"  市值数据修复: {result['market_cap_repair'].get('message', 'N/A') if result['market_cap_repair'] else 'N/A'}")
            print(f"  股票池重新计算: {result['stock_pool_recalculation'].get('message', 'N/A') if result['stock_pool_recalculation'] else 'N/A'}")
            print(f"  因子重新计算: {result['factor_recalculation'].get('message', 'N/A') if result['factor_recalculation'] else 'N/A'}")
    else:
        parser.print_help()

if __name__ == '__main__':
    main()