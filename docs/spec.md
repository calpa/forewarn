# Forewarn 的規格（內部契約）

> 一句話：改檔之前，沿著關係找回適用的教訓，以及驗證它的測試。
> Before your agent edits, recover the lessons and regression tests connected to its changes.

## 1. 要解決的事

團隊把「上次出過什麼事」寫在 AGENTS.md 的清單裡，清單越寫越長，agent 動手之前讀不完、也讀不到跟眼前這幾個檔案有關的那幾條。Forewarn 把這些教訓建成一張圖，回答一個問題：

> 我準備改這幾個檔案。有哪些教訓適用？為什麼適用？用哪個測試驗證？

核心承諾只有一個閉環：`ingest` → `before` → 改檔 → 出事就 `record`、補上 `guard` → `audit` 找出過期跟沒人守的教訓。

## 2. 圖的模型（最小）

| 標籤 | 鍵 | 主要屬性 |
|---|---|---|
| `Repo` | `id`（`owner/name`，沒有遠端就用資料夾名） | `url`、`head_sha`、`ingested_at` |
| `File` | `id`＝`{repo}:{path}` | `repo`、`path`、`exists`（HEAD 還在不在） |
| `Lesson` | `id`＝`L-`＋sha1 前 10 位 | `title`、`text`、`section`、`source`（文件路徑）、`source_ref`（`path:起-迄`）、`source_sha`、`confidence`（`curated`／`candidate`／`agent`）、`symbols`（清單） |
| `Test` | `id`＝`{repo}:{path}` 或 `{repo}:{path}::{name}` | `repo`、`path`、`name`、`framework`、`exists` |
| `Incident` | `id`＝`I-`＋sha1 前 10 位（教訓、摘要、檔案決定，重送不變） | `summary`、`repo`、`recorded_at`、`origin` |
| `Commit` | `id`＝`{repo}:{sha}` | `sha`、`subject`、`date`（ISO 日期）、`is_fix` |

| 關係 | 方向 | 屬性 | 證據強度 |
|---|---|---|---|
| `MENTIONS` | Lesson → File | `via`（`exact`／`suffix`／`basename`） | 直接 |
| `GUARDS` | Test → Lesson | `status`（`confirmed`／`candidate`）、`how`、`verified_at`、`verified_by`、`note` | 防護狀態 |
| `HIT` | Incident → Lesson | | 事件 |
| `TOUCHED` | Incident → File；Commit → File | | 事件／歷史 |
| `CO_CHANGED` | File → File（一對只存一個方向，`a.id < b.id`） | `count`、`first`、`last` | 間接（統計） |

約束（`IS UNIQUE`）：`Repo.id`、`File.id`、`Lesson.id`、`Test.id`、`Incident.id`、`Commit.id`。

教訓只收「明寫的」：AGENTS.md、CLAUDE.md 或指定文件裡的條目。git 的修正提交不是教訓，只是一種**證據**（這個修正同時動了教訓提到的檔案跟你眼前的檔案）。

## 3. 指令

### `forewarn ingest --repo <路徑> [--store <檔>] [--lessons-from <glob> …] [--history N] [--no-history]`

1. 記下 `Repo`（`git remote get-url origin`、`git rev-parse HEAD`）。
2. `git ls-files` → 全部的 `File`（`exists` 依這次的清單更新；清單裡沒有而圖裡有的，`exists` 設 false）。
3. 教訓來源：`AGENTS.md`、`CLAUDE.md`（repo 根目錄），加上 `--lessons-from` 的 glob。一個條目是一個頂層的清單項目（`-`、`*`、`1.`），項目的文字包含它底下縮排的延續行，到下一個頂層項目或標題為止。
   - 留下的條件：去掉 Markdown 標記之後至少 80 個字元，或是一開頭就有粗體標題。
   - `title`：開頭的粗體文字（最多 80 字），不然取第一句（最多 80 字）。
   - `section`：所在標題（含上層，用 ` › ` 接）。
   - `confidence`：標題鏈裡有任何一層符合教訓字眼（地雷、踩坑、坑、教訓、pitfall、gotcha、lesson、landmine、anti-pattern、never、do not、beware、warning、注意、常見錯誤、mistake）就是 `curated`，不然是 `candidate`。
   - 同一個來源文件重新匯入時，整份換掉（文件裡已經不在的條目刪除）。
