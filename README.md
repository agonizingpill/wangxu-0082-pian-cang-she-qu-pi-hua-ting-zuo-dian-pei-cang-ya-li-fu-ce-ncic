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

## 同一实体垫 180° 换边成对复测

单朝向按固定参考分布判图时，台架转 180° 后左右偏压互换，同一实体垫可能一次能签、一次被拦。`040_paired_retest.sql` 与 `domain/orientation.py`、`domain/retest.py` 把复测改成**成对案件**：

- 六个固定测点按“前排到后排、每排左到右”编号，180° 旋转的点序置换固定为 `(5,4,3,2,1,0)`（向量反转）。`A` 为 0° 原位，`B` 为 180° 换边；任何 B 图先经 `canonicalize` 归一回 A 帧再参与判定。朝向接受 `A/B`、`0/180`、`0deg/180deg`、`left/right`、`换边/对调` 等拼写。
- 一个案件必须齐套 `A/B × empty/loaded` 四份读数才出结论；判定只依赖无序槽位集合，先做见证门（扣件扣合、台面偏移 ≤±3 mm）、换边一致性门（归一后 RMSE 与偏压差）、参考分布导出的左右偏压门；KernelPCA 残差作为留证检查并镜像到 `pressure_fits`，供原配案复核。提交顺序、到达顺序、哪个班交哪个朝向都得到同一份 `pass/fail`。
- 结论与两份朝向读数可回读：`GET /retest-cases/{code}` 返回 `verdict`/`final_conclusion`、`conclusion.checks`、`two_readings`（每朝向空载/带载的原始左右偏压、归一后偏压和六点值）、`readings` 明细与当前 `loan`。

接口（除特别注明外均需 Bearer；`operator`/`admin` 可录入，`admin` 签借，任意登录角色可回读）：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /fittings/{code}/retest-cases`（别名 `/retests`） | 从配案入口为该 fitting 的同一实体垫开成对复测案；同垫有未签案件时收敛回原案 |
| `POST /retest-cases`（别名 `/retests`） | 按 `fitting`（或已配案的 `pad`）建案，可带 `idempotency_key` |
| `POST /retest-cases/{code}/orientations` | 一个班提交一个朝向的完整两份状态（`orientation` + `empty` + `loaded`），可带 `idempotency_key` |
| `POST /retest-cases/{code}/maps` | 单槽位补录（一个朝向 × 一个载荷状态） |
| `POST /retest-cases/{code}/conclude` | 齐套后显式复算（通常在末次提交时自动完成） |
| `GET /retest-cases/{code}?wait=<秒>` | 回读两次读数与最终结论；`wait` 可短轮询等另一班朝向齐套 |
| `POST /retest-cases/{code}/loan` | 主管签借（仅 admin）；已存在原单时返回原单并标 `reused:true` |
| `POST /retest-batches`（别名 `/retest-batch`） | 整批成对复测，最多 240 项；同步返回每垫结论、`elapsed_ms`、`limit_ms=40000`、`within_limit` |
| `POST /retest-batches/demo` | 对种子内置的 24 块 `PAD-R01..R24`（配案 `FIT-RT-01..24`）跑确定性批次 |
| `GET /retest-batches/{code}` | 回读批次结果 |
| `GET /fittings/{code}` | 原配案详情新增 `retest_cases` 列表；复测结案时归一后的成对场会镜像进 `pressure_trials/pressure_fits`，原 `/fittings/{code}/loan` 流程同样可用且重试返回原单 |

不重复开借单的保证落在数据库与事务里：`retest_cases` 对同一 `pad` 的 `collecting/concluded` 案件有部分唯一索引，建案/签借分别取垫、艇台咨询锁与 `SELECT ... FOR UPDATE`；`retest_maps` 主键为 `(case_code, orientation, load_state)`，相同读数重试幂等、不同读数拒绝覆盖；客户端键存 `retest_idempotency` 重放同一响应。借单仍只写 `pad_loans`，其 `fitting` 主键与 `(pad)`、`(hull)` 两条在借部分唯一索引保证一实体/一艇台至多一张在借单；签借时按 fitting → 在借 pad → 在借 hull 顺序复用原单，已签案件的状态不被晚到换边图或重试回退。

24 块垫整批验收：

```sh
# 容器内（README 顶部的 compose 环境）
docker compose exec -T backend python -m scripts.retest_batch_demo
# 本地直连数据库时
DATABASE_URL=postgresql://wangxu:password@127.0.0.1:18161/wangxu \
REDIS_URL=redis://127.0.0.1:6379/0 PROJECT_ID=wangxu-0082 \
JWT_SECRET=local-demo-change-this-jwt-key-at-deployment \
python -m scripts.retest_batch_demo
```

脚本输出每块垫两个朝向的原始左右偏压与统一结论、整批毫秒数；确定性批次号 `RTB-DEMO-FLEET24` 与固定托盘号使重复运行直接回放同一批结果。种子批次中 `PAD-R01` 注入了强单侧偏压用于验证拦截，其余 23 块通过；本机 24 对垫共 96 份六点读数、48 次按状态的核重建，整批约 0.2–1.5 秒，远低于 40 秒上限。纯逻辑单测见 `backend/tests/test_orientation.py`（`pytest backend/tests`，无需数据库）。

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
│   │   ├── routes.py           既有配案/测图/签借业务 API 的路由入口
│   │   ├── retest_routes.py    180° 换边成对复测与批次 API
│   │   ├── orientation.py      180° 点序置换、朝向归一、偏压指标与成对裁决（纯函数）
│   │   ├── retest.py           复测案件/读数/批次服务、并发收敛与借单幂等
│   │   ├── seat_inventory.py   保存艇座、坐垫与扣件尺寸
│   │   ├── kernel_pressure.py  用核方法重建坐垫台架压力
│   │   ├── pressure_review.py  复核空载和带砝码静态测图
│   │   ├── pad_checkout.py     记录坐垫发放和归还（重试返回原单）
│   │   ├── static_maps.py      空载/带载六点测图录入与校验
│   │   ├── tasks.py            为 worker 注册本项目的异步任务
│   │   └── seed.py             准备业务演示数据与 24 块复测垫舰队
│   ├── migrations/             按编号执行的 PostgreSQL 迁移，覆盖艇座库存、静压试装、坐垫借还与换边成对复测
│   │   ├── 001_core.sql        创建账号、审计事件和任务队列表
│   │   ├── 020_static_fittings.sql
│   │   ├── 030_pad_loans.sql
│   │   └── 040_paired_retest.sql  复测批次、成对案件、朝向读数与幂等记录
│   ├── scripts/                演示环境初始化与批次验收命令
│   │   ├── seed_demo.py        初始化演示账号并导入业务样例
│   │   └── retest_batch_demo.py 24 块垫成对复测整批（40 秒验收）
│   └── tests/                  朝向归一与成对裁决的纯逻辑单测（无需数据库）
├── gateway/                    Nginx 网关配置
│   └── default.conf            转发 HTTP 请求到 API，并限制登录频率
├── .env.example                本地启动所需的环境变量示例
└── docker-compose.yml          编排网关、API、worker、PostgreSQL 与 Redis
```
