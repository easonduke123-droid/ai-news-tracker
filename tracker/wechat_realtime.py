from __future__ import annotations

from datetime import datetime, timedelta
from threading import Event
from typing import Any, Callable
import os
import subprocess
import time

from tracker.cancel import check_cancel
from tracker.wechat_groups import GroupMessage

ProgressCallback = Callable[[str], None]

MODERN_WECHAT_PROCESSES = {"WeChatAppEx.exe", "Weixin.exe"}
CLASSIC_WECHAT_PROCESSES = {"WeChat.exe"}
ALL_WECHAT_PROCESSES = MODERN_WECHAT_PROCESSES | CLASSIC_WECHAT_PROCESSES


def discover_live_groups(progress_cb: ProgressCallback | None = None) -> list[str]:
    runtime = _detect_wechat_runtime()

    # Prefer UI automation on modern runtime (WeChatAppEx/Weixin).
    # In mixed runtime, wcferry can still attach to an incompatible process and hang.
    if runtime["has_modern"]:
        wx = _try_new_wxauto()
        if wx is not None:
            names = _get_wxauto_session_names(wx)
            if names:
                _emit(progress_cb, f"实时模式发现会话: {len(names)} 个（WeChatAppEx/Weixin）")
                return names
            _emit(progress_cb, "wxauto 已连接，但暂未读取到会话列表。")
        raise RuntimeError(
            "检测到新版微信（WeChatAppEx/Weixin），但未成功连接 UI 自动化。"
            "请先把微信主窗口切到前台后重试；如仍失败，请改用“目录导入模式”。"
        )

    # Primary: wcferry
    wcf = _try_new_wcf()
    if wcf is not None:
        groups = _discover_groups_from_wcf(wcf)
        _safe_cleanup_wcf(wcf)
        if groups:
            _emit(progress_cb, f"实时模式发现群: {len(groups)} 个")
            return groups
        _emit(progress_cb, "wcferry 已连接，但未读取到群聊列表。")

    # Fallback: wxauto
    wx = _try_new_wxauto()
    if wx is not None:
        names = _get_wxauto_session_names(wx)
        if names:
            _emit(progress_cb, f"实时模式发现会话: {len(names)} 个")
            return names

    raise RuntimeError(
        "实时微信模式不可用。请先启动并登录 PC 微信；如使用新版 WeChatAppEx，建议切换“目录导入模式”。"
    )


