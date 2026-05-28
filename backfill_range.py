from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Callable
from zoneinfo import ZoneInfo

import requests

from tracker.cancel import UserCancelledError, check_cancel
from tracker.config import load_settings
from tracker.models import Activity
from tracker.summarizer import summarize_updates

TZ = ZoneInfo("Asia/Shanghai")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.zhihu.com/"}

AUTHOR_OVERRIDE: dict[str, str] = {}


@dataclass(slots=True)
class BackfillResult:
    total_in_range: int
    added_to_db: int
    report_file: str
    db_file: str


ProgressCallback = Callable[[str, str], None]


def parse_pin_text(content: object) -> str:
    texts: list[str] = []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict):
                t = block.get("content") or block.get("title") or block.get("own_text") or ""
                if isinstance(t, str) and t.strip():
                    texts.append(t)
    text = "\n".join(texts)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fetch_pins_for_source(
    token: str,
    author: str,
    start_dt: datetime,
    end_dt: datetime,
    cancel_event: Event | None = None,
) -> list[Activity]:
    offset = 0
    out: list[Activity] = []

    while True:
        check_cancel(cancel_event)
        resp = requests.get(
            f"https://www.zhihu.com/api/v4/members/{token}/pins",
            params={"limit": 20, "offset": offset},
            headers=UA,
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        rows = payload.get("data", [])
        if not rows:
            break

        reached_older = False
        for row in rows:
            check_cancel(cancel_event)
            created = int(row.get("created") or 0)
            if created <= 0:
                continue
            dt = datetime.fromtimestamp(created, TZ)
            if dt < start_dt:
                reached_older = True
                continue
            if dt > end_dt:
                continue

            pin_id = str(row.get("id") or "")
            title = (row.get("excerpt_title") or "").strip()
            content = parse_pin_text(row.get("content"))
            if not title:
                title = f"想法：{content[:40]}" if content else "发布想法"
            raw_url = str(row.get("url") or "")
            url = raw_url if raw_url.startswith("http") else f"https://www.zhihu.com{raw_url}"

            out.append(
                Activity(
                    activity_id=f"zhihu:{token}:pin:{pin_id}",
                    platform="zhihu",
                    author=AUTHOR_OVERRIDE.get(token, author),
                    title=title,
                    content=content,
                    url=url,
                    published_at=dt,
                    raw=row,
                )
            )

        if reached_older:
            break

        paging = payload.get("paging", {})
        if paging.get("is_end"):
            break

        offset += 20
        if offset > 1000:
            break

    return out


def append_rows_with_dedupe(db_file: Path, items: list[Activity], report_stem: str) -> int:
    if not db_file.exists():
        db_file.write_text(
            "| 日期 | 平台 | 作者 | 标题 | 链接 | 日报 |\n|---|---|---|---|---|---|\n",
            encoding="utf-8",
        )

    existing = db_file.read_text(encoding="utf-8")
    existing_urls = set(re.findall(r"\[原文\]\((https?://[^)]+)\)", existing))

    rows: list[str] = [existing.rstrip("\n")]
    added = 0
    for i in sorted(items, key=lambda x: x.published_at):
        if i.url in existing_urls:
            continue
        existing_urls.add(i.url)
        safe_title = i.title.replace("|", " ").strip()
        rows.append(
            f"| {i.published_at:%Y-%m-%d} | {i.platform} | {i.author} | {safe_title} | [原文]({i.url}) | [[{report_stem}]] |"
        )
        added += 1

    db_file.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return added


def run_backfill(
    config_path: str,
    start_date: str,
    end_date: str,
    cancel_event: Event | None = None,
    progress_cb: ProgressCallback | None = None,
) -> BackfillResult:
    def _emit(detail: str) -> None:
        if progress_cb is not None:
            progress_cb("running", detail)

    check_cancel(cancel_event)
    settings = load_settings(config_path)

    start_dt = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=TZ)
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=TZ) + timedelta(days=1) - timedelta(seconds=1)

    items: list[Activity] = []
    for s in settings.sources:
        check_cancel(cancel_event)
        if not s.active or s.platform.lower() != "zhihu" or not s.member_token:
            continue
        try:
            _emit(f"抓取中：{s.author}")
            items.extend(fetch_pins_for_source(s.member_token, s.author, start_dt, end_dt, cancel_event=cancel_event))
        except UserCancelledError:
            raise
        except Exception as e:
            print(f"[WARN] 抓取失败 {s.author}: {e}")

    dedup: dict[str, Activity] = {}
    for i in items:
        check_cancel(cancel_event)
        dedup[i.activity_id] = i
    items = sorted(dedup.values(), key=lambda x: x.published_at)

    check_cancel(cancel_event)
    _emit("生成回补摘要")
    summary = summarize_updates(items, settings.app.enable_ai_summary, settings.app.openai_model)

    vault = Path(settings.obsidian.vault_path).expanduser()
    daily_dir = vault / settings.obsidian.daily_folder
    db_file = vault / settings.obsidian.database_file
    daily_dir.mkdir(parents=True, exist_ok=True)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    report_stem = f"{start_date}_{end_date}-AI-作者区间回补"
    report_file = daily_dir / f"{report_stem}.md"

    lines = [
        "---",
        f"date: {end_date}",
        "type: ai-news-backfill",
        f"range: {start_date} to {end_date}",
        "tags: [ai-news, zhihu, backfill]",
        "---",
        "",
        f"# AI 作者区间回补（{start_date} ~ {end_date}）",
        "",
        summary.strip(),
        "",
        "## 明细",
    ]
    if not items:
        lines.append("- 该区间未抓到可用动态。")
    else:
        for i in sorted(items, key=lambda x: x.published_at, reverse=True):
            lines.extend(
                [
                    f"### {i.author} | {i.title}",
                    f"- 发布时间: {i.published_at:%Y-%m-%d %H:%M:%S}",
                    f"- 链接: {i.url}",
                    f"- 摘要: {(i.content or '无摘要')[:260]}",
                    "",
                ]
            )

    check_cancel(cancel_event)
    report_file.write_text("\n".join(lines), encoding="utf-8")

    _emit("更新数据库索引")
    added = append_rows_with_dedupe(db_file, items, report_stem)

    return BackfillResult(total_in_range=len(items), added_to_db=added, report_file=str(report_file), db_file=str(db_file))


def main() -> None:
    p = argparse.ArgumentParser(description="回补指定日期区间知乎动态并写入 Obsidian")
    p.add_argument("--config", default="config/config.yaml")
    p.add_argument("--start", required=True, help="YYYY-MM-DD")
    p.add_argument("--end", required=True, help="YYYY-MM-DD")
    args = p.parse_args()

    result = run_backfill(args.config, args.start, args.end)
    print("回补完成:")
    print(f"- 区间动态总数: {result.total_in_range}")
    print(f"- 新增写入数据库: {result.added_to_db}")
    print(f"- 回补报告: {result.report_file}")
    print(f"- 数据库: {result.db_file}")


if __name__ == "__main__":
    main()
