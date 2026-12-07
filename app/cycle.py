"""只跑一轮无限抽抽乐点击：再抽一次 → 确认 → 跳过。永不点击确定结果。"""

from __future__ import annotations

import random

from PySide6.QtCore import QObject, QTimer, Signal

from .config import load_calibration
from .game_window import (
    click_client,
    focus_window,
    in_forbidden_zone,
    is_stop_hotkey_down,
)
from .i18n import tr


def _pair(cfg: dict, min_key: str, max_key: str) -> tuple[int, int]:
    low = int(cfg.get(min_key, 0))
    high = int(cfg.get(max_key, low))
    if high < low:
        high = low
    return low, high


def _append_burst_steps(
    steps: list[tuple[str, int, int]],
    name: str,
    count: int,
    before: tuple[int, int],
    between: tuple[int, int],
) -> None:
    for index in range(max(1, count)):
        low, high = before if index == 0 else between
        steps.append((name, low, high))


def main_steps(cfg: dict) -> list[tuple[str, int, int]]:
    steps = [
        ("focus", *_pair(cfg, "focus_delay_min_ms", "focus_delay_max_ms")),
        ("reroll", *_pair(cfg, "reroll_delay_min_ms", "reroll_delay_max_ms")),
    ]
    _append_burst_steps(
        steps,
        "confirm",
        int(cfg.get("confirm_burst_count", 1)),
        _pair(cfg, "confirm_delay_min_ms", "confirm_delay_max_ms"),
        _pair(cfg, "confirm_burst_interval_min_ms", "confirm_burst_interval_max_ms"),
    )
    _append_burst_steps(
        steps,
        "skip",
        int(cfg.get("skip_burst_count", 1)),
        _pair(cfg, "skip_delay_min_ms", "skip_delay_max_ms"),
        _pair(cfg, "skip_burst_interval_min_ms", "skip_burst_interval_max_ms"),
    )
    return steps


def extra_skip_steps(cfg: dict) -> list[tuple[str, int, int]]:
    count = max(1, int(cfg.get("extra_skip_clicks", 1)))
    between = _pair(cfg, "extra_skip_delay_min_ms", "extra_skip_delay_max_ms")
    return [("skip", *between) for _ in range(count)]


def _as_point(value, fallback: tuple[float, float]) -> tuple[float, float]:
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return float(value[0]), float(value[1])
    return fallback


def _as_box(value, fallback: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        x0, y0, x1, y1 = (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
        if x1 > x0 and y1 > y0:
            return x0, y0, x1, y1
    return fallback


_CLICK_TARGETS = {
    "click_reroll": ((0.76194, 0.927664), (0.721556, 0.906855, 0.802325, 0.948473)),
    "click_dialog_confirm": ((0.544328, 0.626741), (0.512108, 0.61002, 0.576548, 0.643462)),
    "click_skip": ((0.922486, 0.055732), (0.912439, 0.042783, 0.932532, 0.068681)),
}


class OneCycle(QObject):
    logged = Signal(str)
    finished = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._hwnd = 0
        self._cfg: dict = {}
        self._queue: list[tuple[str, int, int]] = []
        self._done_reason = tr("worker.cycle_done")
        self._running = False
        self._held_point: tuple[str, float, float] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._advance)
        self._hotkey = QTimer(self)
        self._hotkey.setInterval(50)
        self._hotkey.timeout.connect(self._poll_hotkey)

    @property
    def running(self) -> bool:
        return self._running

    def start(self, hwnd: int, cfg: dict) -> None:
        if self._running:
            return
        self._begin(hwnd, cfg, main_steps(cfg), tr("worker.cycle_done"))

    def skip_once(self, hwnd: int, cfg: dict) -> None:
        """结果页还没出来时，再按设置补点跳过。"""
        self._begin(hwnd, cfg, extra_skip_steps(cfg), tr("worker.extra_skip_done"))

    def _begin(
        self,
        hwnd: int,
        cfg: dict,
        queue: list[tuple[str, int, int]],
        done_reason: str,
    ) -> None:
        if self._running:
            return
        self._hwnd = hwnd
        self._cfg = {**load_calibration(), **cfg}
        self._held_point = None
        self._running = True
        self._done_reason = done_reason
        self._queue = list(queue)
        self._hotkey.start()
        self._arm_next()

    def stop(self, reason: str | None = None) -> None:
        if not self._running:
            return
        self._running = False
        self._queue.clear()
        self._timer.stop()
        self._hotkey.stop()
        self.finished.emit(reason if reason is not None else tr("worker.stopped"))

    def _poll_hotkey(self) -> None:
        if self._running and is_stop_hotkey_down():
            self.stop(tr("worker.hotkey_stopped"))

    def _arm_next(self) -> None:
        if not self._running:
            return
        if not self._queue:
            self.stop(self._done_reason)
            return
        _name, low, high = self._queue[0]
        low, high = int(low), int(high)
        if high < low:
            high = low
        self._timer.start(random.randint(low, high))

    def _advance(self) -> None:
        if not self._running or not self._queue:
            return
        name, _delay, _exact = self._queue.pop(0)
        try:
            self._run_step(name)
        except Exception as exc:
            self.stop(tr("worker.click_error", exc=exc))
            return
        self._arm_next()

    def _run_step(self, name: str) -> None:
        if name == "focus":
            if not focus_window(self._hwnd):
                raise RuntimeError(tr("worker.focus_failed"))
            self.logged.emit(tr("worker.focused"))
            return
        if name == "reroll":
            self._click("click_reroll", tr("worker.step_reroll"))
            return
        if name == "confirm":
            self._click("click_dialog_confirm", tr("worker.step_confirm"))
            return
        if name == "skip":
            self._click("click_skip", tr("worker.step_skip"))
            return

    def _click(self, key: str, label: str) -> None:
        point, default_box = _CLICK_TARGETS[key]
        box = _as_box(self._cfg.get(f"{key}_box"), default_box)
        if self._cfg.get(key):
            cx, cy = _as_point(self._cfg.get(key), point)
            x0, y0, x1, y1 = box
            if not (x0 <= cx <= x1 and y0 <= cy <= y1):
                hw, hh = (x1 - x0) / 2, (y1 - y0) / 2
                box = (cx - hw, cy - hh, cx + hw, cy + hh)
        held = self._held_point
        if held is not None and held[0] == key:
            nx, ny = held[1], held[2]
        else:
            nx = ny = 0.0
            for _ in range(8):
                nx = random.uniform(box[0], box[2])
                ny = random.uniform(box[1], box[3])
                if not in_forbidden_zone(nx, ny):
                    break
            else:
                raise RuntimeError(tr("worker.forbidden_zone"))
            self._held_point = (key, nx, ny)
        click_client(self._hwnd, nx, ny)
        self.logged.emit(tr("worker.clicked", label=label))
