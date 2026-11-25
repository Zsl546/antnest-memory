"""正文清洗 + "待分析数据"消毒（纯加法，html.parser 标准库自实现）。

确定性操作（结构清洗/切片/hash）用规则；语义判断不在此模块（交 judge）。
清洗后的正文一律可经本模块 sanitize_for_judge() 或 CleanResult.sanitized() 包裹为
untrusted data 防 prompt injection；两者均为 judge.wrap_untrusted 的薄封装，行为一致，
不改动 judge 侧任何现有实现。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .judge import wrap_untrusted


def sanitize_for_judge(text: str) -> str:
    """送 judge 前的消毒薄封装：等价 judge.wrap_untrusted（复用其逻辑，行为一致）。

    纯加法入口，内部不做语义判断；与 CleanResult.sanitized() 输出一致（str -> str）。
    """
    return wrap_untrusted(text)


_SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside",
              "noscript", "iframe", "form", "svg", "button", "select"}
_AD_HINTS = ("advert", "banner", "sidebar", "comment", "cookie", "promo",
             "related", "menu", "footer", "navbar", "popup")


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._title: list[str] = []
        self._text: list[str] = []
        self._skip_tags: list[str] = []   # 触发跳过的标签栈，精确配平
        self._in_title = False

    def _is_ad(self, attrs) -> bool:
        for key, val in attrs:
            if key in ("class", "id", "role") and val:
                low = val.lower()
                if any(h in low for h in _AD_HINTS):
                    return True
        return False

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if tag in _SKIP_TAGS or self._is_ad(attrs):
            self._skip_tags.append(tag)
        if tag == "title" and not self._skip_tags:
            self._in_title = True
        if tag in ("p", "br", "div", "section", "article", "li", "h1", "h2", "h3"):
            self._text.append("\n")

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag == "title":
            self._in_title = False
        # 闭合的标签若在跳过栈中，回退到它（含）为止，保证嵌套正文不被提前放行
        if self._skip_tags and tag in self._skip_tags:
            idx = len(self._skip_tags) - 1 - self._skip_tags[::-1].index(tag)
            del self._skip_tags[idx:]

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


@dataclass
class CleanResult:
    title: str
    text: str
    snippets: list[str] = field(default_factory=list)
    source_url: str = ""
    content_sha256: str = ""

    def sanitized(self) -> str:
        """送 judge 前统一包裹为 untrusted data。"""
        return wrap_untrusted(self.text)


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
