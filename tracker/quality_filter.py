from __future__ import annotations

import re
from dataclasses import dataclass

from tracker.models import Activity


@dataclass(slots=True)
class QualityFilterResult:
    kept: list[Activity]
    dropped: list[Activity]


_LOW_VALUE_PATTERNS = [
    r"加\s*[vV微薇vxVX]\s*信",
    r"\b(vx|wx|v信)\b",
    r"私信(我|咨询|了解)",
    r"扫码",
    r"推广|广告|恰饭|带货|返利|团购|优惠码",
    r"抽奖|转发|点赞|三连|互关",
    r"课程|训练营|付费社群|咨询服务",
    r"合作请联系|商务合作",
]

_HIGH_VALUE_HINTS = [
    "llm",
    "rl",
    "rlhf",
    "多智能体",
    "强化学习",
    "agent",
    "评测",
    "benchmark",
    "开源",
    "论文",
    "训练",
    "推理",
    "对齐",
    "架构",
    "实验",
    "复现",
]


def filter_high_quality(items: list[Activity]) -> QualityFilterResult:
    kept: list[Activity] = []
    dropped: list[Activity] = []

    for item in items:
        if _is_high_quality(item):
            kept.append(item)
        else:
            dropped.append(item)

    return QualityFilterResult(kept=kept, dropped=dropped)


def _is_high_quality(item: Activity) -> bool:
    title = (item.title or "").strip()
    content = (item.content or "").strip()
    text = f"{title}\n{content}"
    norm = _normalize_text(text)

    score = 0

    # 长度太短通常是闲聊或噪声
    if len(norm) < 18:
        score -= 35
    elif len(norm) >= 70:
        score += 15
    elif len(norm) >= 35:
        score += 8

    # 含明确技术关键词加分
    for kw in _HIGH_VALUE_HINTS:
        if kw in norm:
            score += 10

    # 含外链通常是可追踪内容
    if (item.url or "").startswith("http"):
        score += 5

    # 结构化表达（句号/分号）加分，纯口号降分
    punctuation_hits = sum(1 for p in ["。", "；", ":", "："] if p in text)
    score += min(10, punctuation_hits * 3)

    # 广告/引流/灌水强降分
    for pat in _LOW_VALUE_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            score -= 45

    # 纯互动口号降分
    if re.search(r"求(点赞|转发|关注)|冲冲冲|哈哈哈|水一条", text, flags=re.IGNORECASE):
        score -= 20

    # 标题和正文都太短且没有关键词，视为低质量
    keyword_hit = any(kw in norm for kw in _HIGH_VALUE_HINTS)
    if len(title) < 8 and len(content) < 28 and not keyword_hit:
        score -= 20

    return score >= 10


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()
