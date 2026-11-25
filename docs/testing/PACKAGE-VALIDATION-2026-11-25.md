# 1.0.0 发布包验证记录

验证日期：2026-11-25  
验证对象：`neuro-brain-memory-system` 1.0.0 暂存包  
原则：所有动态测试使用临时数据库或只读资产，不写生产记忆。

## 静态与安装器

| 检查 | 结果 |
|---|---|
| PowerShell AST 语法 | 14/14 通过 |
| Python `compileall` | 通过 |
| 关键文件 | 16/16 存在 |
| 禁止目录混入 | 无 |
| 敏感信息模式扫描 | 通过 |
| 安装器 `-ValidateOnly` | 通过 |

## 功能回归

| 脚本 | 结果 |
|---|---|
| `verify_fusion_smoke.py` | 14/14 PASS |
| `verify_guardian.py` | 43/43 PASS |
| `verify_user_ingest.py` | 24/24 PASS |
| `verify_output_bridge.py` | 20/20 PASS |
| `verify_project_cortex.py` | 31/31 PASS |
| `verify_kb_manager.py` | 30/30 PASS |
| `verify_extensions_local.py` | 46/46 PASS |
| `verify_hardening.py` | 49/52 PASS；3 项仅因本机未安装 WSL，`bash.exe` 为 Microsoft Store 占位程序 |

## 加固测试说明

失败的 3 项是 S4 的 shell 适配器测试。测试调用了 `shutil.which("bash")`，在本机解析到：

`C:\Windows\System32\bash.exe`

该程序不是可用的 POSIX shell，而是未安装 WSL 时显示的 Microsoft Store 提示。失败发生在测试运行环境，不涉及 49 项已通过的业务数据、治理、审计和隔离断言。

在安装 Git for Windows Bash 或启用 WSL 的环境中，可直接重跑：

```powershell
$env:PYTHONPATH = '<NEURO_BRAIN_ROOT>'
& '<NEURO_BRAIN_ROOT>\.venv\Scripts\python.exe' .\app\demo\verify_hardening.py
```

## 尚未执行

- 没有在当前生产目录原地运行新的安装器，避免覆盖正在使用的服务。
- 没有上传或验证 GitHub Release，因为 GitHub 仓库创建权限尚未取得。
- 没有在全新 Windows 主机上完成端到端安装耗时测试。
