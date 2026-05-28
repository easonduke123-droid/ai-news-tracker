from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class Source:
    platform: str
    author: str
    member_token: str
    profile_url: str
    description: str
    active: bool = True


@dataclass(slots=True)
class AppConfig:
    scan_limit_per_author: int
    openai_model: str
    enable_ai_summary: bool


@dataclass(slots=True)
class SchedulerConfig:
    hour: int
    minute: int
    timezone: str


@dataclass(slots=True)
class ObsidianConfig:
    vault_path: str
    daily_folder: str
    database_file: str


@dataclass(slots=True)
class NotificationConfig:
    enabled: bool
    toast_title: str


@dataclass(slots=True)
class StorageConfig:
    sqlite_path: str


@dataclass(slots=True)
class Settings:
    app: AppConfig
    scheduler: SchedulerConfig
    obsidian: ObsidianConfig
    notification: NotificationConfig
    storage: StorageConfig
    sources: list[Source]


@dataclass(slots=True)
class Activity:
    activity_id: str
    platform: str
    author: str
    title: str
    content: str
    url: str
    published_at: datetime
    raw: dict[str, Any]
