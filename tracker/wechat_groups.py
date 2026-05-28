from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Callable

from openai import OpenAI

from tracker.cancel import check_cancel
from tracker.models import ObsidianConfig


@dataclass(slots=True)
class GroupFile:
    group_name: str
    path: Path
    message_count_hint: int = 0


@dataclass(slots=True)
class GroupMessage:
    group_name: str
    sender: str
    content: str
    ts: datetime
    source_file: str


@dataclass(slots=True)
class WeChatSummaryResult:
    selected_groups: int
    parsed_messages: int
    kept_messages: int
    dropped_messages: int
    summary_note: str
    database_file: str
    core_points: list[str]


ProgressCallback = Callable[[str], None]

_LOW_VALUE_PATTERNS = [
    r"加\s*[vV微薇vxVX]\s*信",
    r"\b(vx|wx|v信)\b",
    r"私信(我|咨询|了解)",
    r"扫码",
    r"推广|广告|返利|团购|优惠码",
    r"抽奖|转发|点赞|三连|互关|投票",
    r"合作请联系|商务合作",
    r"在吗|收到|哈哈|哈哈哈|ok|好的|嗯嗯|111|666",
]

_HIGH_VALUE_HINTS = [
    "ai",
    "llm",
    "agent",
    "rl",
    "rlhf",
    "多智能体",
    "强化学习",
    "论文",
    "开源",
    "数据",
    "评测",
    "benchmark",
    "实验",
    "复现",
    "产品",
    "架构",
    "部署",
    "推理",
    "训练",
    "成本",
    "效率",
]


def discover_group_files(data_dir: str) -> list[GroupFile]:
    root = Path(data_dir).expanduser()
    if not root.exists() or not root.is_dir():
        return []

    candidates: list[GroupFile] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in {".txt", ".md", ".json"}:
            continue
        if p.stat().st_size <= 0:
            continue
        group_name = _guess_group_name(p)
        if not group_name:
            continue
        candidates.append(GroupFile(group_name=group_name, path=p))

    merged: dict[str, GroupFile] = {}
    for g in candidates:
        if g.group_name not in merged:
            merged[g.group_name] = g
            continue
        # Prefer larger file as likely fuller log.
        if g.path.stat().st_size > merged[g.group_name].path.stat().st_size:
            merged[g.group_name] = g
    return sorted(merged.values(), key=lambda x: x.group_name.lower())


def summarize_selected_groups(
    group_files: list[GroupFile],
    selected_groups: list[str],
    obsidian: ObsidianConfig,
    enable_ai: bool,
    model: str,
    days: int = 7,
    progress_cb: ProgressCallback | None = None,
    cancel_event: Event | None = None,
) -> WeChatSummaryResult:
    check_cancel(cancel_event)
    _emit(progress_cb, "开始解析群消息")
    selected_set = {g.strip() for g in selected_groups if g.strip()}
    files = [g for g in group_files if g.group_name in selected_set]
    messages: list[GroupMessage] = []
    for g in files:
        check_cancel(cancel_event)
        rows = _parse_group_file(g.path, g.group_name)
        messages.extend(rows)
        _emit(progress_cb, f"已解析 {g.group_name}: {len(rows)} 条")

    if days > 0:
        cutoff = datetime.now() - timedelta(days=days)
        messages = [m for m in messages if m.ts >= cutoff]
        _emit(progress_cb, f"已按最近 {days} 天筛选: {len(messages)} 条")

    return summarize_messages_to_obsidian(
        messages=messages,
        selected_group_count=len(selected_set),
        obsidian=obsidian,
        enable_ai=enable_ai,
        model=model,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )


def summarize_messages_to_obsidian(
    messages: list[GroupMessage],
    selected_group_count: int,
    obsidian: ObsidianConfig,
    enable_ai: bool,
    model: str,
    progress_cb: ProgressCallback | None = None,
    cancel_event: Event | None = None,
) -> WeChatSummaryResult:
    parsed_count = len(messages)
    check_cancel(cancel_event)
    kept, dropped = _filter_valuable_messages(messages)
    _emit(progress_cb, f"质量过滤完成: 保留 {len(kept)} 条, 剔除 {len(dropped)} 条")

    summary_text = _summarize_group_messages(kept, enable_ai, model)
    core_points = _extract_points(summary_text, kept)

    check_cancel(cancel_event)
    note_file, db_file = _write_obsidian_group_summary(obsidian, kept, dropped, summary_text, core_points)
    _emit(progress_cb, f"已写入 Obsidian: {note_file.name}")

    return WeChatSummaryResult(
        selected_groups=selected_group_count,
        parsed_messages=parsed_count,
        kept_messages=len(kept),
        dropped_messages=len(dropped),
        summary_note=str(note_file),
        database_file=str(db_file),
        core_points=core_points,
    )