def collect_live_messages(
    selected_groups: list[str],
    lookback_minutes: int = 120,
    per_group_limit: int = 80,
    progress_cb: ProgressCallback | None = None,
    cancel_event: Event | None = None,
) -> list[GroupMessage]:
    if not selected_groups:
        return []

    runtime = _detect_wechat_runtime()

    # Prefer UI automation on modern runtime (WeChatAppEx/Weixin).
    # In mixed runtime, wcferry can still attach to an incompatible process and hang.
    if runtime["has_modern"]:
        wx = _try_new_wxauto()
        if wx is not None:
            return _collect_messages_with_wxauto(
                wx,
                selected_groups=selected_groups,
                lookback_minutes=lookback_minutes,
                per_group_limit=per_group_limit,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
        raise RuntimeError(
            "检测到新版微信（WeChatAppEx/Weixin），但未成功连接 UI 自动化。"
            "请改用“目录导入模式”，或将微信主窗口切到前台后重试。"
        )

    wcf = _try_new_wcf()
    if wcf is not None:
        try:
            return _collect_messages_with_wcf(
                wcf,
                selected_groups=selected_groups,
                lookback_minutes=lookback_minutes,
                per_group_limit=per_group_limit,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
        finally:
            _safe_cleanup_wcf(wcf)

    wx = _try_new_wxauto()
    if wx is not None:
        return _collect_messages_with_wxauto(
            wx,
            selected_groups=selected_groups,
            lookback_minutes=lookback_minutes,
            per_group_limit=per_group_limit,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    raise RuntimeError("实时模式不可用：未能连接 wcferry 或 wxauto。")


def _collect_messages_with_wcf(
    wcf: Any,
    selected_groups: list[str],
    lookback_minutes: int,
    per_group_limit: int,
    progress_cb: ProgressCallback | None,
    cancel_event: Event | None,
) -> list[GroupMessage]:
    check_cancel(cancel_event)
    contacts = _safe_get_contacts(wcf)
    name_to_wxid = _build_group_map(contacts)
    cutoff_ts = int((datetime.now() - timedelta(minutes=max(1, lookback_minutes))).timestamp())
    out: list[GroupMessage] = []

    db_names = _safe_get_db_names(wcf)
    msg_dbs = [d for d in db_names if "msg" in d.lower()] or db_names
    for group_name in selected_groups:
        check_cancel(cancel_event)
        wxid = name_to_wxid.get(group_name)
        if not wxid:
            _emit(progress_cb, f"未找到群 ID，跳过: {group_name}")
            continue
        rows = []
        for db in msg_dbs:
            rows = _query_recent_group_msgs(
                wcf,
                db_name=db,
                wxid=wxid,
                cutoff_ts=cutoff_ts,
                limit=max(10, per_group_limit),
            )
            if rows:
                break
        parsed = _convert_wcf_rows(group_name, rows)
        out.extend(parsed[:per_group_limit])
        _emit(progress_cb, f"{group_name}: 获取 {len(parsed[:per_group_limit])} 条")

    return out


def _collect_messages_with_wxauto(
    wx: Any,
    selected_groups: list[str],
    lookback_minutes: int,
    per_group_limit: int,
    progress_cb: ProgressCallback | None,
    cancel_event: Event | None,
) -> list[GroupMessage]:
    now = datetime.now()
    cutoff = now - timedelta(minutes=max(1, lookback_minutes))

    out: list[GroupMessage] = []
    for group in selected_groups:
        check_cancel(cancel_event)
        _emit(progress_cb, f"实时抓取(wxauto): {group}")
        _wxauto_chat_with(wx, group)
        time.sleep(0.5)
        rows = _wxauto_get_messages(wx, limit=per_group_limit)
        out.extend(_convert_wxauto_rows(group, rows, cutoff=cutoff))
    return out


def _emit(cb: ProgressCallback | None, msg: str) -> None:
    if cb is not None:
        cb(msg)


def _try_new_wcf() -> Any | None:
    try:
        import wcferry.client as wcf_client  # type: ignore
    except Exception:
        return None

    # Avoid hard process exit in wcferry init failure paths (it may call os._exit).
    runtime = _detect_wechat_runtime()
    if not runtime["has_classic"]:
        return None

    old_exit = getattr(wcf_client.os, "_exit", None)

    def _guarded_exit(code: int) -> None:
        raise RuntimeError(f"wcferry exited during init: {code}")

    try:
        if callable(old_exit):
            wcf_client.os._exit = _guarded_exit
        wcf = wcf_client.Wcf(debug=False, block=False)
        if hasattr(wcf, "is_login") and callable(wcf.is_login) and not wcf.is_login():
            _safe_cleanup_wcf(wcf)
            return None
        return wcf
    except Exception:
        return None
    finally:
        if callable(old_exit):
            wcf_client.os._exit = old_exit


def _has_wechat_install() -> bool:
    exe_candidates = [
        os.path.join(os.getenv("ProgramFiles", ""), "Tencent", "WeChat", "WeChat.exe"),
        os.path.join(os.getenv("ProgramFiles(x86)", ""), "Tencent", "WeChat", "WeChat.exe"),
        os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "Tencent", "WeChat", "WeChat.exe"),
        os.path.join(os.getenv("ProgramFiles", ""), "Tencent", "Weixin", "Weixin.exe"),
        os.path.join(os.getenv("ProgramFiles(x86)", ""), "Tencent", "Weixin", "Weixin.exe"),
        os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "Tencent", "xwechat", "WeChatAppEx.exe"),
    ]
    for p in exe_candidates:
        if p and os.path.exists(p):
            return True

    try:
        import winreg  # type: ignore

        for reg_key, exe_name in (
            (r"Software\Tencent\WeChat", "WeChat.exe"),
            (r"Software\Tencent\Weixin", "Weixin.exe"),
            (r"Software\Tencent\xwechat", "WeChatAppEx.exe"),
        ):
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key)
                install_path, _ = winreg.QueryValueEx(key, "InstallPath")
                if install_path:
                    exe = os.path.join(str(install_path), exe_name)
                    if os.path.exists(exe):
                        return True
            except Exception:
                continue
    except Exception:
        pass

    return False


