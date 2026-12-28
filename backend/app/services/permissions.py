from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from app.services.history import CHANGEABLE_FIELDS

# ---------------------------------------------------------------------------
# 正式验收的语义判定
#
# 原则（改进清单 01）：
# - 只有“项目负责人明确断言已经验收”的原话，才能支撑写入「已验收」类结论。
# - 疑问、计划、附条件表态、否定、自测/客服核查结果都不能作为验收依据。
# - “尚未验收通过”“待验收”等否定/未完成表述不是验收结论，可以作为进展保存。
# - 同一任务的验收原话必须能在内容里定位到该任务（编号或工作项）。
# ---------------------------------------------------------------------------

POSITIVE_ACCEPTANCE_RE = re.compile(
    r"已验收|验收通过|通过验收|验收合格|验收完成|完成验收|验收完毕|"
    r"确认验收(?!条件|标准|口径|规则|时间|范围|要求|[未不])|验收条件(?:已|均|全部)?(?:通过|合格)"
)
NEGATION_RE = re.compile(
    r"未通过|不通过|没通过|未验收|尚未验收|还未验收|还没验收|没有验收|"
    r"不能验收|无法验收|不同意|拒绝验收|暂不验收|暂未验收|不予验收|"
    r"未合格|不合格|尚未合格|未完成验收|验收未通过|验收不合格"
)
GENERIC_NEGATION_RE = re.compile(r"(?:尚未|还未|还没|未|没有|没|不|非|无|勿)")
QUESTION_RE = re.compile(r"是否|能否|能不能|可不可以|吗|？|\?|有没有|是不是|何时|什么时候|对吧")
PLAN_CONDITIONAL_RE = re.compile(
    r"等|待|如果|若|假如|一旦|只要|除非|准备|计划|打算|预计|预期|争取|希望|有望|拟|将要|将会|需要|须|要求|申请|"
    r"请.{0,16}确认验收|请验收|可否|能否|尚需|能通过验收|可通过验收|"
    r"之后|以后|才能|才可|方可|后再|"
    r"验收(?:通过|合格|完成)?前|"
    r"(?:验收通过|通过验收|验收合格|验收完成|确认验收|同意验收|可以验收)后(?:再|将|会|才|通知|处理|发布|上线|跟进|更新|修改)?"
)
SENTENCE_RE = re.compile(r"[^。；;！!？?\n]+[？?]*")
CONDITION_RE = re.compile(r"如果|假如|倘若|只要|一旦|除非|若|等到|待.+后|前提是")
OTHER_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z]+[-_]\d+(?:[-_][A-Za-z0-9]+)*(?![A-Za-z0-9_-])")
TAG_QUESTION_RE = re.compile(r"[,，]\s*(?:对吗|对吧|是吗|是吧|是不是|没错吧|对不对|没错吗)\s*[?？]*$")


def _clauses(text: str, task: dict | None = None, tasks: Sequence[dict] = ()) -> Iterator[str]:
    """保留问句/条件的作用范围，逗号后可沿用主语，句号或新任务切换主语。"""
    for sentence in SENTENCE_RE.findall(str(text or "")):
        if QUESTION_RE.search(sentence) or CONDITION_RE.search(sentence):
            continue
        applies = task is None
        for part in re.split(r"[，,]+", sentence):
            clause = part.strip()
            if not clause:
                continue
            if task:
                mentions_target = task_identified_in_text(clause, task)
                mentions_other = any(
                    t.get("编号") != task.get("编号") and task_identified_in_text(clause, t) for t in tasks
                ) or any(mid != task.get("编号") for mid in OTHER_ID_RE.findall(clause))
                if mentions_target or mentions_other:
                    applies = mentions_target and not mentions_other
            if applies:
                yield clause


def _clause_is_positive_acceptance(clause: str) -> bool:
    if not clause or not POSITIVE_ACCEPTANCE_RE.search(clause):
        return False
    # 疑问
    if QUESTION_RE.search(clause):
        return False
    # 明确否定
    if NEGATION_RE.search(clause):
        return False
    # 否定词出现在验收断言之前或在断言附近（“未验收通过”“没有通过验收”“不确认验收”）
    match = POSITIVE_ACCEPTANCE_RE.search(clause)
    assert match is not None
    prefix = clause[: match.start()]
    if GENERIC_NEGATION_RE.search(prefix):
        return False
    # 计划/条件/要求（“等验收通过后再…”“如果验收通过…”“需要验收通过…”）
    # 注意“我确认验收通过”不应被误判：PLAN_CONDITIONAL_RE 不含“确认/核实”
    return not PLAN_CONDITIONAL_RE.search(clause)


