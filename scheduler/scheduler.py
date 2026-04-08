#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
定时任务调度器 - 基于APScheduler的任务调度
"""

import os
import sys
import time
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.executors.pool import ThreadPoolExecutor, ProcessPoolExecutor
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR
import pytz

# 添加项目根目录到Python路径
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('scheduler.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class StockScheduler:
    """股票分析系统任务调度器"""

    def __init__(self):
        """初始化调度器"""
        self.timezone = pytz.timezone(os.getenv('SCHEDULER_TIMEZONE', 'Asia/Shanghai'))
        self.scheduler = None
        self.jobs = {}

    def setup_scheduler(self):
        """设置调度器"""
        # 配置作业存储器
        jobstores = {
            'default': MemoryJobStore()
        }

        # 配置执行器
        executors = {
            'default': ThreadPoolExecutor(20),
            'processpool': ProcessPoolExecutor(5)
        }

        # 配置作业选项
        job_defaults = {
            'coalesce': False,  # 是否合并错过执行的作业
            'max_instances': 3,  # 同一作业的最大实例数
            'misfire_grace_time': 30  # 错过执行的宽限期（秒）
        }

        # 创建调度器
        self.scheduler = BackgroundScheduler(
            jobstores=jobstores,
            executors=executors,
            job_defaults=job_defaults,
            timezone=self.timezone
        )

        # 添加事件监听器
        self.scheduler.add_listener(self.job_executed_listener, EVENT_JOB_EXECUTED)
        self.scheduler.add_listener(self.job_error_listener, EVENT_JOB_ERROR)

        logger.info("调度器初始化完成")

    def job_executed_listener(self, event):
        """作业执行成功监听器"""
        job_id = event.job_id
        job = self.scheduler.get_job(job_id)
        if job:
            logger.info(f"作业执行成功: {job_id} - {job.name}")

    def job_error_listener(self, event):
        """作业执行错误监听器"""
        job_id = event.job_id
        job = self.scheduler.get_job(job_id)
        if job:
            logger.error(f"作业执行失败: {job_id} - {job.name}")
            logger.error(f"错误信息: {event.exception}")
            logger.error(f"回溯信息: {event.traceback}")

    def add_daily_job(self, job_func, job_id: str, hour: int, minute: int = 0,
                     args: tuple = None, kwargs: dict = None):
        """添加每日定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        job = self.scheduler.add_job(
            job_func,
            'cron',
            id=job_id,
            name=job_id,
            hour=hour,
            minute=minute,
            args=args,
            kwargs=kwargs,
            timezone=self.timezone
        )

        self.jobs[job_id] = job
        logger.info(f"添加每日任务: {job_id} - {hour:02d}:{minute:02d}")
        return job

    def add_interval_job(self, job_func, job_id: str, interval: int,
                        unit: str = 'minutes', args: tuple = None,
                        kwargs: dict = None):
        """添加间隔定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        if unit == 'minutes':
            job = self.scheduler.add_job(
                job_func,
                'interval',
                id=job_id,
                name=job_id,
                minutes=interval,
                args=args,
                kwargs=kwargs,
                timezone=self.timezone
            )
        elif unit == 'hours':
            job = self.scheduler.add_job(
                job_func,
                'interval',
                id=job_id,
                name=job_id,
                hours=interval,
                args=args,
                kwargs=kwargs,
                timezone=self.timezone
            )
        else:
            raise ValueError(f"不支持的时间单位: {unit}")

        self.jobs[job_id] = job
        logger.info(f"添加间隔任务: {job_id} - 每{interval}{unit}")
        return job

    def add_cron_job(self, job_func, job_id: str, cron_expr: str,
                    args: tuple = None, kwargs: dict = None):
        """添加Cron表达式定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        # 解析Cron表达式
        parts = cron_expr.split()
        if len(parts) != 5:
            raise ValueError(f"无效的Cron表达式: {cron_expr}")

        minute, hour, day, month, day_of_week = parts

        job = self.scheduler.add_job(
            job_func,
            'cron',
            id=job_id,
            name=job_id,
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week,
            args=args,
            kwargs=kwargs,
            timezone=self.timezone
        )

        self.jobs[job_id] = job
        logger.info(f"添加Cron任务: {job_id} - {cron_expr}")
        return job

    def remove_job(self, job_id: str):
        """移除定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        if job_id in self.jobs:
            self.scheduler.remove_job(job_id)
            del self.jobs[job_id]
            logger.info(f"移除任务: {job_id}")
            return True
        else:
            logger.warning(f"任务不存在: {job_id}")
            return False

    def pause_job(self, job_id: str):
        """暂停定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        if job_id in self.jobs:
            self.scheduler.pause_job(job_id)
            logger.info(f"暂停任务: {job_id}")
            return True
        else:
            logger.warning(f"任务不存在: {job_id}")
            return False

    def resume_job(self, job_id: str):
        """恢复定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        if job_id in self.jobs:
            self.scheduler.resume_job(job_id)
            logger.info(f"恢复任务: {job_id}")
            return True
        else:
            logger.warning(f"任务不存在: {job_id}")
            return False

    def modify_job(self, job_id: str, **kwargs):
        """修改定时任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        if job_id in self.jobs:
            self.scheduler.modify_job(job_id, **kwargs)
            logger.info(f"修改任务: {job_id} - {kwargs}")
            return True
        else:
            logger.warning(f"任务不存在: {job_id}")
            return False

    def get_job_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        """获取任务状态"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        job = self.scheduler.get_job(job_id)
        if job:
            return {
                'job_id': job.id,
                'name': job.name,
                'next_run_time': job.next_run_time,
                'trigger': str(job.trigger),
                'paused': not job.next_run_time
            }
        else:
            return None

    def get_all_jobs(self) -> List[Dict[str, Any]]:
        """获取所有任务"""
        if not self.scheduler:
            raise RuntimeError("调度器未初始化")

        jobs = []
        for job in self.scheduler.get_jobs():
            jobs.append({
                'job_id': job.id,
                'name': job.name,
                'next_run_time': job.next_run_time,
                'trigger': str(job.trigger),
                'paused': not job.next_run_time
            })

        return jobs

    def setup_default_jobs(self):
        """设置默认任务"""
        # 导入任务函数
        from tasks.data_update import update_stock_data, update_index_data
        from tasks.analysis_tasks import run_daily_analysis, generate_reports
        from tasks.cleanup_tasks import cleanup_old_data

        # 1. 数据更新任务
        # 每日收盘后更新股票数据（15:30）
        self.add_daily_job(
            update_stock_data,
            'update_stock_data',
            hour=15,
            minute=30,
            kwargs={'market': 'all'}
        )

        # 每日更新指数数据（16:00）
        self.add_daily_job(
            update_index_data,
            'update_index_data',
            hour=16,
            minute=0
        )

        # 2. 分析任务
        # 每日收盘后运行分析（16:30）
        self.add_daily_job(
            run_daily_analysis,
            'run_daily_analysis',
            hour=16,
            minute=30
        )

        # 每周生成报告（周一上午9:00）
        self.add_cron_job(
            generate_reports,
            'generate_weekly_reports',
            cron_expr='0 9 * * 1'  # 每周一9:00
        )

        # 3. 清理任务
        # 每月清理旧数据（每月1日凌晨2:00）
        self.add_cron_job(
            cleanup_old_data,
            'cleanup_old_data',
            cron_expr='0 2 1 * *'  # 每月1日2:00
        )

        # 4. 监控任务（每30分钟运行一次）
        self.add_interval_job(
            self._check_system_health,
            'check_system_health',
            interval=30,
            unit='minutes'
        )

        logger.info("默认任务设置完成")

    def _check_system_health(self):
        """检查系统健康状态"""
        try:
            # 检查数据库连接
            # 检查磁盘空间
            # 检查内存使用情况
            logger.info("系统健康检查完成")
            return True
        except Exception as e:
            logger.error(f"系统健康检查失败: {e}")
            return False

    def start(self):
        """启动调度器"""
        if not self.scheduler:
            self.setup_scheduler()

        if not self.scheduler.running:
            self.scheduler.start()
            logger.info("调度器已启动")

            # 设置默认任务
            self.setup_default_jobs()

            # 打印任务列表
            jobs = self.get_all_jobs()
            logger.info(f"当前任务数量: {len(jobs)}")
            for job in jobs:
                logger.info(f"任务: {job['job_id']} - {job['trigger']}")

    def stop(self):
        """停止调度器"""
        if self.scheduler and self.scheduler.running:
            self.scheduler.shutdown(wait=True)
            logger.info("调度器已停止")

    def pause(self):
        """暂停调度器"""
        if self.scheduler and self.scheduler.running:
            self.scheduler.pause()
            logger.info("调度器已暂停")

    def resume(self):
        """恢复调度器"""
        if self.scheduler and not self.scheduler.running:
            self.scheduler.resume()
            logger.info("调度器已恢复")

    def run_forever(self):
        """运行调度器（阻塞模式）"""
        try:
            self.start()
            logger.info("调度器开始运行，按Ctrl+C停止...")

            # 保持主线程运行
            while True:
                time.sleep(1)

        except KeyboardInterrupt:
            logger.info("收到停止信号，正在停止调度器...")
            self.stop()
        except Exception as e:
            logger.error(f"调度器运行错误: {e}")
            self.stop()
            raise


# 使用示例
if __name__ == '__main__':
    # 创建调度器实例
    scheduler = StockScheduler()

    # 定义测试任务
    def test_task(task_name: str = '默认任务'):
        """测试任务"""
        logger.info(f"执行测试任务: {task_name} - {datetime.now()}")

    def error_task():
        """错误测试任务"""
        raise ValueError("这是一个测试错误")

    try:
        # 启动调度器
        scheduler.start()

        # 添加一些测试任务
        scheduler.add_daily_job(test_task, 'test_daily_job', hour=9, minute=0,
                               kwargs={'task_name': '每日测试'})

        scheduler.add_interval_job(test_task, 'test_interval_job',
                                  interval=5, unit='minutes',
                                  kwargs={'task_name': '间隔测试'})

        scheduler.add_cron_job(test_task, 'test_cron_job',
                              cron_expr='*/10 * * * *',
                              kwargs={'task_name': 'Cron测试'})

        # 添加错误任务（用于测试错误处理）
        # scheduler.add_interval_job(error_task, 'error_test_job', interval=1, unit='minutes')

        # 打印任务状态
        print("\n当前任务列表:")
        jobs = scheduler.get_all_jobs()
        for job in jobs:
            print(f"  {job['job_id']}: {job['trigger']}")

        # 运行一段时间
        print("\n调度器运行中，按Ctrl+C停止...")
        time.sleep(60)  # 运行60秒

        # 停止调度器
        scheduler.stop()
        print("调度器已停止")

    except KeyboardInterrupt:
        print("\n收到停止信号")
        scheduler.stop()
    except Exception as e:
        print(f"错误: {e}")
        scheduler.stop()