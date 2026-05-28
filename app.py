from __future__ import annotations

import argparse
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from tracker.config import load_settings, save_settings
from tracker.pipeline import run_once
from tracker.token_resolver import auto_resolve_member_tokens


DEFAULT_CONFIG = "config/config.yaml"
EXAMPLE_CONFIG = "config/config.example.yaml"


def cmd_init() -> None:
    target = Path(DEFAULT_CONFIG)
    src = Path(EXAMPLE_CONFIG)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        print(f"配置已存在: {target}")
        return
    target.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"已生成配置模板: {target}")


def cmd_resolve(config_path: str) -> None:
    settings = load_settings(config_path)
    rr = auto_resolve_member_tokens(settings)
    save_settings(config_path, settings)
    print("自动补全 member_token 完成:")
    print(f"- 新补全: {rr.resolved}")
    print(f"- 仍缺失: {rr.unresolved}")
    for line in rr.details:
        print(f"  - {line}")


def cmd_run_once(config_path: str, auto_resolve: bool = False) -> None:
    settings = load_settings(config_path)
    if auto_resolve:
        rr = auto_resolve_member_tokens(settings)
        save_settings(config_path, settings)
        print(f"自动补全 token: 新补全 {rr.resolved}，仍缺失 {rr.unresolved}")

    result = run_once(settings)
    print("扫描完成:")
    print(f"- 新增动态: {result['new_count']}")
    print(f"- 覆盖作者: {result['author_count']}")
    print(f"- 作者分布: {result['author_breakdown'] or '无'}")
    print(f"- 日报文件: {result['daily_note']}")
    print(f"- 数据库文件: {result['database']}")
    print(f"- 跳过源数量: {result['skipped_sources']}")


def cmd_schedule(config_path: str, auto_resolve: bool = False) -> None:
    settings = load_settings(config_path)

    scheduler = BlockingScheduler(timezone=settings.scheduler.timezone)
    scheduler.add_job(
        lambda: cmd_run_once(config_path, auto_resolve=auto_resolve),
        CronTrigger(hour=settings.scheduler.hour, minute=settings.scheduler.minute),
        id="ai_news_daily_job",
        replace_existing=True,
    )

    print(
        "定时任务已启动: "
        f"每天 {settings.scheduler.hour:02d}:{settings.scheduler.minute:02d} "
        f"({settings.scheduler.timezone})"
    )
    cmd_run_once(config_path, auto_resolve=auto_resolve)
    scheduler.start()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="AI 作者动态追踪器")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="生成配置模板")

    p_resolve = sub.add_parser("resolve-tokens", help="自动补全缺失的 member_token 并写回配置")
    p_resolve.add_argument("--config", default=DEFAULT_CONFIG)

    p_once = sub.add_parser("run-once", help="立即执行一次扫描")
    p_once.add_argument("--config", default=DEFAULT_CONFIG)
    p_once.add_argument("--auto-resolve", action="store_true", help="扫描前自动补全 token")

    p_schedule = sub.add_parser("schedule", help="按配置每天定时扫描")
    p_schedule.add_argument("--config", default=DEFAULT_CONFIG)
    p_schedule.add_argument("--auto-resolve", action="store_true", help="每次扫描前自动补全 token")

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "init":
        cmd_init()
    elif args.command == "resolve-tokens":
        cmd_resolve(args.config)
    elif args.command == "run-once":
        cmd_run_once(args.config, auto_resolve=args.auto_resolve)
    elif args.command == "schedule":
        cmd_schedule(args.config, auto_resolve=args.auto_resolve)
    else:
        parser.error("unknown command")


if __name__ == "__main__":
    main()
