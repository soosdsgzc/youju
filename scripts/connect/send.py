#!/usr/bin/env python3
"""Local enterprise delivery helper. Python 3.10+ standard library only."""

from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import re
import sys

ENDPOINT = "/api/connect/v1/batches"
LIMIT = 5 * 1024 * 1024


class DeliveryError(Exception):
    """A safe message for a terminal or MCP client, without request contents."""


def configure(parser):
    location = parser.add_mutually_exclusive_group(required=True)
    location.add_argument("--source", help="在有据产品目录中安装时使用的来源编号")
    location.add_argument("--credentials", type=Path, help="仅限本机接入程序读取的来源 .env 路径")
    parser.add_argument("--port", type=int, default=8000, help="本机后端端口，默认 8000")


def credentials(args):
    path = args.credentials
    if args.source is not None:
        if not re.fullmatch(r"[a-f0-9]{16}", args.source):
            raise DeliveryError("来源编号格式不正确。")
        default = Path(__file__).resolve().parent.parent.parent / "data"
        root = Path(os.environ.get("QINGHE_DATA_DIR") or default)
        path = root / "connections" / args.source / ".env"
    try:
        if path.is_symlink() or not path.is_file() or (os.name == "posix" and path.stat().st_mode & 0o077):
            raise DeliveryError("请检查本机来源配置文件是否存在且只有当前账号可以读取。")
        value = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise DeliveryError("无法读取本机来源配置，请检查文件路径。") from None
    match = re.fullmatch(r"YOUJU_CONNECT_TOKEN=([a-f0-9]{16}\.[a-zA-Z0-9_-]{43})", value)
    if not match or (args.source and not match[1].startswith(args.source + ".")):
        raise DeliveryError("请使用对应来源的原始接入配置。")
    return match[1]


def deliver(args, payload: bytes):
    if not (1 <= args.port <= 65535):
        raise DeliveryError("本机端口无效。")
    if not payload or len(payload) > LIMIT:
        raise DeliveryError("请选择不超过 5 MB 的非空资料。")
    # Never use an environment proxy, follow redirects, or take a URL from a tool call.
    conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=15)
    try:
        conn.request(
            "POST",
            ENDPOINT,
            body=payload,
            headers={
                "Authorization": "Bearer " + credentials(args),
                "Content-Type": "application/json",
            },
        )
        response = conn.getresponse()
        body = json.loads(response.read(8192))
        if response.status != 200:
            error = body.get("error", {}).get("code")
            hint = {
                "SOURCE_AUTH": "请核实来源配置。",
                "SOURCE_PAUSED": "来源已暂停接收。",
                "SOURCE_SCOPE": "来源不允许这种资料，请检查接入范围。",
                "BATCH_FIELDS": "请核对必填项与字段类型。",
                "SAMPLE_RESERVED": "试收仅接受该范围的原版公开样例，正式资料请改用独立批次号。",
                "BATCH_JSON": "请检查 JSON 编码与字段名。",
                "BATCH_ROWS": "请检查同号任务或同号消息。",
                "BATCH_CONFLICT": "同批次号已有不同内容，请核实原件。",
                "BATCH_TOO_LARGE": "资料过大，请分批提交。",
            }.get(error, "请检查工作台状态和接入说明。")
            raise DeliveryError(f"投递未确认（HTTP {response.status}）。{hint}")
        if (
            not re.fullmatch(r"[0-9a-f]{32}", body["receipt_id"])
            or any(type(body[k]) is not int or body[k] < 0 for k in ("task_count", "message_count"))
            or any(type(body[k]) is not bool for k in ("duplicate", "sample"))
        ):
            raise DeliveryError("本机回执不完整，请沿用原批次号重试。")
        return {k: body[k] for k in ("receipt_id", "task_count", "message_count", "duplicate", "sample")}
    except (http.client.HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError):
        raise DeliveryError("未取得回执。请确认本机有据服务已启动，使用相同批次号和原文重试。") from None
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="向本机有据工作台交付一批资料，不触发模型。")
    configure(parser)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--file", help="UTF-8 JSON 文件路径，传 - 从标准输入读取")
    inputs.add_argument("--example", choices=["both", "tasks", "messages"], help="使用内置公开样例")
    args = parser.parse_args()
    try:
        if args.example:
            data = json.loads(Path(__file__).with_name("example.json").read_text(encoding="utf-8"))
            if args.example != "both":
                data.pop("tasks" if args.example == "messages" else "messages")
            payload = json.dumps(data, ensure_ascii=False).encode()
        elif args.file == "-":
            payload = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with Path(args.file).open("rb") as file:
                payload = file.read(LIMIT + 1)
        print(json.dumps(deliver(args, payload), ensure_ascii=False))
    except DeliveryError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (ValueError, OSError, KeyError):
        print("无法读取待交付的文件，请核对路径和格式。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
