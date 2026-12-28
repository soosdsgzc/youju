from __future__ import annotations

import math
import os
from dataclasses import dataclass, replace
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent
DEFAULT_PROMPT_DIR = BACKEND_DIR / "app" / "services" / "prompts"


def _parse_dotenv(path: Path) -> dict[str, str]:
    """读取简单的 KEY=VALUE 配置；不覆盖已存在的环境变量。"""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _pick(dotenv: dict[str, str], name: str, default: str) -> str:
    if name in os.environ:
        return os.environ[name]
    if name in dotenv:
        return dotenv[name]
    return default


def _as_float(value: str, default: float) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) and v > 0 else default
    except (TypeError, ValueError):
        return default


def _as_int(value: str, default: int) -> int:
    try:
        v = int(value)
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path = PROJECT_DIR / "data"
    api_key: str = ""
    base_url: str = "https://aihubmix.com/v1"
    model: str = "glm-5.3-flash"
    prompt_version: str = "v4"
    model_timeout_seconds: float = 90.0
    max_model_calls: int = 2
    max_upload_bytes: int = 5 * 1024 * 1024
    cors_allowed_origins: tuple[str, ...] = ()
    prompt_dir: Path = DEFAULT_PROMPT_DIR
    glm_reasoning_effort: str = "low"
    indexed_review: bool = True

    @property
    def reasoning_effort(self) -> str | None:
        # 只为已验证的网关和模型指定推理强度，其他兼容接口保留原请求。
        endpoint = self.base_url.rstrip("/").removesuffix("/chat/completions")
        if endpoint != "https://aihubmix.com/v1" or self.model != "glm-5.3-flash":
            return None
        level = self.glm_reasoning_effort.strip().lower()
        if level == "default":
            return None
        return level if level in {"low", "high", "max"} else "low"

    @property
    def compact_response(self) -> bool:
        return self.prompt_version == "v4" and self.reasoning_effort == "low"

    @property
    def api_key_configured(self) -> bool:
        return bool(self.api_key.strip())

    def with_data_dir(self, data_dir: Path | str) -> Settings:
        return replace(self, data_dir=Path(data_dir))


def load_settings() -> Settings:
    dotenv = _parse_dotenv(BACKEND_DIR / ".env")

    data_dir_raw = _pick(dotenv, "QINGHE_DATA_DIR", "").strip()
    data_dir = Path(data_dir_raw).expanduser() if data_dir_raw else (PROJECT_DIR / "data")

    max_upload_mb = _as_int(_pick(dotenv, "MAX_UPLOAD_MB", "5"), 5)
    max_upload_mb = max(1, min(max_upload_mb, 100))

    origins_raw = _pick(dotenv, "CORS_ALLOWED_ORIGINS", "")
    origins = tuple(o.strip() for o in origins_raw.split(",") if o.strip())

    return Settings(
        data_dir=data_dir,
        # Require deliberate opt-in even when a key exists in the host environment.
        api_key=(_pick(dotenv, "APIEX_API_KEY", "").strip()
                 if _pick(dotenv, "YOUJU_ENABLE_MODEL", "0") == "1" else ""),
        base_url=_pick(dotenv, "APIEX_BASE_URL", "https://aihubmix.com/v1").strip()
        or "https://aihubmix.com/v1",
        model=_pick(dotenv, "APIEX_MODEL", "glm-5.3-flash").strip() or "glm-5.3-flash",
        glm_reasoning_effort=_pick(dotenv, "GLM_REASONING_EFFORT", "low"),
        indexed_review=_pick(dotenv, "INDEXED_REVIEW", "1").strip().lower() in {"1", "true", "yes", "on"},
        prompt_version=_pick(dotenv, "PROMPT_VERSION", "v4").strip() or "v4",
        model_timeout_seconds=_as_float(_pick(dotenv, "MODEL_TIMEOUT_SECONDS", "90"), 90.0),
        max_model_calls=max(1, min(_as_int(_pick(dotenv, "MAX_MODEL_CALLS_PER_ANALYSIS", "2"), 2), 2)),
        max_upload_bytes=max_upload_mb * 1024 * 1024,
        cors_allowed_origins=origins,
        prompt_dir=DEFAULT_PROMPT_DIR,
    )