def contains_acceptance_claim(text: str) -> bool:
    """判断一段文字是否在断言“已经验收/验收通过/验收合格”等结论。"""
    # 写入前检查比证据准入更保守。「已验收，下一步怎么办？」首句仍然是结论。
    # 反问整个结论、以条件开头的句子不算肯定断言。
    for sentence in SENTENCE_RE.findall(str(text or "")):
        if TAG_QUESTION_RE.search(sentence):
            continue
        for clause in re.split(r"[，,]+", sentence):
            if CONDITION_RE.search(clause) or QUESTION_RE.search(clause):
                break
            if _clause_is_positive_acceptance(clause):
                return True
    return False


def is_project_lead_source(source: str) -> bool:
    return str(source or "").strip() == "项目负责人"


def task_identified_in_text(text: str, task: dict | None) -> bool:
    if not task:
        return True
    content = str(text or "")
    task_id = str(task.get("编号", "")).strip()
    if task_id and contains_task_id(content, task_id):
        return True
    title = str(task.get("工作项", "")).strip()
    return len(title) >= 2 and title in content


def contains_task_id(text: str, token: str) -> bool:
    if not token or token not in text:
        return False
    return bool(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(token) + r"(?![A-Za-z0-9_-])", text))


def is_acceptance_evidence(record: dict, task: dict | None = None, tasks: Sequence[dict] = ()) -> bool:
    """一条聊天记录是否可作为某一任务「负责人明确验收」的原话。

    - 来源必须是项目负责人；
    - 内容中必须有肯定断言（不是疑问、否定、计划、附条件、要求）；
    - 给定任务时，原话必须能定位到该任务（编号或工作项），防止跨任务套用。
    """
    if not isinstance(record, dict):
        return False
    source = str(record.get("来源") or record.get("source") or "").strip()
    content = str(record.get("内容") or record.get("content") or "")
    if not is_project_lead_source(source):
        return False
    return any(_clause_is_positive_acceptance(c) for c in _clauses(content, task, tasks))


ACCEPTANCE_CRITERIA_TOPIC_RE = re.compile(
    r"验收(?:条件|标准|要求|口径|规则|内容)|按[^。；\n]{0,24}验收|作为验收|验收以"
)
ACCEPTANCE_CRITERIA_APPROVAL_RE = re.compile(
    r"批准|同意|认可|确认|核实|改为|调整为|改成|定为|设为|采用|接受|更新为|明确"
)
ACCEPTANCE_CRITERIA_UNCHANGED_RE = re.compile(
    r"不变|保持|维持|暂缓|暂不|待确认|待核实|需核实|还要核实|待定|未定|还没|尚未|未批准|不批准|没批准|不同意|不确认|"
    r"不能|无法|不建议|不需要|无需|拒绝"
)


def _clause_approves_criteria(clause: str) -> bool:
    if not clause or "验收" not in clause:
        return False
    if not ACCEPTANCE_CRITERIA_TOPIC_RE.search(clause):
        return False
    if not ACCEPTANCE_CRITERIA_APPROVAL_RE.search(clause):
        return False
    if QUESTION_RE.search(clause):
        return False
    if ACCEPTANCE_CRITERIA_UNCHANGED_RE.search(clause):
        return False
    if NEGATION_RE.search(clause):
        return False
    match = ACCEPTANCE_CRITERIA_APPROVAL_RE.search(clause)
    assert match is not None
    if GENERIC_NEGATION_RE.search(clause[: match.start()]):
        return False
    return not PLAN_CONDITIONAL_RE.search(clause)


def is_acceptance_criteria_approval(
    record: dict, task: dict | None = None, tasks: Sequence[dict] = ()
) -> bool:
    """原话是否是“同一任务的项目负责人明确批准/变更验收条件”的肯定断言。

    客户材料的销售/客服转述、收到材料、对其他任务的批准、疑问/计划/否定、
    “验收条件不变/待定”等都不能作为修改任务表「验收条件」的依据。
    """
    if not isinstance(record, dict):
        return False
    source = str(record.get("来源") or record.get("source") or "").strip()
    content = str(record.get("内容") or record.get("content") or "")
    if not is_project_lead_source(source):
        return False
    return any(_clause_approves_criteria(c) for c in _clauses(content, task, tasks))


def field_evidence(decision: dict, field: str) -> list[str]:
    """旧决定可能只列整组证据。字段有单独来源时，不能向同组其他字段借用。"""
    change = next((c for c in decision.get("changes", []) if c.get("field") == field), {})
    return change.get("evidence_ids") or decision.get("evidence_ids", [])


def can_modify_field(field: str) -> bool:
    return field in CHANGEABLE_FIELDS
