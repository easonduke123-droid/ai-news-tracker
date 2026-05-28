from __future__ import annotations

import hashlib
import re
from datetime import datetime
from html import unescape
from threading import Event
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

import requests

from tracker.cancel import check_cancel
from tracker.models import Activity, Source


class GenericPlatformClient:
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
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )

    def fetch_recent(self, source: Source, limit: int, cancel_event: Event | None = None) -> list[Activity]:
        check_cancel(cancel_event)
        candidates = self._feed_candidates(source)
        for url in candidates:
            check_cancel(cancel_event)
            try:
                resp = self.session.get(url, timeout=self.timeout)
                if resp.status_code >= 400:
                    continue
                items = self._parse_feed(source, url, resp.text, limit)
                if items:
                    return items
            except Exception:
                continue

        snapshot = self._fetch_profile_snapshot(source, cancel_event)
        return [snapshot] if snapshot else []

    def _feed_candidates(self, source: Source) -> list[str]:
        author = source.author.strip()
        platform = source.platform.strip().lower()
        profile = source.profile_url.strip()
        urls: list[str] = []

        if profile:
            urls.extend([profile.rstrip("/") + "/feed", profile.rstrip("/") + "/rss", profile.rstrip("/") + ".atom"])

        if platform in {"x", "twitter"} and author:
            urls.append(f"https://nitter.net/{author}/rss")
        elif platform == "github" and author:
            urls.append(f"https://github.com/{author}.atom")
        elif platform == "medium" and author:
            user = author[1:] if author.startswith("@") else author
            urls.append(f"https://medium.com/feed/@{user}")

        out: list[str] = []
        seen: set[str] = set()
        for u in urls:
            if u and u not in seen:
                seen.add(u)
                out.append(u)
        return out

    def _parse_feed(self, source: Source, feed_url: str, xml_text: str, limit: int) -> list[Activity]:
        try:
            root = ET.fromstring(xml_text)
        except Exception:
            return []

        items: list[Activity] = []
        for node in root.findall(".//item") + root.findall(".//{http://www.w3.org/2005/Atom}entry"):
            title = self._xml_text(node, ["title", "{http://www.w3.org/2005/Atom}title"]).strip()
            link = self._xml_link(node)
            content = self._xml_text(
                node,
                [
                    "description",
                    "{http://purl.org/rss/1.0/modules/content/}encoded",
                    "{http://www.w3.org/2005/Atom}summary",
                    "{http://www.w3.org/2005/Atom}content",
                ],
            )
            published_raw = self._xml_text(
                node,
                ["pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published", "{http://www.w3.org/2005/Atom}updated"],
            )
            published_at = self._parse_time(published_raw)
            plain = self._clean_text(content)
            if not title and plain:
                title = plain[:40]
            if not title:
                continue

            aid_src = link or f"{title}|{published_raw}|{plain[:120]}"
            aid = hashlib.sha1(aid_src.encode("utf-8", errors="ignore")).hexdigest()[:24]
            items.append(
                Activity(
                    activity_id=f"{source.platform}:{source.author}:{aid}",
                    platform=source.platform,
                    author=source.author,
                    title=title[:160],
                    content=plain[:1500],
                    url=link or feed_url,
                    published_at=published_at,
                    raw={"feed": feed_url},
                )
            )
            if len(items) >= max(1, min(limit, 50)):
                break
        return items

    def _fetch_profile_snapshot(self, source: Source, cancel_event: Event | None) -> Activity | None:
        check_cancel(cancel_event)
        profile_url = source.profile_url.strip() or self._build_profile_url(source.platform, source.author)
        if not profile_url:
            return None
        try:
            resp = self.session.get(profile_url, timeout=self.timeout)
            resp.raise_for_status()
        except Exception:
            return None
        check_cancel(cancel_event)

        html = resp.text or ""
        title = self._extract_title(html) or f"{source.platform} 主页"
        text = self._clean_text(self._strip_html(html))
        links = self._extract_links(profile_url, html)
        body = text[:800]
        if links:
            body += "\n\n近期链接:\n" + "\n".join(f"- {u}" for u in links[:8])

        content_for_id = f"{title}|{body[:600]}"
        aid = hashlib.sha1(content_for_id.encode("utf-8", errors="ignore")).hexdigest()[:24]
        return Activity(
            activity_id=f"web:{source.platform}:{source.author}:{aid}",
            platform=source.platform,
            author=source.author,
            title=f"{source.platform} 快照: {title}"[:180],
            content=body[:1500],
            url=profile_url,
            published_at=datetime.now(),
            raw={"mode": "snapshot"},
        )

    def _build_profile_url(self, platform: str, author: str) -> str:
        p = (platform or "").strip().lower()
        a = (author or "").strip()
        if not a:
            return ""
        if p in {"x", "twitter"}:
            return f"https://x.com/{a}"
        if p == "github":
            return f"https://github.com/{a}"
        if p == "bilibili" and a.isdigit():
            return f"https://space.bilibili.com/{a}"
        if p == "weibo" and a.isdigit():
            return f"https://weibo.com/u/{a}"
        if p == "juejin":
            return f"https://juejin.cn/user/{a}"
        return ""

    def _xml_text(self, node: ET.Element, tags: list[str]) -> str:
        for t in tags:
            e = node.find(t)
            if e is not None and e.text:
                return e.text
        return ""

    def _xml_link(self, node: ET.Element) -> str:
        for tag in ["link", "{http://www.w3.org/2005/Atom}link"]:
            e = node.find(tag)
            if e is None:
                continue
            href = e.attrib.get("href", "")
            if href:
                return href
            if e.text and e.text.startswith("http"):
                return e.text
        return ""

    def _parse_time(self, raw: str) -> datetime:
        from dateutil import parser as date_parser

        if not raw:
            return datetime.now()
        try:
            return date_parser.parse(raw)
        except Exception:
            return datetime.now()

    def _extract_title(self, html: str) -> str:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
        if not m:
            return ""
        return self._clean_text(m.group(1))

    def _strip_html(self, html: str) -> str:
        html = re.sub(r"<script\b[^>]*>.*?</script>", " ", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<style\b[^>]*>.*?</style>", " ", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<[^>]+>", " ", html)
        return html

    def _extract_links(self, base_url: str, html: str) -> list[str]:
        base_host = urlparse(base_url).netloc.lower()
        hrefs = re.findall(r'href=["\'](.*?)["\']', html, flags=re.IGNORECASE)
        out: list[str] = []
        seen: set[str] = set()
        for h in hrefs:
            if h.startswith("#") or h.startswith("javascript:"):
                continue
            u = urljoin(base_url, h)
            if not u.startswith("http"):
                continue
            host = urlparse(u).netloc.lower()
            if base_host and host and host != base_host:
                continue
            if u not in seen:
                seen.add(u)
                out.append(u)
            if len(out) >= 12:
                break
        return out

    def _clean_text(self, text: str) -> str:
        text = unescape(text or "")
        text = re.sub(r"\s+", " ", text).strip()
        return text
