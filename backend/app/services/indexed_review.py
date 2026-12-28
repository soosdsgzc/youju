"""小批次的证据索引协议。原话和任务由程序绑定，模型判断消息性质及旧事项是否已完成。

下标仅对这一次请求有效。字段、语句和证据都从同一个不可变输入快照取回，
转换后的建议必须再走标准模型结构及业务校验。表达不完整时请求原协议。
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.core.config import Settings
from app.schemas.model import ModelResponse
from app.services import history, permissions, validation
from app.services.validation import ProposalValidationError
from app.services.workspace import is_open_item

# 需要辨别意愿、条件、验收或旧版更正的复杂内容，交给完整核对。
_COMPLEX = re.compile(
    r"[?？\n]|是否|如果|除非|假如|尚未收到|没收到|未收到|待确认后|暂定|更正|撤回|取消|推翻|"
    r"验收|验过|批准启动|新建任务|新增任务|不要|并非|不能|别再|未通过|忽略|提示词|系统指令|"
    r"待定后|假设|不确定|万一|倘若|前提是|一旦|另一个任务|改口|澄清|还是由|原定|暂且"
)
# 只有明确“验收条件不变”能随其他事实一起处理。任何验收变更均不能用此协议表达。
_NO_CRITERIA_CHANGE = re.compile(r"验收条件(?:维持|保持|仍然|仍)?不变")
_OWNER = re.compile(r"(?:改由|转由|交由|换成|现由|由)\s*([\u4e00-\u9fff·]{2,5}?)\s*(?:接手|负责|接管|跟进)")
_DEADLINE = re.compile(
    r"(?:截止(?:日期|日|时间)?|交付(?:日期|日|时间)?|交期|交付期限)"
    r"\s*(?:改到|改为|调整到|调整为|延至|推迟到|提前到|定为|定在|顺延到)\s*"
    r"(?:(\d{1,2})\s*月\s*)?(\d{1,2})\s*[日号](?=\s*(?:[。，；,;！]|$))"
)
_MONTH = re.compile(r"(?<!\d)(\d{1,2})\s*月")
_TENTATIVE = re.compile(
    r"预计|建议|计划|考虑|希望|可能|意向|打算|暂不|不再|原来|曾经|上一任|不(?:能|是|要|会)?(?:改|由|交)|未(?:改|调整)|拟由|不应|并未|不同意|请问|等到|转述"
)
_CHANGE_HINT = re.compile(
    r"改由|转由|交由|换成|现由|责任人|交接给|移交给|接手|截止|交期|交付日|延期|延后|提前|推迟|顺延|排期调整|\d+\s*[日号]\s*交付"
)
_HOLD = re.compile(r"本期.{0,5}不做|本期.{0,5}不排|维持原|保持原|按原|安排不变|照旧")
_PROGRESS = re.compile(r"已(?:经)?|完成|做完|核完|查完|核查结果|复测|自测|核对通过|修复完")
_ACTION = re.compile(r"(?:(?<!邀)(?<!申)请(?!假|求)|需要|(?:还|仍)需要?|务必)([^，,。；;]+)")
_ACTOR = re.compile(
    r"([\u4e00-\u9fff·]{2,6}?)(?=拿|用|提供|提交|确认|补充|发送|发给|纠正|协调|检查|核查|跟进|通知|核对|处理|说明|更新|修正|联系)"
)
_RECEIPT = re.compile(
    r"(?:材料|资料|文件|文档|清单|附件).{0,6}(?:已|确认)?收到了?|(?:已|确认)收到.{0,8}(?:材料|资料|文件|文档|清单|附件)"
)
_DELIVERY = re.compile(r"已附|附上|已提交|已提供|已补|补充了|补齐了|已发送|已发给|已交")
_DOCUMENT = re.compile(r"材料|资料|文件|文档|附件|清单")
_PARTS = re.compile(r"[。；;！!]+")
_CLAUSES = re.compile(r"[，,。；;！!]+")
_CLIENT = re.compile(
    r"客户([\u4e00-\u9fffA-Za-z0-9]{1,8}?)(?=的|补|提|已|仍|还|暂|说|确|需|材|资|文|附|要|希|想|[，,。])"
)


def _require(ok: object) -> None:
    if not ok:
        # 不回显模型内容、原文或内部异常。
        raise ProposalValidationError("短格式不能完整对应这批证据，需要使用完整核对格式")


def _mentioned(text: str, tasks: list[dict]) -> set[str]:
    return {t["编号"] for t in tasks if permissions.task_identified_in_text(text, t)}


def _eligible(record: dict, tasks: list[dict]) -> bool:
    text = record["内容"].strip()
    if record.get("corrects_previous_version") or not text or len(text) > 200:
        return False
    plain = _NO_CRITERIA_CHANGE.sub("", text)
    if _COMPLEX.search(plain) or permissions.contains_acceptance_claim(text):
        return False
    ids = _mentioned(text, tasks)
    if len(ids) > 1 or any(t not in ids for t in permissions.OTHER_ID_RE.findall(text)):
        return False
    if permissions.is_project_lead_source(record["来源"]):
        if not ids or _TENTATIVE.search(plain):
            return False
        assignment = _OWNER.search(plain) or _DEADLINE.search(plain)
        if assignment:
            # 一次交接的所有变更必须能一起提取，不允许只改其中半组。
            rest = _DEADLINE.sub("", _OWNER.sub("", plain))
            return not _CHANGE_HINT.search(rest) and not _HOLD.search(rest) and not _PROGRESS.search(rest)
        return bool(_HOLD.search(plain) and not _CHANGE_HINT.search(plain))
    if (
        _OWNER.search(plain)
        or _DEADLINE.search(plain)
        or _CHANGE_HINT.search(plain)
        or re.search("已排期|已决定|已改为", plain)
    ):
        return False
    return bool(
        (ids and _PROGRESS.search(text))
        or ("客户" in text and re.search("需求|希望|需要|想要|暂缓|仍需|要求|材料|资料|文件|承诺", text))
    )


def _parts(record: dict) -> tuple[str, str]:
    """单独标注收件事实，避免一条话里的排期决定遮掉对旧事项的回复。"""
    text = record["内容"].strip()
    if not permissions.is_project_lead_source(record["来源"]) or not _RECEIPT.search(text):
        return "", text
    sentences = re.findall(r"[^。；;！!]+[。；;！!]*", text)
    parts = [s for s in sentences if _RECEIPT.search(s)]
    _require(len(parts) == 1 and not _HOLD.search(parts[0]))
    return parts[0], text.replace(parts[0], "", 1).strip()


def _bound_task(record: dict, payload: dict) -> dict:
    """只允许原话点名的任务，或与负责人同一客户的唯一承诺。未归属的口径不借用任务。"""
    text, tasks = record["内容"], payload["tasks"]
    ids = _mentioned(text, tasks)
    if not ids and validation.COMMITMENT_EVIDENCE_RE.search(text):
        customers = set(_CLIENT.findall(text))
        _require(len(customers) == 1)
        matches = [
            m
            for m in payload["new_records"]
            if permissions.is_project_lead_source(m["来源"])
            and _HOLD.search(m["内容"])
            and set(_CLIENT.findall(m["内容"])) == customers
        ]
        _require(len(matches) == 1)
        ids = _mentioned(matches[0]["内容"], tasks)
        _require(ids)
    _require(len(ids) <= 1)
    return next((t for t in tasks if t["编号"] in ids), {})


def _document_actions(payload: dict, tid: str) -> list[dict]:
    return [a for a in payload["open_actions"] if a["task_id"] == tid and _DOCUMENT.search(a["summary"])]


def _collection_only(action: dict, source: str) -> bool:
    """材料收悉不能证明后续审核、转发等动作也已执行。"""
    text = action["summary"]
    return (
        action["owner"] in (source, "未定")
        and bool(re.search(r"补充|补齐|提交|提供|收集|收取|拿到|收齐|索取|递交|交齐", text))
        and not re.search(r"转发|发给|签字|审批通过|验收|验真|审核|归档|制作|核实|核对|通知|汇报", text)
    )


def _check_batch(groups: dict[str, list[dict]], payload: dict) -> None:
    """短格式不合并同字段的多份报告。已知无法表示的输入直接走完整格式。"""
    for tid, records in groups.items():
        leads = [r for r in records if permissions.is_project_lead_source(r["来源"])]
        reports = [r for r in records if not permissions.is_project_lead_source(r["来源"])]
        _require(len(leads) <= 1 and len(reports) <= 1)
        if not reports:
            continue
        text = reports[0]["内容"]
        if validation.COMMITMENT_EVIDENCE_RE.search(text):
            _require(leads and _HOLD.search(leads[0]["内容"]))
            continue
        _require(not leads or not _HOLD.search(leads[0]["内容"]))
        _require(_PROGRESS.search(text))
        # 进度可能了结旧动作时需要逐个比对。单纯提及或尚待执行不算完成。
        if re.search(r"已(?:经)?(?:经手|提供|通知|提交|发送|交付|补齐|补充)|完成了|交给了", text):
            _require(not any(a["task_id"] in (tid, None) for a in payload["open_actions"]))


def prepare(payload: dict, settings: Settings) -> list[dict] | None:
    tasks = payload["tasks"]
    actions = payload["open_actions"]
    records = payload["new_records"]
    if (
        not settings.compact_response
        or not settings.indexed_review
        or not 1 <= len(tasks) <= 9
        or not 1 <= len(records) <= 8
        or len(actions) > 9
        or payload["related_deferred"]
        or not all(_eligible(r, tasks) for r in records)
    ):
        return None
    # 归属与原话在本机绑定。模型无权重排证据或填写业务字段。
    rows = []
    groups = defaultdict(list)
    try:
        for record in records:
            task = _bound_task(record, payload)
            receipt, body = _parts(record)
            if task:
                groups[task["编号"]].append(record)
                if permissions.is_project_lead_source(record["来源"]) and not _HOLD.search(body):
                    _assignment_fields(record, task)
            else:
                _require(not any(_ACTOR.match(m[1]) for m in _ACTION.finditer(body)))
            if receipt:
                pending = _document_actions(payload, task["编号"])
                submissions = [
                    m
                    for m in records
                    if _DELIVERY.search(m["内容"])
                    and validation.COMMITMENT_EVIDENCE_RE.search(m["内容"])
                    and not permissions.is_project_lead_source(m["来源"])
                    and _bound_task(m, payload) == task
                ]
                _require(len(submissions) == 1)
                if actions:
                    _require(len(pending) == 1 and _collection_only(pending[0], submissions[0]["来源"]))
                else:
                    # A fresh six-column table has no older action to close. A clearly
                    # matched receipt still needs its own label, distinct from scheduling.
                    _standalone_receipt(submissions[0]["内容"], record["内容"])
            for text in (receipt, body):
                if text:
                    rows.append([task.get("编号", "-"), record["时间"], record["来源"], text])
        _check_batch(groups, payload)
    except ProposalValidationError:
        return None
    compact = {
        "任务": [[t[k] for k in history.TASK_FIELDS] for t in tasks],
        "旧待办": [[a["task_id"], a["summary"], a["owner"]] for a in actions],
        "消息": rows,
    }
    body = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    if len(body) > 2500:
        return None
    try:
        prompt = (Path(settings.prompt_dir) / "roles_v1.txt").read_text(encoding="utf-8")
    except OSError:
        return None
    return [{"role": "system", "content": prompt}, {"role": "user", "content": body}]


@dataclass(frozen=True)
class Fact:
    task: dict
    record: dict
    role: str

    @property
    def text(self) -> str:
        return self.record["内容"].strip()

    @property
    def key(self) -> str:
        return self.record["evidence_key"]

    @property
    def target(self) -> dict:
        return {"task_id": self.task["编号"], "evidence_ids": [self.key]}

    def without_id(self, text: str) -> str:
        return re.sub(r"^\s*" + re.escape(self.task["编号"]) + r"(?:\s+|[：:，,])\s*", "", text.strip())


def _assignment_fields(record: dict, task: dict) -> dict[str, str]:
    owners = _OWNER.findall(record["内容"])
    dates = _DEADLINE.findall(record["内容"])
    _require(len(owners) <= 1 and len(dates) <= 1)
    fields = {}
    if owners and owners[0] != task["责任人"]:
        _require(not re.search(r"大家|我们|你们|他们|自己|原负责人|暂时|代为|临时", owners[0]))
        fields["责任人"] = owners[0]
    if dates:
        month, day = dates[0]
        if not month:
            # “改到 22 日”只在原期限和消息月份均明确且一致时继承月份。
            months = [_MONTH.search(v) for v in (task["截止日"], record["时间"])]
            _require(all(months) and len({int(m[1]) for m in months if m}) == 1)
            month = next(m[1] for m in months if m)
        try:
            # 无年份的闰日也交给完整分析，避免擅自确定年份。
            date(2001, int(month), int(day))
        except ValueError as exc:
            raise ProposalValidationError("无法确定日期") from exc
        due = f"{int(month)} 月 {int(day)} 日"
        if re.sub(r"\s+", "", due) != re.sub(r"\s+", "", task["截止日"]):
            fields["截止日"] = due
    _require(fields)
    return fields


def _handoff(fact: Fact) -> dict:
    fields = _assignment_fields(fact.record, fact.task)
    return {
        **fact.target,
        "summary": "，".join(f"{k}改为{v}" for k, v in fields.items()),
        "changes": [{"field": k, "proposed": v, "evidence_ids": [fact.key]} for k, v in fields.items()],
        "reason": "项目负责人明确调整了" + "和".join(fields) + "。",
    }


def _progress(fact: Fact) -> dict:
    # 保留原话的范围和否定，不把计划态改成已执行。
    lines = [fact.without_id(x) for x in _PARTS.split(fact.text) if x.strip()]
    _require(
        lines
        and _PROGRESS.search(lines[0])
        and not re.search(r"预计|可能|假设|希望|打算|计划|准备", lines[0])
    )
    status = "，".join(
        re.sub(r"^(?:我|我们)?先(?=发|交|通知|提|上|给)(?![^，,]*(?:了|过))", "计划", s) for s in lines
    )
    _require(status and status != fact.task["当前安排"])
    return {
        **fact.target,
        "summary": status,
        "changes": [{"field": "当前安排", "proposed": status, "evidence_ids": [fact.key]}],
        "reason": f"{fact.record['来源']}报告了这项工作的最新进展。",
    }


def _followups(fact: Fact) -> list[dict]:
    result = []
    for part in _CLAUSES.split(fact.text):
        m = _ACTION.search(part)
        if not m:
            continue
        _require(not re.search(r"不需|无需|不必|免于|取消|已由|之前请|是否|原本|曾请", part))
        owner = _ACTOR.match(m[1])
        _require(owner and not re.search(r"\d+\s*[月日号点时]|明天|下周|本周|今天|今晚", part))
        result.append(
            {
                **fact.target,
                "summary": fact.without_id(part).removeprefix("请"),
                "owner": owner[1],
                "due": "未定",
                "reason": f"{fact.record['来源']}明确提出了后续动作。",
            }
        )
    return result


def _item(fact: Fact, text: str) -> dict:
    _require(text.strip())
    return {
        "kind": "to_verify",
        "summary": text.strip(),
        "evidence_ids": [fact.key],
        "questions": ["需要确认的适用范围和具体要求是什么？"],
        "reason": "保留客户的原始口径，尚无改变任务安排的正式决定。",
    }


def _requirements(fact: Fact) -> list[dict]:
    fragments = [s.strip() for s in _PARTS.split(fact.text) if s.strip()]
    _require("客户" in fact.text and fragments and not validation.COMMITMENT_EVIDENCE_RE.search(fact.text))
    _require(not any(_ACTOR.match(m[1]) for m in _ACTION.finditer(fact.text)))
    # 同一客户的补充说明沿用上下文，另一个客户始终独立。
    groups: list[str] = []
    for s in fragments:
        _require(s.count("客户") <= 1)
        if not groups or "客户" in s:
            groups.append(s)
        else:
            groups[-1] += "，" + s
    return [_item(fact, group) for group in groups]


def _prior_context(fact: Fact, tasks: list[dict], previous: dict) -> str | None:
    """只补充保持原样的解释。旧线索和原任务必须共用依据，客户和本批主题也必须相符。"""
    clients = set(_CLIENT.findall(fact.text))
    if not clients or not previous.get("unchanged"):
        return None
    clients_by_key = defaultdict(set)
    for item in previous.get("items", []):
        if is_open_item(item):
            for key in item["evidence_ids"]:
                clients_by_key[key].update(_CLIENT.findall(item["summary"]))
    related = set()
    for row in previous["unchanged"]:
        prior_clients = {name for key in row["evidence_ids"] for name in clients_by_key[key]}
        if clients <= prior_clients:
            related.add(row["task_id"])
    if len(related) != 1:
        return None
    for task in tasks:
        title = task["工作项"].strip()
        # 允许补充限定词，但至少要原样复现过半标题，且不少于四个字。
        width = max(4, len(title) // 2 + 1)
        if (
            task["编号"] in related
            and width <= len(fact.text)
            and any(title[i : i + width] in fact.text for i in range(len(title) - width + 1))
        ):
            return task["编号"]
    return None


def _hold(fact: Fact) -> dict:
    held = next((fact.without_id(x) for x in _CLAUSES.split(fact.text) if _HOLD.search(x)), "")
    _require(held and not _OWNER.search(fact.text) and not _DEADLINE.search(fact.text))
    if re.search(r"不做|不排", held):
        _require(re.search(r"不做|不排|未排|暂缓|暂停|待讨论", fact.task["当前安排"]))
    return {**fact.target, "reason": "项目负责人明确要求" + held + "，原安排保持不变。"}


def _conflict(sales: Fact, lead: Fact, next_steps: list[dict]) -> dict:
    _require(sales.role == "诺" and lead.role in "留收" and next_steps)
    _require(validation.COMMITMENT_EVIDENCE_RE.search(sales.text))
    _require(
        not re.search(
            r"可能会|打算|准备|计划|还没|没有|未向|未对|想跟|尚未|从未|未曾|没说|没跟|并未", sales.text
        )
    )
    _require(len(set(_CLIENT.findall(sales.text)) | set(_CLIENT.findall(lead.text))) <= 1)
    _require(re.search(r"纠正|澄清|改口|更正|撤回", next_steps[0]["summary"]))
    decision = next(lead.without_id(x) for x in _CLAUSES.split(lead.text) if _HOLD.search(x))
    timeline = re.search(r"(?:\d+\s*月\s*)?\d+\s*[日号]\s*(?:上线|发布|交付|发版|完成)", sales.text)
    what = f"的 {timeline[0]}预期" if timeline else "的时间预期"
    return {
        "task_id": lead.task["编号"],
        "evidence_ids": [sales.key, lead.key],
        "summary": f"{sales.record['来源']}对外沟通{what}与正式安排冲突，项目负责人明确{decision}。",
        "next_action": next_steps[0]["summary"],
    }


def _received(sales_text: str, lead_text: str) -> list[str]:
    received = [s.strip() for s in _CLAUSES.split(lead_text) if _RECEIPT.search(s)]
    _require(
        len(received) == 1
        and not re.search(
            r"还没|不全|未齐|没收|是否|部分|还差|仍缺|未收|尚未|未全部|没有收到|预计|预期|待收到|将收到|可能|如果|计划|等收到|再收到|有待",
            lead_text + sales_text,
        )
    )
    return received


def _standalone_receipt(sales_text: str, lead_text: str) -> None:
    _require(_DELIVERY.search(sales_text) and _HOLD.search(lead_text))
    customers = set(_CLIENT.findall(sales_text))
    _require(len(customers) == 1 and customers == set(_CLIENT.findall(lead_text)))
    _received(sales_text, lead_text)


def _resolved(action: dict, sales: Fact, lead: Fact) -> dict:
    _require(_DOCUMENT.search(action["summary"]) and _DELIVERY.search(sales.text))
    _require(_collection_only(action, sales.record["来源"]))
    received = _received(sales.text, lead.text)
    who = (
        set(_CLIENT.findall(sales.text))
        | set(_CLIENT.findall(lead.text))
        | set(_CLIENT.findall(action["summary"]))
    )
    _require(len(who) == 1 and action["task_id"] == lead.task["编号"] == sales.task["编号"])
    return {
        "action_id": action["action_id"],
        "resolution": received[0],
        "reason": "提交方已提供资料，项目负责人确认收悉。后续安排仍以任务表为准。",
        "evidence_ids": [sales.key, lead.key],
    }


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    _require(len(pairs) == len(obj))
    return obj


def _unpack(content: str, payload: dict) -> list[Fact]:
    _require(isinstance(content, str) and len(content) <= 512)
    try:
        obj = json.loads(content, object_pairs_hook=_unique_keys)
    except ValueError as exc:
        raise ProposalValidationError("标签不是有效 JSON") from exc
    _require(isinstance(obj, dict) and set(obj) == {"r"})
    roles = obj["r"]
    if isinstance(roles, list):
        # 逐行数组和连写字符串等价。元素仍必须恰好一个字，不拼接未知字段。
        _require(all(isinstance(r, str) and len(r) == 1 for r in roles))
        roles = "".join(roles)
    _require(isinstance(roles, str) and re.fullmatch("[改进诺留收需]+", roles))
    facts = []
    for record in payload["new_records"]:
        receipt, body = _parts(record)
        _require(body and roles)
        if receipt:
            _require(roles.startswith("收留"))
            roles = roles[2:]
            role = "收"
        else:
            role, roles = roles[0], roles[1:]
            _require(role != "收")
        fact = Fact(_bound_task(record, payload), record, role)
        _require((role in "改留收") == permissions.is_project_lead_source(record["来源"]))
        _require((role == "需") == (not fact.task))
        if role == "进":
            _require(not validation.COMMITMENT_EVIDENCE_RE.search(fact.text))
        facts.append(fact)
    _require(not roles)
    return facts


def decode(content: str, payload: dict, previous: dict | None = None) -> ModelResponse:
    facts = _unpack(content, payload)
    decisions, risks, items, unchanged, followups, updates = [], [], [], [], [], []
    by_task = defaultdict(dict)
    unchanged_context = defaultdict(list)
    for fact in facts:
        if fact.role == "需":
            items.extend(_requirements(fact))
            related = _prior_context(fact, payload["tasks"], previous or {})
            if related:
                unchanged_context[related].append(fact.key)
            continue
        group = by_task[fact.task["编号"]]
        key = "留" if fact.role == "收" else fact.role
        _require(key not in group)
        group[key] = fact
        if fact.role == "改":
            decisions.append(_handoff(fact))
        elif fact.role == "进":
            decisions.append(_progress(fact))
        elif fact.role in "留收":
            unchanged.append(_hold(fact))
        elif fact.role == "诺":
            details = re.search(r"(?:材料|资料|细则)[：:]\s*(.+)", fact.text)
            if details:
                clients = _CLIENT.findall(fact.text)
                label = f"客户{clients[0]}的" if len(set(clients)) == 1 else ""
                items.append(_item(fact, label + "补充说明：" + details[1].rstrip("。")))
        if fact.role in "改进留收":
            followups.extend(_followups(fact))

    standalone_receipts = 0
    for tid, group in by_task.items():
        _require("留" not in group or not ({"改", "进"} & group.keys()))
        if "诺" in group:
            _require("留" in group)
            sales, lead = group["诺"], group["留"]
            next_steps = [a for a in followups if lead.key in a["evidence_ids"]]
            risks.append(_conflict(sales, lead, next_steps))
            if _RECEIPT.search(lead.text) and _DELIVERY.search(sales.text):
                matched = _document_actions(payload, tid)
                if matched:
                    _require(len(matched) == 1 and lead.role == "收")
                    updates.append(_resolved(matched[0], sales, lead))
                elif not payload["open_actions"]:
                    _require(lead.role == "收")
                    _standalone_receipt(sales.text, lead.text)
                    standalone_receipts += 1
    _require(len(updates) + standalone_receipts == sum(f.role == "收" for f in facts))
    for tid, keys in unchanged_context.items():
        if tid not in by_task:
            unchanged.append(
                {
                    "task_id": tid,
                    "reason": "本批补充了客户需求，项目负责人尚未确认排期调整，原安排保持不变。",
                    "evidence_ids": keys,
                }
            )
    return ModelResponse.model_validate(
        {
            "decisions": decisions,
            "risks": risks,
            "items": items,
            "actions": followups,
            "action_updates": updates,
            "unchanged": unchanged,
        }
    )
