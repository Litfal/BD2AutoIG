"""離線同步 data/bd2db_id_map.json：從 bd2db.souseha.com 抓取最新服裝 ID，嚴格對齊上游 data/costumes.json。

預設為 dry-run（唯讀預覽差異與待審核清單）；確認無誤後加上 --apply 寫入。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.jsonutil import read_json, write_json
from app.paths import BD2DB_MAP_PATH, COSTUMES_PATH

BASE_URL = "https://bd2db.souseha.com/"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
ATTR_TO_ELEMENT = {
    "水": "water",
    "火": "fire",
    "風": "wind",
    "光": "light",
    "暗": "dark",
}


@dataclass(frozen=True)
class Bd2dbCostume:
    game_id: str
    element: str
    character_id: str
    character_en: str
    character_zh: str
    costume_id: str
    costume_zh: str

    @property
    def candidate_key(self) -> str:
        return f"{self.element}:{self.costume_id}"


@dataclass(frozen=True)
class CatalogCostume:
    key: str
    element: str
    costume_id: str
    character: str
    character_zh: str
    costume_zh: str
    character_en: str
    costume_en: str


@dataclass
class SyncReport:
    source_desc: str
    catalog_total: int
    existing_total: int
    preserved_count: int
    added: list[tuple[str, dict[str, str], str]]
    pruned: list[tuple[str, dict[str, str]]]
    unmatched: list[tuple[CatalogCostume, list[Bd2dbCostume]]]
    skipped_bd2db: list[Bd2dbCostume]
    merged: dict[str, dict[str, str]]


def _fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_db_characters_js(base_url: str = BASE_URL, timeout: int = 20) -> tuple[str, str]:
    """從 bd2db 首頁與 main-*.js 動態找出並下載最新的 db-characters-*.js。"""
    html = _fetch_text(base_url, timeout=timeout)
    scripts = re.findall(r"""(?:src|href)=["']([^"']*\.js[^"']*)["']""", html)

    main_url: str | None = None
    db_url: str | None = None
    for src in scripts:
        if "db-characters" in src:
            db_url = urllib.parse.urljoin(base_url, src)
            break
        if "main" in src and main_url is None:
            main_url = urllib.parse.urljoin(base_url, src)

    if db_url is None:
        if main_url is None:
            raise RuntimeError("在 bd2db 首頁找不到 main-*.js 或 db-characters-*.js。")
        main_js = _fetch_text(main_url, timeout=timeout)
        chunks = re.findall(r"""["']([^"']*db-characters[^"']*\.js)["']""", main_js)
        if not chunks:
            raise RuntimeError(f"在 {main_url} 找不到 db-characters-*.js chunk。")
        db_url = urllib.parse.urljoin(base_url, chunks[0])

    return db_url, _fetch_text(db_url, timeout=timeout)


def _extract_js_array(js_text: str) -> str:
    match = re.search(r"(?:const|let|var)\s+\w+\s*=\s*(\[\s*\{\s*characterId\s*:)", js_text)
    if not match:
        raise RuntimeError("在 db-characters JS 中找不到角色陣列定義。")
    start = match.start(1)
    depth = 0
    in_str: str | None = None
    escape = False
    for idx in range(start, len(js_text)):
        ch = js_text[idx]
        if in_str is not None:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == in_str:
                in_str = None
        else:
            if ch in ('"', "'", "`"):
                in_str = ch
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    return js_text[start : idx + 1]
    raise RuntimeError("解析角色陣列時括號未閉合。")


def _js_array_to_json(arr_src: str) -> list[dict]:
    out: list[str] = []
    i = 0
    n = len(arr_src)
    key_pattern = re.compile(r"([A-Za-z_$][A-Za-z0-9_$]*)\s*:")

    while i < n:
        ch = arr_src[i]
        if ch in ('"', "'"):
            quote = ch
            j = i + 1
            buf = ['"']
            while j < n:
                c = arr_src[j]
                if c == "\\" and j + 1 < n:
                    nxt = arr_src[j + 1]
                    if quote == "'" and nxt == "'":
                        buf.append("'")
                    elif quote == "'" and nxt == '"':
                        buf.append('\\"')
                    else:
                        buf.append("\\" + nxt)
                    j += 2
                    continue
                if c == quote:
                    j += 1
                    break
                if quote == "'" and c == '"':
                    buf.append('\\"')
                else:
                    buf.append(c)
                j += 1
            buf.append('"')
            out.append("".join(buf))
            i = j
        elif ch in "{,":
            out.append(ch)
            i += 1
            while i < n and arr_src[i].isspace():
                i += 1
            m_key = key_pattern.match(arr_src, i)
            if m_key:
                out.append(f'"{m_key.group(1)}":')
                i = m_key.end()
        else:
            out.append(ch)
            i += 1

    json_src = "".join(out)
    json_src = re.sub(r":\s*!0\b", ":true", json_src)
    json_src = re.sub(r":\s*!1\b", ":false", json_src)
    data = json.loads(json_src)
    if not isinstance(data, list):
        raise RuntimeError("角色資料解析結果不是 list。")
    return data


