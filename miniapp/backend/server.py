from __future__ import annotations

import os
import re
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, jsonify, request

from backfill_range import run_backfill
from tracker.config import load_settings, save_settings
from tracker.models import AppConfig, NotificationConfig, ObsidianConfig, SchedulerConfig, Settings, Source, StorageConfig
from tracker.pipeline import run_once
from tracker.token_resolver import auto_resolve_member_tokens

BASE_DIR = Path(__file__).resolve().parents[2]
CONFIG_PATH = BASE_DIR / "config" / "config.yaml"
API_KEY = os.getenv("MINIAPP_API_KEY", "")

app = Flask(__name__)
scheduler = BackgroundScheduler()
state_lock = threading.Lock()
last_result: dict[str, Any] | None = None
last_error: str | None = None


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def require_auth() -> tuple[bool, tuple[Any, int] | None]:
    if not API_KEY:
        return True, None
    client_key = request.headers.get("X-API-Key", "")
    if client_key != API_KEY:
        return False, (jsonify({"ok": False, "error": "unauthorized"}), 401)
    return True, None


def parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def normalize_source(raw: dict[str, Any]) -> Source | None:
    platform = str(raw.get("platform", "zhihu")).strip() or "zhihu"
    author = str(raw.get("author", "")).strip()
    member_token = str(raw.get("member_token", "")).strip()
    profile_url = str(raw.get("profile_url", "")).strip()
    description = str(raw.get("description", "")).strip()
    active = parse_bool(raw.get("active", True), True)

    if not any([author, member_token, profile_url, description]):
        return None

    if not member_token and profile_url:
        m = re.search(r"zhihu\.com/people/([^/?#]+)", profile_url)
        if m:
            member_token = m.group(1)

    return Source(
        platform=platform,
        author=author or "未命名作者",
        member_token=member_token,
        profile_url=profile_url,
        description=description,
        active=active,
    )


def source_key(s: Source) -> tuple[str, str]:
    platform = s.platform.strip().lower()
    uniq = s.member_token.strip().lower() or s.profile_url.strip().lower() or s.author.strip().lower()
    return platform, uniq


def parse_import_text(text: str) -> list[Source]:
    import yaml

    text = (text or "").strip()
    if not text:
        return []

    parsed: list[Source] = []

    loaded = None
    try:
        loaded = yaml.safe_load(text)
    except Exception:
        loaded = None

    if isinstance(loaded, dict):
        loaded = loaded.get("sources")

    if isinstance(loaded, list):
        for row in loaded:
            if isinstance(row, dict):
                src = normalize_source(row)
                if src:
                    parsed.append(src)
        if parsed:
            return parsed

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[|,\t]", line)]
        raw = {
            "author": parts[0] if len(parts) > 0 else "",
            "member_token": parts[1] if len(parts) > 1 else "",
            "description": parts[2] if len(parts) > 2 else "",
            "profile_url": parts[3] if len(parts) > 3 else "",
            "platform": parts[4] if len(parts) > 4 else "zhihu",
            "active": parse_bool(parts[5], True) if len(parts) > 5 else True,
        }
        src = normalize_source(raw)
        if src:
            parsed.append(src)

    return parsed


def settings_to_json(settings: Settings) -> dict[str, Any]:
    return {
        "app": asdict(settings.app),
        "scheduler": asdict(settings.scheduler),
        "obsidian": asdict(settings.obsidian),
        "notification": asdict(settings.notification),
        "storage": asdict(settings.storage),
        "sources": [asdict(s) for s in settings.sources],
    }


def settings_from_payload(payload: dict[str, Any], current: Settings) -> Settings:
    app_cfg = payload.get("app", {})
    scheduler_cfg = payload.get("scheduler", {})
    obsidian_cfg = payload.get("obsidian", {})
    notification_cfg = payload.get("notification", {})
    storage_cfg = payload.get("storage", {})

    raw_sources = payload.get("sources", [])
    sources: list[Source] = []
    for s in raw_sources:
        if isinstance(s, dict):
            src = normalize_source(s)
            if src:
                sources.append(src)

    if not sources:
        sources = current.sources

    return Settings(
        app=AppConfig(
            scan_limit_per_author=int(app_cfg.get("scan_limit_per_author", current.app.scan_limit_per_author)),
            openai_model=str(app_cfg.get("openai_model", current.app.openai_model)),
            enable_ai_summary=parse_bool(app_cfg.get("enable_ai_summary", current.app.enable_ai_summary), True),
        ),
        scheduler=SchedulerConfig(
            hour=int(scheduler_cfg.get("hour", current.scheduler.hour)),
            minute=int(scheduler_cfg.get("minute", current.scheduler.minute)),
            timezone=str(scheduler_cfg.get("timezone", current.scheduler.timezone)),
        ),
        obsidian=ObsidianConfig(
            vault_path=str(obsidian_cfg.get("vault_path", current.obsidian.vault_path)),
            daily_folder=str(obsidian_cfg.get("daily_folder", current.obsidian.daily_folder)),
            database_file=str(obsidian_cfg.get("database_file", current.obsidian.database_file)),
        ),
        notification=NotificationConfig(
            enabled=parse_bool(notification_cfg.get("enabled", current.notification.enabled), True),
            toast_title=str(notification_cfg.get("toast_title", current.notification.toast_title)),
        ),
        storage=StorageConfig(
            sqlite_path=str(storage_cfg.get("sqlite_path", current.storage.sqlite_path)),
        ),
        sources=sources,
    )


