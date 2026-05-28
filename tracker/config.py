from __future__ import annotations

import os
from pathlib import Path

import yaml

from tracker.models import (
    AppConfig,
    NotificationConfig,
    ObsidianConfig,
    SchedulerConfig,
    Settings,
    Source,
    StorageConfig,
)


def _to_bool(value: object, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def _default_sqlite_path() -> str:
    base = os.getenv("LOCALAPPDATA") or str(Path.home())
    p = Path(base) / "AI-News-Tracker" / "data" / "tracker_state.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def _normalize_sqlite_path(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return _default_sqlite_path()

    p = Path(raw).expanduser()
    if p.is_dir():
        p = p / "tracker_state.db"

    if not p.is_absolute():
        return _default_sqlite_path()

    return str(p)


def load_settings(path: str) -> Settings:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return parse_settings(data)


def parse_settings(data: dict) -> Settings:
    data = data or {}
    app = data.get("app") or {}
    scheduler = data.get("scheduler") or {}
    obsidian = data.get("obsidian") or {}
    notification = data.get("notification") or {}
    storage = data.get("storage") or {}

    sources: list[Source] = []
    for s in data.get("sources", []) or []:
        if not isinstance(s, dict):
            continue
        platform = str(s.get("platform", "zhihu") or "zhihu").strip() or "zhihu"
        author = str(s.get("author", "") or "").strip()
        member_token = str(s.get("member_token", "") or "").strip()
        profile_url = str(s.get("profile_url", "") or "").strip()
        description = str(s.get("description", "") or "").strip()
        active = _to_bool(s.get("active", True), True)
        if not any([author, member_token, profile_url, description]):
            continue
        sources.append(
            Source(
                platform=platform,
                author=author or "未命名作者",
                member_token=member_token,
                profile_url=profile_url,
                description=description,
                active=active,
            )
        )

    return Settings(
        app=AppConfig(
            scan_limit_per_author=int(app.get("scan_limit_per_author", 20)),
            openai_model=str(app.get("openai_model", "gpt-4.1-mini")),
            enable_ai_summary=_to_bool(app.get("enable_ai_summary", True), True),
        ),
        scheduler=SchedulerConfig(
            hour=int(scheduler.get("hour", 9)),
            minute=int(scheduler.get("minute", 0)),
            timezone=str(scheduler.get("timezone", "Asia/Shanghai")),
        ),
        obsidian=ObsidianConfig(
            vault_path=str(obsidian.get("vault_path", "") or "").strip(),
            daily_folder=str(obsidian.get("daily_folder", "") or "").strip(),
            database_file=str(obsidian.get("database_file", "") or "").strip(),
        ),
        notification=NotificationConfig(
            enabled=_to_bool(notification.get("enabled", True), True),
            toast_title=str(notification.get("toast_title", "AI News Tracker")),
        ),
        storage=StorageConfig(sqlite_path=_normalize_sqlite_path(storage.get("sqlite_path"))),
        sources=sources,
    )


def settings_to_dict(settings: Settings) -> dict:
    return {
        "app": {
            "scan_limit_per_author": settings.app.scan_limit_per_author,
            "openai_model": settings.app.openai_model,
            "enable_ai_summary": settings.app.enable_ai_summary,
        },
        "scheduler": {
            "hour": settings.scheduler.hour,
            "minute": settings.scheduler.minute,
            "timezone": settings.scheduler.timezone,
        },
        "obsidian": {
            "vault_path": settings.obsidian.vault_path,
            "daily_folder": settings.obsidian.daily_folder,
            "database_file": settings.obsidian.database_file,
        },
        "notification": {
            "enabled": settings.notification.enabled,
            "toast_title": settings.notification.toast_title,
        },
        "storage": {
            "sqlite_path": settings.storage.sqlite_path,
        },
        "sources": [
            {
                "platform": s.platform,
                "author": s.author,
                "member_token": s.member_token,
                "profile_url": s.profile_url,
                "description": s.description,
                "active": s.active,
            }
            for s in settings.sources
        ],
    }


def save_settings(path: str, settings: Settings) -> None:
    data = settings_to_dict(settings)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
