from __future__ import annotations


def notify(enabled: bool, title: str, message: str) -> None:
    if not enabled:
        return

    print(f"[NOTIFY] {title}: {message}")

    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass
