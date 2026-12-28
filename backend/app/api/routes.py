from __future__ import annotations

from dataclasses import replace
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from app.api.accounts import authenticated, check_model_access, personal_store
from app.core.audit import audit
from app.core.errors import AppError
from app.schemas.api import (
    ActionDismissRequest,
    AnalyzeRequest,
    ContinueRequest,
    ConversationRequest,
    DecisionRequest,
    EffortRequest,
    ExportRequest,
    ItemCloseRequest,
    PracticeRequest,
    RegroupRequest,
    RelationshipRequest,
    SplitDecisionRequest,
    UndoMergeRequest,
    UnlinkReminderRequest,
)
from app.services import actions as actions_service
from app.services import (
    analysis,
    csv_io,
    decisions,
    exports,
)
from app.services import items as items_service
from app.services import metrics as metrics_service
from app.services import workspace as workspace_service
from app.services.conversation import (
    Journal,
    activity,
    decision_note,
    list_conversations,
)
from app.services.practice import open_practice
from app.services.workspace import build_preview, check_revision

public = APIRouter(prefix="/api")
router = APIRouter(prefix="/api", dependencies=[Depends(authenticated)])


def _settings(request: Request):
    settings = request.app.state.settings
    actor = getattr(request.state, "actor", None)
    return replace(settings, data_dir=personal_store(request).data_dir) if actor and not actor.admin else settings


def _store(request: Request):
    return personal_store(request)


def _model_client(request: Request):
    return request.app.state.model_client


@public.get("/health")
def health(request: Request) -> dict:
    settings = _settings(request)
    try:
        host = urlsplit(settings.base_url).hostname
    except ValueError:
        host = None
    target = ("AIHubMix" if host == "aihubmix.com" else
              "本机模型" if host in ("127.0.0.1", "::1", "localhost") else "自定义模型服务")
    return {
        "status": "ok",
        "model_target": target,
        "model": settings.model,
        "prompt_version": settings.prompt_version,
        "api_key_configured": settings.api_key_configured,
    }


async def _read_upload(file: UploadFile, settings) -> tuple[str, bytes]:
    filename = csv_io.validate_filename(file.filename)
    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        limit_mb = settings.max_upload_bytes // (1024 * 1024)
        raise AppError("FILE_TOO_LARGE", f"文件「{filename}」超过大小上限（{limit_mb} MB）。", 413)
    return filename, raw


@router.post("/import")
async def import_files(
    request: Request,
    task_table: Annotated[UploadFile | None, File()] = None,
    chat: Annotated[UploadFile | None, File()] = None,
    workspace_id: Annotated[str | None, Form()] = None,
    revision: Annotated[int | None, Form()] = None,
) -> dict:
    settings = _settings(request)
    store = _store(request)

    if task_table is None and chat is None:
        raise AppError("MISSING_FILE", "请至少选择一个文件：任务表 CSV 或聊天记录 CSV。")

    if workspace_id:
        if task_table is not None:
            raise AppError(
                "TASK_TABLE_ALREADY_LOADED",
                "这个工作区已经载入任务表；要换一份任务表，请新开一个工作区重新导入任务表。",
                409,
            )
        if chat is None:
            raise AppError("MISSING_FILE", "请选择要载入的聊天记录 CSV。")
        filename, raw = await _read_upload(chat, settings)
        parsed_chat = csv_io.parse_chat_file(raw, filename, settings.max_upload_bytes)
        with store.writing(workspace_id) as workspace:
            if revision is not None:
                check_revision(workspace, revision)
            workspace_service.attach_chat(workspace, parsed_chat)
            store.save(workspace)
            audit(
                settings.data_dir,
                "import_chat",
                workspace_id=workspace["workspace_id"],
                revision=workspace["revision"],
                record_count=len(parsed_chat["records"]),
                duplicate_count=parsed_chat["duplicate_count"],
                raw_record_count=parsed_chat["raw_record_count"],
            )
            preview = build_preview(workspace)
            preview["notice"] = (
                f"已载入聊天文件「{parsed_chat['filename']}」，共 {len(parsed_chat['records'])} 条记录"
                f"（文件内重复 {parsed_chat['duplicate_count']} 条已合并）。"
            )
            return preview

    if task_table is None:
        raise AppError("TASK_TABLE_REQUIRED", "新建工作区需要先上传任务表 CSV；聊天记录可以稍后单独补上。")

    tf_filename, tf_raw = await _read_upload(task_table, settings)
    parsed_tasks = csv_io.parse_task_table(tf_raw, tf_filename, settings.max_upload_bytes)
    parsed_chat = None
    if chat is not None:
        c_filename, c_raw = await _read_upload(chat, settings)
        parsed_chat = csv_io.parse_chat_file(c_raw, c_filename, settings.max_upload_bytes)

    workspace = workspace_service.make_workspace(store, parsed_tasks, parsed_chat)
    store.save(workspace)
    audit(
        settings.data_dir,
        "import",
        workspace_id=workspace["workspace_id"],
        revision=workspace["revision"],
        task_count=len(parsed_tasks["tasks"]),
        has_history=parsed_tasks["has_history"],
        chat_records=len(parsed_chat["records"]) if parsed_chat else 0,
    )
    preview = build_preview(workspace)
    notice = f"已载入任务表「{parsed_tasks['filename']}」，共 {len(parsed_tasks['tasks'])} 项任务。"
    if parsed_chat:
        notice += (
            f" 已载入聊天「{parsed_chat['filename']}」，共 {len(parsed_chat['records'])} 条记录"
            f"（文件内重复 {parsed_chat['duplicate_count']} 条已合并）。"
        )
    else:
        notice += " 尚未上传聊天记录，请继续上传本批聊天 CSV。"
    preview["notice"] = notice
    return preview


