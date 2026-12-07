"""服装图鉴：主数据在 costumes.json，持有进度只存在 collection.json。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .i18n import LANG_EN, LANG_ZH_TW, get_language, to_traditional_zh, tr
from .jsonutil import read_json, write_json
from .paths import AVATARS_DIR, BD2DB_MAP_PATH, COLLECTION_PATH, COSTUMES_PATH, DATA_DIR

ELEMENTS = ("water", "fire", "wind", "light", "dark")
ELEMENT_LABELS = {
    "water": "水",
    "fire": "火",
    "wind": "风",
    "light": "光",
    "dark": "暗",
}
SOURCE_NORMAL = "normal"
SOURCE_ANNIVERSARY_GIFT = "anniversary_gift"
SOURCE_ANNIVERSARY_POOL = "anniversary_pool"
SOURCE_COLLAB_GIFT = "collab_gift"
SOURCE_COLLAB_POOL = "collab_pool"
SOURCE_SPECIAL = (
    SOURCE_ANNIVERSARY_GIFT,
    SOURCE_ANNIVERSARY_POOL,
    SOURCE_COLLAB_GIFT,
    SOURCE_COLLAB_POOL,
)
SOURCE_LABELS = {
    SOURCE_NORMAL: "常驻",
    SOURCE_ANNIVERSARY_GIFT: "周年活动赠送",
    SOURCE_ANNIVERSARY_POOL: "周年限定卡池",
    SOURCE_COLLAB_GIFT: "联动活动赠送",
    SOURCE_COLLAB_POOL: "联动限定卡池",
}
DEFAULT_STARS = 5
PLUS_RANGE = range(6)
COSTUME_FILE = re.compile(
    r"^(?P<character>.+)_(?P<index>\d+)(?:_(?:prestige|special))?\.png$",
    re.IGNORECASE,
)


def element_label(element: str) -> str:
    if element in ELEMENTS:
        return tr(f"element.{element}")
    return element


def source_label_for(source: str) -> str:
    if source in SOURCE_LABELS:
        return tr(f"source.{source}")
    return tr(f"source.{SOURCE_NORMAL}")


@dataclass
class Costume:
    id: str
    character: str
    index: int
    element: str
    plus: int | None = None
    source: str = SOURCE_NORMAL
    stars: int = DEFAULT_STARS
    character_zh: str = ""
    costume_zh: str = ""
    character_en: str = ""
    costume_en: str = ""

    @property
    def key(self) -> str:
        return f"{self.element}:{self.id}"

    def file_stem(self) -> str:
        if self.character_en and self.costume_en:
            return media_stem(self.character_en, self.costume_en)
        return self.id

    @property
    def in_unlimited_pool(self) -> bool:
        return self.source == SOURCE_NORMAL

    def plus_label(self) -> str:
        if self.plus is None:
            return tr("costume.unowned")
        return f"+{self.plus}"

    def character_label(self) -> str:
        lang = get_language()
        if lang == LANG_EN:
            return self.character_en or self.character or self.character_zh
        if lang == LANG_ZH_TW:
            return to_traditional_zh(self.character_zh) or self.character
        return self.character_zh or self.character

    def costume_label(self) -> str:
        lang = get_language()
        if lang == LANG_EN:
            return self.costume_en or self.costume_zh or f"#{self.index}"
        if lang == LANG_ZH_TW:
            return to_traditional_zh(self.costume_zh) or f"#{self.index}"
        return self.costume_zh or f"#{self.index}"

    def display_name(self) -> str:
        return f"{self.character_label()} {self.costume_label()}"

    def source_label(self) -> str:
        return source_label_for(self.source)

    def stars_label(self) -> str:
        return tr("costume.stars", n=self.stars)


def _costume_from_row(row: dict) -> Costume | None:
    costume_id = str(row.get("id") or "").strip()
    character = str(row.get("character") or "").strip()
    element = str(row.get("element") or "").strip()
    try:
        index = int(row.get("index"))
    except (TypeError, ValueError):
        return None
    if not costume_id or not character or element not in ELEMENTS:
        return None
    source = str(row.get("source") or SOURCE_NORMAL)
    if source not in SOURCE_LABELS:
        source = SOURCE_NORMAL
    try:
        stars = int(row.get("stars") or DEFAULT_STARS)
    except (TypeError, ValueError):
        stars = DEFAULT_STARS
    if stars not in (3, 4, 5):
        stars = DEFAULT_STARS
    return Costume(
        id=costume_id,
        character=character,
        index=index,
        element=element,
        source=source,
        stars=stars,
        character_zh=str(row.get("character_zh") or ""),
        costume_zh=str(row.get("costume_zh") or ""),
        character_en=str(row.get("character_en") or character),
        costume_en=str(row.get("costume_en") or ""),
    )


def _load_costumes_file(path: Path) -> list[Costume]:
    raw = read_json(path, default={})
    rows = raw.get("costumes") if isinstance(raw, dict) else raw
    found: dict[str, Costume] = {}
    if not isinstance(rows, list):
        return []
    for row in rows:
        if not isinstance(row, dict):
            continue
        costume = _costume_from_row(row)
        if costume is None or costume.key in found:
            continue
        found[costume.key] = costume
    return _sorted_costumes(found)


def _scan_icons(root: Path) -> list[Costume]:
    found: dict[str, Costume] = {}
    if not root.exists():
        return []
    for element in ELEMENTS:
        folder = root / element
        if not folder.is_dir():
            continue
        for file in folder.glob("*.png"):
            match = COSTUME_FILE.match(file.name)
            if not match:
                continue
            costume_id = f"{match.group('character')}_{match.group('index')}"
            key = f"{element}:{costume_id}"
            if key in found:
                continue
            found[key] = Costume(
                id=costume_id,
                character=match.group("character"),
                index=int(match.group("index")),
                element=element,
            )
    return _sorted_costumes(found)


def _sorted_costumes(found: dict[str, Costume]) -> list[Costume]:
    return sorted(
        found.values(),
        key=lambda item: (ELEMENTS.index(item.element), item.character.lower(), item.index),
    )


def media_stem(character_en: str, costume_en: str) -> str:
    def part(text: str) -> str:
        return "_".join(text.replace("'", "").replace("’", "").split())

    return f"{part(character_en)}_{part(costume_en)}"


_BY_KEY: dict[str, Costume] | None = None


def _costume_by_id(element: str, costume_id: str) -> Costume | None:
    global _BY_KEY
    if _BY_KEY is None:
        _BY_KEY = {item.key: item for item in scan_catalog()}
    key = costume_id if ":" in costume_id else f"{element}:{costume_id}"
    found = _BY_KEY.get(key)
    if found is not None:
        return found
    for item in _BY_KEY.values():
        if item.id == costume_id:
            return item
    return None


def icon_path(element: str, costume_id: str, plus: int = 0) -> Path:
    folder = AVATARS_DIR / element
    names = [f"{costume_id}.png"]
    costume = _costume_by_id(element, costume_id)
    if costume is not None:
        stem = costume.file_stem()
        if stem != costume_id:
            names.insert(0, f"{stem}.png")
    for name in names:
        path = folder / name
        if path.exists():
            return path
    return folder / names[0]


def load_progress(path: Path | None = None) -> dict[str, int]:
    target = path or COLLECTION_PATH
    raw = read_json(target, default={})
    owned = raw.get("owned", {}) if isinstance(raw, dict) else {}
    progress: dict[str, int] = {}
    if isinstance(owned, dict):
        for key, value in owned.items():
            if value is None:
                continue
            progress[str(key)] = int(value)
    return progress


def save_progress(progress: dict[str, int], path: Path | None = None) -> None:
    target = path or COLLECTION_PATH
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_json(target, {"owned": dict(sorted(progress.items()))})


_CATALOG_CACHE: list[Costume] | None = None


def scan_catalog(avatars_dir: Path | None = None) -> list[Costume]:
    global _CATALOG_CACHE
    if avatars_dir is None and _CATALOG_CACHE is not None:
        return [replace(item) for item in _CATALOG_CACHE]
    costumes = _load_costumes_file(COSTUMES_PATH)
    if not costumes:
        costumes = _scan_icons(avatars_dir or AVATARS_DIR)
    if avatars_dir is None:
        _CATALOG_CACHE = [replace(item) for item in costumes]
    return costumes


def load_collection() -> list[Costume]:
    progress = load_progress()
    costumes = scan_catalog()
    for costume in costumes:
        if costume.key in progress:
            costume.plus = progress[costume.key]
    return costumes


def set_owned(progress: dict[str, int], costume: Costume, plus: int | None) -> dict[str, int]:
    updated = dict(progress)
    if plus is None:
        updated.pop(costume.key, None)
    else:
        if plus not in PLUS_RANGE:
            raise ValueError(f"加值必须是 0-5: {plus}")
        updated[costume.key] = plus
    costume.plus = plus
    save_progress(updated)
    return updated


def element_label(element: str) -> str:
    if element in ELEMENTS:
        return tr(f"element.{element}")
    return element


def source_label_for(source: str) -> str:
    if source in SOURCE_LABELS:
        return tr(f"source.{source}")
    return tr(f"source.{SOURCE_NORMAL}")


@dataclass
class Bd2dbImportChange:
    """BD2DBExporter 匯入時的單筆突破變動明細。"""

    costume: Costume
    prev_plus: int | None
    new_plus: int

    def prev_label(self) -> str:
        return "未持有" if self.prev_plus is None else f"+{self.prev_plus}"


def element_label(element: str) -> str:
    if element in ELEMENTS:
        return tr(f"element.{element}")
    return element


def source_label_for(source: str) -> str:
    if source in SOURCE_LABELS:
        return tr(f"source.{source}")
    return tr(f"source.{SOURCE_NORMAL}")


@dataclass
class Bd2dbImportResult:
    """BD2DBExporter 服裝匯入結果摘要。"""

    total_in_file: int
    matched: int
    newly_owned: int
    updated: int
    unchanged: int
    unmapped_ids: list[str]
    not_in_catalog: list[str]
    changes: list[Bd2dbImportChange] = field(default_factory=list)


def load_bd2db_id_map(path: Path | None = None) -> dict[str, dict[str, str]]:
    """載入遊戲服裝 ID 與 BD2AutoIG key 的對照表。"""
    raw = read_json(path or BD2DB_MAP_PATH, default={})
    rows = raw.get("costumes", {}) if isinstance(raw, dict) else {}
    if not isinstance(rows, dict):
        return {}
    return {str(k): v for k, v in rows.items() if isinstance(v, dict) and v.get("key")}


def import_bd2db_costumes(
    export_path: Path,
    *,
    map_path: Path | None = None,
    collection_path: Path | None = None,
) -> Bd2dbImportResult:
    """從 BD2DBExporter 匯出的 bd2db-costumes_*.json 同步突破等級到 collection.json。"""
    raw = read_json(export_path, default=None)
    if not isinstance(raw, dict):
        raise ValueError("無法讀取 JSON 檔案，請確認格式是否正確。")
    schema = raw.get("schema")
    kind = raw.get("kind")
    if (schema and schema != "bd2db-player-data") or (kind and kind != "costumes"):
        raise ValueError("這不是 BD2DBExporter 匯出的服裝檔案（需要 kind=costumes）。")
    rows = raw.get("costumes")
    if not isinstance(rows, list):
        raise ValueError("檔案中缺少 costumes 清單。")

    id_map = load_bd2db_id_map(map_path)
    if not id_map:
        raise ValueError("找不到對照表 data/bd2db_id_map.json。")

    catalog = scan_catalog()
    catalog_by_key = {item.key: item for item in catalog}
    progress = load_progress(collection_path)

    matched = 0
    newly_owned = 0
    updated = 0
    unchanged = 0
    unmapped_ids: list[str] = []
    not_in_catalog: list[str] = []
    changes: list[Bd2dbImportChange] = []

    for row in rows:
        if not isinstance(row, dict) or "id" not in row or "level" not in row:
            continue
        try:
            gid = str(int(row["id"]))
            level = max(0, min(5, int(row["level"])))
        except (TypeError, ValueError):
            continue

        mapped = id_map.get(gid)
        if mapped is None:
            unmapped_ids.append(gid)
            continue

        key = str(mapped["key"])
        costume = catalog_by_key.get(key)
        if costume is None:
            label = f"{mapped.get('character_zh', '')} {mapped.get('costume_zh', '')}".strip()
            not_in_catalog.append(f"{label} ({key}, id={gid})" if label else f"{key} (id={gid})")
            continue

        matched += 1
        prev = progress.get(key)
        if prev is None:
            newly_owned += 1
            updated += 1
            changes.append(Bd2dbImportChange(costume=costume, prev_plus=None, new_plus=level))
        elif prev != level:
            updated += 1
            changes.append(Bd2dbImportChange(costume=costume, prev_plus=prev, new_plus=level))
        else:
            unchanged += 1
        progress[key] = level

    if updated > 0:
        save_progress(progress, collection_path)

    changes.sort(
        key=lambda item: (
            0 if item.prev_plus is None else 1,
            ELEMENTS.index(item.costume.element),
            item.costume.character.lower(),
            item.costume.index,
        )
    )

    return Bd2dbImportResult(
        total_in_file=len(rows),
        matched=matched,
        newly_owned=newly_owned,
        updated=updated,
        unchanged=unchanged,
        unmapped_ids=unmapped_ids,
        not_in_catalog=not_in_catalog,
        changes=changes,
    )