def parse_bd2db_characters_js(js_text: str) -> list[Bd2dbCostume]:
    """解析 db-characters-*.js 並回傳正規化後的服裝清單。"""
    characters = _js_array_to_json(_extract_js_array(js_text))
    records: list[Bd2dbCostume] = []
    seen_gids: set[str] = set()

    for char in characters:
        if not isinstance(char, dict):
            continue
        attr = str(char.get("attribute") or "").strip()
        element = ATTR_TO_ELEMENT.get(attr)
        if not element:
            raise RuntimeError(f"未知角色屬性：{attr!r}（characterId={char.get('characterId')}）")
        char_id = str(char.get("characterId") or "").strip()
        char_en = str(char.get("enName") or char_id).strip()
        char_zh_default = str(char.get("character") or "").strip()

        for cos in char.get("costumes") or []:
            if not isinstance(cos, dict):
                continue
            raw_gid = str(cos.get("gameId") or "").strip()
            if not raw_gid.isdigit():
                raise RuntimeError(f"無效 gameId：{raw_gid!r}（costumeId={cos.get('costumeId')}）")
            gid = str(int(raw_gid))
            if gid in seen_gids:
                raise RuntimeError(f"bd2db 來源內出現重複 gameId：{gid}")
            seen_gids.add(gid)

            costume_id = str(cos.get("costumeId") or "").strip()
            costume_zh = str(cos.get("costumeName") or "").strip()
            char_zh = str(cos.get("character") or char_zh_default).strip()
            if not costume_id:
                raise RuntimeError(f"gameId={gid} 缺少 costumeId。")

            records.append(
                Bd2dbCostume(
                    game_id=gid,
                    element=element,
                    character_id=char_id,
                    character_en=char_en,
                    character_zh=char_zh,
                    costume_id=costume_id,
                    costume_zh=costume_zh,
                )
            )

    if not records:
        raise RuntimeError("未解析出任何服裝資料。")
    return records


def load_catalog(costumes_path: Path) -> dict[str, CatalogCostume]:
    raw = read_json(costumes_path, default={})
    rows = raw.get("costumes") if isinstance(raw, dict) else raw
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"無法讀取圖鑑檔案：{costumes_path}")

    catalog: dict[str, CatalogCostume] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()
        if not key:
            continue
        catalog[key] = CatalogCostume(
            key=key,
            element=str(row.get("element") or "").strip(),
            costume_id=str(row.get("id") or "").strip(),
            character=str(row.get("character") or "").strip(),
            character_zh=str(row.get("character_zh") or "").strip(),
            costume_zh=str(row.get("costume_zh") or "").strip(),
            character_en=str(row.get("character_en") or "").strip(),
            costume_en=str(row.get("costume_en") or "").strip(),
        )
    if not catalog:
        raise RuntimeError(f"圖鑑檔案內沒有有效服裝：{costumes_path}")
    return catalog


def parse_overrides(raw_overrides: list[str], catalog: dict[str, CatalogCostume]) -> dict[str, str]:
    """解析 --override gameId=key，並檢查格式與 1:1 衝突。"""
    overrides: dict[str, str] = {}
    used_keys: dict[str, str] = {}
    for item in raw_overrides:
        if "=" not in item:
            raise ValueError(f"無效的 --override 格式（需要 gameId=key）：{item}")
        raw_gid, raw_key = item.split("=", 1)
        raw_gid = raw_gid.strip()
        key = raw_key.strip()
        if not raw_gid.isdigit():
            raise ValueError(f"--override 的 gameId 必須為數字：{raw_gid}")
        gid = str(int(raw_gid))
        if key not in catalog:
            raise ValueError(f"--override 的 key 不存在於 costumes.json：{key}")
        if gid in overrides and overrides[gid] != key:
            raise ValueError(f"--override 重複指定 gameId={gid}")
        if key in used_keys and used_keys[key] != gid:
            raise ValueError(f"--override 重複指定 key={key}（{used_keys[key]} 與 {gid}）")
        overrides[gid] = key
        used_keys[key] = gid
    return overrides


