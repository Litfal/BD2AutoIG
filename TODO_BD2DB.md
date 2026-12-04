# BD2DBExporter 整合待辦事項

## 已完成
- [x] 建立遊戲服裝 ID 對照表：`data/bd2db_id_map.json`（涵蓋 `data/costumes.json` 全部 190 件服裝，嚴格 1:1 對齊）
- [x] 實作匯入邏輯：`app/collection.py`（`import_bd2db_costumes`、`load_bd2db_id_map`、`Bd2dbImportResult`）
- [x] 實作圖鑑頁基礎匯入按鈕：`app/collection_page.py`（「导入 BD2DB」按鈕）
- [x] 建立離線同步腳本：`tools/sync_bd2db_map.py`（嚴格 1:1 對齊 `data/costumes.json`，支援 dry-run / `--apply` / `--override` / `--input-js`）
- [x] 實作匯入變更明細 UI：`app/bd2db_import_dialog.py`（顯示頭像、突破前後變化、並可直接設定 5 星常駐服裝想要等級）

---

## 待辦事項（依實作順序）

### 1. ID 對照表更新策略與離線維護
- **1.1 新角色／服裝來源（不自動加入）**：目前上游原作者仍持續維護，`data/costumes.json`、`data/avatars/`、`data/samples/` 維持依賴上游 repo 透過 Pull / Sync 取得，不在程式內自動新增服裝。
- **1.2 離線更新 `data/bd2db_id_map.json`（已實作，支援 BD2DBExporter 匯出資料）**：採離線腳本 `tools/sync_bd2db_map.py` + AI／人工審核更新，不於程式內直爬第三方網站。
  - **對齊原則（嚴格 1:1）**：嚴格對齊上游 `data/costumes.json`，保留既有有效映射，僅補齊缺漏 `gameId`；預設清理不在 `costumes.json` 內的條目，不自創 `key`。
  - **工具規格（`tools/sync_bd2db_map.py`）**：
    - 預設 dry-run（唯讀預覽差異、覆蓋率與待審核候選清單），顯式傳入 `--apply` 才原子寫入 `data/bd2db_id_map.json`。
    - 支援 `--override <gameId>=<key>` 處理拼法差異特例，以及 `--input-js <path>` 供離線測試。
    - 名稱來源：`bd2db_id_map.json` 的 `character_zh` / `costume_zh` 維持 `bd2db.souseha.com` 原始抓取內容，不做修改（執行期僅依賴 `key`）。
  - **審核工作流**：同步上游 `costumes.json` → 執行 `.venv\Scripts\python.exe tools\sync_bd2db_map.py`（dry-run 初審 → 視需要 `--override` → `--apply`）→ 人工透過 `git diff` 覆核後提交。

### 2. 匯入變更明細 UI（已實作）
- **目標**：匯入 `bd2db-costumes_*.json` 後，在介面清楚列出本次實際變動的服裝清單。
- **實作細節**：
  - 擴充 `app/collection.py` 的 `Bd2dbImportResult` 與 `Bd2dbImportChange`，記錄每筆新增持有與突破變動明細。
  - 新增 `app/bd2db_import_dialog.py`（`Bd2dbImportDialog`），顯示小頭像、破度前後變化（`未持有 → +X` / `+A → +B`），並可針對 5 星常駐服裝即時點擊設定 `⭐ / ⭕ / ❌`（立即寫入 `wanted.json`），下方同時列出圖鑑尚未收錄與未知服裝 ID。

---

## `tools/sync_bd2db_map.py` 使用說明

當上游 repo 更新 `data/costumes.json` 後，依以下步驟同步 `data/bd2db_id_map.json`：

### 1. 預覽差異（預設 dry-run，不修改檔案）
```bat
.venv\Scripts\python.exe tools\sync_bd2db_map.py
```
腳本會連線 `https://bd2db.souseha.com/` 取得最新 `db-characters-*.js`，並輸出：
- **圖鑑覆蓋率與 1:1 檢查結果**
- **`[+]` 新增對照**：自動配對成功的 `gameId -> key`
- **`[-]` 清理未收錄條目**：`bd2db_id_map.json` 中不在 `data/costumes.json` 的項目
- **`[!]` 尚未配對項目與候選清單**：遇到拼法差異時不會自動猜測，僅列出同屬性／同角色候選供確認
- **`[i]` bd2db 有但上游尚未收錄**：已略過，不自創 `key`

### 2. 處理未自動配對的特例（如有 `[!]` 項目）
核對候選清單中的 `gameId=key`，透過 `--override` 手動指定（可重複傳入）並先預覽：
```bat
.venv\Scripts\python.exe tools\sync_bd2db_map.py --override 68002=dark:Valze_2
```

### 3. 套用寫入與覆核提交
確認輸出無誤後加上 `--apply` 原子寫入 `data/bd2db_id_map.json`，並用 `git diff` 覆核：
```bat
.venv\Scripts\python.exe tools\sync_bd2db_map.py --apply
git diff data/bd2db_id_map.json
```

### 4. 其他常用參數
- `--input-js <path>`：改從本地 `db-characters-*.js` 讀取（離線測試／除錯用）。
- `--costumes <path>` / `--map <path>`：指定替代的 `costumes.json` 或 `bd2db_id_map.json` 路徑。
