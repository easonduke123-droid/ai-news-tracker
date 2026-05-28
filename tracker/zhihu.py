from __future__ import annotations

from datetime import datetime
from threading import Event
from typing import Any

import requests
from dateutil import parser as date_parser

from tracker.cancel import check_cancel
from tracker.models import Activity, Source


class ZhihuClient:
    BASE_URL = "https://www.zhihu.com/api/v4/members/{token}/activities"

    def __init__(self, timeout: int = 20):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.zhihu.com/",
            }
        )

    def fetch_recent(self, source: Source, limit: int, cancel_event: Event | None = None) -> list[Activity]:
        if not source.member_token:
            return []

        check_cancel(cancel_event)
        params = {"limit": max(1, min(limit, 50))}
        url = self.BASE_URL.format(token=source.member_token)
        resp = self.session.get(url, params=params, timeout=self.timeout)
        resp.raise_for_status()
        check_cancel(cancel_event)

        payload = resp.json()
        items = payload.get("data", [])
        activities: list[Activity] = []
        for item in items:
            activity = self._to_activity(source, item)
            if activity is not None:
                activities.append(activity)
        return activities

    def _to_activity(self, source: Source, item: dict[str, Any]) -> Activity | None:
        target = item.get("target", {})
        title = self._pick_title(item, target)
        content = self._pick_content(item, target)
        published_at = self._pick_time(item, target)
        url = self._pick_url(item, target)
        raw_id = str(item.get("id") or f"{source.member_token}:{published_at.isoformat()}:{title}")

        if not title:
            return None

        return Activity(
            activity_id=f"zhihu:{source.member_token}:{raw_id}",
            platform="zhihu",
            author=source.author,
            title=title.strip(),
            content=content.strip(),
            url=url,
            published_at=published_at,
            raw=item,
        )

    def _pick_title(self, item: dict[str, Any], target: dict[str, Any]) -> str:
        verb = item.get("verb", "")
        t = target.get("type", "")

        if t == "answer":
            q = (target.get("question") or {}).get("title", "")
            return f"回答：{q}" if q else "发布回答"
        if t == "article":
            return target.get("title", "") or "发布文章"
        if t == "pin":
            snippet = target.get("excerpt_title") or target.get("excerpt", "")
            snippet = (snippet or "").replace("\n", " ").strip()
            return f"想法：{snippet[:40]}" if snippet else "发布想法"
        if t == "question":
            return target.get("title", "") or "提出问题"

        fallback = target.get("title") or target.get("name") or "动态更新"
        if verb:
            return f"{verb}: {fallback}"
        return fallback

    def _pick_content(self, item: dict[str, Any], target: dict[str, Any]) -> str:
        parts = []
        for key in ["excerpt", "content", "detail_text"]:
            val = target.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
        for key in ["action_text", "reason"]:
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
        joined = "\n".join(parts).replace("\u200b", " ").strip()
        return joined[:1500]

    def _pick_time(self, item: dict[str, Any], target: dict[str, Any]) -> datetime:
        candidates = [
            target.get("updated_time"),
            target.get("created"),
            item.get("created_time"),
            item.get("created"),
        ]
        for c in candidates:
            if c is None:
                continue
            if isinstance(c, (int, float)):
                return datetime.fromtimestamp(int(c))
            if isinstance(c, str):
                try:
                    return date_parser.parse(c)
                except Exception:
                    pass
        return datetime.now()

    def _pick_url(self, item: dict[str, Any], target: dict[str, Any]) -> str:
        for c in [target.get("url"), item.get("target_url"), item.get("url")]:
            if isinstance(c, str) and c.startswith("http"):
                return c.replace("api.zhihu.com", "www.zhihu.com")
        return "https://www.zhihu.com/"
