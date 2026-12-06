"""比对基底版本与当前打包目录，生成增量更新 zip。

用法示例：
  .venv\\Scripts\\python.exe tools\\make_patch.py ^
    --base-dir build\\base_release\\BD2AutoIG ^
    --new-dir dist\\BD2AutoIG ^
    --base-version 1.1.3

产物默认输出至 dist/BD2AutoIG-<当前版本>-patch-from-<基底版本>.zip。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import VERSION

APP_NAME = "BD2AutoIG"
CHUNK_SIZE = 1024 * 1024


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        raise SystemExit(f"找不到目录：{root}")
    files: dict[str, Path] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            files[rel] = path
    if not files:
        raise SystemExit(f"目录为空：{root}")
    return files


def _build_cleanup_bat(deleted: list[str]) -> str:
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        'cd /d "%~dp0"',
        "echo 正在清理旧版本已移除的文件...",
    ]
    for rel in deleted:
        win_rel = rel.replace("/", "\\")
        lines.append(f'if exist "{win_rel}" del /f /q "{win_rel}"')
    lines.extend([
        "echo 清理完成。",
        "pause",
        "",
    ])
    return "\r\n".join(lines)


def build_patch(
    base_dir: Path,
    new_dir: Path,
    base_version: str,
    new_version: str,
    out_path: Path,
) -> tuple[int, int, int]:
    base_files = _collect_files(base_dir)
    new_files = _collect_files(new_dir)

    changed_or_added: list[tuple[str, Path]] = []
    for rel, new_path in new_files.items():
        base_path = base_files.get(rel)
        if base_path is None or _sha256(base_path) != _sha256(new_path):
            changed_or_added.append((rel, new_path))

    deleted = [rel for rel in base_files if rel not in new_files]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    with zipfile.ZipFile(
        out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for rel, path in changed_or_added:
            arcname = f"{APP_NAME}/{rel}"
            archive.write(path, arcname)
        if deleted:
            archive.writestr(
                f"{APP_NAME}/cleanup_removed_files.bat",
                _build_cleanup_bat(deleted).encode("utf-8"),
            )

    added_count = sum(1 for rel, _ in changed_or_added if rel not in base_files)
    modified_count = len(changed_or_added) - added_count
    return added_count, modified_count, len(deleted)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成 BD2AutoIG 增量更新包")
    parser.add_argument("--base-dir", type=Path, required=True, help="基底版本解压目录（BD2AutoIG/）")
    parser.add_argument("--new-dir", type=Path, default=_ROOT / "dist" / APP_NAME, help="新版本打包目录")
    parser.add_argument("--base-version", required=True, help="基底版本号（例如 1.1.3）")
    parser.add_argument("--new-version", default=VERSION, help="新版本号（默认读取 app.VERSION）")
    parser.add_argument("--out", type=Path, default=None, help="输出 zip 路径")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    base_ver = args.base_version.lstrip("v")
    new_ver = args.new_version.lstrip("v")
    out_path = args.out or (
        _ROOT / "dist" / f"{APP_NAME}-{new_ver}-patch-from-{base_ver}.zip"
    )
    added, modified, deleted = build_patch(
        base_dir=args.base_dir,
        new_dir=args.new_dir,
        base_version=base_ver,
        new_version=new_ver,
        out_path=out_path,
    )
    print(
        f"已生成增量包 {out_path}（{out_path.stat().st_size} 字节）："
        f"新增 {added}，修改 {modified}，移除 {deleted}"
    )


if __name__ == "__main__":
    main()
