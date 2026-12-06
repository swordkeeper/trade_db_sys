# config —— 配置文件

全部配置集中在这里。**只有 `global.json` 的 `project.root` 和 `project.data_root` 可以写绝对路径，其余路径一律相对 `project.root`。**

| 文件 | 管什么 |
|---|---|
| `global.json` | 项目根目录、长期数据保存目录（仅这两个绝对路径）、环境名、项目说明 |
| `paths.json` | 运行时用到的所有目录与文件位置，全部相对根目录 |
| `app.json` | 标的列表、任务开关与间隔、数据保留天数、运行开关 |
| `network.json` | 用哪个数据源、超时、重试、限速、代理、熔断 |
| `storage.json` | 本地临时库（SQLite）参数、外部实体库连接、写入与导出 |
| `logging.json` | 日志级别、输出格式、文件轮转 |
| `user.json` | 用户习惯：时区、显示格式、默认条数、危险操作是否二次确认 |
| `workbuddy.json` | 与 AI 协作的约定：先读哪些文档、哪些命令不许执行、交接模板 |

## 改配置的规矩

1. 改运行路径 → 只改 `paths.json`；不要在其他文件里写路径。
2. 换机器 → 只改 `global.json` 的 `project.root` 和 `project.data_root`。
3. 加配置项 → 先在本文档登记，再改 JSON，避免出现"没人知道这个键干什么"。
4. 密钥不进配置 → 数据库账号密码、接口 Key 一律走环境变量，配置里只写变量名。
5. JSON 不能写注释 → 需要解释时用 `_comment` 键，或写进本 README。

## 环境变量（部署时可临时覆盖）

| 变量 | 对应配置 |
|---|---|
| `TDB_ROOT` | 项目根目录，同时作为配置目录的来源 |
| `TDB_DATA_ROOT` | `project.data_root`（长期保存的数据目录） |
| `TDB_DB_PATH` | `paths.db_file`（本地库文件） |
| `TDB_LOG_DIR` | `paths.logs`（日志目录） |
| `TDB_DATA_SOURCE` | `network.active_source` |
| `TDB_SYMBOLS` | `app.symbols`（逗号分隔） |
| `TDB_POLL_INTERVAL_SECONDS` | 采集间隔 |
| `TDB_RETENTION_DAYS` | 数据保留天数 |
| `TDB_LOG_LEVEL` | 日志级别 |
| `TDB_DB_USER` / `TDB_DB_PASSWORD` | 外部库账号密码 |
| `TDB_SOURCE_API_KEY` | 数据源密钥 |