def merge_sources(existing: list[Source], incoming: list[Source]) -> tuple[list[Source], int]:
    merged = list(existing)
    seen = {source_key(s) for s in existing}
    added = 0
    for src in incoming:
        k = source_key(src)
        if k in seen:
            continue
        seen.add(k)
        merged.append(src)
        added += 1
    return merged, added


def execute_run_once() -> dict[str, Any]:
    global last_result, last_error
    with state_lock:
        settings = load_settings(str(CONFIG_PATH))
        result = run_once(settings)
        last_result = result
        last_error = None
        return result


def scheduled_run() -> None:
    global last_error
    try:
        execute_run_once()
    except Exception as e:
        last_error = str(e)


def reload_schedule() -> None:
    settings = load_settings(str(CONFIG_PATH))
    scheduler.remove_all_jobs()
    scheduler.add_job(
        func=scheduled_run,
        trigger=CronTrigger(
            hour=settings.scheduler.hour,
            minute=settings.scheduler.minute,
            timezone=settings.scheduler.timezone,
        ),
        id="miniapp_daily_job",
        replace_existing=True,
    )


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "time": now_str()})


@app.get("/api/config")
def get_config():
    ok, resp = require_auth()
    if not ok:
        return resp
    settings = load_settings(str(CONFIG_PATH))
    return jsonify({"ok": True, "config": settings_to_json(settings)})


@app.post("/api/config")
def set_config():
    ok, resp = require_auth()
    if not ok:
        return resp
    payload = request.get_json(silent=True) or {}
    current = load_settings(str(CONFIG_PATH))
    updated = settings_from_payload(payload, current)
    save_settings(str(CONFIG_PATH), updated)
    reload_schedule()
    return jsonify({"ok": True, "message": "config_saved"})


@app.post("/api/sources/import")
def import_sources():
    ok, resp = require_auth()
    if not ok:
        return resp
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text", ""))
    incoming = parse_import_text(text)

    settings = load_settings(str(CONFIG_PATH))
    merged, added = merge_sources(settings.sources, incoming)
    settings.sources = merged
    rr = auto_resolve_member_tokens(settings)
    save_settings(str(CONFIG_PATH), settings)
    reload_schedule()

    return jsonify(
        {
            "ok": True,
            "parsed": len(incoming),
            "added": added,
            "resolved": rr.resolved,
            "unresolved": rr.unresolved,
            "details": rr.details,
        }
    )


@app.post("/api/sources/resolve")
def resolve_tokens():
    ok, resp = require_auth()
    if not ok:
        return resp
    settings = load_settings(str(CONFIG_PATH))
    rr = auto_resolve_member_tokens(settings)
    save_settings(str(CONFIG_PATH), settings)
    reload_schedule()
    return jsonify({"ok": True, "resolved": rr.resolved, "unresolved": rr.unresolved, "details": rr.details})


@app.post("/api/run-once")
def run_once_api():
    ok, resp = require_auth()
    if not ok:
        return resp
    payload = request.get_json(silent=True) or {}
    auto_resolve = parse_bool(payload.get("auto_resolve", True), True)

    settings = load_settings(str(CONFIG_PATH))
    rr_info: dict[str, Any] = {"resolved": 0, "unresolved": 0}
    if auto_resolve:
        rr = auto_resolve_member_tokens(settings)
        save_settings(str(CONFIG_PATH), settings)
        rr_info = {"resolved": rr.resolved, "unresolved": rr.unresolved}

    result = execute_run_once()
    return jsonify({"ok": True, "resolve": rr_info, "result": result})


@app.post("/api/backfill")
def backfill_api():
    ok, resp = require_auth()
    if not ok:
        return resp
    payload = request.get_json(silent=True) or {}
    start = str(payload.get("start", "")).strip()
    end = str(payload.get("end", "")).strip()
    if not start or not end:
        return jsonify({"ok": False, "error": "start/end required"}), 400

    result = run_backfill(str(CONFIG_PATH), start, end)
    return jsonify(
        {
            "ok": True,
            "total_in_range": result.total_in_range,
            "added_to_db": result.added_to_db,
            "report_file": result.report_file,
            "db_file": result.db_file,
        }
    )


@app.get("/api/status")
def status_api():
    ok, resp = require_auth()
    if not ok:
        return resp
    settings = load_settings(str(CONFIG_PATH))
    return jsonify(
        {
            "ok": True,
            "time": now_str(),
            "last_result": last_result,
            "last_error": last_error,
            "scheduler": asdict(settings.scheduler),
            "obsidian": asdict(settings.obsidian),
            "source_count": len(settings.sources),
            "active_source_count": len([s for s in settings.sources if s.active]),
        }
    )


def create_app() -> Flask:
    if not scheduler.running:
        scheduler.start()
    reload_schedule()
    return app


if __name__ == "__main__":
    create_app()
    host = os.getenv("MINIAPP_HOST", "0.0.0.0")
    port = int(os.getenv("MINIAPP_PORT", "7070"))
    app.run(host=host, port=port, debug=False)
