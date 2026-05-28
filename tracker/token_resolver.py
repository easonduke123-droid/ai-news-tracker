from __future__ import annotations

import re
from dataclasses import dataclass
from threading import Event
from typing import Callable

import requests

from tracker.cancel import check_cancel
from tracker.models import Settings


@dataclass(slots=True)
class ResolveResult:
    resolved: int
    unresolved: int
    details: list[str]


ProgressCallback = Callable[[str], None]


def _extract_token_from_url(url: str) -> str:
    m = re.search(r"https?://www\.zhihu\.com/people/([^/?#]+)", url or "")
    return m.group(1) if m else ""


def _author_aliases(author: str) -> list[str]:
    aliases: list[str] = []
    for a in re.split(r"[\s/|,，、]+", author):
        a = a.strip()
        if a:
            aliases.append(a)
    compact = re.sub(r"\s+", "", author).strip()
    if compact and compact not in aliases:
        aliases.append(compact)
    return aliases


def _score_candidate(author: str, token: str, title: str, body: str, href: str, member_name: str, headline: str) -> int:
    text = f"{title} {body} {href} {member_name} {headline}".lower()
    score = 0
    author_lower = author.lower().strip()
    if author_lower and author_lower in text:
        score += 120
    for alias in _author_aliases(author):
        alias_l = alias.lower()
        if len(alias_l) >= 2 and alias_l in text:
            score += 30
        if token and alias_l == token.lower():
            score += 40
    if token and token.lower() in text:
        score += 10
    if "/people/" in href:
        score += 20
    return score


def _fetch_member_info(token: str, session: requests.Session, cache: dict[str, tuple[str, str, str]]) -> tuple[str, str, str]:
    if not token:
        return "", "", ""
    if token in cache:
        return cache[token]
    url = f"https://www.zhihu.com/api/v4/members/{token}"
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            cache[token] = ("", "", "")
            return "", "", ""
        j = r.json()
        name = str(j.get("name") or "")
        headline = str(j.get("headline") or "")
        url_token = str(j.get("url_token") or token)
        cache[token] = (name, headline, url_token)
        return cache[token]
    except Exception:
        cache[token] = ("", "", "")
        return "", "", ""


def _is_confident_match(author: str, token: str, member_name: str, headline: str) -> bool:
    hay = f"{member_name} {headline} {token}".lower()
    compact_author = re.sub(r"\s+", "", author).lower()
    if compact_author and compact_author in hay:
        return True

    for alias in _author_aliases(author):
        alias = alias.strip()
        if not alias:
            continue
        if re.search(r"[a-zA-Z]", alias):
            if len(alias) >= 3 and alias.lower() in hay:
                return True
        else:
            if len(alias) >= 2 and alias in f"{member_name}{headline}":
                return True
    return False


def _search_token_by_author(
    author: str,
    session: requests.Session,
    cache: dict[str, tuple[str, str, str]],
    cancel_event: Event | None,
) -> tuple[str, str]:
    try:
        from ddgs import DDGS
    except Exception:
        return "", ""

    check_cancel(cancel_event)
    aliases = _author_aliases(author)
    queries = [f"site:zhihu.com/people {author}", f"{author} 知乎"]
    for alias in aliases:
        if alias and alias != author:
            queries.append(f"site:zhihu.com/people {alias}")
            queries.append(f"{alias} 知乎")

    unique_queries: list[str] = []
    seen_query: set[str] = set()
    for q in queries:
        q = q.strip()
        if q and q not in seen_query:
            seen_query.add(q)
            unique_queries.append(q)

    best_score = -1
    best_token = ""
    best_url = ""
    seen_token: set[str] = set()

    ddgs = DDGS()
    for q in unique_queries:
        check_cancel(cancel_event)
        results: list[dict] = []
        for backend in ("duckduckgo", "auto"):
            try:
                results = ddgs.text(q, max_results=8, backend=backend)
            except Exception:
                results = []
            if results:
                break

        for r in results:
            check_cancel(cancel_event)
            href = str(r.get("href") or "")
            title = str(r.get("title") or "")
            body = str(r.get("body") or "")

            raw_token = _extract_token_from_url(href)
            if not raw_token or raw_token in seen_token:
                continue
            seen_token.add(raw_token)

            member_name, headline, url_token = _fetch_member_info(raw_token, session, cache)
            token_for_check = url_token or raw_token
            if not _is_confident_match(author, token_for_check, member_name, headline):
                continue

            score = _score_candidate(author, token_for_check, title, body, href, member_name, headline)
            if score > best_score:
                best_score = score
                best_token = token_for_check
                best_url = f"https://www.zhihu.com/people/{token_for_check}"

    if best_score < 35:
        return "", ""
    return best_token, best_url


def auto_resolve_member_tokens(
    settings: Settings,
    cancel_event: Event | None = None,
    progress_cb: ProgressCallback | None = None,
) -> ResolveResult:
    def _emit(msg: str) -> None:
        if progress_cb is not None:
            progress_cb(msg)

    resolved = 0
    unresolved = 0
    details: list[str] = []

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": "https://www.zhihu.com/"})
    member_cache: dict[str, tuple[str, str, str]] = {}

    for s in settings.sources:
        check_cancel(cancel_event)
        if not s.active or s.platform.lower() != "zhihu":
            continue
        _emit(f"校验中：{s.author}")

        # Step 1: 已有 token 时优先校验；若接口不可达，不误清空。
        if s.member_token:
            name, headline, url_token = _fetch_member_info(s.member_token, session, member_cache)
            if name or headline or url_token:
                verified_token = url_token or s.member_token
                if _is_confident_match(s.author, verified_token, name, headline):
                    if s.member_token != verified_token:
                        s.member_token = verified_token
                        s.profile_url = f"https://www.zhihu.com/people/{verified_token}"
                        details.append(f"{s.author}: token 归一化为 {verified_token}")
                    continue
                details.append(f"{s.author}: 现有 token 疑似错绑，已清空后重试")
                s.member_token = ""
            else:
                details.append(f"{s.author}: 现有 token 暂无法验证，先保留")
                continue

        # Step 2: 从主页 URL 提取并校验
        if not s.member_token and s.profile_url:
            token = _extract_token_from_url(s.profile_url)
            if token:
                name, headline, url_token = _fetch_member_info(token, session, member_cache)
                verified_token = url_token or token
                if _is_confident_match(s.author, verified_token, name, headline):
                    s.member_token = verified_token
                    s.profile_url = f"https://www.zhihu.com/people/{verified_token}"
                    resolved += 1
                    details.append(f"{s.author}: 从 profile_url 提取 token={verified_token}")
                    continue

        # Step 3: 搜索兜底
        token, url = _search_token_by_author(s.author, session, member_cache, cancel_event)
        if token:
            s.member_token = token
            s.profile_url = url
            resolved += 1
            details.append(f"{s.author}: 自动匹配 token={token}")
        else:
            unresolved += 1
            details.append(f"{s.author}: 未匹配到 token")

    return ResolveResult(resolved=resolved, unresolved=unresolved, details=details)
