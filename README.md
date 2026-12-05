# trade_db_sys

交易数据维护后台。

**只负责**：取数据、处理数据、整理数据、临时保存数据、记账。
**不负责**：长期存储（在外部数据库或专用设备）、网页界面（后台项目）。

---

## 目录结构

```
trade_db_sys/
├─ config/                      配置（唯一允许绝对路径的地方）
│  ├─ global.json               项目根目录、环境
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
│  └─ 07-使用/                  使用说明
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

1. **路径**：只有 `config/global.json` 的 `project.root` 是绝对路径，其余全部相对根目录。
   换机器只改这一个值。
2. **存储**：本地只存临时数据，可随时清空重建；实体数据在外部。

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

完整索引：[docs/README.md](docs/README.md)
