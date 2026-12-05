# src —— 源码

```
src/trade_db_sys/
├─ domain/           领域层：实体、规则、抽象接口、异常
├─ application/      应用层：用例编排、命令与结果对象
├─ infrastructure/   基础设施：数据库、数据源、配置、日志、调度
├─ interfaces/       接口层：命令行
├─ bootstrap.py      组合根：装配依赖
└─ __main__.py       支持 python -m trade_db_sys
```

## 各层一句话

| 层 | 只干这件事 | 绝对不能有 |
|---|---|---|
| `domain/` | 定义"什么是对的" | SQL、HTTP、读文件 |
| `application/` | 把多个步骤串起来 | 具体数据库/网络调用 |
| `infrastructure/` | 和外界打交道 | 业务规则 |
| `interfaces/` | 收参数、出结果 | 业务逻辑 |

## 依赖方向

只能往下：`interfaces → application → domain`，`infrastructure → domain`。
`bootstrap.py` 是唯一例外，它负责把实现注入抽象。

## 新增文件放哪

| 要写的东西 | 放哪 |
|---|---|
| 一条数据校验规则 | `domain/entities.py` |
| 一个新的业务流程 | `application/use_cases.py` |
| 调某个外部接口 | `infrastructure/sources/` |
| 写某个数据库 | `infrastructure/db/` |
| 一个命令行子命令 | `interfaces/cli.py` |
