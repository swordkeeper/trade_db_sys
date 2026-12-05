# scripts —— 辅助脚本

放开发与运维用的脚本，不属于业务代码。

## 建议放什么

| 类型 | 例 |
|---|---|
| 启动脚本 | `start.cmd`（设好 PYTHONPATH 后启动） |
| 定时调用 | `run-once.cmd`（给 Windows 任务计划用） |
| 数据导出 | 一次性把本地临时数据导成 CSV |

## 约定

- 脚本名用 ASCII，内容也用 ASCII，避免 Windows 下中文路径乱码
- 脚本里不写绝对路径，用 `%~dp0..` 定位项目根
- 复杂逻辑写进 Python 模块，脚本只做一行调用

## 示例：start.cmd

```cmd
@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\src"
python -m trade_db_sys serve
```