@router.get("/workspaces/{workspace_id}")
def get_workspace(workspace_id: str, request: Request) -> dict:
    store = _store(request)
    preview = build_preview(store.load(workspace_id))
    busy = store.write_in_progress(workspace_id)
    preview["write_in_progress"] = busy
    return preview


@router.get("/conversations")
def conversations(request: Request) -> dict:
    return list_conversations(_store(request))


@router.get("/conversations/{workspace_id}/{batch_seq}")
def conversation(workspace_id: str, batch_seq: int, request: Request) -> dict:
    return Journal(_store(request), workspace_id, batch_seq).view()


@router.post("/conversations/question")
def ask(req: ConversationRequest, request: Request) -> dict:
    return Journal(_store(request), req.workspace_id, req.batch_seq).message(req)


@router.post("/conversations/example")
def practice(req: PracticeRequest, request: Request) -> dict:
    return open_practice(_store(request), _settings(request).max_upload_bytes, req.question)


@router.post("/analyze")
def analyze(req: AnalyzeRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        before_revision = workspace["revision"]
        journal = Journal.current(store, workspace)
        existing = bool(workspace["current"].get("analysis"))
        local_only = not request.state.actor.user.can_analyze or (
            bool(workspace.get("company_sources")) and not req.confirm_company_data
        )
        if not existing and not local_only:
            journal.start(req.question)
        try:
            outcome = analysis.run_analysis(
                workspace,
                settings,
                _model_client(request),
                req.prompt_version,
                req.confirm_corrections,
                req.correction_decisions,
                progress=None if existing or local_only else journal.mark,
                confirm_company_data=req.confirm_company_data,
                authorize_model=lambda: check_model_access(request),
            )
            if local_only and not existing:
                journal.start(req.question)
        except AppError as exc:
            if local_only:
                raise
            # 失败也留记录：run_analysis 会把模型调用次数/耗时/失败原因追加到 metrics，
            # 这里保存指标但不改变工作区修订号和业务数据。
            try:
                store.save(workspace)
                if not existing:
                    journal.mark("failed")
            except AppError:
                pass
            audit(
                settings.data_dir,
                "analyze_failed",
                workspace_id=workspace["workspace_id"],
                revision=before_revision,
                error_code=exc.code,
            )
            raise
        if outcome.get("workspace_changed"):
            journal.finish(workspace)
            meta = workspace["current"].get("analysis") or {}
            audit(
                settings.data_dir,
                "analyze",
                workspace_id=workspace["workspace_id"],
                revision=workspace["revision"],
                skipped=outcome.get("skipped", False),
                skip_reason=outcome.get("skip_reason"),
                calls=meta.get("calls"),
                retries=meta.get("retries"),
                duration_ms=meta.get("duration_ms"),
                new_record_count=outcome.get("new_record_count"),
                auto_items=(outcome.get("proposals") or {}).get("auto_items", 0),
                error_code=None,
            )
        proposals = outcome.get("proposals") or {}
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "skipped": bool(outcome.get("skipped")),
            "skip_reason": outcome.get("skip_reason"),
            "new_record_count": outcome.get("new_record_count", 0),
            "duplicate_count": outcome.get("duplicate_count", 0),
            "analysis": workspace["current"].get("analysis"),
            "decisions_added": [d.get("id") for d in proposals.get("decisions", [])],
            "risks_added": [r.get("id") for r in proposals.get("risks", [])],
            "items_added": [i.get("id") for i in proposals.get("items", [])],
            "actions_added": [a.get("id") for a in proposals.get("actions", [])],
            "action_suggestions_added": [s.get("id") for s in proposals.get("action_suggestions", [])],
            "unchanged_added": len(proposals.get("unchanged", [])),
            "preview": build_preview(workspace),
        }


