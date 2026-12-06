# trade_db_sys

交易数据维护后台。

> **切记：本后台项目与数据仓库 `C:\projects\trade_db` 是两个不同的独立系统，不是同一个项目的两个部分，任何时候都不要混淆。**
>
> - **数据仓库 `trade_db`**：只负责按固定格式存储数据；不取数、不解析、不清洗、不转换、不跑处理逻辑。
> - **本后台 `trade_db_sys`**：只负责取数、清洗、校验、转换成仓库固定格式后交给仓库存储；不做长期存储、不决定仓库结构。
> - 核心契约：**仓库只接收成品，不负责加工**。详见 [需求说明](docs/01-需求/需求说明.md) 的「两个项目的职责边界」。

**只负责**：取数据、处理数据、整理数据、临时保存数据、记账。
**不负责**：长期存储（在外部数据库或专用设备）、网页界面（后台项目）。

---

## 目录结构

```
trade_db_sys/
├─ config/                      配置（唯一允许绝对路径的地方）
│  ├─ global.json               项目根目录、数据保存目录、环境
│  ├─ paths.json                所有运行路径（相对根目录）
│  ├─ app.json                  标的、任务、保留策略
│  ├─ network.json              数据源、超时、重试、代理
│  ├─ storage.json              本地临时库 + 外部实体库
│  ├─ logging.json              日志级别与轮转
│  ├─ user.json                 用户习惯与安全偏好
│  └─ workbuddy.json            AI 协作约定
│
├─ src/                         源码
│  └─ trade_db_sys/
│     ├─ domain/                领域层：实体、规则、抽象接口
│     ├─ application/           应用层：用例编排
│     ├─ infrastructure/        基础设施：数据库、数据源、配置、日志、调度
│     ├─ interfaces/            接口层：命令行
│     ├─ bootstrap.py           组合根：装配依赖
│     └─ __main__.py            python -m trade_db_sys
│
├─ tests/                       测试（当前只有说明）
├─ scripts/                     启动脚本、定时脚本（当前只有说明）
├─ migrations/                  建表与变更脚本
├─ docs/                        文档
│  ├─ 01-需求/                  需求说明
│  ├─ 02-架构/                  架构说明
│  ├─ 03-开发/                  开发说明
│  ├─ 04-运维/                  运维说明
│  ├─ 05-进度/                  工程进度
│  ├─ 06-协作/                  WorkBuddy 协作说明
│  ├─ 07-使用/                  使用说明
│  ├─ 08-存储/                  长期存储设计
│  └─ 09-数据源/                数据源登记与取数协议
│
├─ var/                         运行时产物（不进版本库）
│  ├─ data/                     本地 SQLite 临时库
│  ├─ logs/                     应用日志、操作日志
│  ├─ cache/  tmp/  state/      缓存、临时文件、进程状态
│  ├─ locks/  staging/  exports/
│
├─ .gitignore
└─ README.md
```

每个目录下都有 `README.md` 说明该放什么，从任意目录进去都能看懂。

---

## 两条铁律

1. **路径**：只有 `config/global.json` 里的两个路径是绝对路径——
   `project.root`（项目代码根）和 `project.data_root`（长期保存数据的目录）。
   其余全部相对 `project.root`。换机器只改这两个值。
2. **存储**：`var/` 下只存临时数据，可随时清空重建；
   需要长期保存的数据放到 `project.data_root` 指定的目录。

---

## 文档从哪看

| 想了解 | 去看 |
|---|---|
| 做什么、不做什么 | [docs/01-需求/需求说明.md](docs/01-需求/需求说明.md) |
| 代码怎么分层 | [docs/02-架构/架构说明.md](docs/02-架构/架构说明.md) |
| 代码往哪写 | [docs/03-开发/开发说明.md](docs/03-开发/开发说明.md) |
| 怎么部署排障 | [docs/04-运维/运维说明.md](docs/04-运维/运维说明.md) |
| 现在做到哪 | [docs/05-进度/工程进度.md](docs/05-进度/工程进度.md) |
| AI 协作规则 | [docs/06-协作/WorkBuddy协作说明.md](docs/06-协作/WorkBuddy协作说明.md) |
| 命令怎么用 | [docs/07-使用/使用说明.md](docs/07-使用/使用说明.md) |
| 长期数据怎么存 | [docs/08-存储/存储设计.md](docs/08-存储/存储设计.md) |
| 数据源怎么取数 | [docs/09-数据源/README.md](docs/09-数据源/README.md) |
| 日K双源取数与交叉校验 | [docs/03-开发/日K取数程序.md](docs/03-开发/日K取数程序.md) |

完整索引：[docs/README.md](docs/README.md)
