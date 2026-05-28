from __future__ import annotations

from threading import Event


class UserCancelledError(RuntimeError):
    pass


def check_cancel(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise UserCancelledError("用户已暂停当前任务")
