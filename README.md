# 偏舱 · 社区皮划艇坐垫配舱压力复测

岩湾社区借用点的 4 名器材员负责坐垫和艇座的物料台架检查。以往只登记垫宽，扣件位置和空载、带砝码的静态测图分在各人本子里，双重发放也可能冲突。本后端把物料库存、逐状态压力重建和真实取还记录连起来。所有测量为合成台架数据，不用于航行适用性判断。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18661/health
```

网关 18661、API 19661、数据库 18161。接口见 `GET /openapi.json`，用 `POST /auth/login` 带 Bearer token。主管 `admin/admin-wangxu-demo` 登艇垫和参考曲线、签借垫单。场员 `operator/operator-wangxu-demo` 登实际台试、录还件。审阅 `viewer/viewer-wangxu-demo` 查测图、重建和在借物资。

1. 08:05 核查 `KAYAK-BR7` 的座腔 380 mm、间距 154 mm。宽 428 mm 的 `PAD-BIG` 拒绝，宽 365 mm 的 `PAD-L12` 进入静态配案。
2. 固定六个测点先录空载 `TRAY-A1`。缺带载图不能跑模型。
3. 用模拟 69 kg 工况复测 `TRAY-A2`，记两组位置、真实配件是否扣合和静态偏移。项目不发设备控制指令。
4. worker 按同艇座型、是否加载分别拟合 RBF Kernel PCA，保留三轴及六点反投影，并以标准化残差对照参考分布。偏载件因为左侧异常残差较大被拦。
5. 主管复核两次扣合和台面偏移、空载与带载均通过后签垫。另一艇的替借申请不能再用同一在借实体。
6. 实物归还时登记 `BACK`，完成波次，再允许下一艇按新一份已通过的台架记录借垫。

每状态 24 组六点校准图。先按各状态历史标准化，再学习低维核坐标和带正则的重建，用标准化 RMSE 及训练误差 Q90 确定阈值。实体卡要求实际留证独立于模型。

五服务为 Python 3.11/FastAPI、PostgreSQL、Redis、worker、Nginx。代码见 `backend/domain`，约束见 `backend/migrations`，种子 `backend/scripts/seed_demo.py`。状态与角色见 `001_core.sql`、`020_static_fittings.sql`、`static_maps.py`。本地安装依赖并配置数据库、Redis 和 JWT，在 `backend` 运行 `uvicorn main:app` 与 `python -m core.queue_worker`。许可证见 [LICENSE](LICENSE)。

## 目录结构

```text
├── backend/                    FastAPI 应用、业务处理和后台任务
│   ├── main.py                 应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile              构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt        Python 依赖清单
│   ├── core/                   运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py           读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py      登录和身份查询接口
│   │   ├── jobs.py             后台任务入队与状态查询
│   │   └── queue_worker.py     从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/                 艇座和坐垫物料、静压重建、安装复核及取还
│   │   ├── routes.py           业务 API 的路由入口
│   │   ├── seat_inventory.py   保存艇座、坐垫与扣件尺寸
│   │   ├── kernel_pressure.py  用核方法重建坐垫台架压力
│   │   ├── pressure_review.py  复核空载和带砝码静态测图
│   │   ├── pad_checkout.py     记录坐垫发放和归还
│   │   ├── tasks.py            为 worker 注册本项目的异步任务
│   │   └── seed.py             准备业务演示数据
│   ├── migrations/             按编号执行的 PostgreSQL 迁移，覆盖艇座库存、静压试装和坐垫借还
│   │   └── 001_core.sql        创建账号、审计事件和任务队列表
│   └── scripts/                演示环境初始化命令
│       └── seed_demo.py        初始化演示账号并导入业务样例
├── gateway/                    Nginx 网关配置
│   └── default.conf            转发 HTTP 请求到 API，并限制登录频率
├── .env.example                本地启动所需的环境变量示例
└── docker-compose.yml          编排网关、API、worker、PostgreSQL 与 Redis
```