def _candidates_for(item: CatalogCostume, unused: list[Bd2dbCostume]) -> list[Bd2dbCostume]:
    same_el = [rec for rec in unused if rec.element == item.element]
    char_low = item.character.lower()
    same_char = [
        rec
        for rec in same_el
        if rec.character_id.lower() == char_low or rec.character_en.lower().replace(" ", "") == char_low
    ]
    return same_char if same_char else same_el


def sync_map(
    *,
    bd2db_records: list[Bd2dbCostume],
    catalog: dict[str, CatalogCostume],
    existing_map: dict[str, dict[str, str]],
    overrides: dict[str, str],
    source_desc: str,
) -> SyncReport:
    """執行嚴格 1:1 合併與完整性檢查。"""
    by_gid = {rec.game_id: rec for rec in bd2db_records}
    merged: dict[str, dict[str, str]] = {}
    used_keys: dict[str, str] = {}
    pruned: list[tuple[str, dict[str, str]]] = []
    added: list[tuple[str, dict[str, str], str]] = []

    # 1. 保留既有有效映射；不在 costumes.json 者依嚴格 1:1 策略清理
    for raw_gid, entry in existing_map.items():
        if not isinstance(entry, dict) or not entry.get("key"):
            continue
        gid = str(int(raw_gid)) if str(raw_gid).isdigit() else str(raw_gid)
        key = str(entry["key"])
        if key not in catalog:
            pruned.append((gid, entry))
            continue
        if key in used_keys:
            raise RuntimeError(f"現有對照表存在重複 key={key}（gameId {used_keys[key]} 與 {gid}）")
        merged[gid] = {
            "key": key,
            "character_zh": str(entry.get("character_zh") or ""),
            "costume_zh": str(entry.get("costume_zh") or ""),
        }
        used_keys[key] = gid

    # 2. 套用人工/AI --override
    for gid, key in overrides.items():
        if gid in merged:
            if merged[gid]["key"] != key:
                raise RuntimeError(f"--override 衝突：gameId={gid} 已有對應 {merged[gid]['key']}，無法改為 {key}")
            continue
        if key in used_keys:
            raise RuntimeError(f"--override 衝突：key={key} 已被 gameId={used_keys[key]} 使用")
        rec = by_gid.get(gid)
        entry = {
            "key": key,
            "character_zh": rec.character_zh if rec else "",
            "costume_zh": rec.costume_zh if rec else "",
        }
        merged[gid] = entry
        used_keys[key] = gid
        added.append((gid, entry, "override"))

    # 3. 自動比對缺漏的 costumes.json 服裝
    unused = [rec for rec in bd2db_records if rec.game_id not in merged]
    exact_idx: dict[str, list[Bd2dbCostume]] = {}
    lower_idx: dict[str, list[Bd2dbCostume]] = {}
    for rec in unused:
        exact_idx.setdefault(rec.candidate_key, []).append(rec)
        lower_idx.setdefault(rec.candidate_key.lower(), []).append(rec)

    still_missing: list[CatalogCostume] = []
    for key, item in catalog.items():
        if key in used_keys:
            continue
        matches = exact_idx.get(key, [])
        method = "exact"
        if len(matches) != 1:
            matches = lower_idx.get(key.lower(), [])
            method = "case-insensitive"
        if len(matches) == 1 and matches[0].game_id not in merged:
            rec = matches[0]
            entry = {
                "key": key,
                "character_zh": rec.character_zh,
                "costume_zh": rec.costume_zh,
            }
            merged[rec.game_id] = entry
            used_keys[key] = rec.game_id
            added.append((rec.game_id, entry, method))
        else:
            still_missing.append(item)

    remaining_unused = [rec for rec in bd2db_records if rec.game_id not in merged]
    unmatched = [(item, _candidates_for(item, remaining_unused)) for item in still_missing]
    skipped_bd2db = [rec for rec in remaining_unused if rec.candidate_key not in catalog]

    # 4. 完整性檢查與排序
    if len(set(merged.keys())) != len(merged):
        raise RuntimeError("完整性檢查失敗：出現重複 gameId。")
    final_keys = [v["key"] for v in merged.values()]
    if len(set(final_keys)) != len(final_keys):
        raise RuntimeError("完整性檢查失敗：出現重複 key。")
    for key in final_keys:
        if key not in catalog:
            raise RuntimeError(f"完整性檢查失敗：{key} 不存在於 costumes.json。")

    sorted_merged = {
        gid: merged[gid]
        for gid in sorted(merged.keys(), key=lambda x: int(x) if x.isdigit() else 0)
    }

    return SyncReport(
        source_desc=source_desc,
        catalog_total=len(catalog),
        existing_total=len(existing_map),
        preserved_count=len(merged) - len(added),
        added=added,
        pruned=pruned,
        unmatched=unmatched,
        skipped_bd2db=skipped_bd2db,
        merged=sorted_merged,
    )


