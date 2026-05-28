from __future__ import annotations

import os
import queue
import re
import sys
import threading
import tkinter as tk
import webbrowser
import json
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

# Ensure source-mode launch (`python windows_dist/desktop_app.py`) can import project modules.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backfill_range import run_backfill
from tracker.cancel import UserCancelledError, check_cancel
from tracker.config import load_settings, save_settings
from tracker.models import ObsidianConfig, SchedulerConfig, Settings, Source
from tracker.obsidian import ensure_obsidian_storage
from tracker.pipeline import run_once
from tracker.token_resolver import auto_resolve_member_tokens
from tracker.wechat_groups import GroupFile, discover_group_files, summarize_selected_groups
from tracker.wechat_groups import summarize_messages_to_obsidian
from tracker.wechat_realtime import collect_live_messages, discover_live_groups
from tracker.wxauto_tools import (
    inspect_capabilities as wxauto_inspect_capabilities,
    get_session_list as wxauto_get_session_list,
    read_chat_messages as wxauto_read_chat_messages,
    send_text_message as wxauto_send_text_message,
    list_friends as wxauto_list_friends,
    send_files as wxauto_send_files,
    listen_start as wxauto_listen_start,
    listen_poll as wxauto_listen_poll,
    listen_stop as wxauto_listen_stop,
)

APP_NAME = "AI News Tracker"


def app_data_dir() -> Path:
    base = os.getenv("LOCALAPPDATA") or str(Path.home())
    p = Path(base) / "AI-News-Tracker"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    p = os.getenv("AI_NEWS_CONFIG")
    if p:
        return Path(p)
    return app_data_dir() / "config" / "config.yaml"


