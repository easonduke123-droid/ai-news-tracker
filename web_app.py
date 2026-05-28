from __future__ import annotations

import re
import threading
from pathlib import Path

import yaml
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, flash, get_flashed_messages, redirect, render_template_string, request, url_for

from tracker.config import load_settings, save_settings
from tracker.models import AppConfig, NotificationConfig, ObsidianConfig, SchedulerConfig, Settings, Source, StorageConfig
from tracker.obsidian import ensure_obsidian_storage
from tracker.pipeline import run_once
from tracker.token_resolver import auto_resolve_member_tokens

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config" / "config.yaml"
EXAMPLE_PATH = BASE_DIR / "config" / "config.example.yaml"

app = Flask(__name__)
app.secret_key = "ai-news-web-ui"

scheduler = BackgroundScheduler()
state_lock = threading.Lock()
last_result: dict[str, str | int] | None = None
last_error: str | None = None

HTML = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI 作者动态追踪器</title>
  <style>
    :root {
      --bg: #f7f3ea;
      --card: #fffaf1;
      --line: #d4c8b0;
      --ink: #2f2a22;
      --accent: #1b7f5f;
      --accent-2: #c25b2d;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Microsoft YaHei UI", "PingFang SC", sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at 20% -10%, #e8dcc5 0 30%, transparent 40%),
        radial-gradient(circle at 100% 0%, #dfd1bb 0 20%, transparent 35%),
        var(--bg);
    }
    .wrap { max-width: 1100px; margin: 20px auto 80px; padding: 0 16px; }
    .card {
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 16px;
      margin-bottom: 14px;
      box-shadow: 0 6px 14px rgba(64, 48, 18, 0.06);
    }
    h1 { margin: 0 0 8px; }
    h2 { margin: 4px 0 12px; font-size: 18px; }
    .row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 10px; }
    .row-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 10px; }
    label { font-size: 12px; opacity: 0.85; display: block; margin-bottom: 4px; }
    input, select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 8px;
      font-size: 14px;
      background: #fff;
    }
    textarea {
      width: 100%;
      min-height: 140px;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 8px;
      font-size: 13px;
      background: #fff;
      font-family: Consolas, "Microsoft YaHei UI", monospace;
    }
    table { width: 100%; border-collapse: collapse; }
    th, td { border: 1px solid var(--line); padding: 8px; font-size: 13px; vertical-align: top; }
    th { background: #efe4cf; }
    .btns { display: flex; gap: 10px; flex-wrap: wrap; }
    button {
      border: 0;
      border-radius: 9px;
      padding: 10px 14px;
      cursor: pointer;
      color: #fff;
      background: var(--accent);
    }
    button.secondary { background: #5c6f91; }
    button.warn { background: var(--accent-2); }
    .tip { font-size: 13px; opacity: 0.85; }
    .flash { padding: 10px; border-radius: 8px; margin-bottom: 10px; background: #e8f8ee; border: 1px solid #9fd6b0; }
    .error { background: #ffe9e9; border: 1px solid #f2aaaa; }
    .mono { font-family: Consolas, monospace; font-size: 13px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>AI 作者动态追踪器</h1>
      <div class="tip">网页维护配置、每日自动扫描、结果写入 Obsidian。</div>
    </div>

    {% for msg in messages %}
      <div class="flash">{{ msg }}</div>
    {% endfor %}
    {% if last_error %}
      <div class="flash error">最近一次执行错误: {{ last_error }}</div>
    {% endif %}

    <form method="post" action="{{ url_for('import_sources') }}">
      <div class="card">
        <h2>导入作者清单</h2>
        <div class="tip">支持 JSON/YAML 或逐行文本导入，自动去重并新增到当前清单。</div>
        <textarea name="import_text" placeholder='示例1(JSON): [{"platform":"zhihu","author":"示例作者","member_token":"<your-member-token>"}]
示例2(逐行-旧): 示例作者|<your-member-token>|示例描述|https://www.zhihu.com/people/<your-member-token>|zhihu|true
示例3(逐行-新): github|openai|https://github.com/openai'></textarea>
        <div class="btns" style="margin-top:10px;">
          <button type="submit">导入并自动新增</button>
        </div>
      </div>
    </form>

    <form method="post" action="{{ url_for('save') }}">
      <div class="card">
        <h2>基础设置</h2>
        <div class="row">
          <div><label>每作者抓取上限</label><input type="number" name="scan_limit_per_author" value="{{ settings.app.scan_limit_per_author }}" /></div>
          <div><label>OpenAI 模型</label><input name="openai_model" value="{{ settings.app.openai_model }}" /></div>
          <div>
            <label>AI 总结</label>
            <select name="enable_ai_summary">
              <option value="true" {% if settings.app.enable_ai_summary %}selected{% endif %}>启用</option>
              <option value="false" {% if not settings.app.enable_ai_summary %}selected{% endif %}>关闭</option>
            </select>
          </div>
          <div><label>状态库 sqlite 路径</label><input name="sqlite_path" value="{{ settings.storage.sqlite_path }}" /></div>
        </div>

        <div class="row">
          <div><label>定时小时</label><input type="number" name="hour" min="0" max="23" value="{{ settings.scheduler.hour }}" /></div>
          <div><label>定时分钟</label><input type="number" name="minute" min="0" max="59" value="{{ settings.scheduler.minute }}" /></div>
          <div><label>时区</label><input name="timezone" value="{{ settings.scheduler.timezone }}" /></div>
          <div><label>通知标题</label><input name="toast_title" value="{{ settings.notification.toast_title }}" /></div>
        </div>

        <div class="row-2">
          <div><label>Obsidian Vault 路径</label><input name="vault_path" placeholder="请填写你自己的 Obsidian Vault 路径，例如 D:/MyObsidianVault" value="{{ settings.obsidian.vault_path }}" /></div>
          <div><label>日报目录</label><input name="daily_folder" placeholder="请填写日报目录（保存后自动创建），例如 AI-News/Daily" value="{{ settings.obsidian.daily_folder }}" /></div>
        </div>
        <div class="row-2">
          <div><label>数据库文件</label><input name="database_file" placeholder="请填写数据库文件路径（保存后自动创建），例如 AI-News/AI-News-DB.md" value="{{ settings.obsidian.database_file }}" /></div>
          <div>
            <label>通知开关</label>
            <select name="notification_enabled">
              <option value="true" {% if settings.notification.enabled %}selected{% endif %}>启用</option>
              <option value="false" {% if not settings.notification.enabled %}selected{% endif %}>关闭</option>
            </select>
          </div>
        </div>
        <div class="tip">提示：日报目录和数据库文件用于日报与数据存储，建议放在 Obsidian 的报告目录中。</div>
      </div>

      <div class="card">
        <h2>作者清单</h2>
        <table id="source-table">
          <thead>
            <tr>
              <th>平台</th><th>作者</th><th>member_token</th><th>主页</th><th>描述</th><th>启用</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            {% for s in settings.sources %}
            <tr>
              <td><input name="source_platform" value="{{ s.platform }}" /></td>
              <td><input name="source_author" value="{{ s.author }}" /></td>
              <td><input name="source_member_token" value="{{ s.member_token }}" /></td>
              <td><input name="source_profile_url" value="{{ s.profile_url }}" /></td>
              <td><input name="source_description" value="{{ s.description }}" /></td>
              <td>
                <select name="source_active">
                  <option value="true" {% if s.active %}selected{% endif %}>是</option>
                  <option value="false" {% if not s.active %}selected{% endif %}>否</option>
                </select>
              </td>
              <td><button type="button" class="warn" onclick="removeRow(this)">删除</button></td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
        <div class="btns" style="margin-top:10px;">
          <button type="button" class="secondary" onclick="addRow()">新增作者</button>
          <button type="submit">保存配置</button>
        </div>
      </div>
    </form>

    <div class="card">
      <h2>执行</h2>
      <div class="btns">
        <form method="post" action="{{ url_for('run_scan') }}"><button>立即扫描一次</button></form>
        <form method="post" action="{{ url_for('resolve_tokens') }}"><button class="secondary">自动补全Token</button></form>
      </div>
      <div class="tip" style="margin-top:10px;">网页服务启动后会自动按配置定时扫描。</div>
      {% if last_result %}
      <div class="mono" style="margin-top:10px;">
        原始新增: {{ last_result.get('raw_new_count', last_result['new_count']) }} 条 |
        过滤后保留: {{ last_result['new_count'] }} 条 |
        剔除: {{ last_result.get('filtered_out_count', 0) }} 条 |
        覆盖作者: {{ last_result['author_count'] }} |
        跳过源: {{ last_result['skipped_sources'] }}<br/>
        日报: {{ last_result['daily_note'] }}<br/>
        数据库: {{ last_result['database'] }}<br/>
        作者分布: {{ last_result['author_breakdown'] or '无' }}
      </div>
      <div style="margin-top:10px; padding:10px; border:1px solid var(--line); border-radius:8px; background:#fff;">
        <div><strong>本次扫描总结</strong></div>
        <div style="margin-top:6px;">{{ last_result.get('scan_summary_title', '本次扫描完成') }}</div>
        <div style="margin-top:4px; opacity:0.85;">{{ last_result.get('scan_summary_meta', '') }}</div>
        <div style="margin-top:8px;">
          {% set link_text = last_result.get('scan_summary_points_links', '').strip() %}
          {% if link_text %}
            <ul style="margin:0; padding-left:18px;">
              {% for line in link_text.split('\n') %}
                {% set parts = line.split('\t') %}
                {% set point = parts[0].strip() %}
                {% set link = (parts[1].strip() if parts|length > 1 else '') %}
                <li>
                  {% if link.startswith('http') %}
                    <a href="{{ link }}" target="_blank" rel="noopener noreferrer">{{ point }}</a>
                  {% else %}
                    {{ point }}
                  {% endif %}
                </li>
              {% endfor %}
            </ul>
          {% else %}
            <pre class="mono" style="white-space:pre-wrap; margin:0;">{{ last_result.get('scan_summary_points', '暂无核心要点。') }}</pre>
          {% endif %}
        </div>
      </div>
      {% endif %}
    </div>
  </div>

  <script>
    function addRow() {
      const tbody = document.querySelector('#source-table tbody');
      const row = document.createElement('tr');
      row.innerHTML = `
        <td><input name="source_platform" value="zhihu" /></td>
        <td><input name="source_author" value="" /></td>
        <td><input name="source_member_token" value="" /></td>
        <td><input name="source_profile_url" value="" /></td>
        <td><input name="source_description" value="" /></td>
        <td>
          <select name="source_active">
            <option value="true" selected>是</option>
            <option value="false">否</option>
          </select>
        </td>
        <td><button type="button" class="warn" onclick="removeRow(this)">删除</button></td>
      `;
      tbody.appendChild(row);
    }

    function removeRow(btn) {
      const row = btn.closest('tr');
      row.remove();
    }
  </script>
</body>
</html>
"""


def ensure_config() -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists() and EXAMPLE_PATH.exists():
        CONFIG_PATH.write_text(EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")


def parse_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}


def _normalize_source(raw: dict) -> Source | None:
    platform = str(raw.get("platform", "zhihu")).strip() or "zhihu"
    author = str(raw.get("author", "")).strip()
    member_token = str(raw.get("member_token", "")).strip()
    profile_url = str(raw.get("profile_url", "")).strip()
    description = str(raw.get("description", "")).strip()
    active_raw = raw.get("active", True)
    active = parse_bool(active_raw, True) if isinstance(active_raw, str) else bool(active_raw)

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


def parse_import_text(text: str) -> list[Source]:
    text = text.strip()
    if not text:
        return []

    parsed_sources: list[Source] = []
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
                src = _normalize_source(row)
                if src is not None:
                    parsed_sources.append(src)
        if parsed_sources:
            return parsed_sources

    known_platforms = {
        "zhihu",
        "x",
        "twitter",
        "github",
        "weibo",
        "bilibili",
        "juejin",
        "xiaohongshu",
        "wechat",
        "rss",
        "medium",
    }

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[|,\t]", line)]
        if not parts:
            continue
        if len(parts) >= 2 and parts[0].lower() in known_platforms:
            raw = {
                "platform": parts[0],
                "author": parts[1] if len(parts) > 1 else "",
                "profile_url": parts[2] if len(parts) > 2 else "",
                "description": parts[3] if len(parts) > 3 else "",
                "member_token": parts[4] if len(parts) > 4 else "",
                "active": parse_bool(parts[5], True) if len(parts) > 5 else True,
            }
        else:
            raw = {
                "author": parts[0] if len(parts) > 0 else "",
                "member_token": parts[1] if len(parts) > 1 else "",
                "description": parts[2] if len(parts) > 2 else "",
                "profile_url": parts[3] if len(parts) > 3 else "",
                "platform": parts[4] if len(parts) > 4 else "zhihu",
                "active": parse_bool(parts[5], True) if len(parts) > 5 else True,
            }
        src = _normalize_source(raw)
        if src is not None:
            parsed_sources.append(src)

    return parsed_sources


def source_identity_key(s: Source) -> tuple[str, str]:
    platform = s.platform.strip().lower()
    unique = s.member_token.strip().lower() or s.profile_url.strip().lower() or s.author.strip().lower()
    return platform, unique


def merge_sources(existing: list[Source], incoming: list[Source]) -> tuple[list[Source], int]:
    merged = list(existing)
    seen = {source_identity_key(s) for s in existing}
    added = 0
    for src in incoming:
        key = source_identity_key(src)
        if key in seen:
            continue
        seen.add(key)
        merged.append(src)
        added += 1
    return merged, added


def build_settings_from_form() -> Settings:
    app_cfg = {
        "scan_limit_per_author": int(request.form.get("scan_limit_per_author", "20")),
        "openai_model": request.form.get("openai_model", "gpt-4.1-mini").strip(),
        "enable_ai_summary": parse_bool(request.form.get("enable_ai_summary", "true"), True),
    }
    scheduler_cfg = {
        "hour": max(0, min(23, int(request.form.get("hour", "9")))),
        "minute": max(0, min(59, int(request.form.get("minute", "0")))),
        "timezone": request.form.get("timezone", "Asia/Shanghai").strip() or "Asia/Shanghai",
    }
    obsidian_cfg = {
        "vault_path": request.form.get("vault_path", "").strip(),
        "daily_folder": request.form.get("daily_folder", "").strip(),
        "database_file": request.form.get("database_file", "").strip(),
    }
    notification_cfg = {
        "enabled": parse_bool(request.form.get("notification_enabled", "true"), True),
        "toast_title": request.form.get("toast_title", "AI News Tracker").strip() or "AI News Tracker",
    }
    storage_cfg = {
        "sqlite_path": request.form.get("sqlite_path", "./tracker_state.db").strip() or "./tracker_state.db",
    }

    platforms = request.form.getlist("source_platform")
    authors = request.form.getlist("source_author")
    tokens = request.form.getlist("source_member_token")
    urls = request.form.getlist("source_profile_url")
    descs = request.form.getlist("source_description")
    actives = request.form.getlist("source_active")

    sources: list[Source] = []
    total = max(len(platforms), len(authors), len(tokens), len(urls), len(descs), len(actives))
    for i in range(total):
        platform = (platforms[i] if i < len(platforms) else "zhihu").strip() or "zhihu"
        author = (authors[i] if i < len(authors) else "").strip()
        token = (tokens[i] if i < len(tokens) else "").strip()
        profile_url = (urls[i] if i < len(urls) else "").strip()
        description = (descs[i] if i < len(descs) else "").strip()
        active = parse_bool(actives[i] if i < len(actives) else "true", True)

        if not any([author, token, profile_url, description]):
            continue

        sources.append(
            Source(
                platform=platform,
                author=author or "未命名作者",
                member_token=token,
                profile_url=profile_url,
                description=description,
                active=active,
            )
        )

    return Settings(
        app=AppConfig(**app_cfg),
        scheduler=SchedulerConfig(**scheduler_cfg),
        obsidian=ObsidianConfig(**obsidian_cfg),
        notification=NotificationConfig(**notification_cfg),
        storage=StorageConfig(**storage_cfg),
        sources=sources,
    )


def schedule_daily_job() -> None:
    settings = load_settings(str(CONFIG_PATH))
    scheduler.remove_all_jobs()
    scheduler.add_job(
        func=scheduled_run,
        trigger=CronTrigger(
            hour=settings.scheduler.hour,
            minute=settings.scheduler.minute,
            timezone=settings.scheduler.timezone,
        ),
        id="ai_news_web_daily_job",
        replace_existing=True,
    )


def scheduled_run() -> None:
    execute_run_once(with_flash=False)


def execute_run_once(with_flash: bool = True) -> None:
    global last_result, last_error
    with state_lock:
        try:
            settings = load_settings(str(CONFIG_PATH))
            result = run_once(settings)
            last_result = result
            last_error = None
            if with_flash:
                flash(
                    f"扫描完成：保留 {result['new_count']} 条（原始 {result.get('raw_new_count', result['new_count'])}，"
                    f"剔除 {result.get('filtered_out_count', 0)}），覆盖 {result['author_count']} 位作者。"
                )
        except Exception as e:
            last_error = str(e)
            if with_flash:
                flash(f"扫描失败：{e}")


@app.get("/")
def index():
    ensure_config()
    settings = load_settings(str(CONFIG_PATH))
    return render_template_string(
        HTML,
        settings=settings,
        last_result=last_result,
        last_error=last_error,
        messages=get_flashed_messages(),
    )


@app.post("/save")
def save():
    ensure_config()
    try:
        settings = build_settings_from_form()
        if not settings.obsidian.vault_path.strip():
            flash("请先填写你自己的 Obsidian Vault 路径，再保存配置。")
            return redirect(url_for("index"))
        if not settings.obsidian.daily_folder.strip():
            flash("请先填写你自己创建的 Obsidian 日报目录，再保存配置。")
            return redirect(url_for("index"))
        if not settings.obsidian.database_file.strip():
            flash("请先填写你自己创建的 Obsidian 数据库文件路径，再保存配置。")
            return redirect(url_for("index"))
        _, created_daily, created_db = ensure_obsidian_storage(settings.obsidian)
        save_settings(str(CONFIG_PATH), settings)
        schedule_daily_job()
        flash(
            "配置已保存，并已自动创建日报目录与数据库文件。"
            f" 日报目录: {created_daily}；数据库文件: {created_db}。"
            " 建议将其放在 Obsidian 报告目录中。"
        )
    except Exception as e:
        flash(f"配置保存失败：{e}")
    return redirect(url_for("index"))


@app.post("/import")
def import_sources():
    ensure_config()
    raw_text = request.form.get("import_text", "")
    try:
        incoming = parse_import_text(raw_text)
        if not incoming:
            flash("未解析到可导入的作者，请检查格式。")
            return redirect(url_for("index"))

        settings = load_settings(str(CONFIG_PATH))
        merged_sources, added_count = merge_sources(settings.sources, incoming)
        settings.sources = merged_sources
        rr = auto_resolve_member_tokens(settings)
        save_settings(str(CONFIG_PATH), settings)
        schedule_daily_job()
        flash(f"导入完成: 解析 {len(incoming)} 条, 新增 {added_count} 条, 自动补全 token {rr.resolved} 条, 未补全 {rr.unresolved} 条。")
    except Exception as e:
        flash(f"导入失败: {e}")
    return redirect(url_for("index"))


@app.post("/resolve-tokens")
def resolve_tokens():
    ensure_config()
    try:
        settings = load_settings(str(CONFIG_PATH))
        rr = auto_resolve_member_tokens(settings)
        save_settings(str(CONFIG_PATH), settings)
        schedule_daily_job()
        flash(f"Token补全完成: 新增 {rr.resolved} 条, 仍缺失 {rr.unresolved} 条。")
    except Exception as e:
        flash(f"Token补全失败: {e}")
    return redirect(url_for("index"))


@app.post("/run")
def run_scan():
    execute_run_once(with_flash=True)
    return redirect(url_for("index"))


if __name__ == "__main__":
    ensure_config()
    if not scheduler.running:
        scheduler.start()
    schedule_daily_job()
    app.run(host="127.0.0.1", port=5050, debug=False)
