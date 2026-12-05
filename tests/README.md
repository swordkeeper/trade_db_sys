# tests —— 测试

> 本目录当前只有说明，没有测试代码。需要时再按下面结构加。

## 建议结构

```
tests/
├─ unit/          纯逻辑，不碰数据库和网络
│  ├─ 配置解析
│  ├─ 数据校验规则
│  └─ 用例编排（用假实现替换接口）
├─ integration/   真实 SQLite，验证读写与幂等
├─ fixtures/      测试数据（样本 JSON、临时库）
└─ manual/        手工验证页（临时用，不属于产品）
```

## 约定

- 单元测试不连数据库、不发网络请求
- 集成测试用临时目录建库，跑完即删，不污染 `var/`
- `tests/manual/` 里的页面只是临时看数据用，不能当产品功能

## 运行

```bash
python -m unittest discover -s tests -t .
# 或装了 pytest
pytest
```
