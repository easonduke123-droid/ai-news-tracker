from __future__ import annotations

import os
from collections import defaultdict

from openai import OpenAI

from tracker.models import Activity


def summarize_updates(items: list[Activity], enable_ai: bool, model: str) -> str:
    if not items:
        return "今天没有检测到新的作者动态。"

    if enable_ai and os.getenv("OPENAI_API_KEY"):
        try:
            return _summarize_with_openai(items, model)
        except Exception:
            return _fallback_summary(items)

    return _fallback_summary(items)


def _summarize_with_openai(items: list[Activity], model: str) -> str:
    client = OpenAI()
    grouped: dict[str, list[Activity]] = defaultdict(list)
    for item in items:
        grouped[item.author].append(item)

    blocks = []
    for author, rows in grouped.items():
        lines = [f"作者: {author}"]
        for r in sorted(rows, key=lambda x: x.published_at, reverse=True)[:8]:
            lines.append(f"- 标题: {r.title}")
            if r.content:
                lines.append(f"  内容: {r.content[:260]}")
            lines.append(f"  链接: {r.url}")
        blocks.append("\n".join(lines))

    prompt = (
        "你是AI资讯研究助理。请基于以下作者更新，输出中文Markdown总结。"
        "格式要求：\n"
        "1) `## 今日总览`，100-180字。\n"
        "2) `## 作者观点速记`，每位作者1-3条要点。\n"
        "3) `## 值得跟进`，给出3条后续观察建议。\n"
        "保持客观、信息密度高，不要编造。\n\n"
        + "\n\n".join(blocks)
    )

    resp = client.responses.create(
        model=model,
        input=prompt,
        temperature=0.3,
    )
    return (resp.output_text or "").strip()


def _fallback_summary(items: list[Activity]) -> str:
    grouped: dict[str, list[Activity]] = defaultdict(list)
    for item in items:
        grouped[item.author].append(item)

    lines = ["## 今日总览", f"共发现 {len(items)} 条新动态，覆盖 {len(grouped)} 位作者。", "", "## 作者观点速记"]
    for author, rows in grouped.items():
        lines.append(f"### {author}")
        for row in sorted(rows, key=lambda x: x.published_at, reverse=True)[:3]:
            content = row.content.replace("\n", " ")[:90] if row.content else ""
            lines.append(f"- {row.title}；{content}".rstrip("；"))

    lines.extend(["", "## 值得跟进", "- 观察不同作者对同一热点的分歧点。", "- 记录重复出现的技术关键词，形成周趋势。", "- 对强观点文章做二次溯源，避免信息偏差。"])
    return "\n".join(lines)
