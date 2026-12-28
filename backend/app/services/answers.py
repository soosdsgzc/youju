"""只查已核对的本批结果，不向模型发送追问，也不执行写入指令。"""

from __future__ import annotations

import re

from app.services.workspace import known_evidence_ids

STATE = {
    "confirmed": "已确认",
    "modified": "修改后确认",
    "pending": "待确认",
    "deferred": "已暂缓",
    "rejected": "已否决",
}


def _change(d: dict) -> str:
    state = d["state"]
    written = state in ("confirmed", "modified")
    values = "，".join(
        f"{c['field']}从「{c['before'] or '空'}」改为「{c['after' if written else 'proposed']}」"
        for c in d["changes"]
    )
    if not written:
        values = "建议" + values + ("，未写入" if state == "pending" else "，保留原值")
    return f"{d['task_id']} · {STATE[state]}　{values}"


def _task_ids(tasks: list[dict], q: str) -> set[str]:
    codes = {
        t["编号"]
        for t in tasks
        if re.search(rf"(?<![\w-]){re.escape(t['编号'])}(?![\w-])", q, re.IGNORECASE | re.ASCII)
    }
    if codes:
        return codes
    named = {t["编号"] for t in tasks if t["工作项"] and t["工作项"] in q}
    if named:
        return named
    terms = {q[i : i + 2] for i in range(len(q) - 1) if q[i : i + 2].isalnum()}
    # Narrow by an actual task name fragment. Ignore question words shared across projects.
    terms -= {
        "项目",
        "任务",
        "负责",
        "责任",
        "时间",
        "安排",
        "跟进",
        "什么",
        "情况",
        "目前",
        "需要",
        "查看",
        "如何",
        "交付",
        "确认",
        "支持",
        "当前",
        "结果",
        "客户",
        "全部",
        "验收",
        "依据",
        "风险",
        "哪些",
        "谁来",
        "原话",
        "回复",
        "这项",
        "这条",
        "怎么",
        "交接",
        "之前",
        "本批",
        "所有",
        "帮我",
        "还有",
        "那谁",
    }
    return {t["编号"] for t in tasks if any(pair in t["工作项"] for pair in terms)}


def _state_filter(q: str) -> set[str]:
    """A request for one decision state must not include unrelated recommendations."""
    rules = {
        "pending": r"待确认|待处理|没[有]?确认|未确认|还剩几条|还剩哪些|没处理|未处理",
        "confirmed": r"已(?:经)?确认|确认过|已(?:经)?写入|已(?:经)?采纳",
        "modified": r"修改后确认|修改过|已修改|已(?:经)?写入|已(?:经)?采纳",
        "deferred": r"暂缓|搁置",
        "rejected": r"否决|已拒绝",
    }
    return {state for state, pattern in rules.items() if re.search(pattern, q)}


