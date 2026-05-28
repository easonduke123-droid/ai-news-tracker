from __future__ import annotations

from datetime import datetime
from pathlib import Path

from tracker.models import Activity, ObsidianConfig


def ensure_obsidian_storage(cfg: ObsidianConfig) -> tuple[Path, Path, Path]:
    if not (cfg.vault_path or "").strip():
        raise ValueError("请先在设置中填写你自己的 Obsidian Vault 路径。")
    if not (cfg.daily_folder or "").strip():
        raise ValueError("请先在设置中填写你自己创建的 Obsidian 日报目录。")
    if not (cfg.database_file or "").strip():
        raise ValueError("请先在设置中填写你自己创建的 Obsidian 数据库文件路径。")

    vault = Path(cfg.vault_path).expanduser()
    if not vault.exists() or not vault.is_dir():
        raise ValueError("Obsidian Vault 路径不存在，请先确认路径正确。")

    daily_dir = vault / cfg.daily_folder
    db_file = vault / cfg.database_file
    daily_dir.mkdir(parents=True, exist_ok=True)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    if not db_file.exists():
        db_file.write_text(
            "| 日期 | 平台 | 作者 | 标题 | 链接 | 日报 |\n|---|---|---|---|---|---|\n",
            encoding="utf-8",
        )
    return vault, daily_dir, db_file


def write_to_obsidian(cfg: ObsidianConfig, items: list[Activity], summary: str) -> tuple[Path, Path]:
    _, daily_dir, db_file = ensure_obsidian_storage(cfg)

    now = datetime.now()
    day_name = f"{now:%Y-%m-%d}-AI-作者追踪.md"
    day_file = daily_dir / day_name

    daily_content = _build_daily_note(now, items, summary)
    day_file.write_text(daily_content, encoding="utf-8")

    _append_database_rows(db_file, items, day_file)
    return day_file, db_file


def _build_daily_note(now: datetime, items: list[Activity], summary: str) -> str:
    lines = [
        "---",
        f"date: {now:%Y-%m-%d}",
        "type: ai-news-daily",
        "tags: [ai-news, zhihu, daily-digest]",
        "---",
        "",
        f"# AI 作者追踪日报（{now:%Y-%m-%d}）",
        "",
        summary.strip(),
        "",
        "## 新增动态明细",
    ]

    if not items:
        lines.append("- 今天没有新增动态。")
    else:
        for i in sorted(items, key=lambda x: x.published_at, reverse=True):
            lines.extend(
                [
                    f"### {i.author} | {i.title}",
                    f"- 平台: {i.platform}",
                    f"- 发布时间: {i.published_at:%Y-%m-%d %H:%M:%S}",
                    f"- 链接: {i.url}",
                    f"- 摘要: {(i.content or '无摘要')[:220]}",
                    "",
                ]
            )

    return "\n".join(lines)


def _append_database_rows(db_file: Path, items: list[Activity], day_file: Path) -> None:
    if not db_file.exists():
        db_file.write_text(
            "| 日期 | 平台 | 作者 | 标题 | 链接 | 日报 |\n|---|---|---|---|---|---|\n",
            encoding="utf-8",
        )

    if not items:
        return

    existing = db_file.read_text(encoding="utf-8")
    lines = [existing.rstrip("\n")]
    day_link = day_file.stem

    for i in sorted(items, key=lambda x: x.published_at):
        safe_title = i.title.replace("|", " ").strip()
        row = (
            f"| {i.published_at:%Y-%m-%d} | {i.platform} | {i.author} | {safe_title} "
            f"| [原文]({i.url}) | [[{day_link}]] |"
        )
        lines.append(row)

    db_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