def bundled_base() -> Path:
    if getattr(__import__("sys"), "frozen", False):
        import sys as _sys

        return Path(getattr(_sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def ensure_default_config() -> Path:
    target = config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return target

    src = bundled_base() / "config" / "config.example.yaml"
    if not src.exists():
        raise FileNotFoundError(f"未找到默认配置模板: {src}")

    target.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return target


def parse_bool(v: Any, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in {"1", "true", "yes", "on", "y"}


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


def parse_import_text(text: str) -> list[Source]:
    import yaml

    text = (text or "").strip()
    if not text:
        return []

    out: list[Source] = []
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
                s = normalize_source(row)
                if s:
                    out.append(s)
        if out:
            return out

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
        row: dict[str, Any]

        # 支持更直观的格式:
        # 1) 平台,用户名
        # 2) 平台,用户名,主页URL
        # 3) 兼容旧格式: 作者,token,描述,主页,平台,active
        if len(parts) >= 2 and parts[0].lower() in known_platforms:
            row = {
                "platform": parts[0],
                "author": parts[1] if len(parts) > 1 else "",
                "profile_url": parts[2] if len(parts) > 2 else "",
                "description": parts[3] if len(parts) > 3 else "",
                "member_token": parts[4] if len(parts) > 4 else "",
                "active": parse_bool(parts[5], True) if len(parts) > 5 else True,
            }
        else:
            row = {
                "author": parts[0] if len(parts) > 0 else "",
                "member_token": parts[1] if len(parts) > 1 else "",
                "description": parts[2] if len(parts) > 2 else "",
                "profile_url": parts[3] if len(parts) > 3 else "",
                "platform": parts[4] if len(parts) > 4 else "zhihu",
                "active": parse_bool(parts[5], True) if len(parts) > 5 else True,
            }

        s = normalize_source(
            row
        )
        if s:
            out.append(s)

    return out


def source_key(s: Source) -> tuple[str, str]:
    return (
        s.platform.strip().lower(),
        s.member_token.strip().lower() or s.profile_url.strip().lower() or s.author.strip().lower(),
    )


class DesktopApp(tk.Tk):
    SCAN_PROGRESS_STEPS: list[tuple[str, str]] = [
        ("load_config", "加载配置"),
        ("resolve_tokens", "自动补全 Token"),
        ("save_config", "保存配置"),
        ("fetch_sources", "抓取作者动态"),
        ("dedup", "新增去重"),
        ("quality_filter", "质量过滤"),
        ("summarize", "生成观点总结"),
        ("write_obsidian", "写入 Obsidian"),
        ("mark_seen", "更新去重状态"),
        ("notify", "发送提醒"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.title(APP_NAME)
        self.geometry("1240x820")
        self.minsize(1080, 760)
        self.configure(bg="#dbe8f5")
        self._icon_ref: tk.PhotoImage | None = None
        self._set_window_icon()

        self.config_file = ensure_default_config()
        self.scheduler = BackgroundScheduler()
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.progress_queue: queue.Queue[tuple[str, dict[str, str]]] = queue.Queue()
        self.current_settings = load_settings(str(self.config_file))
        self.wechat_state_file = app_data_dir() / "wechat_groups_state.json"
        self.wechat_group_files: list[GroupFile] = []
        self.wechat_group_index: dict[str, GroupFile] = {}
        self.wxauto_last_sessions: list[str] = []

        self.scan_step_rows: dict[str, str] = {}
        self.scan_completed_steps: set[str] = set()
        self.tab_frames: dict[str, tk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.action_buttons: list[ttk.Button] = []

        self.current_job_thread: threading.Thread | None = None
        self.current_job_cancel_event: threading.Event | None = None
        self.current_job_name: str = ""
        self.job_lock = threading.Lock()

        self._build_ui()
        self._load_into_form()
        self._start_scheduler()
        self._show_tab("run")

        self.after(250, self._flush_logs)

    def _set_window_icon(self) -> None:
        # Prefer PNG icon for Tk window; fall back to ICO when available.
        png = bundled_base() / "windows_dist" / "assets" / "ai_news_logo.png"
        ico = bundled_base() / "windows_dist" / "assets" / "ai_news_logo.ico"
        try:
            if png.exists():
                self._icon_ref = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._icon_ref)
                return
        except Exception:
            pass
        try:
            if ico.exists():
                self.iconbitmap(str(ico))
        except Exception:
            pass

    def _build_ui(self) -> None:
        # Top bar
        top = tk.Frame(self, bg="#67a5da", height=88)
        top.pack(side="top", fill="x")
        top.pack_propagate(False)
        tk.Label(top, text="AI News 控制台", bg="#67a5da", fg="white", font=("Microsoft YaHei UI", 20, "bold")).pack(
            side="left", padx=20
        )

        status_panel = tk.Frame(top, bg="#67a5da")
        status_panel.pack(side="right", padx=20)
        self.status_var = tk.StringVar(value="就绪")
        tk.Label(status_panel, textvariable=self.status_var, bg="#67a5da", fg="white", font=("Microsoft YaHei UI", 12)).pack(
            side="right"
        )

        # Body
        body = tk.Frame(self, bg="#dbe8f5")
        body.pack(side="top", fill="both", expand=True)

        sidebar = tk.Frame(body, width=220, bg="#c8d9ea")
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="导航", bg="#c8d9ea", fg="#2f5f8d", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(24, 14)
        )
        self._build_nav_button(sidebar, "run", "首页")
        self._build_nav_button(sidebar, "sources", "作者清单")
        self._build_nav_button(sidebar, "wechat", "微信群总结")
        self._build_nav_button(sidebar, "wxauto", "WxAuto")
        self._build_nav_button(sidebar, "config", "设置")

        content = tk.Frame(body, bg="#eaf2fb")
        content.pack(side="left", fill="both", expand=True)
        content.pack_propagate(False)

        self.tab_run = tk.Frame(content, bg="#eaf2fb")
        self.tab_sources = tk.Frame(content, bg="#eaf2fb")
        self.tab_wechat = tk.Frame(content, bg="#eaf2fb")
        self.tab_wxauto = tk.Frame(content, bg="#eaf2fb")
        self.tab_config = tk.Frame(content, bg="#eaf2fb")
        self.tab_frames = {
            "run": self.tab_run,
            "sources": self.tab_sources,
            "wechat": self.tab_wechat,
            "wxauto": self.tab_wxauto,
            "config": self.tab_config,
        }

        self._build_run_tab()
        self._build_sources_tab()
        self._build_wechat_tab()
        self._build_wxauto_tab()
        self._build_config_tab()

    def _build_nav_button(self, parent: tk.Widget, tab_key: str, text: str) -> None:
        btn = tk.Button(
            parent,
            text=text,
            relief="flat",
            bd=0,
            bg="#c8d9ea",
            fg="#315a84",
            activebackground="#7cb4e6",
            activeforeground="white",
            font=("Microsoft YaHei UI", 14),
            command=lambda: self._show_tab(tab_key),
            anchor="w",
            padx=20,
            pady=10,
        )
        btn.pack(fill="x", padx=10, pady=4)
        self.nav_buttons[tab_key] = btn

    def _show_tab(self, tab_key: str) -> None:
        for k, frame in self.tab_frames.items():
            if k == tab_key:
                frame.pack(fill="both", expand=True, padx=14, pady=14)
            else:
                frame.pack_forget()
        for k, btn in self.nav_buttons.items():
            btn.configure(bg="#7cb4e6" if k == tab_key else "#c8d9ea", fg="white" if k == tab_key else "#315a84")

    def _build_run_tab(self) -> None:
        frame = self.tab_run
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(5, weight=1)

        hero = tk.Frame(frame, bg="#5aa2e2", height=74)
        hero.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        hero.grid_propagate(False)
        hero.columnconfigure(0, weight=1)
        self.header_progress_text = tk.StringVar(value="等待任务")
        tk.Label(hero, textvariable=self.header_progress_text, bg="#5aa2e2", fg="white", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(8, 0)
        )
        self.header_progress_var = tk.DoubleVar(value=0)
        ttk.Progressbar(hero, variable=self.header_progress_var, maximum=100, mode="determinate").grid(
            row=1, column=0, sticky="ew", padx=16, pady=(2, 12)
        )

        op = ttk.Labelframe(frame, text="任务操作")
        op.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        self.btn_resolve = ttk.Button(op, text="自动补全Token", command=self.resolve_tokens)
        self.btn_scan = ttk.Button(op, text="立即扫描并同步", command=self.run_once_now)
        self.btn_reload = ttk.Button(op, text="重载定时任务", command=self.reload_schedule)
        self.btn_pause = ttk.Button(op, text="暂停当前任务", command=self.pause_current_task, state="disabled")
        self.btn_resolve.grid(row=0, column=0, padx=6, pady=8)
        self.btn_scan.grid(row=0, column=1, padx=6, pady=8)
        self.btn_reload.grid(row=0, column=2, padx=6, pady=8)
        self.btn_pause.grid(row=0, column=3, padx=6, pady=8)
        self.action_buttons.extend([self.btn_resolve, self.btn_scan, self.btn_reload])

        bf = ttk.Labelframe(frame, text="区间回补")
        bf.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(bf, text="开始日期(YYYY-MM-DD)").grid(row=0, column=0, padx=6, pady=8)
        ttk.Label(bf, text="结束日期(YYYY-MM-DD)").grid(row=0, column=2, padx=6, pady=8)
        self.start_entry = ttk.Entry(bf, width=16)
        self.end_entry = ttk.Entry(bf, width=16)
        self.start_entry.grid(row=0, column=1, padx=6, pady=8)
        self.end_entry.grid(row=0, column=3, padx=6, pady=8)
        self.start_entry.insert(0, datetime.now().strftime("%Y-%m-01"))
        self.end_entry.insert(0, datetime.now().strftime("%Y-%m-%d"))
        self.btn_backfill = ttk.Button(bf, text="执行回补并入库", command=self.run_backfill_action)
        self.btn_backfill.grid(row=0, column=4, padx=8, pady=8)
        self.action_buttons.append(self.btn_backfill)

        progress_frame = ttk.Labelframe(frame, text="扫描进度")
        progress_frame.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        progress_frame.columnconfigure(0, weight=1)
        self.scan_progress_var = tk.DoubleVar(value=0.0)
        self.scan_progress_text_var = tk.StringVar(value="等待扫描任务")
        ttk.Progressbar(progress_frame, variable=self.scan_progress_var, maximum=100, mode="determinate").grid(
            row=0, column=0, sticky="ew", padx=8, pady=(8, 4)
        )
        ttk.Label(progress_frame, textvariable=self.scan_progress_text_var).grid(row=1, column=0, sticky="w", padx=8, pady=(0, 8))

        summary_frame = ttk.Labelframe(frame, text="本次扫描总结")
        summary_frame.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        summary_frame.columnconfigure(0, weight=1)
        self.scan_summary_stats_var = tk.StringVar(value="暂无扫描结果")
        ttk.Label(summary_frame, textvariable=self.scan_summary_stats_var).grid(row=0, column=0, sticky="w", padx=8, pady=(8, 4))
        self.scan_summary_tree = ttk.Treeview(summary_frame, columns=("point", "url"), show="headings", height=5)
        self.scan_summary_tree.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.scan_summary_tree.heading("point", text="核心要点（双击打开原文）")
        self.scan_summary_tree.heading("url", text="链接")
        self.scan_summary_tree.column("point", width=560)
        self.scan_summary_tree.column("url", width=360)
        self.scan_summary_tree.bind("<Double-1>", self._on_summary_point_double_click)

        run_notebook = ttk.Notebook(frame)
        run_notebook.grid(row=5, column=0, sticky="nsew")
        log_frame = ttk.Frame(run_notebook)
        steps_frame = ttk.Frame(run_notebook)
        run_notebook.add(log_frame, text="运行日志")
        run_notebook.add(steps_frame, text="进度步骤")

        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, wrap="word")
        self.log_text.grid(row=0, column=0, sticky="nsew")

        steps_frame.rowconfigure(0, weight=1)
        steps_frame.columnconfigure(0, weight=1)
        self.step_tree = ttk.Treeview(steps_frame, columns=("step", "status", "detail", "time"), show="headings")
        self.step_tree.grid(row=0, column=0, sticky="nsew")
        self.step_tree.heading("step", text="步骤")
        self.step_tree.heading("status", text="状态")
        self.step_tree.heading("detail", text="详情")
        self.step_tree.heading("time", text="更新时间")
        self.step_tree.column("step", width=170)
        self.step_tree.column("status", width=88, anchor="center")
        self.step_tree.column("detail", width=630)
        self.step_tree.column("time", width=130, anchor="center")
        self._reset_scan_progress_ui()

    def _build_sources_tab(self) -> None:
        frame = self.tab_sources
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        import_box = ttk.Labelframe(frame, text="批量导入")
        import_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        import_box.columnconfigure(0, weight=1)
        self.import_text = tk.Text(import_box, height=6, wrap="word")
        self.import_text.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        self.btn_import = ttk.Button(import_box, text="导入并自动新增", command=self.import_sources_action)
        self.btn_import.grid(row=1, column=0, sticky="w", padx=8, pady=(0, 8))
        self.action_buttons.append(self.btn_import)

        list_box = ttk.Labelframe(frame, text="作者清单")
        list_box.grid(row=1, column=0, sticky="nsew")
        list_box.rowconfigure(0, weight=1)
        list_box.columnconfigure(0, weight=1)

        cols = ("active", "platform", "author", "token", "profile")
        self.tree = ttk.Treeview(list_box, columns=cols, show="headings")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.heading("active", text="启用")
        self.tree.heading("platform", text="平台")
        self.tree.heading("author", text="作者")
        self.tree.heading("token", text="member_token")
        self.tree.heading("profile", text="主页")
        self.tree.column("active", width=70, anchor="center")
        self.tree.column("platform", width=80, anchor="center")
        self.tree.column("author", width=180)
        self.tree.column("token", width=240)
        self.tree.column("profile", width=420)

    def _build_wechat_tab(self) -> None:
        frame = self.tab_wechat
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        frame.rowconfigure(3, weight=1)

        bind_box = ttk.Labelframe(frame, text="微信连接与数据源")
        bind_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        bind_box.columnconfigure(1, weight=1)
        self.wechat_source_mode_var = tk.StringVar(value="file")
        ttk.Radiobutton(bind_box, text="目录导入模式(稳定)", variable=self.wechat_source_mode_var, value="file").grid(
            row=0, column=0, padx=6, pady=8, sticky="w"
        )
        ttk.Radiobutton(bind_box, text="实时WeChat模式(实验)", variable=self.wechat_source_mode_var, value="live").grid(
            row=0, column=1, padx=6, pady=8, sticky="w"
        )
        self.wechat_dir_var = tk.StringVar()
        ttk.Label(bind_box, text="聊天数据目录").grid(row=1, column=0, padx=6, pady=8, sticky="e")
        ttk.Entry(bind_box, textvariable=self.wechat_dir_var).grid(row=1, column=1, padx=6, pady=8, sticky="ew")
        self.btn_wechat_pick_dir = ttk.Button(bind_box, text="选择目录", command=self.pick_wechat_dir)
        self.btn_wechat_refresh = ttk.Button(bind_box, text="刷新群列表", command=self.refresh_wechat_groups)
        self.btn_wechat_pick_dir.grid(row=1, column=2, padx=6, pady=8)
        self.btn_wechat_refresh.grid(row=1, column=3, padx=6, pady=8)
        self.action_buttons.extend([self.btn_wechat_pick_dir, self.btn_wechat_refresh])

        run_box = ttk.Labelframe(frame, text="总结设置")
        run_box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(run_box, text="时间范围(天)").grid(row=0, column=0, padx=6, pady=8)
        self.wechat_days_var = tk.StringVar(value="7")
        ttk.Entry(run_box, textvariable=self.wechat_days_var, width=8).grid(row=0, column=1, padx=6, pady=8)
        self.btn_wechat_select_all = ttk.Button(run_box, text="全选群", command=self.wechat_select_all_groups)
        self.btn_wechat_run = ttk.Button(run_box, text="总结选中群并写入Obsidian", command=self.run_wechat_summary)
        self.btn_wechat_select_all.grid(row=0, column=2, padx=6, pady=8)
        self.btn_wechat_run.grid(row=0, column=3, padx=6, pady=8)
        self.action_buttons.extend([self.btn_wechat_select_all, self.btn_wechat_run])

        list_box = ttk.Labelframe(frame, text="可选微信群")
        list_box.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        list_box.columnconfigure(0, weight=1)
        list_box.rowconfigure(0, weight=1)
        self.wechat_group_list = tk.Listbox(list_box, selectmode="extended")
        self.wechat_group_list.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        summary_box = ttk.Labelframe(frame, text="本次微信群总结")
        summary_box.grid(row=3, column=0, sticky="nsew")
        summary_box.columnconfigure(0, weight=1)
        summary_box.rowconfigure(1, weight=1)
        self.wechat_summary_stats_var = tk.StringVar(value="暂无结果")
        ttk.Label(summary_box, textvariable=self.wechat_summary_stats_var).grid(row=0, column=0, sticky="w", padx=8, pady=(8, 4))
        self.wechat_summary_text = tk.Text(summary_box, wrap="word", height=9)
        self.wechat_summary_text.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

    def _build_wxauto_tab(self) -> None:
        frame = self.tab_wxauto
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        cap_box = ttk.Labelframe(frame, text="WxAuto 能力")
        cap_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        cap_box.columnconfigure(0, weight=1)
        self.wxauto_cap_text = tk.Text(cap_box, wrap="word", height=10)
        self.wxauto_cap_text.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        self.btn_wxauto_refresh_caps = ttk.Button(cap_box, text="刷新能力清单", command=self.refresh_wxauto_capabilities)
        self.btn_wxauto_refresh_caps.grid(row=1, column=0, sticky="w", padx=8, pady=(0, 8))
        self.action_buttons.append(self.btn_wxauto_refresh_caps)

        op_box = ttk.Labelframe(frame, text="WxAuto 测试")
        op_box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        op_box.columnconfigure(1, weight=1)
        ttk.Label(op_box, text="会话名").grid(row=0, column=0, padx=6, pady=8, sticky="e")
        self.wxauto_chat_var = tk.StringVar()
        ttk.Entry(op_box, textvariable=self.wxauto_chat_var).grid(row=0, column=1, padx=6, pady=8, sticky="ew")
        self.btn_wxauto_sessions = ttk.Button(op_box, text="刷新会话", command=self.run_wxauto_refresh_sessions)
        self.btn_wxauto_read = ttk.Button(op_box, text="读取最近消息", command=self.run_wxauto_read_messages)
        self.btn_wxauto_friends = ttk.Button(op_box, text="获取好友(前200)", command=self.run_wxauto_list_friends)
        self.btn_wxauto_sessions.grid(row=0, column=2, padx=6, pady=8)
        self.btn_wxauto_read.grid(row=0, column=3, padx=6, pady=8)
        self.btn_wxauto_friends.grid(row=0, column=4, padx=6, pady=8)

        ttk.Label(op_box, text="发送文本").grid(row=1, column=0, padx=6, pady=8, sticky="e")
        self.wxauto_send_var = tk.StringVar()
        ttk.Entry(op_box, textvariable=self.wxauto_send_var).grid(row=1, column=1, padx=6, pady=8, sticky="ew")
        self.btn_wxauto_send = ttk.Button(op_box, text="发送测试消息", command=self.run_wxauto_send_message)
        self.btn_wxauto_send.grid(row=1, column=2, padx=6, pady=8, sticky="w")

        ttk.Label(op_box, text="发送文件").grid(row=2, column=0, padx=6, pady=8, sticky="e")
        self.wxauto_file_var = tk.StringVar()
        ttk.Entry(op_box, textvariable=self.wxauto_file_var).grid(row=2, column=1, padx=6, pady=8, sticky="ew")
        self.btn_wxauto_pick_file = ttk.Button(op_box, text="选择文件", command=self.pick_wxauto_file)
        self.btn_wxauto_send_file = ttk.Button(op_box, text="发送文件", command=self.run_wxauto_send_file)
        self.btn_wxauto_pick_file.grid(row=2, column=2, padx=6, pady=8, sticky="w")
        self.btn_wxauto_send_file.grid(row=2, column=3, padx=6, pady=8, sticky="w")

        ttk.Label(op_box, text="监听消息").grid(row=3, column=0, padx=6, pady=8, sticky="e")
        self.btn_wxauto_listen_start = ttk.Button(op_box, text="开始监听", command=self.run_wxauto_listen_start)
        self.btn_wxauto_listen_poll = ttk.Button(op_box, text="轮询消息", command=self.run_wxauto_listen_poll)
        self.btn_wxauto_listen_stop = ttk.Button(op_box, text="停止监听", command=self.run_wxauto_listen_stop)
        self.btn_wxauto_listen_start.grid(row=3, column=1, padx=6, pady=8, sticky="w")
        self.btn_wxauto_listen_poll.grid(row=3, column=2, padx=6, pady=8, sticky="w")
        self.btn_wxauto_listen_stop.grid(row=3, column=3, padx=6, pady=8, sticky="w")
        self.action_buttons.extend(
            [
                self.btn_wxauto_sessions,
                self.btn_wxauto_read,
                self.btn_wxauto_friends,
                self.btn_wxauto_send,
                self.btn_wxauto_pick_file,
                self.btn_wxauto_send_file,
                self.btn_wxauto_listen_start,
                self.btn_wxauto_listen_poll,
                self.btn_wxauto_listen_stop,
            ]
        )

        out_box = ttk.Labelframe(frame, text="WxAuto 输出")
        out_box.grid(row=2, column=0, sticky="nsew")
        out_box.columnconfigure(0, weight=1)
        out_box.rowconfigure(0, weight=1)
        self.wxauto_output_text = tk.Text(out_box, wrap="word", height=12)
        self.wxauto_output_text.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        self.refresh_wxauto_capabilities()

    def _build_config_tab(self) -> None:
        frame = self.tab_config
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=f"配置文件: {self.config_file}").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

        ttk.Label(frame, text="Vault路径").grid(row=1, column=0, sticky="e", padx=6, pady=6)
        ttk.Label(frame, text="日报目录").grid(row=2, column=0, sticky="e", padx=6, pady=6)
        ttk.Label(frame, text="数据库文件").grid(row=3, column=0, sticky="e", padx=6, pady=6)
        ttk.Label(frame, text="每天定时(小时)").grid(row=4, column=0, sticky="e", padx=6, pady=6)
        ttk.Label(frame, text="每天定时(分钟)").grid(row=5, column=0, sticky="e", padx=6, pady=6)

        self.vault_var = tk.StringVar()
        self.daily_var = tk.StringVar()
        self.db_var = tk.StringVar()
        self.hour_var = tk.StringVar()
        self.minute_var = tk.StringVar()

        ttk.Entry(frame, textvariable=self.vault_var).grid(row=1, column=1, sticky="ew", padx=6, pady=6)
        ttk.Label(
            frame,
            text="请填写你自己的 Obsidian Vault 路径，例如 D:/MyObsidianVault",
            foreground="#666666",
        ).grid(row=1, column=2, sticky="w", padx=6, pady=6)
        ttk.Entry(frame, textvariable=self.daily_var).grid(row=2, column=1, sticky="ew", padx=6, pady=6)
        ttk.Label(
            frame,
            text="请填写日报目录（保存后自动创建），例如 AI-News/Daily",
            foreground="#666666",
        ).grid(row=2, column=2, sticky="w", padx=6, pady=6)
        ttk.Entry(frame, textvariable=self.db_var).grid(row=3, column=1, sticky="ew", padx=6, pady=6)
        ttk.Label(
            frame,
            text="请填写数据库文件路径（保存后自动创建），例如 AI-News/AI-News-DB.md",
            foreground="#666666",
        ).grid(row=3, column=2, sticky="w", padx=6, pady=6)
        ttk.Label(
            frame,
            text="提示：日报目录和数据库文件用于日报与数据存储，建议放在 Obsidian 的报告目录中。",
            foreground="#666666",
        ).grid(row=6, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 6))
        ttk.Entry(frame, textvariable=self.hour_var, width=10).grid(row=4, column=1, sticky="w", padx=6, pady=6)
        ttk.Entry(frame, textvariable=self.minute_var, width=10).grid(row=5, column=1, sticky="w", padx=6, pady=6)
        self.btn_save = ttk.Button(frame, text="保存配置", command=self.save_config_from_form)
        self.btn_save.grid(row=7, column=1, sticky="w", padx=6, pady=10)
        self.action_buttons.append(self.btn_save)

    def _set_busy_state(self, busy: bool) -> None:
        for b in self.action_buttons:
            b.configure(state="disabled" if busy else "normal")
        self.btn_pause.configure(state="normal" if busy else "disabled")

    def _log(self, msg: str) -> None:
        now = datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(f"[{now}] {msg}")

    def _flush_logs(self) -> None:
        while not self.log_queue.empty():
            line = self.log_queue.get()
            self.log_text.insert("end", line + "\n")
            self.log_text.see("end")
        self._flush_progress_events()
        self.after(250, self._flush_logs)

    def _reset_scan_progress_ui(self) -> None:
        self.scan_completed_steps = set()
        self.scan_step_rows = {}
        self.scan_progress_var.set(0.0)
        self.header_progress_var.set(0.0)
        self.scan_progress_text_var.set("等待扫描任务")
        self.header_progress_text.set("等待任务")
        for i in self.step_tree.get_children():
            self.step_tree.delete(i)
        for step_key, step_label in self.SCAN_PROGRESS_STEPS:
            row = self.step_tree.insert("", "end", values=(step_label, "待执行", "", ""))
            self.scan_step_rows[step_key] = row
        self._set_scan_summary_ui("暂无扫描结果", "", "")

    def _set_scan_summary_ui(self, stats: str, points_text: str, links_text: str) -> None:
        self.scan_summary_stats_var.set(stats or "暂无扫描结果")
        for row in self.scan_summary_tree.get_children():
            self.scan_summary_tree.delete(row)

        lines = [ln.strip() for ln in (links_text or "").splitlines() if ln.strip()]
        if lines:
            for ln in lines:
                if "\t" in ln:
                    point, url = ln.split("\t", 1)
                else:
                    point, url = ln, ""
                self.scan_summary_tree.insert("", "end", values=(point.strip(), url.strip()))
            return

        # Fallback to plain points
        plain = [ln.strip().lstrip("-").strip() for ln in (points_text or "").splitlines() if ln.strip()]
        if not plain:
            plain = ["暂无核心要点。"]
        for p in plain:
            self.scan_summary_tree.insert("", "end", values=(p, ""))

    def _on_summary_point_double_click(self, _event: tk.Event) -> None:
        selected = self.scan_summary_tree.selection()
        if not selected:
            return
        row = selected[0]
        vals = self.scan_summary_tree.item(row, "values")
        url = vals[1] if len(vals) > 1 else ""
        if isinstance(url, str) and url.startswith("http"):
            try:
                webbrowser.open(url)
                self._log(f"已打开原文: {url}")
            except Exception as e:
                self._log(f"打开链接失败: {e}")

    def _set_scan_step_ui(self, step_key: str, status: str, detail: str) -> None:
        row = self.scan_step_rows.get(step_key)
        if not row:
            return

        status_text = {"pending": "待执行", "running": "进行中", "done": "已完成", "failed": "失败"}.get(status, status)
        step_label = next((label for key, label in self.SCAN_PROGRESS_STEPS if key == step_key), step_key)
        now = datetime.now().strftime("%H:%M:%S")
        self.step_tree.item(row, values=(step_label, status_text, detail, now))

        if status == "done":
            self.scan_completed_steps.add(step_key)
        total = len(self.SCAN_PROGRESS_STEPS)
        done = len(self.scan_completed_steps)
        percent = (done / total) * 100 if total else 0.0
        self.scan_progress_var.set(percent)
        self.header_progress_var.set(percent)

        if status == "running":
            text = f"进行中：{step_label}"
        elif status == "failed":
            text = f"失败：{step_label}"
        elif done == total:
            text = "扫描流程已完成"
        else:
            text = f"已完成 {done}/{total} 步"
        self.scan_progress_text_var.set(text)
        self.header_progress_text.set(text)

    def _queue_progress_event(self, event: str, payload: dict[str, str]) -> None:
        self.progress_queue.put((event, payload))

    def _flush_progress_events(self) -> None:
        while not self.progress_queue.empty():
            event, payload = self.progress_queue.get()
            if event == "reset":
                self._reset_scan_progress_ui()
            elif event == "step":
                self._set_scan_step_ui(payload.get("step_key", ""), payload.get("status", ""), payload.get("detail", ""))
            elif event == "scan_summary":
                self._set_scan_summary_ui(
                    payload.get("stats", ""),
                    payload.get("points", ""),
                    payload.get("point_links", ""),
                )

    def _load_into_form(self) -> None:
        self.current_settings = load_settings(str(self.config_file))
        self.vault_var.set(self.current_settings.obsidian.vault_path)
        self.daily_var.set(self.current_settings.obsidian.daily_folder)
        self.db_var.set(self.current_settings.obsidian.database_file)
        self.hour_var.set(str(self.current_settings.scheduler.hour))
        self.minute_var.set(str(self.current_settings.scheduler.minute))

        for i in self.tree.get_children():
            self.tree.delete(i)
        for s in self.current_settings.sources:
            self.tree.insert("", "end", values=("是" if s.active else "否", s.platform, s.author, s.member_token, s.profile_url))

        self.status_var.set(f"已加载 {len(self.current_settings.sources)} 个源")
        self._load_wechat_state()

    def _load_wechat_state(self) -> None:
        data: dict[str, Any] = {}
        if self.wechat_state_file.exists():
            try:
                data = json.loads(self.wechat_state_file.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        self.wechat_dir_var.set(str(data.get("wechat_data_dir", "")).strip())
        self.wechat_days_var.set(str(data.get("wechat_days", "7")).strip() or "7")
        self.wechat_source_mode_var.set(str(data.get("wechat_source_mode", "file")).strip() or "file")
        self.wechat_summary_stats_var.set("暂无结果")
        self.wechat_summary_text.delete("1.0", "end")
        self.wechat_summary_text.insert("1.0", "请选择微信群并执行总结。")
        self.refresh_wechat_groups(silent=True)

    def _save_wechat_state(self) -> None:
        payload = {
            "wechat_data_dir": self.wechat_dir_var.get().strip(),
            "wechat_days": self.wechat_days_var.get().strip() or "7",
            "wechat_source_mode": self.wechat_source_mode_var.get().strip() or "file",
        }
        self.wechat_state_file.parent.mkdir(parents=True, exist_ok=True)
        self.wechat_state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def pick_wechat_dir(self) -> None:
        d = filedialog.askdirectory(title="选择微信聊天数据目录")
        if not d:
            return
        self.wechat_dir_var.set(d)
        self._save_wechat_state()
        self.refresh_wechat_groups()

    def refresh_wechat_groups(self, silent: bool = False) -> None:
        mode = self.wechat_source_mode_var.get().strip() or "file"
        groups: list[GroupFile] = []
        if mode == "live":
            try:
                live_names = discover_live_groups(progress_cb=lambda msg: self._log(f"微信群总结: {msg}"))
            except Exception as e:
                data_dir = self.wechat_dir_var.get().strip()
                if data_dir:
                    groups = discover_group_files(data_dir)
                    if not silent:
                        self._log(f"实时模式失败，已自动回退目录模式: {e}")
                else:
                    if not silent:
                        messagebox.showerror(
                            APP_NAME,
                            f"实时模式刷新失败: {e}\n\n可填写聊天目录后重试，或切换到“目录导入模式”。",
                        )
                    return
            else:
                groups = [GroupFile(group_name=n, path=Path(f"wxauto://{n}")) for n in live_names]
        else:
            data_dir = self.wechat_dir_var.get().strip()
            if not data_dir:
                if not silent:
                    messagebox.showwarning(APP_NAME, "请先选择微信聊天数据目录")
                return
            groups = discover_group_files(data_dir)

        self.wechat_group_files = groups
        self.wechat_group_index = {g.group_name: g for g in groups}

        self.wechat_group_list.delete(0, "end")
        for g in groups:
            label = g.group_name if mode == "live" else f"{g.group_name}  [{g.path.name}]"
            self.wechat_group_list.insert("end", label)

        self._save_wechat_state()
        if not silent:
            src = "实时微信" if mode == "live" else "目录导入"
            self._log(f"微信群列表已刷新({src}): {len(groups)} 个群")
        self.wechat_summary_stats_var.set(f"已发现 {len(groups)} 个群")

    def wechat_select_all_groups(self) -> None:
        if self.wechat_group_list.size() <= 0:
            return
        self.wechat_group_list.selection_set(0, "end")

    def run_wechat_summary(self) -> None:
        self._run_job_in_thread("微信群总结", self._run_wechat_summary_internal)

    def _run_wechat_summary_internal(self, cancel_event: threading.Event) -> None:
        mode = self.wechat_source_mode_var.get().strip() or "file"
        if mode == "file":
            data_dir = self.wechat_dir_var.get().strip()
            if not data_dir:
                raise RuntimeError("请先选择微信聊天数据目录")
        if not self.wechat_group_files:
            self.refresh_wechat_groups(silent=True)
        if not self.wechat_group_files:
            raise RuntimeError("未发现可用群，请检查目录或微信连接")

        idxs = list(self.wechat_group_list.curselection())
        if not idxs:
            raise RuntimeError("请先选择至少一个群")
        selected_names: list[str] = []
        for i in idxs:
            if i < 0 or i >= len(self.wechat_group_files):
                continue
            selected_names.append(self.wechat_group_files[i].group_name)
        if not selected_names:
            raise RuntimeError("请选择有效群")

        try:
            days = max(1, int(self.wechat_days_var.get().strip() or "7"))
        except Exception:
            days = 7
            self.wechat_days_var.set("7")

        settings = load_settings(str(self.config_file))
        if mode == "live":
            try:
                live_messages = collect_live_messages(
                    selected_groups=selected_names,
                    lookback_minutes=days * 24 * 60,
                    per_group_limit=120,
                    progress_cb=lambda msg: self._log(f"微信群总结: {msg}"),
                    cancel_event=cancel_event,
                )
            except Exception as e:
                data_dir = self.wechat_dir_var.get().strip()
                if not data_dir:
                    raise RuntimeError(f"实时模式读取失败: {e}")
                self._log(f"实时模式读取失败，自动回退目录模式: {e}")
                all_file_groups = discover_group_files(data_dir)
                selected_file_groups = [g for g in all_file_groups if g.group_name in set(selected_names)]
                if not selected_file_groups:
                    raise RuntimeError("目录模式未匹配到已选群，请先刷新群列表并重新选择。")
                result = summarize_selected_groups(
                    group_files=selected_file_groups,
                    selected_groups=[g.group_name for g in selected_file_groups],
                    obsidian=settings.obsidian,
                    enable_ai=settings.app.enable_ai_summary,
                    model=settings.app.openai_model,
                    days=days,
                    progress_cb=lambda msg: self._log(f"微信群总结: {msg}"),
                    cancel_event=cancel_event,
                )
            else:
                result = summarize_messages_to_obsidian(
                    messages=live_messages,
                    selected_group_count=len(selected_names),
                    obsidian=settings.obsidian,
                    enable_ai=settings.app.enable_ai_summary,
                    model=settings.app.openai_model,
                    progress_cb=lambda msg: self._log(f"微信群总结: {msg}"),
                    cancel_event=cancel_event,
                )
        else:
            result = summarize_selected_groups(
                group_files=self.wechat_group_files,
                selected_groups=selected_names,
                obsidian=settings.obsidian,
                enable_ai=settings.app.enable_ai_summary,
                model=settings.app.openai_model,
                days=days,
                progress_cb=lambda msg: self._log(f"微信群总结: {msg}"),
                cancel_event=cancel_event,
            )

        self._save_wechat_state()
        self.wechat_summary_stats_var.set(
            f"群 {result.selected_groups} 个 | 解析 {result.parsed_messages} | 保留 {result.kept_messages} | 剔除 {result.dropped_messages}"
        )
        self.wechat_summary_text.delete("1.0", "end")
        if result.core_points:
            self.wechat_summary_text.insert("1.0", "\n".join(f"- {p}" for p in result.core_points))
        else:
            self.wechat_summary_text.insert("1.0", "暂无核心要点。")
        self._log(
            f"微信群总结完成: 保留 {result.kept_messages}, 剔除 {result.dropped_messages}, "
            f"日报 {result.summary_note}, 数据库 {result.database_file}"
        )

    def _set_wxauto_output(self, lines: list[str]) -> None:
        self.wxauto_output_text.delete("1.0", "end")
        self.wxauto_output_text.insert("1.0", "\n".join(lines) if lines else "No output.")

    def refresh_wxauto_capabilities(self) -> None:
        caps = wxauto_inspect_capabilities()
        lines = []
        for c in caps:
            mark = "OK" if c.available else "NO"
            lines.append(f"[{mark}] {c.title}: {c.description}")
        self.wxauto_cap_text.delete("1.0", "end")
        self.wxauto_cap_text.insert("1.0", "\n".join(lines))

    def run_wxauto_refresh_sessions(self) -> None:
        self._run_job_in_thread("WxAuto 刷新会话", self._run_wxauto_refresh_sessions_internal)

    def _run_wxauto_refresh_sessions_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        sessions = wxauto_get_session_list(max_items=200)
        self.wxauto_last_sessions = sessions
        if sessions and not self.wxauto_chat_var.get().strip():
            self.wxauto_chat_var.set(sessions[0])
        lines = [f"会话数: {len(sessions)}"]
        lines.extend([f"- {s}" for s in sessions[:100]])
        self._set_wxauto_output(lines)
        self._log(f"WxAuto 已读取会话 {len(sessions)} 个")

    def run_wxauto_read_messages(self) -> None:
        self._run_job_in_thread("WxAuto 读取消息", self._run_wxauto_read_messages_internal)

    def _run_wxauto_read_messages_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        chat_name = self.wxauto_chat_var.get().strip()
        if not chat_name:
            raise RuntimeError("请先输入会话名，或先点击“刷新会话”。")
        rows = wxauto_read_chat_messages(chat_name=chat_name, limit=80)
        lines = [f"会话: {chat_name}", f"消息条数: {len(rows)}", ""]
        lines.extend(rows)
        self._set_wxauto_output(lines)
        self._log(f"WxAuto 已读取 {chat_name} 最近消息 {len(rows)} 条")

    def run_wxauto_send_message(self) -> None:
        self._run_job_in_thread("WxAuto 发送消息", self._run_wxauto_send_message_internal)

    def _run_wxauto_send_message_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        chat_name = self.wxauto_chat_var.get().strip()
        if not chat_name:
            raise RuntimeError("请先输入会话名。")
        text = self.wxauto_send_var.get().strip()
        if not text:
            raise RuntimeError("请先输入要发送的文本。")
        wxauto_send_text_message(chat_name=chat_name, text=text)
        self._set_wxauto_output([f"已发送到 {chat_name}:", text])
        self._log(f"WxAuto 发送成功: {chat_name}")

    def run_wxauto_list_friends(self) -> None:
        self._run_job_in_thread("WxAuto 获取好友", self._run_wxauto_list_friends_internal)

    def _run_wxauto_list_friends_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        names = wxauto_list_friends(max_items=200)
        lines = [f"好友数(最多200): {len(names)}"]
        lines.extend([f"- {n}" for n in names])
        self._set_wxauto_output(lines)
        self._log(f"WxAuto 已读取好友 {len(names)} 个")

    def pick_wxauto_file(self) -> None:
        p = filedialog.askopenfilename(title="选择要发送的文件")
        if p:
            self.wxauto_file_var.set(p)

    def run_wxauto_send_file(self) -> None:
        self._run_job_in_thread("WxAuto 发送文件", self._run_wxauto_send_file_internal)

    def _run_wxauto_send_file_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        chat_name = self.wxauto_chat_var.get().strip()
        if not chat_name:
            raise RuntimeError("请先输入会话名。")
        raw = self.wxauto_file_var.get().strip()
        if not raw:
            raise RuntimeError("请先选择文件。")
        paths = [p.strip() for p in raw.split(";") if p.strip()]
        wxauto_send_files(chat_name=chat_name, file_paths=paths)
        self._set_wxauto_output([f"已发送文件到 {chat_name}:", *paths])
        self._log(f"WxAuto 发送文件成功: {chat_name}")

    def run_wxauto_listen_start(self) -> None:
        self._run_job_in_thread("WxAuto 开始监听", self._run_wxauto_listen_start_internal)

    def _run_wxauto_listen_start_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        chat_name = self.wxauto_chat_var.get().strip()
        if not chat_name:
            raise RuntimeError("请先输入会话名。")
        wxauto_listen_start(chat_name=chat_name)
        self._set_wxauto_output([f"已开始监听: {chat_name}", "点击“轮询消息”查看新消息。"])
        self._log(f"WxAuto 监听已启动: {chat_name}")

    def run_wxauto_listen_poll(self) -> None:
        self._run_job_in_thread("WxAuto 轮询消息", self._run_wxauto_listen_poll_internal)

    def _run_wxauto_listen_poll_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        lines = wxauto_listen_poll()
        if not lines:
            lines = ["暂无新消息。"]
        self._set_wxauto_output(lines)
        self._log("WxAuto 轮询完成")

    def run_wxauto_listen_stop(self) -> None:
        self._run_job_in_thread("WxAuto 停止监听", self._run_wxauto_listen_stop_internal)

    def _run_wxauto_listen_stop_internal(self, cancel_event: threading.Event) -> None:
        check_cancel(cancel_event)
        wxauto_listen_stop()
        self._set_wxauto_output(["监听已停止。"])
        self._log("WxAuto 监听已停止")

    def save_config_from_form(self) -> None:
        try:
            vault_path = self.vault_var.get().strip()
            daily_folder = self.daily_var.get().strip()
            database_file = self.db_var.get().strip()
            if not vault_path:
                messagebox.showwarning(APP_NAME, "请先填写你自己的 Obsidian Vault 路径，然后再保存配置。")
                return
            if not daily_folder:
                messagebox.showwarning(APP_NAME, "请先填写你创建的 Obsidian 日报目录，然后再保存配置。")
                return
            if not database_file:
                messagebox.showwarning(APP_NAME, "请先填写你创建的 Obsidian 数据库文件路径，然后再保存配置。")
                return

            # Prefer in-memory settings to avoid save failure caused by temporary
            # on-disk format incompatibility.
            settings = self.current_settings
            if settings is None:
                settings = load_settings(str(self.config_file))

            def _safe_int(v: str, default: int, lo: int, hi: int) -> int:
                try:
                    n = int((v or "").strip())
                except Exception:
                    n = default
                return max(lo, min(hi, n))

            settings.obsidian = ObsidianConfig(
                vault_path=vault_path,
                daily_folder=daily_folder,
                database_file=database_file,
            )
            _, created_daily, created_db = ensure_obsidian_storage(settings.obsidian)
            settings.scheduler = SchedulerConfig(
                hour=_safe_int(self.hour_var.get(), settings.scheduler.hour, 0, 23),
                minute=_safe_int(self.minute_var.get(), settings.scheduler.minute, 0, 59),
                timezone=settings.scheduler.timezone,
            )
            save_settings(str(self.config_file), settings)
            self._load_into_form()
            self.reload_schedule()
            messagebox.showinfo(
                APP_NAME,
                "配置已保存，并已自动创建日报目录与数据库文件。\n"
                f"日报目录: {created_daily}\n数据库文件: {created_db}\n\n"
                "提示：这两个路径用于日报和数据存储，建议放在 Obsidian 的报告目录中。",
            )
        except Exception as e:
            messagebox.showerror(APP_NAME, f"保存失败: {e}")

    def _start_scheduler(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()
        self.reload_schedule()

    def reload_schedule(self) -> None:
        settings = load_settings(str(self.config_file))
        self.scheduler.remove_all_jobs()
        self.scheduler.add_job(
            func=lambda: self._run_job_in_thread("定时扫描", self._run_once_internal),
            trigger=CronTrigger(hour=settings.scheduler.hour, minute=settings.scheduler.minute, timezone=settings.scheduler.timezone),
            id="desktop_daily_job",
            replace_existing=True,
        )
        self._log(f"定时任务已重载: 每天 {settings.scheduler.hour:02d}:{settings.scheduler.minute:02d} ({settings.scheduler.timezone})")

    def _run_job_in_thread(self, title: str, fn: Callable[[threading.Event], None]) -> None:
        with self.job_lock:
            if self.current_job_thread is not None and self.current_job_thread.is_alive():
                messagebox.showwarning(APP_NAME, f"当前任务“{self.current_job_name}”正在执行，请先暂停或等待完成。")
                return
            cancel_event = threading.Event()
            self.current_job_cancel_event = cancel_event
            self.current_job_name = title

        def worker() -> None:
            self._set_busy_state(True)
            self.status_var.set(f"{title}中...")
            try:
                fn(cancel_event)
            except UserCancelledError:
                self._log(f"{title}已暂停")
                self.status_var.set(f"{title}已暂停")
            except Exception as e:
                self._log(f"{title}失败: {e}")
                self.status_var.set(f"{title}失败")
            else:
                self.status_var.set(f"{title}完成")
            finally:
                with self.job_lock:
                    self.current_job_thread = None
                    self.current_job_cancel_event = None
                    self.current_job_name = ""
                self._set_busy_state(False)

        t = threading.Thread(target=worker, daemon=True)
        with self.job_lock:
            self.current_job_thread = t
        t.start()

    def pause_current_task(self) -> None:
        with self.job_lock:
            if self.current_job_cancel_event is None or self.current_job_thread is None or not self.current_job_thread.is_alive():
                self._log("当前没有可暂停的任务")
                return
            self.current_job_cancel_event.set()
            self._log(f"已请求暂停任务：{self.current_job_name}")

    def resolve_tokens(self) -> None:
        self._run_job_in_thread("Token补全", self._resolve_tokens_internal)

    def _resolve_tokens_internal(self, cancel_event: threading.Event) -> None:
        settings = load_settings(str(self.config_file))
        rr = auto_resolve_member_tokens(settings, cancel_event=cancel_event, progress_cb=lambda msg: self._log(msg))
        save_settings(str(self.config_file), settings)
        self._load_into_form()
        self._log(f"Token补全完成: 新增 {rr.resolved}, 缺失 {rr.unresolved}")

    def run_once_now(self) -> None:
        self._run_job_in_thread("立即扫描", self._run_once_internal)

    def _run_once_internal(self, cancel_event: threading.Event) -> None:
        self._queue_progress_event("reset", {})
        current_step = "load_config"
        try:
            self._queue_progress_event("step", {"step_key": "load_config", "status": "running", "detail": "读取配置文件"})
            settings = load_settings(str(self.config_file))
            self._queue_progress_event(
                "step",
                {"step_key": "load_config", "status": "done", "detail": f"配置加载完成，启用源 {len(settings.sources)} 个"},
            )

            current_step = "resolve_tokens"
            self._queue_progress_event("step", {"step_key": "resolve_tokens", "status": "running", "detail": "校验并补全 member_token"})
            rr = auto_resolve_member_tokens(
                settings,
                cancel_event=cancel_event,
                progress_cb=lambda msg: self._queue_progress_event(
                    "step", {"step_key": "resolve_tokens", "status": "running", "detail": msg}
                ),
            )
            self._queue_progress_event(
                "step",
                {"step_key": "resolve_tokens", "status": "done", "detail": f"新补全 {rr.resolved} 条，未补全 {rr.unresolved} 条"},
            )

            current_step = "save_config"
            self._queue_progress_event("step", {"step_key": "save_config", "status": "running", "detail": "保存最新配置"})
            save_settings(str(self.config_file), settings)
            self._queue_progress_event("step", {"step_key": "save_config", "status": "done", "detail": "配置已保存"})

            def pipeline_progress(step: str, status: str, detail: str) -> None:
                nonlocal current_step
                if status == "running":
                    current_step = step
                self._queue_progress_event("step", {"step_key": step, "status": status, "detail": detail})

            result = run_once(settings, progress_cb=pipeline_progress, cancel_event=cancel_event)
            summary_stats = (
                f"{result.get('scan_summary_title', '本次扫描完成')} | "
                f"{result.get('scan_summary_meta', '')}"
            ).strip(" |")
            self._queue_progress_event(
                "scan_summary",
                {
                    "stats": summary_stats,
                    "points": str(result.get("scan_summary_points", "")),
                    "point_links": str(result.get("scan_summary_points_links", "")),
                },
            )
            self._log(f"自动补全 token: 新补全 {rr.resolved}, 未补全 {rr.unresolved}")
            self._log(
                f"扫描完成: 原始新增 {result.get('raw_new_count', result['new_count'])} 条, "
                f"过滤后保留 {result['new_count']} 条, 剔除 {result.get('filtered_out_count', 0)} 条, "
                f"覆盖 {result['author_count']} 位作者, 数据库: {result['database']}"
            )
        except UserCancelledError:
            self._queue_progress_event("step", {"step_key": current_step, "status": "failed", "detail": "用户暂停了任务"})
            raise
        except Exception as e:
            self._queue_progress_event("step", {"step_key": current_step, "status": "failed", "detail": f"任务异常：{e}"})
            raise

    def run_backfill_action(self) -> None:
        self._run_job_in_thread("区间回补", self._run_backfill_internal)

    def _run_backfill_internal(self, cancel_event: threading.Event) -> None:
        start = self.start_entry.get().strip()
        end = self.end_entry.get().strip()
        result = run_backfill(
            str(self.config_file),
            start,
            end,
            cancel_event=cancel_event,
            progress_cb=lambda status, detail: self._log(f"回补进度: {detail}"),
        )
        self._log(f"回补完成: 区间总数 {result.total_in_range}, 新增入库 {result.added_to_db}, 报告 {result.report_file}")

    def import_sources_action(self) -> None:
        text = self.import_text.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning(APP_NAME, "请先输入导入内容")
            return
        self._run_job_in_thread("导入作者", lambda cancel_event: self._import_sources_internal(text, cancel_event))

    def _import_sources_internal(self, text: str, cancel_event: threading.Event) -> None:
        incoming = parse_import_text(text)
        settings = load_settings(str(self.config_file))
        seen = {source_key(s) for s in settings.sources}
        added = 0
        for s in incoming:
            if cancel_event.is_set():
                raise UserCancelledError("用户已暂停当前任务")
            k = source_key(s)
            if k in seen:
                continue
            seen.add(k)
            settings.sources.append(s)
            added += 1

        rr = auto_resolve_member_tokens(settings, cancel_event=cancel_event, progress_cb=lambda msg: self._log(msg))
        save_settings(str(self.config_file), settings)
        self._load_into_form()
        self.import_text.delete("1.0", "end")
        self._log(f"导入完成: 解析 {len(incoming)} 条, 新增 {added} 条, token补全 {rr.resolved} 条")


def main() -> None:
    app = DesktopApp()
    app.mainloop()


if __name__ == "__main__":
    main()