def answer(
    workspace: dict, w: dict, question: str, previous: str = "", prior: dict | None = None
) -> dict:
    """Freeze text and exact versioned references at the revision the user saw."""
    q = question.strip()
    known = known_evidence_ids(workspace)
    scope = _task_ids(w["tasks"], q)
    continuation = re.search(
        r"这条|这项|那条|那项|它|刚才|这个|这件|为什么|依据呢|原话呢|然后呢|证据呢|那谁|接下来呢"
        r"|^(?:那|所以|那么)?(?:谁负责|哪天交付|什么时候交付|截止日|日期|负责人|谁来跟进|后续|有风险吗|(?:帮我)?(?:怎么)?回复客户|怎么回)[呢吗呀？?。 ]*$",
        q,
    )
    inherited = False
    if not scope and continuation and not re.search(r"全部|整个项目|所有|全表|整批|其他任务", q):
        # Only inherit one known task from this journal. Old answers did not have focus_id.
        remembered = (prior or {}).get("focus_id")
        if remembered:
            scope = {t["编号"] for t in w["tasks"] if t["编号"] == remembered}
        elif previous and (not prior or "focus_id" not in prior):
            old = _task_ids(w["tasks"], previous)
            if len(old) == 1:
                scope = old
        inherited = bool(scope)
    tasks = [t for t in w["tasks"] if t["编号"] in scope]
    risks = [
        r for r in w["risks"] if r["origin"] == "current" and (not scope or r.get("task_id") in scope)
    ]
    changes = [
        d for d in w["decisions"] if d["origin"] == "current" and (not scope or d["task_id"] in scope)
    ]
    actions = [
        a for a in w["actions"] if a["state"] == "open" and (not scope or a.get("task_id") in scope)
    ]
    items = [i for i in w["items"] if i["state"] == "open" and not scope]
    lines = []

    def add(text, entry=None):
        refs = (entry or {}).get("evidence_ids", [])
        lines.append(
            {"text": text.strip(), "evidence_ids": list(dict.fromkeys(i for i in refs if i in known))}
        )

    def result(kind, title, draft="", focus=None):
        task_id = next(iter(scope)) if len(scope) == 1 else focus
        if kind == "help":
            task_id = None
        return {
            "kind": kind,
            "title": title,
            "lines": lines,
            "draft": draft,
            "focus_id": task_id,
            "inherited": bool(task_id and inherited),
        }

    def risk_rows():
        for r in risks:
            add(
                r["summary"].rstrip("。")
                + ("。建议" + r["next_action"] if r.get("next_action") else ""),
                r,
            )

    def action_rows():
        for a in actions:
            owner, due = a.get("owner"), a.get("due")
            who = f"{owner} · " if owner and owner not in a["summary"] else ""
            when = f"（{due}）" if due and due != "未定" else ""
            add(("此前未结 · " if a.get("origin") == "history" else "") + who + a["summary"] + when, a)

    if re.search(
        r"直接(改|写|发|确认)|帮我(审批|发送|发给|改表|确认|否决|撤销|导出)|全部确认|一键确认", q
    ):
        add("请在对应的变更卡里逐条处理。交接文件需要由你生成，客户回复也只会保存为草稿。")
        return result("help", "我没有改表或对外发送。")
    requested = re.findall(r"(?<![a-zA-Z0-9_-])[A-Za-z]+[-_]\d+(?![a-zA-Z0-9_-])", q)
    missing = set(requested) - {
        code for code in requested if any(code.casefold() == t["编号"].casefold() for t in w["tasks"])
    }
    if missing:
        sources = [
            m for m in w["chats"] if m["编号"].casefold() in {code.casefold() for code in missing}
        ]
        if len(sources) == len(missing):
            for m in sources:
                mid = m["编号"]
                add(
                    f"{mid} · {m['来源']}　{m['内容']}",
                    {"evidence_ids": [w["evidence_keys"].get(mid, mid)]},
                )
            return result("source", "这是你提到的消息原话。")
        add("请检查编号，或直接输入工作项名称。")
        return result("help", "本批没有找到编号 " + "、".join(sorted(missing)) + "。")
    if not scope and re.search(r"这项|这条|那项|那条|这个任务|它的|这件事", q):
        add("请补充任务编号或工作项名称，我就能单独核对它的安排和依据。")
        return result("help", "还不能确定你指的是哪项任务。")
    states = _state_filter(q)
    if states and not re.search(r"汇报|周报|日报|总结|报告|风险|原话|依据|原因|为什么|跟进|回复", q):
        chosen = [d for d in changes if d["state"] in states]
        for d in chosen:
            add(_change(d), d)
        if not chosen:
            add("本批还没有符合这个处理状态的变更建议。")
        label = "、".join(v for k, v in STATE.items() if k in states)
        ids = {d["task_id"] for d in chosen}
        return result(
            "change",
            f"{label}的建议有 {len(chosen)} 条。",
            focus=next(iter(ids)) if len(ids) == 1 else None,
        )
    if re.search(r"回复|回信|怎么回|回客户|话术|告诉客户|发给客户|客户怎么说|致歉|写一段", q):
        external = [
            r
            for r in risks
            if re.search("客户|承诺|对外|销售", r["summary"] + (r.get("next_action") or ""))
        ]
        if scope and not external:
            add("若要回复另一项任务，请带上它的编号。")
            return result("help", "这项任务中没有可用于起草回复的对外承诺。")
        if len(external) != 1:
            add("请指定一项有对外承诺的任务编号，我会用已核实的信息起草。")
            return result("help", "还不能确定该回复哪件事。")
        risk = external[0]
        task = next((t for t in w["tasks"] if t["编号"] == risk.get("task_id")), None)
        subject = f"「{task['工作项']}」" if task else "您提到的事项"
        # A customer draft must not expose internal speakers, task IDs or tentative dates.
        message = risk["summary"] + (risk.get("next_action") or "")
        if re.search("本期(依然|仍然|仍)?不做|不在本期|本期不(安排|上线|排期)", message):
            draft = f"您好，关于{subject}，之前沟通的上线时间需要更正。这项需求尚未纳入本期安排，给您带来的不便很抱歉。具体时间待排期确认后再与您同步。"
        elif re.search("时间|交付|上线|排期", message):
            draft = f"您好，关于{subject}，之前沟通的时间还需要进一步核实。为避免影响您的安排，请先不要以这个时间为准。确认后我们再与您同步。"
        else:
            draft = f"您好，关于{subject}，我们还需要核实之前沟通的信息。给您带来的不便很抱歉，待确认后再与您同步。"
        add("请核对收件人和对外口径。以下依据只供内部查看，不会随草稿复制。", risk)
        return result("reply", "客户回复草稿", draft, risk.get("task_id"))
    if re.search("汇报|周报|日报|简报|总结|交接单|进展报告|报告|复盘", q):
        for d in changes:
            add(_change(d), d)
        risk_rows()
        action_rows()
        for i in items:
            add("待核实 · " + i["summary"], i)
        for d in w["history"]["deferred"]:
            if not scope or d["task_id"] in scope:
                add("此前暂缓 · " + d["summary"], d)
        for c in w["deferred_corrections"]:
            if not scope:
                add(f"暂缓更正 · {c['record_id']}，{c['reason']}", {"evidence_ids": [c["evidence_key"]]})
        if not lines:
            add("没有找到需改表的建议或待跟进事项。")
        return result(
            "report", "进展汇报草稿", "项目进展汇报\n" + "\n".join("• " + x["text"] for x in lines)
        )
    if re.search(
        "跟进|联系|催|待办|后续|谁来(?!负责)|下一步|谁要|找谁|要做什么|谁去|然后呢|接下来呢", q
    ):
        named = {a["owner"] for a in w["actions"] if a.get("owner") and a["owner"] in q}
        if named:
            actions = [a for a in actions if a.get("owner") in named]
        action_rows()
        if not actions and named:
            add("未找到由该人员负责的未结跟进事项。")
            return result("follow", "没有匹配的跟进记录。")
        if not actions:
            for i in items:
                add(("待核实 · " if not i.get("owner") else i["owner"] + " · ") + i["summary"], i)
            if not lines:
                risk_rows()
            if not lines:
                add("没有找到未完成的跟进动作。")
            return result("follow", "还没有明确的跟进分工。")
        owners = list(
            dict.fromkeys(
                a.get("owner") for a in actions if a.get("owner") not in (None, "", "未定", "未指定")
            )
        )
        title = (
            "、".join(owners) + "需要跟进。"
            if 0 < len(owners) <= 4
            else f"还有 {len(actions)} 项需要跟进。"
        )
        if all(not a.get("due") or a["due"] == "未定" for a in actions):
            add("这些跟进事项还没有明确的截止日。")
        topics = {a.get("task_id") for a in actions}
        return result("follow", title, focus=next(iter(topics)) if len(topics) == 1 else None)
    if re.search("冲突|风险|矛盾|分歧|承诺|能上线|能交付|延期吗|有问题|隐患|不一致", q):
        risk_rows()
        if not risks:
            add("没有找到相关风险记录。仅凭这一点无法确认交付日期或验收状态。")
        return result(
            "risk",
            f"发现 {len(risks)} 处需要核实的风险。" if risks else "本批没有匹配的风险提醒。",
            focus=risks[0].get("task_id") if len(risks) == 1 else None,
        )
    if re.search("哪句|依据|谁说|原话|证据|为什么|凭什么|原因|怎么判断", q):
        # A follow-up about the last answer refers to its own evidence. Other changes
        # on the same task may describe an entirely different discussion.
        entries = [*risks, *changes, *actions]
        refs = [key for row in entries for key in row.get("evidence_ids", [])]
        specific = []
        if inherited and prior and prior.get("focus_id") in scope:
            specific = [
                key
                for row in prior.get("lines", [])
                for key in row.get("evidence_ids", [])
                if key in known
            ]
            if specific:
                refs = specific
        refs = list(dict.fromkeys(key for key in refs if key in known))
        if refs:
            quotes = {
                w["evidence_keys"].get(row["编号"], row["编号"]): (row["来源"], row["内容"])
                for row in w["chats"]
            }
            for key, old in w["history"]["quotes"].items():
                quotes.setdefault(key, (old["source"], old["content"]))
            for key in refs[:4]:
                if key in quotes:
                    person, text = quotes[key]
                    excerpt = text[:140].rstrip() + ("…" if len(text) > 140 else "")
                    add(f"{person}　「{excerpt}」", {"evidence_ids": [key]})
            if len(refs) > 4:
                add(f"另有 {len(refs) - 4} 条相关消息，点编号查看原文。", {"evidence_ids": refs[4:]})
            if lines:
                return result(
                    "source",
                    "上条回答依据的是这段原话。"
                    if len(refs) == 1 and specific
                    else f"找到了 {len(refs)} 条相关原话。",
                )
        if scope:
            add("这项任务没有关联的消息依据，请核对任务表或补充聊天记录。")
            return result("source", "没有找到对应的原话。")
    if re.search("接手|交接|换人|谁负责|谁来负责|负责人是谁|哪天交付|什么时候交付|截止日", q):
        owners = [d for d in changes if any(c["field"] == "责任人" for c in d["changes"])]
        if len(owners) == 1 and not re.search("待确认|暂缓|否决|只看", q):
            d = owners[0]
            task = next((t for t in w["tasks"] if t["编号"] == d["task_id"]), None)
            if task:
                values = {c["field"]: c["proposed"] for c in d["changes"]}
                status = d["state"]
                if status == "pending":
                    title = f"建议由{values['责任人']}接手"
                    if values.get("截止日") and values["截止日"] != "未定":
                        title += f"，{values['截止日']}交付"
                    add(
                        f"{task['工作项']}还需你确认。表内仍是{task['责任人'] or '负责人未定'}，截止日{task['截止日'] or '未定'}。",
                        d,
                    )
                else:
                    title = f"表内负责人是{task['责任人'] or '未定'}，截止日{task['截止日'] or '未定'}"
                    add(_change(d), d)
                return result("change", title + "。", focus=d["task_id"])
    people = {t["责任人"] for t in w["tasks"] if t["责任人"] and t["责任人"] in q}
    people.update(
        c["proposed"]
        for d in changes
        for c in d["changes"]
        if c["field"] == "责任人" and c["proposed"] in q
    )
    if people and not scope:
        tasks = [t for t in w["tasks"] if t["责任人"] in people]
        changes = [
            d
            for d in changes
            if any(c["proposed"] in people for c in d["changes"] if c["field"] == "责任人")
            or any(d["task_id"] == t["编号"] for t in tasks)
        ]
    if (
        tasks
        or people
        or re.search(
            "变更|变动|改动|更改|调整|更新|变化|接手|交接|负责|日期|排期|截止|交付|验收|进度|待确认|写入|暂缓|否决|进展",
            q,
        )
    ):
        for task in tasks:
            add(
                f"表内 · {task['编号']} {task['工作项']}，{task['责任人'] or '负责人未定'}，截止日{task['截止日'] or '未定'}。{task['当前安排']}"
            )
        for d in changes:
            if re.search("接手|交接|换人", q) and not any(c["field"] == "责任人" for c in d["changes"]):
                continue
            if "待确认" in q and d["state"] != "pending":
                continue
            add(_change(d), d)
        if tasks:
            risk_rows()
        if not lines:
            add("没有找到匹配的变更建议。")
        return result("change", "这是目前的任务安排和变更记录。")
    # Unknown questions get exact source matches or an honest scope boundary.
    key = q.strip("？? 。")
    if len(key) >= 2:
        for message in w["chats"]:
            if key not in message["内容"] and key not in (message["编号"], message["来源"]):
                continue
            mid = message["编号"]
            add(
                f"{message['来源']} · {message['时间']}　{message['内容']}",
                {"evidence_ids": [w["evidence_keys"].get(mid, mid)]},
            )
        if lines:
            return result("source", "在这批聊天中找到了相关原话。")
    add(
        "我可以依据这批任务和消息查变更、找冲突、列出跟进人或整理汇报。试试任务编号、工作项名称或一段原话。"
    )
    return result("help", "这批资料里没有找到直接依据。")