def print_report(report: SyncReport, *, applied: bool) -> None:
    print(f"來源：{report.source_desc}")
    print(f"圖鑑總數：{report.catalog_total}｜現有對照：{report.existing_total}｜保留：{report.preserved_count}")
    print(f"同步後筆數：{len(report.merged)} / {report.catalog_total}（1:1 對齊檢查通過）")

    if report.added:
        print(f"\n[+] 新增對照（{len(report.added)} 筆）：")
        for gid, entry, method in report.added:
            print(f"  - {gid} -> {entry['key']} ({entry['character_zh']} {entry['costume_zh']}) [{method}]")
    else:
        print("\n[+] 新增對照：0 筆")

    if report.pruned:
        print(f"\n[-] 清理未收錄條目（{len(report.pruned)} 筆，不在 costumes.json）：")
        for gid, entry in report.pruned:
            print(f"  - {gid} -> {entry.get('key')} ({entry.get('character_zh', '')} {entry.get('costume_zh', '')})")

    if report.unmatched:
        print(f"\n[!] 尚未配對（{len(report.unmatched)} 筆，需人工/AI 確認後使用 --override）：")
        for item, cands in report.unmatched:
            print(f"  - {item.key} ({item.character_zh} {item.costume_zh} / {item.character_en} - {item.costume_en})")
            for cand in cands[:5]:
                print(f"      候選: {cand.game_id}={item.key}  [bd2db: {cand.candidate_key} | {cand.character_zh} {cand.costume_zh}]")

    if report.skipped_bd2db:
        print(f"\n[i] bd2db 有但上游尚未收錄（已略過 {len(report.skipped_bd2db)} 筆）：")
        for rec in report.skipped_bd2db:
            print(f"  - {rec.game_id} ({rec.candidate_key} | {rec.character_zh} {rec.costume_zh})")

    if applied:
        print("\n[OK] 已原子寫入更新。")
    else:
        print("\n[DRY-RUN] 尚未寫入檔案；確認無誤後請加上 --apply。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="離線同步 data/bd2db_id_map.json（嚴格對齊 data/costumes.json）。")
    parser.add_argument("--apply", action="store_true", help="實際寫入對照表（預設僅 dry-run 預覽）。")
    parser.add_argument("--input-js", type=Path, default=None, help="從本地 db-characters-*.js 讀取（離線模式）。")
    parser.add_argument("--costumes", type=Path, default=COSTUMES_PATH, help="指定 costumes.json 路徑。")
    parser.add_argument("--map", type=Path, default=BD2DB_MAP_PATH, help="指定 bd2db_id_map.json 路徑。")
    parser.add_argument(
        "--override",
        action="append",
        default=[],
        metavar="GAME_ID=KEY",
        help="手動指定映射（可重複），例如 --override 68002=dark:Valze_2",
    )
    args = parser.parse_args(argv)

    try:
        catalog = load_catalog(args.costumes)
        overrides = parse_overrides(args.override, catalog)
        if args.input_js is not None:
            js_text = args.input_js.read_text(encoding="utf-8")
            source_desc = str(args.input_js)
        else:
            source_desc, js_text = fetch_db_characters_js()
        bd2db_records = parse_bd2db_characters_js(js_text)

        raw_map = read_json(args.map, default={})
        existing_map = raw_map.get("costumes", {}) if isinstance(raw_map, dict) else {}
        if not isinstance(existing_map, dict):
            existing_map = {}

        report = sync_map(
            bd2db_records=bd2db_records,
            catalog=catalog,
            existing_map=existing_map,
            overrides=overrides,
            source_desc=source_desc,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.apply:
        write_json(
            args.map,
            {
                "source": "bd2db.souseha.com",
                "count": len(report.merged),
                "costumes": report.merged,
            },
        )
    print_report(report, applied=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
