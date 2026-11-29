"""正文清洗 + "待分析数据"消毒（纯加法，html.parser 标准库自实现）。

确定性操作（结构清洗/切片/hash）用规则；语义判断不在此模块（交 judge）。
清洗后的正文一律可经本模块 sanitize_for_judge() 或 CleanResult.sanitized() 包裹为
untrusted data 防 prompt injection；两者均为 judge.wrap_untrusted 的薄封装，行为一致，
不改动 judge 侧任何现有实现。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：正文清洗 + "待分析数据"消毒（纯加法，html.parser 标准库自实现）。 确定性操作（结构清洗/切片/hash）用规则；语义判断不在此模块（交 judge）。 清洗后的正文一律可经本模块 sanitize_for_judge() 或 CleanResult.sanitized() 包裹为 untrusted data 防 prompt injection；两者均为 judge.wrap_untrusted 的薄封装，行为一致， 不改动 judge 侧任何现有实现。
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .judge import wrap_untrusted


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `sanitize_for_judge`。
# 目的：送 judge 前的消毒薄封装：等价 judge.wrap_untrusted（复用其逻辑，行为一致）。 纯加法入口，内部不做语义判断；与 CleanResult.sanitized() 输出一致（str -> str）。
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `wrap_untrusted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def sanitize_for_judge(text: str) -> str:
    """送 judge 前的消毒薄封装：等价 judge.wrap_untrusted（复用其逻辑，行为一致）。

    纯加法入口，内部不做语义判断；与 CleanResult.sanitized() 输出一致（str -> str）。
    """
    return wrap_untrusted(text)


_SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside",
              "noscript", "iframe", "form", "svg", "button", "select"}
_AD_HINTS = ("advert", "banner", "sidebar", "comment", "cookie", "promo",
             "related", "menu", "footer", "navbar", "popup")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `_Extractor`。
# 目的：定义 `_Extractor` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `super().__init__`、`super`、`val.lower`、`any`、`(tag or '').lower`、`self._is_ad`、`self._skip_tags.append`、`self._text.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class _Extractor(HTMLParser):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `super().__init__`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._title: list[str] = []
        self._text: list[str] = []
        self._skip_tags: list[str] = []   # 触发跳过的标签栈，精确配平
        self._in_title = False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_is_ad`。
    # 目的：封装内部步骤 `_is_ad`，限制实现细节的可见范围
    # 输入：实例自身、`attrs`。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `val.lower`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _is_ad(self, attrs) -> bool:
        for key, val in attrs:
            if key in ("class", "id", "role") and val:
                low = val.lower()
                if any(h in low for h in _AD_HINTS):
                    return True
        return False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `handle_starttag`。
    # 目的：实现 `handle_starttag` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`tag`、`attrs`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `(tag or '').lower`、`self._is_ad`、`self._skip_tags.append`、`self._text.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if tag in _SKIP_TAGS or self._is_ad(attrs):
            self._skip_tags.append(tag)
        if tag == "title" and not self._skip_tags:
            self._in_title = True
        if tag in ("p", "br", "div", "section", "article", "li", "h1", "h2", "h3"):
            self._text.append("\n")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `handle_endtag`。
    # 目的：实现 `handle_endtag` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`tag`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `(tag or '').lower`、`len`、`self._skip_tags[::-1].index`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag == "title":
            self._in_title = False
        # 闭合的标签若在跳过栈中，回退到它（含）为止，保证嵌套正文不被提前放行
        if self._skip_tags and tag in self._skip_tags:
            idx = len(self._skip_tags) - 1 - self._skip_tags[::-1].index(tag)
            del self._skip_tags[idx:]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `handle_data`。
    # 目的：实现 `handle_data` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`data`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `data.strip`、`self._title.append`、`self._text.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def handle_data(self, data):
        if self._skip_tags:
            return
        chunk = data.strip()
        if not chunk:
            return
        if self._in_title:
            self._title.append(chunk)
        else:
            self._text.append(chunk)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `CleanResult`。
# 目的：定义 `CleanResult` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`wrap_untrusted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class CleanResult:
    title: str
    text: str
    snippets: list[str] = field(default_factory=list)
    source_url: str = ""
    content_sha256: str = ""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `sanitized`。
    # 目的：送 judge 前统一包裹为 untrusted data。
    # 输入：实例自身。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `wrap_untrusted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def sanitized(self) -> str:
        """送 judge 前统一包裹为 untrusted data。"""
        return wrap_untrusted(self.text)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `extract_main`。
# 目的：去 script/style/nav/header/footer/aside/广告容器；输出正文 + 标题 + 分段。
# 输入：`html`（str）、关键字参数 `base_url`（str）、关键字参数 `min_snippet_chars`（int），默认 `20`。
# 输出：返回类型声明为 `CleanResult`。
# 副作用：函数体直接调用 `_Extractor`、`parser.feed`、`parser.close`、`''.join`、`re.sub('[ \\t\\u00a0]+', ' ', ln).strip`、`re.sub`、`raw.split`、`'\n'.join` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def extract_main(html: str, *, base_url: str,
                 min_snippet_chars: int = 20) -> CleanResult:
    """去 script/style/nav/header/footer/aside/广告容器；输出正文 + 标题 + 分段。"""
    parser = _Extractor()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        pass  # 格式异常按已解析部分继续（不整篇丢弃，降级链）
    # 规整正文：合并空白、去空行
    raw = "".join(parser._text)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in raw.split("\n")]
    text = "\n".join(ln for ln in lines if ln)
    # 按空行/段落切片，供 judge 分段判定（1.2 万字不整篇入 judge）
    snippets = [s.strip() for s in re.split(r"\n{2,}", text) if len(s.strip()) >= min_snippet_chars]
    return CleanResult(
        title=" ".join(parser._title).strip(),
        text=text,
        snippets=snippets,
        source_url=base_url,
        content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
