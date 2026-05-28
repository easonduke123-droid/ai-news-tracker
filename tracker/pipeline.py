from __future__ import annotations

from collections import defaultdict
import re
from threading import Event
from typing import Callable

from tracker.cancel import UserCancelledError, check_cancel
from tracker.generic import GenericPlatformClient
from tracker.models import Activity, Settings
from tracker.notifier import notify
from tracker.obsidian import write_to_obsidian
from tracker.quality_filter import filter_high_quality
from tracker.storage import Storage
from tracker.summarizer import summarize_updates
from tracker.zhihu import ZhihuClient

ProgressCallback = Callable[[str, str, str], None]


def _emit_progress(cb: ProgressCallback | None, step: str, status: str, detail: str) -> None:
    if cb is None:
        return
    cb(step, status, detail)


def _extract_core_points(summary: str, items: list[Activity], max_points: int = 4) -> list[str]:
    points: list[str] = []
    seen: set[str] = set()

    for raw in summary.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("- "):
            p = line[2:].strip()
        elif re.match(r"^\d+\.\s+", line):
            p = re.sub(r"^\d+\.\s+", "", line).strip()
        else:
            continue
        if p and p not in seen:
            seen.add(p)
            points.append(p)
        if len(points) >= max_points:
            return points

    if not points:
        for row in sorted(items, key=lambda x: x.published_at, reverse=True)[:max_points]:
            p = f"{row.author}: {row.title}"
            if p not in seen:
                seen.add(p)
                points.append(p)
    return points[:max_points]


def _tokenize_text(text: str) -> set[str]:
    chunks = re.split(r"[^a-zA-Z0-9\u4e00-\u9fff]+", (text or "").lower())
    return {c for c in chunks if len(c) >= 2}


def _best_match_url(point: str, items: list[Activity]) -> str:
    point_tokens = _tokenize_text(point)
    best_url = ""
    best_score = 0
    for item in items:
        item_text = f"{item.title} {item.content}"
        item_tokens = _tokenize_text(item_text)
        overlap = len(point_tokens & item_tokens) if point_tokens else 0
        score = overlap * 3
        if item.author and item.author.lower() in point.lower():
            score += 2
        if score > best_score and item.url:
            best_score = score
            best_url = item.url
    if best_url:
        return best_url
    return items[0].url if items else ""


def _build_point_links(points: list[str], items: list[Activity]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for p in points:
        out.append((p, _best_match_url(p, items)))
    return out


def run_once(
    settings: Settings,
    progress_cb: ProgressCallback | None = None,
    cancel_event: Event | None = None,
) -> dict[str, str | int]:
    check_cancel(cancel_event)
    storage = Storage(settings.storage.sqlite_path)
    zhihu = ZhihuClient()
    generic = GenericPlatformClient()

    all_items: list[Activity] = []
    skipped_sources = 0

    _emit_progress(progress_cb, "fetch_sources", "running", "开始抓取作者动态")
    for source in settings.sources:
        check_cancel(cancel_event)
        if not source.active:
            continue

        try:
            _emit_progress(progress_cb, "fetch_sources", "running", f"抓取中: {source.platform}/{source.author}")
            if source.platform.lower() == "zhihu":
                if not source.member_token:
                    skipped_sources += 1
                    continue
                items = zhihu.fetch_recent(source, settings.app.scan_limit_per_author, cancel_event=cancel_event)
            else:
                # Non-Zhihu sources: try feed first, then profile snapshot fallback.
                items = generic.fetch_recent(source, settings.app.scan_limit_per_author, cancel_event=cancel_event)
                if not items:
                    skipped_sources += 1
            all_items.extend(items)
        except UserCancelledError:
            raise
        except Exception as e:
            print(f"[WARN] 抓取失败 {source.platform}/{source.author}: {e}")
            _emit_progress(progress_cb, "fetch_sources", "running", f"抓取失败并跳过: {source.author}")

    _emit_progress(progress_cb, "fetch_sources", "done", f"抓取完成，共 {len(all_items)} 条候选内容")

    check_cancel(cancel_event)
    _emit_progress(progress_cb, "dedup", "running", "执行去重，筛选新增内容")
    new_items = storage.filter_new(all_items)
    new_items = sorted(new_items, key=lambda x: x.published_at)
    _emit_progress(progress_cb, "dedup", "done", f"去重完成，新增 {len(new_items)} 条")

    check_cancel(cancel_event)
    _emit_progress(progress_cb, "quality_filter", "running", "过滤低价值内容（广告/闲聊/灌水）")
    quality_result = filter_high_quality(new_items)
    kept_items = sorted(quality_result.kept, key=lambda x: x.published_at)
    dropped_count = len(quality_result.dropped)
    _emit_progress(progress_cb, "quality_filter", "done", f"过滤完成，保留 {len(kept_items)} 条，剔除 {dropped_count} 条")

    check_cancel(cancel_event)
    _emit_progress(progress_cb, "summarize", "running", "生成观点总结")
    summary = summarize_updates(
        kept_items,
        enable_ai=settings.app.enable_ai_summary,
        model=settings.app.openai_model,
    )
    _emit_progress(progress_cb, "summarize", "done", "总结完成")

    check_cancel(cancel_event)
    _emit_progress(progress_cb, "write_obsidian", "running", "写入 Obsidian")
    day_file, db_file = write_to_obsidian(settings.obsidian, kept_items, summary)
    _emit_progress(progress_cb, "write_obsidian", "done", f"写入完成: {day_file.name}")

    check_cancel(cancel_event)
    _emit_progress(progress_cb, "mark_seen", "running", "更新去重状态")
    storage.mark_seen(new_items)
    _emit_progress(progress_cb, "mark_seen", "done", "去重状态已更新")

    author_count = len({i.author for i in kept_items})
    check_cancel(cancel_event)
    _emit_progress(progress_cb, "notify", "running", "发送提醒")
    notify(
        settings.notification.enabled,
        settings.notification.toast_title,
        f"新增高质量内容 {len(kept_items)} 条，覆盖 {author_count} 位作者",
    )
    _emit_progress(progress_cb, "notify", "done", "提醒已发送")

    by_author: dict[str, int] = defaultdict(int)
    for i in kept_items:
        by_author[i.author] += 1
    top_authors = sorted(by_author.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    top_author_text = "、".join(f"{name}({cnt})" for name, cnt in top_authors) if top_authors else "无"
    core_points = _extract_core_points(summary, kept_items, max_points=4)
    point_links = _build_point_links(core_points, kept_items)

    return {
        "new_count": len(kept_items),
        "raw_new_count": len(new_items),
        "filtered_out_count": dropped_count,
        "author_count": author_count,
        "daily_note": str(day_file),
        "database": str(db_file),
        "skipped_sources": skipped_sources,
        "author_breakdown": ", ".join(f"{k}:{v}" for k, v in sorted(by_author.items())),
        "scan_summary_title": (
            f"本次新增高质量内容 {len(kept_items)} 条（原始 {len(new_items)}，剔除 {dropped_count}）"
        ),
        "scan_summary_meta": f"覆盖作者 {author_count} 位；高频作者：{top_author_text}",
        "scan_summary_points": "\n".join(f"- {p}" for p in core_points),
        "scan_summary_points_links": "\n".join(f"{p}\t{u}" for p, u in point_links),
    }
