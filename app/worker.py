"""背景线程自动重抽 Worker：集中式取消检查，不阻塞 Qt UI 主线程。"""

from __future__ import annotations

import random
import threading
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .collection import Costume
from .config import load_calibration, load_config
from .cycle import (
    _CLICK_TARGETS,
    _as_box,
    _as_point,
    extra_skip_steps,
    main_steps,
)
from .game_window import (
    capture_window_image,
    click_client,
    find_game_window,
    focus_window,
    in_forbidden_zone,
    is_stop_hotkey_down,
)
from .recognize import format_hits, unknown_slots
from .samples import SampleLibrary, save_last_round
from .slots import crop_slots, resolve_slot_rects
from .wanted import count_wanted, format_wanted_counts, meets_expected


class _CancelledError(Exception):
    """内部取消信号：由底层原语抛出，在 Worker 顶层统一收尾。"""


class RerollWorker(QObject):
    """在独立背景线程执行无限重抽循环，通过 Qt Signal 回传 UI 更新。"""

    logged = Signal(str)
    slots_updated = Signal(object, object, list, str)
    pull_recorded = Signal(list, object)
    sample_count_changed = Signal()
    alert_requested = Signal(str, str, str)
    finished = Signal(str)

    def __init__(
        self,
        *,
        hwnd: int,
        initial_shot: QImage,
        cfg: dict,
        catalog: dict[str, Costume],
        wanted: dict[str, str],
        progress: dict[str, int],
        library: SampleLibrary,
        collect_on: bool,
        stop_on_cycles: bool,
        stop_on_expected: bool,
        max_cycles: int,
        use_hotkey_fallback: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._hwnd = hwnd
        self._initial_shot = initial_shot
        self._cfg = {**load_calibration(), **cfg}
        self._catalog = dict(catalog)
        self._wanted = dict(wanted)
        self._progress = dict(progress)
        self._library = library
        self._collect_on = collect_on
        self._stop_on_cycles = stop_on_cycles
        self._stop_on_expected = stop_on_expected
        self._collect_remaining = max_cycles if stop_on_cycles else 0
        self._use_hotkey_fallback = use_hotkey_fallback
        self._hotkey_was_down = use_hotkey_fallback and is_stop_hotkey_down()

        self._stop_event = threading.Event()
        self._stop_lock = threading.Lock()
        self._stop_reason = "已停止。"
        self._thread: threading.Thread | None = None

        self._collect_round = 0
        self._session_unlabeled = 0
        self._round_started_at: float | None = None
        self._held_point: tuple[str, float, float] | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._thread = threading.Thread(target=self._run, name="BD2RerollWorker", daemon=True)
        self._thread.start()

    def request_stop(self, reason: str = "已停止。") -> None:
        with self._stop_lock:
            if not self._stop_event.is_set():
                self._stop_reason = reason
                self._stop_event.set()

    def join(self, timeout: float = 2.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _check_cancel(self) -> None:
        if self._stop_event.is_set():
            raise _CancelledError()
        if self._use_hotkey_fallback:
            down = is_stop_hotkey_down()
            if down and not self._hotkey_was_down:
                self.request_stop("已按 F8 急停。")
                raise _CancelledError()
            self._hotkey_was_down = down

    def _wait_ms(self, ms: int) -> None:
        self._check_cancel()
        if ms <= 0:
            return
        if not self._use_hotkey_fallback:
            if self._stop_event.wait(ms / 1000.0):
                raise _CancelledError()
            return
        # 若 RegisterHotKey 被其他程序占用，退回每 50ms 轮询 GetAsyncKeyState
        deadline = time.monotonic() + ms / 1000.0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self._stop_event.wait(min(0.05, remaining)):
                raise _CancelledError()
            self._check_cancel()

    def _cfg_int(self, key: str) -> int:
        return int(self._cfg[key])

    def _unlabeled_note(self) -> str:
        if self._session_unlabeled <= 0:
            return ""
        return f"本次有 {self._session_unlabeled} 件未标注服装已存到 data/samples/raw/。"

    def _emit_finish(self, reason: str) -> None:
        note = self._unlabeled_note()
        if reason:
            self.logged.emit(reason)
        if note and (not reason or "未标注" not in reason):
            self.logged.emit(note)
        self.finished.emit(reason)

    def _run(self) -> None:
        try:
            shot: QImage | None = self._initial_shot
            after_reroll = False
            while True:
                self._check_cancel()
                if shot is None:
                    shot = self._capture_game()
                    if shot is None:
                        self._emit_finish("已中断：找不到游戏窗口或截图失败。")
                        return
                should_continue = self._evaluate_page(shot, after_reroll=after_reroll)
                if not should_continue:
                    return
                shot = None
                self._start_reroll()
                after_reroll = True
        except _CancelledError:
            self._emit_finish(self._stop_reason)
        except Exception as exc:
            self._emit_finish(f"点击中断：{exc}")

    def _capture_game(self) -> QImage | None:
        self._check_cancel()
        keywords = self._cfg.get("window_title_keywords") or ["BrownDust", "棕色尘埃"]
        game = find_game_window(keywords)
        if game is None:
            return None
        self._hwnd = game.hwnd
        shot = capture_window_image(game.hwnd)
        if shot is None or shot.isNull():
            return None
        return shot

    def _show_slots(self, shot: QImage) -> tuple[str, list[QImage], list[str | None]]:
        rects, source = resolve_slot_rects(shot, self._cfg)
        crops = crop_slots(shot, self._cfg, rects)
        if source != "detect":
            costume_ids: list[str | None] = [None] * len(crops)
            self.slots_updated.emit(shot, rects, costume_ids, source)
            return source, crops, costume_ids
        costume_ids, debug = self._library.identify_crops_debug(crops)
        if self._cfg.get("save_last_round"):
            save_last_round(crops, costume_ids, debug, shot)
        self.slots_updated.emit(shot, rects, costume_ids, source)
        star, accept, reject = count_wanted(costume_ids, self._catalog, self._wanted, self._progress)
        self.logged.emit(format_hits(costume_ids, self._catalog))
        self.logged.emit(
            f"本轮抽中 {star + accept + reject} 个5星服装，其中 {format_wanted_counts(star, accept, reject)}"
        )
        return source, crops, costume_ids

    def _evaluate_page(self, shot: QImage, after_reroll: bool) -> bool:
        settle_tries = 0
        skip_hunt_tries = 1 if after_reroll else 0
        unknown_tries = 0
        current_shot = shot

        while True:
            self._check_cancel()
            source, crops, costume_ids = self._show_slots(current_shot)
            if source != "detect":
                if after_reroll:
                    limit = self._cfg_int("skip_hunt_max")
                    if skip_hunt_tries >= limit:
                        self._emit_finish(f"点了 {limit} 次跳过仍未看到十连结果，已停止重抽。")
                        self.alert_requested.emit(
                            "未回到结果页",
                            f"已在「跳过」处点了 {limit} 次，画面上仍找不到十连。已停止重抽。\n请确认动画是否卡住，或停在抽取结果页后再试。",
                            "error",
                        )
                        return False
                    skip_hunt_tries += 1
                    clicks = self._cfg_int("extra_skip_clicks")
                    self.logged.emit(f"还没看到十连，再点 {clicks} 次跳过（{skip_hunt_tries}/{limit}）。")
                    self._run_steps(extra_skip_steps(self._cfg))
                    self.logged.emit("已再点跳过。")
                    self._wait_ms(self._cfg_int("extra_skip_after_ms"))
                    next_shot = self._capture_game()
                    if next_shot is None:
                        self._emit_finish("已中断：找不到游戏窗口。")
                        return False
                    current_shot = next_shot
                    continue

                if settle_tries < self._cfg_int("locate_retry_max"):
                    settle_tries += 1
                    wait = self._cfg_int("locate_retry_ms")
                    self.logged.emit(f"结果页还没稳定，{wait}ms 后再识别。")
                    self._wait_ms(wait)
                    next_shot = self._capture_game()
                    if next_shot is None:
                        self._emit_finish("已中断：找不到游戏窗口。")
                        return False
                    current_shot = next_shot
                    continue

                self._emit_finish("格子未稳定套住十连，已停止重抽。请停在结果页后重试。")
                self.alert_requested.emit(
                    "无法识别",
                    "格子未稳定套住十连，已停止重抽。请确认停在抽取结果页后再试。",
                    "error",
                )
                return False

            unknown = unknown_slots(costume_ids)
            identify_max = self._cfg_int("identify_retry_max")
            if unknown and unknown_tries < identify_max:
                unknown_tries += 1
                slots_text = "、".join(str(item) for item in unknown)
                wait = self._cfg_int("identify_retry_ms")
                self.logged.emit(f"格子 {slots_text} 未识别，{wait}ms 后重试（{unknown_tries}/{identify_max}）。")
                self._wait_ms(wait)
                next_shot = self._capture_game()
                if next_shot is None:
                    self._emit_finish("已中断：找不到游戏窗口。")
                    return False
                current_shot = next_shot
                continue
            break

        elapsed_sec: float | None = None
        if after_reroll and self._round_started_at is not None:
            elapsed_sec = max(0.0, time.monotonic() - self._round_started_at)
        self._round_started_at = None

        self.pull_recorded.emit(list(costume_ids), elapsed_sec)

        if unknown:
            added = self._ingest_unknowns(current_shot, crops, unknown)
            self._session_unlabeled += added
            slots_text = "、".join(str(item) for item in unknown)
            if not self._collect_on:
                self._emit_finish(f"格子 {slots_text} 未能识别，已停止重抽。")
                if added:
                    detail = "未识别卡面已存到 data/samples/raw/，请补上服装 id 后再继续。"
                else:
                    detail = "这些卡面与尚未标注的样本相似，请先补标注后再继续。"
                self.alert_requested.emit(
                    "有服装未能识别",
                    f"格子 {slots_text} 未能对照已有样本识别，已停止重抽。\n{detail}",
                    "error",
                )
                return False
            self.logged.emit(f"采集模式：格子 {slots_text} 未识别已保存，本轮继续。")

        star, accept, reject = count_wanted(
            costume_ids,
            self._catalog,
            self._wanted,
            self._progress,
        )
        counts = format_wanted_counts(star, accept, reject)
        elapsed_note = f"（耗时 {elapsed_sec:.2f}s）" if elapsed_sec is not None else ""
        if self._stop_on_expected and meets_expected(star, accept, reject, self._cfg):
            self._emit_finish(f"本轮 {counts}{elapsed_note}，已符合预期。请手动点金色「确定结果」。")
            extra = self._unlabeled_note()
            self.alert_requested.emit(
                "已达到条件",
                f"本轮 {counts}，已符合预期。\n请手动点金色「确定结果」。本助手不会代点。"
                + (f"\n{extra}" if extra else ""),
                "success",
            )
            return False

        if after_reroll and self._stop_on_cycles and self._collect_remaining <= 0:
            note = self._unlabeled_note()
            self._emit_finish("已跑完设定循环次数。不会点击「确定结果」。")
            if note:
                self.alert_requested.emit("循环结束", note, "error")
            return False

        if self._stop_on_expected:
            self.logged.emit(f"本轮 {counts}{elapsed_note}，未达标，继续重抽。")
        else:
            self.logged.emit(f"本轮 {counts}{elapsed_note}，继续重抽。")
        return True

    def _ingest_unknowns(self, shot: QImage, crops: list[QImage], slots: list[int]) -> int:
        unknown_crops = [crops[slot - 1] for slot in slots if 0 < slot <= len(crops)]
        added, archived = self._library.ingest(
            unknown_crops,
            self._collect_round,
            (shot.width(), shot.height()),
            slots=slots,
        )
        self._collect_round += 1
        self.sample_count_changed.emit()
        parts = []
        if added:
            parts.append(f"已新存 {added} 张到 data/samples/raw/，请补 labels.json")
        if archived:
            parts.append(f"另有 {archived} 张与已有样本过近，未重复保存")
        if parts:
            self.logged.emit("；".join(parts) + "。")
        else:
            self.logged.emit("未识别卡面未能保存，请确认格子套准后再试。")
        return added

    def _start_reroll(self) -> None:
        self._check_cancel()
        if self._stop_on_cycles:
            self.logged.emit(f"还剩 {self._collect_remaining} 轮重抽。不会点「确定结果」。")
        else:
            self.logged.emit("继续重抽。不会点「确定结果」。")
        self._round_started_at = time.monotonic()
        self._run_steps(main_steps(self._cfg))
        self.logged.emit("一轮点击完成，请确认已回到抽取结果页。")
        self._cfg = {**load_calibration(), **load_config()}
        self._collect_remaining -= 1
        self._wait_ms(self._cfg_int("after_skip_ms"))

    def _run_steps(self, steps: list[tuple[str, int, int]]) -> None:
        self._held_point = None
        for name, low, high in steps:
            low_i, high_i = int(low), int(high)
            if high_i < low_i:
                high_i = low_i
            self._wait_ms(random.randint(low_i, high_i))
            self._run_step(name)

    def _run_step(self, name: str) -> None:
        self._check_cancel()
        if name == "focus":
            if not focus_window(self._hwnd):
                raise RuntimeError("无法聚焦游戏窗口")
            self.logged.emit("已聚焦游戏窗口，开始一轮重抽。不会点击「确定结果」。")
            return
        if name == "reroll":
            self._click("click_reroll", "再抽一次")
            return
        if name == "confirm":
            self._click("click_dialog_confirm", "提示框「确认」")
            return
        if name == "skip":
            self._click("click_skip", "跳过")
            return

    def _click(self, key: str, label: str) -> None:
        self._check_cancel()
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
                raise RuntimeError("目标落在「确定结果」区域，已取消点击")
            self._held_point = (key, nx, ny)
        click_client(self._hwnd, nx, ny)
        self.logged.emit(f"已点击「{label}」。")