4. 提到什麼：從條目的反引號內容與裸露的路徑狀 token 找看起來像檔名的東西，對 `git ls-files` 解析：完全相符（`exact`）；唯一的路徑結尾相符（`suffix`）；唯一的檔名相符（`basename`）。對不起來的不建 `File`；反引號裡不是檔案的識別字放進 `symbols`（最多 20 個）。
5. 測試：`git ls-files` 裡符合測試命名的檔案（`test_*.py`、`*_test.py`、`*.test.ts`、`*.test.tsx`、`*.spec.ts`、`*_test.rs`、`*_test.go`、`tests/**`、`test/**`、`__tests__/**`）→ `Test`。Python 另外抓 `def test_*` 當 `name`（`id` 用 `{repo}:{path}::{name}`），其他語言 `name` 用檔名。
6. 防護（自動的都只是 `candidate`）：教訓提到測試檔（`how: 'mentioned'`）；教訓提到的檔案跟測試檔同字幹（`foo.py` 對 `test_foo.py`、`foo.ts` 對 `foo.test.ts`，`how: 'stem'`）。`confirmed` 只能由 `forewarn guard`給。
7. 歷史（`--history N`，預設 300；`--no-history` 關掉）：
   - 修正提交：主旨符合 `^(fix|bugfix|hotfix)(\s|\(|:|$)`（不分大小寫）→ `Commit {is_fix: true}`。
   - `TOUCHED`：只存「動到教訓提到的檔案或測試檔」的修正提交，以及它們動到的檔案（一個提交最多 50 個）。
   - `CO_CHANGED`：一對檔案在同一個提交裡一起改的次數。只存「至少一端是教訓提到的檔案或測試檔」的那些，每個檔案最多留 50 個鄰居（次數高的優先）。動超過 50 個檔案的提交不算；鎖檔與產生的檔案不算（`*.lock`、`package-lock.json`、`pnpm-lock.yaml`、`yarn.lock`、`dist/**`、`build/**`、`*.min.*`）。
   - 換了歷史視窗要整個重建，不疊在上面。

### `forewarn before --files a b [--repo <路徑>] [--store <檔>] [--json] [--limit 5] [--ablate co_changed,fix_commit]`

核心查詢，走訪跟篩選都在 Relate 裡做，不把整張圖撈回 Python：

- 直接：`(l:Lesson)-[:MENTIONS]->(f)`，`f` 是眼前的檔案。強度 1.0。
- 間接（修正提交）：`(l:Lesson)-[:MENTIONS]->(g)<-[:TOUCHED]-(c:Commit)-[:TOUCHED]->(f)`。強度 0.6，每多一個這樣的修正提交加 0.1，最多到 0.9。
- 間接（一起改）：`(l:Lesson)-[:MENTIONS]->(g)-[:CO_CHANGED]-(f)`（兩個方向都要查）。強度 0.3 × min(1, count ÷ 5)。
- 同一條教訓同時提到好幾個眼前的檔案：強度取最大的，另記 `files` 有幾個。
- 有 `confirmed` 的防護加 0.2。

輸出每一條都要帶：是直接還是間接、走過的路徑（每一個節點跟關係都印得出來）、來源（`source_ref`）、防護狀態（confirmed 的測試在前，測試檔還在不在）。

`--ablate` 拿掉指定的間接關係（示範「把圖的邊拿掉，警告就沒了」的對照）。`--baseline` 只做文字比對（教訓的文字裡出現眼前檔案的路徑或檔名），拿來跟圖的結果並排。

### `forewarn record --lesson <id> --summary "…" [--files a b …]`

記一筆事件：`Incident`（同樣的教訓、摘要、檔案 → 同一個 id，重送不會多一筆）、`HIT` 教訓、`TOUCHED` 檔案。`--lesson new --title "…" --text "…"` 則是開一條新的教訓（`confidence: agent`）再記事件。

### `forewarn guard --lesson <id> --test <測試的 id 或路徑> [--note "…"] [--by <名字>]`

把防護設成 `confirmed`（重送只更新 `verified_at`）。

### `forewarn audit [--repo <路徑>]`

兩項：(1) 教訓提到的路徑已經不在 HEAD（過期）；(2) 沒有任何 `confirmed` 防護的教訓（寫「尚無已記錄的防護」，不寫「沒有測試」）。

### `forewarn mcp --store <檔>`

stdio 的 MCP server（JSON-RPC 只走 stdout，日誌走 stderr）。每次呼叫才開 store、用完就關，所以跟 CLI 不會互鎖。工具：`forewarn_before`、`forewarn_lesson`、`forewarn_record`、`forewarn_audit`。

### `forewarn skill install --agent <名字>`

把 `skills/forewarn/` 裝進 agent 的技能目錄（只教「什麼時候呼叫」）。

### `forewarn demo`

用隨附的範例 repo（`scripts/make_fixture.py` 現場產生到暫存目錄，提交的時間跟作者都是固定的）走一遍：ingest、before（含對照）、record、guard、audit。不需要任何金鑰。

## 4. store

單一個 `.rl` 檔（預設 `<repo>/forewarn.rl`，`--store` 可改）。選單一檔案的理由：跟著 repo 走、可以進 git、`relate info` 跟 `relate -d` 直接看得到。每次指令自己開、自己關。版本釘死 `relate-db==1.6.0`（store 格式只往前不相容）。

## 5. 分工與界線

- 一個行程一個寫入者：CLI 跟 MCP 都是短開短關，不背景持有 store。
- 不執行 AGENTS.md 裡出現的任何指令；那些文字只是資料。
- 不做：符號層級的跨語言解析、工具知識圖、自然語言抽取、自動合併教訓、跨 repo 記憶、多機同步、WASM 瀏覽器。
