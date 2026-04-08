# 股票分析系统 (Stock Analyzer)

一个完整的股票数据分析、回测和可视化系统。

## 项目结构

```
4-stock-analyzer/
├── data/           # 数据获取、清洗和存储
├── analysis/       # 技术指标计算和选股策略
├── backtest/       # 策略回测模块
├── web/            # Flask Web应用
├── scheduler/      # 定时任务调度
├── .env.example    # 环境变量模板
├── .env            # 实际配置（gitignore）
├── .gitignore
├── requirements.txt
└── README.md
```

## 功能特性

### 1. 数据模块 (data/)
- 股票数据获取（实时/历史）
- 数据清洗和预处理
- 数据存储和管理
- 基本面数据获取

### 2. 分析模块 (analysis/)
- 技术指标计算（MA、MACD、RSI、BOLL等）
- 基本面分析
- 选股策略实现
- 风险评估

### 3. 回测模块 (backtest/)
- 策略回测框架
- 绩效评估指标
- 风险控制
- 参数优化

### 4. Web应用 (web/)
- 数据可视化仪表板
- 实时监控
- 策略配置界面
- 回测结果展示

### 5. 定时任务 (scheduler/)
- 定时数据更新
- 策略自动运行
- 报告生成
- 异常监控

## 快速开始

### 1. 环境配置

```bash
# 克隆项目
git clone <repository-url>
cd 4-stock-analyzer

# 创建虚拟环境
python -m venv venv

# 激活虚拟环境
# Windows
venv\Scripts\activate
# Linux/Mac
source venv/bin/activate

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
# 编辑.env文件，填入实际配置
```

### 2. 数据库设置

```bash
# 使用MySQL数据库
# 确保MySQL服务器正在运行

# 初始化数据库（创建数据库和表结构）
python db_init.py init

# 检查数据库状态
python db_init.py status

# 创建示例数据
python db_init.py sample

# 完整初始化（推荐）
python db_init.py all
```

### 3. 运行系统

```bash
# 方法1: 分别启动各个模块

# 启动Web应用（数据可视化界面）
cd web
python app.py

# 启动定时任务调度器（后台任务）
cd scheduler
python scheduler.py

# 方法2: 使用生产环境部署（推荐）
# 可以使用supervisor或systemd管理多个进程
```

## 配置说明

### 数据库配置 (MySQL)
- `DB_HOST`: MySQL主机地址 (默认: localhost)
- `DB_PORT`: MySQL端口 (默认: 3306)
- `DB_USER`: MySQL用户名 (默认: root)
- `DB_PASSWORD`: MySQL密码
- `DB_NAME`: 数据库名称 (默认: stock_db)

### 数据源配置 (Ashare/AKShare)
- 使用Ashare和AKShare库获取A股市场数据
- 无需API密钥，直接调用本地数据接口

### Web应用配置
- `FLASK_SECRET_KEY`: Flask应用密钥 (用于会话安全)
- `FLASK_DEBUG`: 调试模式 (默认: True)
- `FLASK_HOST`: 主机地址 (默认: 0.0.0.0)
- `FLASK_PORT`: 端口号 (默认: 5000)

### 定时任务配置
- `SCHEDULER_TIMEZONE`: 时区设置 (默认: Asia/Shanghai)

## 模块详细说明

### data/ 数据模块
- `data_fetcher.py`: 数据获取器
- `data_cleaner.py`: 数据清洗器
- `data_storage.py`: 数据存储
- `data_manager.py`: 数据管理器

### analysis/ 分析模块
- `technical_indicators.py`: 技术指标计算
- `fundamental_analysis.py`: 基本面分析
- `screening_strategies.py`: 选股策略
- `risk_assessment.py`: 风险评估

### backtest/ 回测模块
- `backtest_engine.py`: 回测引擎
- `performance_metrics.py`: 绩效指标
- `strategy_optimizer.py`: 策略优化器
- `risk_controller.py`: 风险控制器

### web/ Web应用
- `app.py`: Flask主应用
- `routes/`: 路由模块
- `templates/`: HTML模板
- `static/`: 静态资源
- `models.py`: 数据模型
- `views.py`: 视图函数

### scheduler/ 定时任务
- `scheduler.py`: 任务调度器
- `tasks/`: 具体任务实现
- `monitor.py`: 任务监控

## 开发指南

### 添加新指标
1. 在 `analysis/technical_indicators.py` 中添加指标函数
2. 在 `analysis/screening_strategies.py` 中实现选股逻辑
3. 在 `backtest/backtest_engine.py` 中集成回测

### 添加新策略
1. 定义策略类，继承基础策略接口
2. 实现买入/卖出信号逻辑
3. 在回测模块中注册策略
4. 在Web界面中添加策略配置选项

### 扩展数据源
1. 在 `data/data_fetcher.py` 中添加新数据源类
2. 实现数据获取接口
3. 配置环境变量中的API密钥

## 测试

```bash
# 运行所有测试
pytest

# 运行特定模块测试
pytest data/
pytest analysis/
pytest backtest/

# 生成测试覆盖率报告
pytest --cov=.
```

## 部署

### Docker部署
```bash
# 构建镜像
docker build -t stock-analyzer .

# 运行容器
docker run -p 5000:5000 --env-file .env stock-analyzer
```

### 生产环境建议
1. 使用Nginx作为反向代理
2. 配置Gunicorn或uWSGI
3. 启用HTTPS
4. 设置数据库备份
5. 配置监控告警

## 贡献指南

1. Fork项目
2. 创建功能分支 (`git checkout -b feature/AmazingFeature`)
3. 提交更改 (`git commit -m 'Add some AmazingFeature'`)
4. 推送到分支 (`git push origin feature/AmazingFeature`)
5. 创建Pull Request

## 许可证

MIT License

## 联系

如有问题或建议，请提交Issue或联系项目维护者。