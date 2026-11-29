# 源码中文注释规范

## 目标

读者只阅读源码和注释，就能知道代码使用什么语言、为何采用当前结构、从哪里进入、输入输出是什么、会修改哪些状态，以及为什么采用这种写法。

## 文件头六要素

每份第一方源码必须在文件头说明：

1. 语言与运行环境；
2. 命名格式；
3. 文件目的；
4. 主要实现逻辑；
5. 相较常见替代写法的优势；
6. 输入、输出和主要副作用。

## 定义级说明

每个类、函数、方法和脚本参数必须说明：

- 职责与目的；
- 输入和默认值；
- 输出或返回结果；
- 文件、数据库、网络、进程或共享状态副作用；
- 关键控制流和失败回退；
- 选择当前写法的原因及相较内联、全局状态或其他替代方案的优势。

纯属显而易见的赋值不需要逐行翻译注释。

## 语言约定

| 语言 | 命名约定 |
|---|---|
| Python | 模块、函数、变量 `snake_case`；类 `PascalCase`；常量 `UPPER_SNAKE_CASE` |
| PowerShell | 函数 `Verb-Noun`；参数和局部变量 `PascalCase`；常量 `UPPER_SNAKE_CASE` |
| Bash | 环境变量 `UPPER_SNAKE_CASE`；函数 `lower_snake_case` |
| Windows Batch | 环境变量 `UPPER_SNAKE_CASE`；外部命令和参数保留原文 |
| YAML | 键使用 `snake_case`；服务与动作名保留官方标识 |
| TOML | 表和键使用 `snake_case` 或工具规定的点号层级 |
| Dockerfile | 指令使用大写；阶段名使用 `lower_snake_case` |
| HTML/CSS | 类和自定义属性使用 `lower-kebab-case` |

技术标识符遵循“准确优先”，不因中文化而改名。

## 审计

全仓只读检查：

```powershell
python .\scripts\Test-SourceComments.py .
```

分类型检查：

```powershell
python .\scripts\Annotate-SourceComments.py .
pwsh -File .\scripts\Annotate-PowerShellComments.ps1
python .\scripts\Annotate-DeclarativeSources.py .
```

批量补齐：

```powershell
python .\scripts\Annotate-SourceComments.py . --write
pwsh -File .\scripts\Annotate-PowerShellComments.ps1 -Write
python .\scripts\Annotate-DeclarativeSources.py . --write
```

生成器只插入注释，不重排执行代码。发布前 `Test-Package.ps1` 会自动审计，存在缺口时阻止构建。

## 适用范围

适用于所有第一方源码。第三方依赖、生成文件、二进制、数据库、日志和其他不可编辑产物不强行修改。