def _emit(cb: ProgressCallback | None, msg: str) -> None:
    if cb is not None:
        cb(msg)


def _guess_group_name(path: Path) -> str:
    stem = path.stem.strip()
    # Common exports like: 群聊-xxx / wechat_group_xxx / xxx_chat
    stem = re.sub(r"^(群聊[-_])", "", stem)
    stem = re.sub(r"^(wechat[_-]?group[_-]?)", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"([_-]?chat)$", "", stem, flags=re.IGNORECASE)
    stem = stem.strip(" _-")
    return stem or path.stem


def _parse_group_file(path: Path, group_name: str) -> list[GroupMessage]:
    if path.suffix.lower() == ".json":
        return _parse_json(path, group_name)
    return _parse_text(path, group_name)


def _parse_json(path: Path, group_name: str) -> list[GroupMessage]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    rows: list[GroupMessage] = []
    if isinstance(data, dict):
        data = data.get("messages", [])
    if not isinstance(data, list):
        return []
    for item in data:
        if not isinstance(item, dict):
            continue
        sender = str(item.get("sender") or item.get("from") or "未知")
        content = str(item.get("content") or item.get("text") or "").strip()
        ts = _parse_dt(item.get("time") or item.get("timestamp")) or datetime.now()
        grp = str(item.get("group") or group_name)
        if not content:
            continue
        rows.append(GroupMessage(group_name=grp, sender=sender, content=content, ts=ts, source_file=str(path)))
    return rows


def _parse_text(path: Path, group_name: str) -> list[GroupMessage]:
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        try:
            text = path.read_text(encoding="utf-16")
        except Exception:
            return []

    rows: list[GroupMessage] = []
    line_re = re.compile(
        r"^\[?(\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?)\]?\s*[- ]?\s*([^:：]{1,40})[:：]\s*(.+)$"
    )
    for ln in text.splitlines():
        line = ln.strip()
        if not line:
            continue
        m = line_re.match(line)
        if m:
            ts = _parse_dt(m.group(1)) or datetime.now()
            sender = m.group(2).strip()
            content = m.group(3).strip()
            if content:
                rows.append(GroupMessage(group_name=group_name, sender=sender, content=content, ts=ts, source_file=str(path)))
            continue
        # Fallback: keep non-empty line as message with unknown sender.
        if len(line) >= 2:
            rows.append(
                GroupMessage(group_name=group_name, sender="未知", content=line, ts=datetime.now(), source_file=str(path))
            )
    return rows


def _parse_dt(raw: object) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(int(raw))
        except Exception:
            return None
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


def _filter_valuable_messages(rows: list[GroupMessage]) -> tuple[list[GroupMessage], list[GroupMessage]]:
    kept: list[GroupMessage] = []
    dropped: list[GroupMessage] = []
    for r in rows:
        score = _score_message(r.content)
        if score >= 10:
            kept.append(r)
        else:
            dropped.append(r)
    return kept, dropped


def _score_message(text: str) -> int:
    t = (text or "").strip()
    norm = t.lower()
    score = 0
    if len(t) >= 80:
        score += 15
    elif len(t) >= 35:
        score += 8
    elif len(t) < 10:
        score -= 20

    for k in _HIGH_VALUE_HINTS:
        if k in norm:
            score += 9

    punctuation = sum(1 for p in ["。", "；", ":", "：", "->"] if p in t)
    score += min(10, punctuation * 2)

    for pat in _LOW_VALUE_PATTERNS:
        if re.search(pat, t, flags=re.IGNORECASE):
            score -= 40

    if re.search(r"^([嗯哦好收到在吗]+|哈哈+|666+|111+)$", t):
        score -= 35
    return score


def _summarize_group_messages(rows: list[GroupMessage], enable_ai: bool, model: str) -> str:
    if not rows:
        return "今天没有识别到高价值群消息。"
    if enable_ai and os.getenv("OPENAI_API_KEY"):
        try:
            return _summarize_with_openai(rows, model)
        except Exception:
            return _fallback_group_summary(rows)
    return _fallback_group_summary(rows)


def _summarize_with_openai(rows: list[GroupMessage], model: str) -> str:
    grouped: dict[str, list[GroupMessage]] = defaultdict(list)
    for r in rows:
        grouped[r.group_name].append(r)

    blocks: list[str] = []
    for group, msgs in grouped.items():
        lines = [f"群: {group}"]
        for m in sorted(msgs, key=lambda x: x.ts, reverse=True)[:20]:
            lines.append(f"- {m.ts:%m-%d %H:%M} {m.sender}: {m.content[:180]}")
        blocks.append("\n".join(lines))

    prompt = (
        "你是微信群情报助手。请对以下消息做高信息密度总结，剔除寒暄和广告，输出中文Markdown。\n"
        "格式：\n"
        "1) `## 群聊高价值总览`（80-150字）\n"
        "2) `## 核心要点`（3-6条）\n"
        "3) `## 可执行建议`（2-4条）\n"
        "要求：不编造，不输出低价值闲聊。\n\n"
        + "\n\n".join(blocks)
    )
    client = OpenAI()
    resp = client.responses.create(model=model, input=prompt, temperature=0.25)
    return (resp.output_text or "").strip()


