"""Local OpenAI-compatible embeddings endpoint for the offline MemOS image."""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：Local OpenAI-compatible embeddings endpoint for the offline MemOS image.
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import onnxruntime as ort
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from tokenizers import Tokenizer

MODEL_DIR = Path("/opt/minilm-onnx")
MODEL_PATH = MODEL_DIR / "model.onnx"
TOKENIZER_PATH = MODEL_DIR / "tokenizer.json"

app = FastAPI(title="MemOS local embeddings")
_session = ort.InferenceSession(str(MODEL_PATH), providers=["CPUExecutionProvider"])
_input_names = {item.name for item in _session.get_inputs()}
_tokenizer = Tokenizer.from_file(str(TOKENIZER_PATH))
_tokenizer.enable_truncation(max_length=256)
_tokenizer.enable_padding(length=256)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `EmbeddingRequest`。
# 目的：定义 `EmbeddingRequest` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class EmbeddingRequest(BaseModel):
    model: str
    input: str | list[str]
    dimensions: int | None = None
    encoding_format: str | None = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_embed`。
# 目的：封装内部步骤 `_embed`，限制实现细节的可见范围
# 输入：`texts`（list[str]）。
# 输出：返回类型声明为 `list[list[float]]`。
# 副作用：函数体直接调用 `_tokenizer.encode_batch`、`np.asarray`、`np.zeros_like`、`_session.run`、`np.expand_dims(attention_mask, axis=-1).astype`、`np.expand_dims`、`np.sum`、`np.clip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _embed(texts: list[str]) -> list[list[float]]:
    encodings = _tokenizer.encode_batch(texts)
    input_ids = np.asarray([item.ids for item in encodings], dtype=np.int64)
    attention_mask = np.asarray(
        [item.attention_mask for item in encodings], dtype=np.int64
    )
    inputs = {"input_ids": input_ids, "attention_mask": attention_mask}
    if "token_type_ids" in _input_names:
        inputs["token_type_ids"] = np.zeros_like(input_ids)

    token_embeddings = _session.run(None, inputs)[0]
    mask = np.expand_dims(attention_mask, axis=-1).astype(token_embeddings.dtype)
    pooled = np.sum(token_embeddings * mask, axis=1)
    pooled /= np.clip(np.sum(mask, axis=1), a_min=1e-9, a_max=None)
    pooled /= np.clip(
        np.linalg.norm(pooled, axis=1, keepdims=True), a_min=1e-9, a_max=None
    )
    return pooled.astype(float).tolist()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `health`。
# 目的：判断系统或组件是否处于健康状态
# 输入：无显式参数。
# 输出：返回类型声明为 `dict[str, str]`。
# 副作用：函数体直接调用 `app.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `embeddings`。
# 目的：实现 `embeddings` 对应的单一职责，供模块内或外部调用
# 输入：`request`（EmbeddingRequest）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `isinstance`、`HTTPException`、`_embed`、`sum`、`len`、`text.split`、`enumerate`、`app.post`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@app.post("/v1/embeddings")
def embeddings(request: EmbeddingRequest) -> dict:
    texts = [request.input] if isinstance(request.input, str) else request.input
    if not texts:
        raise HTTPException(status_code=400, detail="input must not be empty")
    vectors = _embed(texts)
    prompt_tokens = sum(len(text.split()) for text in texts)
    return {
        "object": "list",
        "data": [
            {"object": "embedding", "index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ],
        "model": request.model,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "total_tokens": prompt_tokens,
        },
    }


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8010, log_level="warning")