@router.post("/decisions")
def decide(req: DecisionRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        decision, decision_meta = decisions.apply_decision(workspace, req)
        decision_note(workspace, decision, req.action)
        store.save(workspace)
        audit(
            settings.data_dir,
            "decision",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            decision_id=decision.get("id"),
            action=req.action,
            task_id=decision.get("task_id"),
        )
        response = {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "decision": decision,
            "preview": build_preview(workspace),
        }
        for key in ("merged_into", "merged_from", "merge_id", "resolved_reminder_ids", "restored_reminders"):
            if key in decision_meta:
                response[key] = decision_meta[key]
        return response


@router.post("/decisions/regroup")
def regroup_decisions(req: RegroupRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        created, meta = decisions.regroup_decisions(workspace, req)
        activity(workspace, f"重新分组为 {len(created)} 条建议")
        store.save(workspace)
        audit(
            settings.data_dir,
            "regroup_decisions",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            task_id=created[0].get("task_id") if created else None,
            replaced_decision_ids=meta.get("replaced_decision_ids"),
            decision_ids=meta.get("decision_ids"),
            group_count=len(req.groups),
            has_reason=bool((req.reason or "").strip()),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "replaced_decision_ids": meta["replaced_decision_ids"],
            "decision_ids": meta["decision_ids"],
            "preview": build_preview(workspace),
        }


@router.post("/decisions/relationship")
def set_decision_relationship(req: RelationshipRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        before_related = None
        current = workspace.get("current", {}).get("decisions", [])
        for dec in current:
            if dec.get("id") == req.decision_id:
                before_related = dec.get("related_decision_id")
                break
        decision = decisions.relationship(workspace, req)
        activity(workspace, "已调整提醒关联 · " + decision["summary"], decision)
        store.save(workspace)
        audit(
            settings.data_dir,
            "decision_relationship",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            decision_id=decision.get("id"),
            task_id=decision.get("task_id"),
            from_related_decision_id=before_related,
            to_related_decision_id=req.related_decision_id,
            has_reason=bool((req.reason or "").strip()),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "decision": decision,
            "preview": build_preview(workspace),
        }


@router.post("/decisions/{decision_id}/split")
def split_decision(decision_id: str, req: SplitDecisionRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        created = decisions.split_decision(workspace, decision_id, req)
        activity(workspace, f"已拆分建议 {decision_id}")
        store.save(workspace)
        audit(
            settings.data_dir,
            "split_decision",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            decision_id=decision_id,
            split_into=[d.get("id") for d in created],
            group_count=len(req.groups),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "decisions": created,
            "preview": build_preview(workspace),
        }


@router.post("/decisions/{decision_id}/unlink-reminder")
def unlink_reminder(decision_id: str, req: UnlinkReminderRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        decision = decisions.unlink_reminder(workspace, decision_id, req)
        activity(workspace, "已解除提醒关联 · " + decision["summary"], decision)
        store.save(workspace)
        audit(
            settings.data_dir,
            "unlink_reminder",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            decision_id=decision_id,
            reminder_id=decision.get("unlinked_reminder_id"),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "decision": decision,
            "preview": build_preview(workspace),
        }


@router.post("/reminders/{reminder_id}/undo-merge")
def undo_merge(reminder_id: str, req: UndoMergeRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        reminder, restored = decisions.undo_merge(workspace, reminder_id, req)
        activity(workspace, "已撤销提醒合并 · " + reminder_id)
        store.save(workspace)
        audit(
            settings.data_dir,
            "undo_merge",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            reminder_id=reminder_id,
            restored_decision_id=restored.get("id"),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "reminder": reminder,
            "restored_decision": restored,
            "preview": build_preview(workspace),
        }


@router.post("/items/{item_id}/close")
def close_item(item_id: str, req: ItemCloseRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        item = items_service.close_item(workspace, item_id, req)
        activity(workspace, "已处理 · " + item["summary"], item)
        store.save(workspace)
        audit(
            settings.data_dir,
            "close_item",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            item_id=item_id,
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "item": item,
            "preview": build_preview(workspace),
        }


@router.post("/actions/{action_id}/close")
def close_action(action_id: str, req: ItemCloseRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        action = actions_service.close_action(workspace, action_id, req)
        activity(workspace, "已完成跟进 · " + action["summary"], action)
        store.save(workspace)
        audit(
            settings.data_dir,
            "close_action",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            action_id=action_id,
            task_id=action.get("task_id"),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "action": actions_service.action_public(action),
            "preview": build_preview(workspace),
        }


@router.post("/actions/{action_id}/dismiss-suggestion")
def dismiss_action_suggestion(action_id: str, req: ActionDismissRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        result = actions_service.dismiss_action_suggestion(workspace, action_id, req)
        activity(workspace, "保留跟进 · " + action_id)
        store.save(workspace)
        audit(
            settings.data_dir,
            "dismiss_action_suggestion",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            action_id=action_id,
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            **result,
            "preview": build_preview(workspace),
        }


@router.post("/metrics/effort")
def save_effort(req: EffortRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        record = metrics_service.record_effort(workspace, req)
        activity(workspace, "已记录本批人时对比")
        store.save(workspace)
        audit(
            settings.data_dir,
            "effort_recorded",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            batch_id=workspace["batch_id"],
            quality_passed=record.get("quality_passed"),
            manual_total=record.get("manual_total"),
            tool_total=record.get("tool_total"),
        )
        return {
            "workspace_id": workspace["workspace_id"],
            "batch_id": workspace["batch_id"],
            "revision": workspace["revision"],
            "effort": record,
            "preview": build_preview(workspace),
        }


@router.post("/export")
def export(req: ExportRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        outcome = exports.run_export(workspace)
        result = outcome["result"]
        if outcome.get("workspace_changed"):
            activity(workspace, "已生成交接任务表和变更说明")
            store.save(workspace)
            audit(
                settings.data_dir,
                "export",
                workspace_id=workspace["workspace_id"],
                revision=workspace["revision"],
                snapshot_revision=result.get("snapshot_revision"),
                task_count=(result.get("counts") or {}).get("task_count"),
                changed_fields=(result.get("counts") or {}).get("changed_fields"),
            )
        response = dict(result)
        response["preview"] = build_preview(workspace)
        return response


@router.post("/continue")
def continue_batch(req: ContinueRequest, request: Request) -> dict:
    settings = _settings(request)
    store = _store(request)
    with store.writing(req.workspace_id) as workspace:
        check_revision(workspace, req.revision)
        Journal.current(store, workspace).advance(workspace, exports.continue_workspace)
        audit(
            settings.data_dir,
            "continue",
            workspace_id=workspace["workspace_id"],
            revision=workspace["revision"],
            batch_id=workspace["batch_id"],
        )
        preview = build_preview(workspace)
        preview["continued"] = True
        preview["notice"] = (
            "已进入下一批：本批聊天已清空，历史决定、暂缓提醒与待办事项保留。"
            "请上传新的聊天 CSV 后点击「开始分析」。"
        )
        return preview
