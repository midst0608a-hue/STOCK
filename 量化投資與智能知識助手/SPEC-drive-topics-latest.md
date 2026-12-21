# 需求文件：本地整合改讀 Google Drive 的 topics_latest.md（取代雲端 Muse 每晚推 GitHub）

> 給 Antigravity（本地端 agent）執行的需求文件。
> 背景：市場話題由雲端 Muse 每晚約 20:17 整理，原本直接推上 GitHub，
> 但雲端推送每次都要用戶手動核准，多晚等核准約一小時、甚至撞期 21:45 整合。
> 用戶決定（2026-12-21）：Muse 改把話題原地更新到 Google Drive 固定檔名
> `topics_latest.md`（已實測：新建需核准一次，之後手動與排程觸發的原地更新
> 都不跳核准卡），本地 21:45 整合從同步資料夾讀檔、代推 GitHub。
> 本文件取代 `SPEC-local-market-topics.md` 的「本地自行整理」方案：
> 整理工作仍由 Muse 做，本地只負責讀檔、存檔、代推，不需查新聞。

## 0. 檔案位置與原則

- GitHub：`midst0608a-hue/STOCK`，分支 `main`，直接推 `main`，不開分支
- STOCK 專案資料夾：`量化投資與智能知識助手/`
- 整合程式：`macro_excel.py`（每天 21:45 執行，寫入六個整合分頁）
- **不要改 `radar_v3.py` 本體**，本功能加在 `macro_excel.py` 整合流程裡
- Muse 每晚寫入的固定檔（Google Drive「每日籌碼雷達報表」資料夾）：
  - 本機同步路徑（優先）：`G:\我的雲端硬碟\每日籌碼雷達報表\topics_latest.md`
  - 備援路徑：`G:\My Drive\每日籌碼雷達報表\topics_latest.md`
  - 兩個路徑都試，讀到哪個用哪個；都讀不到走第 3 節 fallback
- 不要刪除或改名 `topics_latest.md` 本身（Muse 每晚原地更新它）
- 只呈現話題與來源，不做買賣建議

## 1. topics_latest.md 的格式（Muse 保證，本地依此解析）

內容與現行 `topics_YYYY-MM-DD.md` 完全相同格式，第一行固定為：

```
# 市場話題清單 — YYYY-MM-DD（週X）
```

- 日期在第一行，格式 `YYYY-MM-DD`，為台北時間當天
- 通過區段標題含「通過二家以上媒體確認」；每則 `### N. 標題`，
  含 `- **相關股票**：` 與 `- **一句話摘要**：` 兩行（全形冒號）
- 候選區段標題以 `## 候選` 開頭，候選不用編號 `###` 標題
- 此格式與 Streamlit `topics_tab.py` 的 `_parse_topic_cards` 相容，
  Muse 寫入前已自行驗證解析

## 2. 新流程（macro_excel.py 整合流程修改）

在現有流程中，`git pull` 之後、寫入 Excel「市場話題」分頁之前，
插入「讀取 Drive 話題檔」步驟：

1. `git pull origin main`（現有步驟，不變）
2. **新增**：讀取 `topics_latest.md`（路徑見第 0 節）
   - 解析第一行日期 `YYYY-MM-DD`
   - 若日期 == 今天（台北時間）：把內容原封不動存成
     `量化投資與智能知識助手/topics_YYYY-MM-DD.md`（覆蓋或新建）
   - 若該檔已存在且內容相同，跳過不重寫（冪等）
3. 寫入 Excel 六個整合分頁（現有步驟；市場話題分頁讀第 2 步存好的
   當天檔案；若第 2 步未取得當天版，讀 repo 裡最新一份舊檔）
4. 存檔、同步 OneDrive／Google Drive（現有步驟）
5. commit + push 到 GitHub `main`（現有步驟；當天的
   `topics_YYYY-MM-DD.md` 要包含在同一個 Daily macro update commit 裡）

## 3. Fallback（不要讓整合中斷、不要拿舊版冒充新版）

以下任一情況，視為「今晚沒有取得 Drive 新版話題」：

- 兩個同步路徑都找不到 `topics_latest.md`
- 檔案第一行解析不出日期，或日期不是今天（台北時間）
- 檔案內容為空或明顯截斷（例如沒有「通過二家以上媒體確認」字樣）

處理方式：

- 沿用 repo 裡最新一份 `topics_YYYY-MM-DD.md` 寫入 Excel（日期誠實，
  不要改名或改日期冒充當天）
- 在 log 明確註明原因（找不到檔／日期為 X 非今天／解析失敗），
  並記錄 `topics_latest.md` 的檔案修改時間（mtime）方便排查同步延遲
- 其他五個分頁照常寫入，整合不中斷

注意同步延遲：Muse 約 20:20 前後寫入 Drive，本地 21:45 讀取，
中間有約 85 分鐘緩衝，正常情況下同步早已完成；若 log 顯示日期
落後一天，先懷疑 Drive 同步未完成，不要自行改讀其他位置的舊檔。

## 4. Log 要求

每晚 log 至少記錄一行話題來源，例如：

- 成功：`市場話題：來源=Drive topics_latest.md，日期=2026-12-22，共 N 則，已存 topics_2026-12-22.md 並隨 Daily macro update 推送`
- Fallback：`市場話題：Drive 未取得當天版（原因：日期=2026-12-21 非今天，mtime=...），沿用 topics_2026-12-21.md`

## 5. 過渡期與切換順序（重要）

1. 本地先完成本規格並上線；在用戶確認本地能正確讀 Drive 之前，
   Muse 每晚仍照舊整理並推 GitHub（用戶照舊核准），兩條路並行不衝突：
   - 若當晚 GitHub 已有當天 `topics_YYYY-MM-DD.md`（pull 下來），
     且 Drive 版日期相同、內容相同，第 2 步冪等跳過即可
   - 若內容不同，以 Drive 版為準覆蓋（Drive 是 Muse 最終版）
2. 本地連續 2–3 晚 log 顯示「來源=Drive」且 Excel 話題分頁日期為當天、
   GitHub Daily macro update commit 含當天 topics 檔，視為驗收通過
3. 用戶通知 Muse 後，Muse 把每晚 20:17 排程改為只寫 Drive
   `topics_latest.md`（不再推 GitHub、不用核准），並關閉或改向
   21:05 推送檢查；在此之前不要假設 Muse 已切換

## 6. 驗收標準

- [ ] `topics_latest.md` 日期為今天時：Excel 市場話題分頁為當天版、
      則數與檔案一致、GitHub 當晚 Daily macro update commit 含
      `topics_YYYY-MM-DD.md`，全程不需用戶核准
- [ ] 把 `topics_latest.md` 日期改成昨天（或暫時改名）測試 fallback：
      整合不中斷、Excel 沿用舊版、log 註明原因與 mtime
- [ ] Streamlit 第 6 分頁（市場話題）摘要卡片正常顯示當天話題
- [ ] log 每晚有一行話題來源紀錄（第 4 節格式）
- [ ] 完成後 push 到 GitHub `main`，commit 訊息說明此變更；
      若需用戶手動串接任何東西（例如確認 Drive 同步路徑），在回報中明說

## 7. 不要做的事

- 不要改 `radar_v3.py` 本體
- 不要刪除、改名或移動 Drive 的 `topics_latest.md`
- 不要把 Excel 本體推上 GitHub
- 不要自行整理話題或改寫話題內容（整理是 Muse 的工作，本地只搬運）
- 不要做「每日摘要與到價提醒」功能（用戶已明示先不要）
