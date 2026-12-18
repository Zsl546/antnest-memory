"""允许通过 ``python -m antnest_live`` 启动监视器。

本模块只转发到 :func:`antnest_live.launcher.main`，不在导入阶段打开端口或浏览器。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+，支持通过 ``python -m antnest_live`` 进入命令行。
# 命名格式：模块入口遵循 Python 标准 ``__main__`` 命名约定。
# 文件目的：把包级命令行入口转发给独立窗口启动器，同时保持导入安全。
# 主要实现逻辑：顶部延迟加载 launcher.main，仅在模块作为程序直接执行时调用并向外返回退出码。
# 方案优势：使用标准模块入口，无需安装控制台脚本即可从任意工作目录启动；相比在脚本内复制启动逻辑，可避免路径和行为漂移。
# 输入与输出：无命令行参数时由 launcher 读取 ``sys.argv``；返回整数退出码，副作用取决于启动器。
# --------------------

from .launcher import main


if __name__ == "__main__":
    raise SystemExit(main())
