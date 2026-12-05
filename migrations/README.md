# migrations —— 迁移脚本

## 当前状态

本地 SQLite 的表结构由 `src/trade_db_sys/infrastructure/db/connection.py` 里的
`SCHEMA` 常量管理，启动时用 `CREATE TABLE IF NOT EXISTS` 幂等执行，**首次运行自动建表**。
所以本地库暂时不需要手工迁移。

## 这个目录放什么

1. 外部数据库（PostgreSQL / MySQL / ClickHouse）的建表与变更脚本 —— 实体数据在外部，
   结构变更必须有可回溯的脚本。
2. 本地库的破坏性变更（改字段类型、拆表），`IF NOT EXISTS` 覆盖不了的情况。

## 命名

```
0001_init.sql
0002_add_symbol_index.sql
```

- 四位序号递增，只追加不修改，已执行过的不要再改内容
- 脚本尽量写成可重复执行，做不到就在开头注明"仅执行一次"
- 执行前先备份；执行后在 `docs/05-进度/工程进度.md` 记一行

## 与代码的关系

表结构改了，`connection.py` 的 `SCHEMA` 和这里的外部库脚本要一起改，
否则本地和外部会不一致。