def _has_wechat_install_or_runtime() -> bool:
    if _has_wechat_install():
        return True
    runtime = _detect_wechat_runtime()
    return runtime["has_any"]


def _detect_wechat_runtime() -> dict[str, bool]:
    names = _running_process_names()
    has_classic = any(n in names for n in CLASSIC_WECHAT_PROCESSES)
    has_modern = any(n in names for n in MODERN_WECHAT_PROCESSES)
    return {
        "has_any": has_classic or has_modern,
        "has_classic": has_classic,
        "has_modern": has_modern,
    }


def _running_process_names() -> set[str]:
    names: set[str] = set()
    try:
        out = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        for raw in out.splitlines():
            if not raw:
                continue
            cols = [c.strip('"') for c in raw.split('","')]
            if cols and cols[0]:
                names.add(cols[0].strip())
    except Exception:
        pass
    return names


def _safe_cleanup_wcf(wcf: Any) -> None:
    try:
        fn = getattr(wcf, "cleanup", None)
        if callable(fn):
            fn()
    except Exception:
        pass


def _safe_get_contacts(wcf: Any) -> list[dict[str, Any]]:
    try:
        data = wcf.get_contacts()
    except Exception:
        return []
    if isinstance(data, list):
        out: list[dict[str, Any]] = []
        for x in data:
            if isinstance(x, dict):
                out.append(x)
        return out
    return []


def _discover_groups_from_wcf(wcf: Any) -> list[str]:
    contacts = _safe_get_contacts(wcf)
    names = []
    for c in contacts:
        wxid = str(c.get("wxid") or c.get("UserName") or "")
        name = str(c.get("name") or c.get("NickName") or c.get("remark") or "")
        if wxid.endswith("@chatroom") and name:
            names.append(name.strip())
    seen: set[str] = set()
    out: list[str] = []
    for n in names:
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return sorted(out, key=str.lower)


