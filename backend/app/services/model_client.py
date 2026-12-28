from __future__ import annotations

import math
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx

from app.core.config import Settings
from app.core.errors import AppError


def valid_cost(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def total_cost_if_known(costs: list) -> float | None:
    """费用缺报或超出可表示范围时不作估算，也不能让非有限值破坏结果保存。"""
    if not costs:
        return None
    total = 0.0
    for raw in costs:
        cost = valid_cost(raw)
        if cost is None:
            return None
        total += cost
    return round(total, 8) if math.isfinite(total) else None


@dataclass
class ModelCallResult:
    content: str
    usage: dict | None = None
    request_id: str | None = None
    duration_ms: int = 0
    cost: float | None = None


class APIexModelClient:
    """OpenAI 兼容 /chat/completions 客户端（当前指向 AIHubMix）。只做一次调用，重试由分析流程控制。"""

    # 兼容只返回完整建议的其他客户端。此传输支持在第一轮协商紧凑的消息标签。
    supports_indexed_review = True

    def __init__(self, settings: Settings):
        self.settings = settings
        self._http: httpx.Client | None = None

    @contextmanager
    def connection_pool(self):
        """只在服务生命周期内复用网关连接。不预发请求，不跨批次保留 Cookie。"""
        if not self.settings.api_key_configured or not self.settings.reasoning_effort:
            yield
            return
        try:
            client = httpx.Client(
                timeout=httpx.Timeout(self.settings.model_timeout_seconds),
                limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=30),
                cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
            )
        except (httpx.HTTPError, OSError, ValueError, TypeError, RuntimeError, ImportError):
            # 连接池初始化失败不影响导入、恢复和导出，单次调用仍走原错误处理。
            yield
            return
        self._http = client
        try:
            yield
        finally:
            self._http = None
            client.close()

    def complete(self, messages: list[dict]) -> ModelCallResult:
        if not self.settings.api_key_configured:
            raise AppError(
                "MODEL_NOT_CONFIGURED",
                "未启用模型。可先体验示例，或按 README 手动开启本地分析。",
                503,
            )
        url = self.settings.base_url.rstrip("/")
        if not url.endswith("/chat/completions"):
            url = f"{url}/chat/completions"
        payload = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": 0.2,
        }
        # GLM-5.3-Flash 不支持关闭思考。降低推理强度，不截断长批次的证据或输出。
        if effort := self.settings.reasoning_effort:
            payload["reasoning_effort"] = effort
        if self.settings.compact_response:
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        start = time.monotonic()
        try:
            session = nullcontext(self._http) if self._http is not None else httpx.Client(
                timeout=httpx.Timeout(self.settings.model_timeout_seconds)
            )
            with session as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise AppError(
                "MODEL_TIMEOUT",
                f"模型调用超时（{int(self.settings.model_timeout_seconds)} 秒内没有响应），请稍后重试；已保留上传内容和已确认决定。",
                504,
            )
        except httpx.HTTPError:
            raise AppError(
                "MODEL_ERROR",
                "模型服务无法连接或网络异常，请稍后重试；已保留上传内容和已确认决定。",
                502,
            )
        duration_ms = int((time.monotonic() - start) * 1000)

        if response.status_code >= 400:
            # 不把上游返回原文放进产品错误或日志，避免泄露内部信息
            raise AppError(
                "MODEL_ERROR",
                f"模型服务返回错误（HTTP {response.status_code}），请稍后重试；已保留上传内容和已确认决定。",
                502,
            )
        try:
            data = response.json()
        except ValueError:
            raise AppError(
                "MODEL_ERROR",
                "模型服务返回的不是预期格式，请稍后重试；已保留上传内容和已确认决定。",
                502,
            )
        try:
            choices = data.get("choices") or []
            content = choices[0]["message"]["content"]
            if not isinstance(content, str):
                raise KeyError("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise AppError(
                "MODEL_ERROR",
                "模型服务返回缺少回复内容，请稍后重试；已保留上传内容和已确认决定。",
                502,
            )

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        usage_norm: dict[str, int] = {}
        for src, dst in (
            ("prompt_tokens", "input_tokens"),
            ("completion_tokens", "output_tokens"),
            ("total_tokens", "total_tokens"),
        ):
            if type(usage.get(src)) is int and usage[src] >= 0:
                usage_norm[dst] = usage[src]
        details = usage.get("completion_tokens_details")
        if isinstance(details, dict):
            reasoning = details.get("reasoning_tokens")
            if type(reasoning) is int and 0 <= reasoning <= usage_norm.get("output_tokens", -1):
                # 属于输出用量的子集。仅记录计数，不读取或保存模型的推理正文。
                usage_norm["reasoning_tokens"] = reasoning
        request_id = data.get("id") if isinstance(data.get("id"), str) else None
        cost: float | None = None
        for source in (usage, data):
            if not isinstance(source, dict):
                continue
            for key in ("cost", "total_cost", "totalCost", "amount", "price"):
                cost = valid_cost(source.get(key))
                if cost is not None:
                    break
            if cost is not None:
                break
        return ModelCallResult(
            content=content,
            usage=usage_norm or None,
            request_id=request_id,
            duration_ms=duration_ms,
            cost=cost,
        )
