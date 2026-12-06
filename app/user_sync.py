"""使用者设定双写镜像（程序目录 + %LOCALAPPDATA%\\BD2AutoIG）与启动冲突处理。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
from typing import Iterable

from .paths import (
    COLLECTION_PATH,
    CONFIG_PATH,
    ROOT,
    STATS_PATH,
    WANTED_PATH,
)


def _default_backup_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "BD2AutoIG"
        return Path.home() / "AppData" / "Local" / "BD2AutoIG"
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "BD2AutoIG"
    return Path.home() / ".local" / "share" / "BD2AutoIG"


USER_BACKUP_DIR = _default_backup_dir()

_SYNC_SPECS: tuple[tuple[Path, str], ...] = (
    (CONFIG_PATH, "基础设置 (config.json)"),
    (COLLECTION_PATH, "图鉴收集度 (data/collection.json)"),
    (WANTED_PATH, "期望服装设置 (data/wanted.json)"),
    (STATS_PATH, "抽卡统计 (data/gacha_stats.json)"),
)


@dataclass(frozen=True)
class SyncConflict:
    local_path: Path
    mirror_path: Path
    label: str
    local_summary: str
    mirror_summary: str


def mirror_path_for(local_path: Path, *, backup_dir: Path | None = None) -> Path | None:
    """若 local_path 属于使用者设定档，回传对应的外部镜像路径，否则回传 None。"""
    resolved_local = local_path.resolve()
    target_backup = (backup_dir or USER_BACKUP_DIR).resolve()
    if resolved_local.parent == target_backup or target_backup in resolved_local.parents:
        return None
    for spec_path, _ in _SYNC_SPECS:
        if resolved_local == spec_path.resolve():
            rel = spec_path.relative_to(ROOT)
            return target_backup / rel
    return None


def sync_file_to_mirror(local_path: Path, *, backup_dir: Path | None = None) -> None:
    """将刚写入的本地设定档原子同步到外部镜像。"""
    mirror = mirror_path_for(local_path, backup_dir=backup_dir)
    if mirror is None or not local_path.exists():
        return
    _copy_atomic(local_path, mirror)


def _copy_atomic(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.copy2(src, tmp)
    tmp.replace(dest)


def _canonical_json_key(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (OSError, json.JSONDecodeError):
        return None


def _files_equivalent(a: Path, b: Path) -> bool:
    key_a = _canonical_json_key(a)
    key_b = _canonical_json_key(b)
    if key_a is not None and key_b is not None:
        return key_a == key_b
    try:
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _format_mtime(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "未知时间"


def _summarize_file(path: Path) -> str:
    stamp = _format_mtime(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return stamp
    if not isinstance(data, dict):
        return stamp
    name = path.name
    if name == "collection.json":
        progress = data.get("progress", data)
        if isinstance(progress, dict):
            owned = sum(1 for v in progress.values() if isinstance(v, int) and v >= 0)
            return f"已持有 {owned} 件 | {stamp}"
    elif name == "wanted.json":
        wanted = data.get("wanted", data)
        if isinstance(wanted, dict):
            stars = sum(1 for v in wanted.values() if v == "star")
            accepts = sum(1 for v in wanted.values() if v == "accept")
            return f"⭐{stars} / ⭕{accepts} | {stamp}"
    elif name == "gacha_stats.json":
        cycles = int(data.get("cycles") or 0)
        return f"累计 {cycles} 抽 | {stamp}"
    return stamp


def sync_user_files(
    *,
    backup_dir: Path | None = None,
    specs: Iterable[tuple[Path, str]] = _SYNC_SPECS,
    example_config: Path | None = None,
) -> list[SyncConflict]:
    """同步无冲突的使用者设定档，并回传仍需使用者决定的冲突清单。"""
    target_backup = backup_dir or USER_BACKUP_DIR
    example = example_config if example_config is not None else (ROOT / "config.example.json")
    conflicts: list[SyncConflict] = []

    for local_path, label in specs:
        rel = local_path.relative_to(ROOT)
        mirror_path = target_backup / rel
        has_local = local_path.exists()
        has_mirror = mirror_path.exists()

        if not has_local and not has_mirror:
            if local_path == CONFIG_PATH and example.exists():
                _copy_atomic(example, local_path)
                _copy_atomic(example, mirror_path)
            continue

        if has_local and not has_mirror:
            _copy_atomic(local_path, mirror_path)
            continue

        if has_mirror and not has_local:
            _copy_atomic(mirror_path, local_path)
            continue

        if not _files_equivalent(local_path, mirror_path):
            conflicts.append(
                SyncConflict(
                    local_path=local_path,
                    mirror_path=mirror_path,
                    label=label,
                    local_summary=_summarize_file(local_path),
                    mirror_summary=_summarize_file(mirror_path),
                )
            )

    return conflicts


def apply_conflict_choice(conflicts: Iterable[SyncConflict], *, use_local: bool) -> None:
    """依使用者选择覆写另一侧的冲突档案。"""
    for item in conflicts:
        if use_local:
            _copy_atomic(item.local_path, item.mirror_path)
        else:
            _copy_atomic(item.mirror_path, item.local_path)
