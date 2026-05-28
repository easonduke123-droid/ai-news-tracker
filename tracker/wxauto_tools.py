from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any

_LISTEN_WX: Any | None = None


@dataclass(slots=True)
class WxAutoCapability:
    key: str
    title: str
    description: str
    available: bool


def _import_wechat_class() -> Any:
    _ensure_local_wxauto_on_path()
    from wxauto import WeChat  # type: ignore

    return WeChat


def _ensure_local_wxauto_on_path() -> None:
    root = Path(__file__).resolve().parent.parent
    local_pkg = root / "SetupPackages" / "wxauto-main"
    if local_pkg.exists():
        p = str(local_pkg)
        if p not in sys.path:
            sys.path.insert(0, p)


def connect_wxauto() -> Any:
    WeChat = _import_wechat_class()
    return WeChat()


def inspect_capabilities() -> list[WxAutoCapability]:
    caps: list[WxAutoCapability] = []
    try:
        WeChat = _import_wechat_class()
    except Exception:
        return [
            WxAutoCapability(
                key="import",
                title="Load wxauto",
                description="wxauto is not importable. Install wxauto and keep WeChat running.",
                available=False,
            )
        ]

    defs = [
        ("session_list", "Session list", "List current chat sessions", "GetSessionList"),
        ("chat_with", "Open chat", "Open target chat by name", "ChatWith"),
        ("read_messages", "Read messages", "Read recent messages in current chat", "GetAllMessage"),
        ("send_text", "Send text", "Send a text message", "SendMsg"),
        ("send_files", "Send files", "Send file(s) to target chat", "SendFiles"),
        ("listen_chat", "Listen chat", "Listen new incoming messages", "AddListenChat"),
        ("poll_listen", "Poll listened", "Fetch listened message batches", "GetListenMessage"),
        ("switch_contact", "Switch contacts", "Switch to contacts page", "SwitchToContact"),
        ("friend_list", "List friends", "Read contact/friend list", "GetAllFriends"),
    ]

    for key, title, desc, fn in defs:
        caps.append(
            WxAutoCapability(
                key=key,
                title=title,
                description=desc,
                available=hasattr(WeChat, fn),
            )
        )
    return caps


def get_session_list(max_items: int = 100) -> list[str]:
    wx = connect_wxauto()
    raw = wx.GetSessionList(reset=True)
    if isinstance(raw, dict):
        names = list(raw.keys())
    elif isinstance(raw, list):
        names = [str(i) for i in raw]
    else:
        names = []
    return [str(i).strip() for i in names if str(i).strip()][:max_items]


def read_chat_messages(chat_name: str, limit: int = 50) -> list[str]:
    wx = connect_wxauto()
    ok = wx.ChatWith(chat_name)
    if not ok:
        raise RuntimeError(f"Chat not found: {chat_name}")

    rows = wx.GetAllMessage()
    if not isinstance(rows, list):
        return []
    rows = rows[-max(1, limit) :]
    out: list[str] = []
    for idx, row in enumerate(rows, start=1):
        out.append(_format_row(idx, row))
    return out


def send_text_message(chat_name: str, text: str) -> None:
    if not text.strip():
        raise RuntimeError("Message text is empty.")
    wx = connect_wxauto()
    ok = wx.ChatWith(chat_name)
    if not ok:
        raise RuntimeError(f"Chat not found: {chat_name}")
    wx.SendMsg(text)


def list_friends(max_items: int = 200) -> list[str]:
    wx = connect_wxauto()
    if hasattr(wx, "SwitchToContact"):
        wx.SwitchToContact()
    rows = wx.GetAllFriends()
    if not isinstance(rows, list):
        return []
    names = [str(i).strip() for i in rows if str(i).strip()]
    return names[:max_items]


def send_files(chat_name: str, file_paths: list[str]) -> None:
    paths = [str(Path(p).expanduser()).strip() for p in file_paths if str(p).strip()]
    if not paths:
        raise RuntimeError("No file path provided.")
    for p in paths:
        if not Path(p).exists():
            raise RuntimeError(f"File not found: {p}")
    wx = connect_wxauto()
    ok = wx.ChatWith(chat_name)
    if not ok:
        raise RuntimeError(f"Chat not found: {chat_name}")
    wx.SendFiles(paths if len(paths) > 1 else paths[0])


def listen_start(chat_name: str) -> None:
    global _LISTEN_WX
    wx = connect_wxauto()
    ok = wx.ChatWith(chat_name)
    if not ok:
        raise RuntimeError(f"Chat not found: {chat_name}")
    wx.AddListenChat(chat_name)
    _LISTEN_WX = wx


def listen_poll() -> list[str]:
    if _LISTEN_WX is None:
        raise RuntimeError("Listen session not started.")
    data = _LISTEN_WX.GetListenMessage()
    lines: list[str] = []
    if isinstance(data, dict):
        for chat, msgs in data.items():
            lines.append(f"[{chat}]")
            if isinstance(msgs, list):
                for idx, row in enumerate(msgs, start=1):
                    lines.append(_format_row(idx, row))
    elif isinstance(data, list):
        for idx, row in enumerate(data, start=1):
            lines.append(_format_row(idx, row))
    else:
        lines.append(str(data))
    return lines


def listen_stop() -> None:
    global _LISTEN_WX
    _LISTEN_WX = None


def _format_row(idx: int, row: Any) -> str:
    if isinstance(row, (list, tuple)):
        parts = [str(p).strip() for p in row if str(p).strip()]
        if len(parts) >= 3:
            return f"{idx}. {parts[0]} | {parts[1]}: {parts[2]}"
        if parts:
            return f"{idx}. " + " | ".join(parts)
    if isinstance(row, dict):
        sender = str(row.get("sender") or row.get("from") or "").strip()
        content = str(row.get("content") or row.get("text") or "").strip()
        ts = str(row.get("time") or row.get("timestamp") or "").strip()
        line = " | ".join([i for i in [ts, sender, content] if i])
        return f"{idx}. {line}" if line else f"{idx}. {row}"
    return f"{idx}. {row}"
