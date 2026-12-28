"""Optional stdio adapter. One fixed source, no paths, network targets or credentials in tool input."""

from __future__ import annotations

import argparse
import json

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict

from send import DeliveryError, configure, deliver


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    id: str
    title: str
    owner: str
    status: str
    due: str
    acceptance: str


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    id: str
    time: str
    source: str
    content: str


def serve(args):
    server = FastMCP("有据 · 企业资料", log_level="ERROR")

    @server.tool(
        title="交给本机有据核对台",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def youju_submit_batch(
        batch_id: str, project: str, tasks: list[Task] | None = None, messages: list[Message] | None = None
    ) -> dict:
        """仅在用户授权后，投递一批任务或沟通记录至本机收件列表。无需密钥参数。
        同一批次号只能重发相同内容。保留原始发言来源和编号，不推断缺失的日期和负责人。
        仅返回数量与回执。不会分析、读取工作区、回写或通知他人。
        """
        try:
            payload = {
                "batch_id": batch_id,
                "project": project,
                "tasks": [t.model_dump() for t in tasks or []],
                "messages": [m.model_dump() for m in messages or []],
            }
            return deliver(args, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        except DeliveryError as exc:
            raise ToolError(str(exc)) from None

    server.run(transport="stdio")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="有据企业资料 · 本机 stdio 接入")
    configure(parser)
    serve(parser.parse_args())