def _build_group_map(contacts: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in contacts:
        wxid = str(c.get("wxid") or c.get("UserName") or "")
        name = str(c.get("name") or c.get("NickName") or c.get("remark") or "").strip()
        if wxid.endswith("@chatroom") and name:
            out[name] = wxid
    return out


def _safe_get_db_names(wcf: Any) -> list[str]:
    try:
        dbs = wcf.get_dbs()
    except Exception:
        return []
    out: list[str] = []
    if isinstance(dbs, list):
        for d in dbs:
            if isinstance(d, str):
                out.append(d)
            elif isinstance(d, dict):
                name = str(d.get("name") or d.get("db_name") or "")
                if name:
                    out.append(name)
            elif isinstance(d, (list, tuple)) and d:
                out.append(str(d[0]))
    return out


def _query_recent_group_msgs(wcf: Any, db_name: str, wxid: str, cutoff_ts: int, limit: int) -> list[dict[str, Any]]:
    sqls = [
        (
            "SELECT StrTalker as talker, StrContent as content, CreateTime as ts, Type as type, "
            "IsSender as is_sender FROM MSG WHERE StrTalker='{wxid}' AND CreateTime>={cutoff} "
            "ORDER BY CreateTime DESC LIMIT {limit}"
        ),
        (
            "SELECT TalkerId as talker, Content as content, CreateTime as ts, Type as type, "
            "IsSender as is_sender FROM MSG WHERE TalkerId='{wxid}' AND CreateTime>={cutoff} "
            "ORDER BY CreateTime DESC LIMIT {limit}"
        ),
    ]
    for tpl in sqls:
        sql = tpl.format(wxid=wxid.replace("'", "''"), cutoff=cutoff_ts, limit=max(1, limit))
        try:
            rows = wcf.query_sql(db_name, sql)
        except Exception:
            continue
        if isinstance(rows, list) and rows:
            out: list[dict[str, Any]] = []
            for r in rows:
                if isinstance(r, dict):
                    out.append(r)
            if out:
                return out
    return []


def _convert_wcf_rows(group_name: str, rows: list[dict[str, Any]]) -> list[GroupMessage]:
    out: list[GroupMessage] = []
    for i, r in enumerate(rows):
        content = str(r.get("content") or "").strip()
        if not content:
            continue
        ts = _parse_any_dt(r.get("ts")) or datetime.now()
        sender = "未知"
        # Group message content often encoded like: "sender_wxid:\nmessage"
        if ":\n" in content:
            maybe_sender, rest = content.split(":\n", 1)
            if maybe_sender and len(maybe_sender) <= 80:
                sender = maybe_sender.strip()
                content = rest.strip()
        out.append(
            GroupMessage(
                group_name=group_name,
                sender=sender,
                content=content,
                ts=ts,
                source_file=f"wcf:{group_name}:{i}",
            )
        )
    return out


def _try_new_wxauto() -> Any | None:
    try:
        from tracker.wxauto_tools import _ensure_local_wxauto_on_path  # type: ignore

        _ensure_local_wxauto_on_path()
        from wxauto import WeChat  # type: ignore
        import wxauto.wxauto as wx_module  # type: ignore
    except Exception:
        return None

    # 1) Try default path.
    try:
        return WeChat()
    except Exception:
        pass

    # 2) Try adapting to current top-level WeChat windows (for mixed/new runtimes).
    candidates = _find_wechat_window_candidates()
    if not candidates:
        return None

    original_find_window = getattr(wx_module, "FindWindow", None)
    original_uia_api = getattr(WeChat, "UiaAPI", None)
    for hwnd, class_name in candidates:
        try:
            if hasattr(wx_module, "uia") and hasattr(wx_module.uia, "WindowControl"):
                WeChat.UiaAPI = wx_module.uia.WindowControl(ClassName=class_name, searchDepth=1)

            if callable(original_find_window):
                def _patched_find_window(classname=None, name=None, _hwnd=hwnd):
                    if (classname in (None, "", "WeChatMainWndForPC")) and not name:
                        return _hwnd
                    try:
                        return original_find_window(classname=classname, name=name)
                    except Exception:
                        return 0

                wx_module.FindWindow = _patched_find_window

            wx = WeChat()
            if hasattr(wx_module, "uia") and hasattr(wx_module.uia, "WindowControl"):
                try:
                    wx.UiaAPI = wx_module.uia.WindowControl(ClassName=class_name, searchDepth=1)
                except Exception:
                    pass
            return wx
        except Exception:
            continue
        finally:
            if callable(original_find_window):
                wx_module.FindWindow = original_find_window
            if original_uia_api is not None:
                WeChat.UiaAPI = original_uia_api
    return None


def _find_wechat_window_candidates() -> list[tuple[int, str]]:
    try:
        import psutil  # type: ignore
        import win32gui  # type: ignore
        import win32process  # type: ignore
    except Exception:
        return []

    wanted = {"WeChat.exe", "Weixin.exe", "WeChatAppEx.exe"}
    pid_name: dict[int, str] = {}
    try:
        for p in psutil.process_iter(["name"]):
            name = str(p.info.get("name") or "")
            if name in wanted:
                pid_name[p.pid] = name
    except Exception:
        return []

    if not pid_name:
        return []

    rows: list[tuple[int, str, str]] = []

    def _cb(hwnd: int, _ctx: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            pname = pid_name.get(pid)
            if not pname:
                return True
            cls = str(win32gui.GetClassName(hwnd) or "").strip()
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            if cls:
                rows.append((hwnd, cls, f"{pname}|{title}"))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return []

    # Prefer classic first, then non-empty title, then stable hwnd order.
    def _score(item: tuple[int, str, str]) -> tuple[int, int, int]:
        hwnd, _cls, meta = item
        pname = meta.split("|", 1)[0]
        title = meta.split("|", 1)[1] if "|" in meta else ""
        classic_rank = 0 if pname == "WeChat.exe" else 1
        title_rank = 0 if title else 1
        return classic_rank, title_rank, hwnd

    rows = sorted(rows, key=_score)
    out: list[tuple[int, str]] = []
    seen_cls: set[str] = set()
    for hwnd, cls, _meta in rows:
        if cls in seen_cls:
            continue
        seen_cls.add(cls)
        out.append((hwnd, cls))
    return out


def _get_wxauto_session_names(wx: Any) -> list[str]:
    methods = ["GetSessionList", "GetSessionListName", "GetAllChats"]
    for m in methods:
        fn = getattr(wx, m, None)
        if not callable(fn):
            continue
        try:
            data = fn()
            names = _normalize_session_names(data)
            if names:
                return names
        except Exception:
            continue
    return []


def _normalize_session_names(data: Any) -> list[str]:
    out: list[str] = []
    if isinstance(data, dict):
        for k in data.keys():
            out.append(str(k).strip())
    elif isinstance(data, (list, tuple, set)):
        for v in data:
            if isinstance(v, str):
                out.append(v.strip())
            elif isinstance(v, dict):
                name = str(v.get("name") or v.get("session") or "").strip()
                if name:
                    out.append(name)
            elif isinstance(v, (list, tuple)) and v:
                out.append(str(v[0]).strip())
    return [x for x in out if x]


def _wxauto_chat_with(wx: Any, group: str) -> None:
    for m in ["ChatWith", "SwitchToChat", "FindChat"]:
        fn = getattr(wx, m, None)
        if not callable(fn):
            continue
        try:
            fn(group)
            return
        except Exception:
            continue
    raise RuntimeError(f"无法切换到会话: {group}")


def _wxauto_get_messages(wx: Any, limit: int) -> list[Any]:
    methods = ["GetAllMessage", "GetAllMessages", "GetLastMessage", "GetRecentMessages"]
    for m in methods:
        fn = getattr(wx, m, None)
        if not callable(fn):
            continue
        for args in ((limit,), tuple()):
            try:
                data = fn(*args)
                if isinstance(data, list):
                    return data[-limit:]
                if data is not None:
                    return [data]
            except Exception:
                continue
    return []


def _convert_wxauto_rows(group_name: str, rows: list[Any], cutoff: datetime) -> list[GroupMessage]:
    out: list[GroupMessage] = []
    for idx, r in enumerate(rows):
        sender = "未知"
        content = ""
        ts = datetime.now()
        if isinstance(r, dict):
            sender = str(r.get("sender") or r.get("from") or sender)
            content = str(r.get("content") or r.get("text") or r.get("msg") or "")
            ts = _parse_any_dt(r.get("time") or r.get("timestamp")) or ts
        elif isinstance(r, (list, tuple)):
            if len(r) >= 2:
                sender = str(r[0])
                content = str(r[1])
            elif len(r) == 1:
                content = str(r[0])
        else:
            content = str(r)
        content = content.strip()
        if not content or ts < cutoff:
            continue
        out.append(
            GroupMessage(
                group_name=group_name,
                sender=sender,
                content=content,
                ts=ts,
                source_file=f"wxauto:{group_name}:{idx}",
            )
        )
    return out


def _parse_any_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(int(raw))
        except Exception:
            return None
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            pass
    return None