def _fallback_group_summary(rows: list[GroupMessage]) -> str:
    by_group: dict[str, list[GroupMessage]] = defaultdict(list)
    for r in rows:
        by_group[r.group_name].append(r)

    lines = [
        "## 群聊高价值总览",
        f"共筛出 {len(rows)} 条高价值消息，覆盖 {len(by_group)} 个群。",
        "",
        "## 核心要点",
    ]
    for group, msgs in sorted(by_group.items(), key=lambda kv: len(kv[1]), reverse=True):
        lines.append(f"### {group}")
        for m in sorted(msgs, key=lambda x: x.ts, reverse=True)[:3]:
            lines.append(f"- {m.sender}: {m.content[:120]}")
    lines += [
        "",
        "## 可执行建议",
        "- 将重复出现的话题汇总为待验证清单。",
        "- 对关键结论补充原始链接与证据来源。",
        "- 对高争议观点安排二次讨论并明确行动项。",
    ]
    return "\n".join(lines)


def _extract_points(summary: str, rows: list[GroupMessage], max_points: int = 5) -> list[str]:
    points: list[str] = []
    for raw in summary.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            points.append(line[2:].strip())
        elif re.match(r"^\d+\.\s+", line):
            points.append(re.sub(r"^\d+\.\s+", "", line).strip())
        if len(points) >= max_points:
            break
    if points:
        return points
    for m in sorted(rows, key=lambda x: x.ts, reverse=True)[:max_points]:
        points.append(f"{m.group_name} | {m.sender}: {m.content[:80]}")
    return points


def _write_obsidian_group_summary(
    obsidian: ObsidianConfig,
    kept: list[GroupMessage],
    dropped: list[GroupMessage],
    summary: str,
    core_points: list[str],
) -> tuple[Path, Path]:
    if not (obsidian.vault_path or "").strip():
        raise ValueError("请先在设置中填写你自己的 Obsidian Vault 路径。")
    vault = Path(obsidian.vault_path).expanduser()
    summary_dir = vault / "AI-News" / "WeChat-Groups"
    db_file = vault / "AI-News" / "WeChat-Group-DB.md"
    summary_dir.mkdir(parents=True, exist_ok=True)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    note = summary_dir / f"{now:%Y-%m-%d}-微信群总结.md"

    by_group: dict[str, list[GroupMessage]] = defaultdict(list)
    for m in kept:
        by_group[m.group_name].append(m)

    lines = [
        "---",
        f"date: {now:%Y-%m-%d}",
        "type: wechat-group-summary",
        "tags: [ai-news, wechat, group-summary]",
        "---",
        "",
        f"# 微信群高价值总结（{now:%Y-%m-%d}）",
        "",
        f"- 解析消息: {len(kept) + len(dropped)}",
        f"- 保留高价值: {len(kept)}",
        f"- 剔除低价值: {len(dropped)}",
        "",
        summary.strip(),
        "",
        "## 核心要点（可复用）",
    ]
    if core_points:
        lines.extend([f"- {p}" for p in core_points])
    else:
        lines.append("- 暂无")

    lines += ["", "## 分群明细"]
    if not by_group:
        lines.append("- 本次没有可保留消息。")
    else:
        for group, msgs in sorted(by_group.items(), key=lambda kv: len(kv[1]), reverse=True):
            lines.append(f"### {group}（{len(msgs)}）")
            for m in sorted(msgs, key=lambda x: x.ts, reverse=True)[:8]:
                lines.append(f"- [{m.ts:%m-%d %H:%M}] {m.sender}: {m.content[:220]}")
            lines.append("")

    note.write_text("\n".join(lines), encoding="utf-8")

    if not db_file.exists():
        db_file.write_text("| 日期 | 群数量 | 高价值消息 | 剔除消息 | 日报 |\n|---|---:|---:|---:|---|\n", encoding="utf-8")
    existing = db_file.read_text(encoding="utf-8").rstrip("\n")
    group_count = len(by_group)
    row = f"| {now:%Y-%m-%d} | {group_count} | {len(kept)} | {len(dropped)} | [[{note.stem}]] |"
    db_file.write_text(existing + "\n" + row + "\n", encoding="utf-8")
    return note, db_file
