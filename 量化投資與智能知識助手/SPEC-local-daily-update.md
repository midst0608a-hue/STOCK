# 需求文件：總經儀表板改由本地端每天自動更新

> 給 Antigravity（本地端 agent）執行的需求文件。
> 背景：原本雲端 Muse 每天早上自動更新總經儀表板，但有兩個問題雲端做不到：
> 1) 期交所 TAIFEX 下載端點從雲端 VM 直接 POST 會逾時；2) 三張 PNG 圖推不上 GitHub（雲端只能推文字檔）。
> 用戶電腦長期開著，因此決定把整個每日更新搬到本地端做，雲端排程在本地驗證通過後停用。
> 本文件只寫「每天要做的事」，不動原來 Streamlit App 的 4 個分頁邏輯。

## 0. 專案位置與檔案

- GitHub：`midst0608a-hue/STOCK`，分支 `main`
- 本地資料夾（Antigravity 專案根目錄下的子資料夾）：
  `量化投資與智能知識助手/`
- 關鍵檔案（都在該資料夾內）：

| 檔案 | 用途 |
|---|---|
| `app.py` | Streamlit App 主程式（6 個分頁，第 5 頁總經、第 6 頁市場話題） |
| `macro_tab.py`、`topics_tab.py` | 第 5、6 分頁模組 |
| `macro_dashboard.py` | 抓 yfinance，產 `macro_snapshot.csv` / `.md` |
| `macro_chart.py` | 畫台股布林日線圖，產 `twii_bollinger.png` |
| `options_m2_charts.py` | 畫選擇權 P/C 圖與 M2-M1B 圖，產 `options_pc.png`、`m2_m1b.png`、兩個 CSV |
| `build_macro_dashboard.py` | 把上面全部組裝成 `macro_dashboard_integrated.html`（單一檔案，圖片 base64 內嵌） |
| `daily_macro_refresh.sh` | 雲端版每日流程腳本（僅供對照步驟，本地用 Windows 排程或手動跑，不直接用這個 .sh） |
| `topics_prototype.py`、`topics_YYYY-MM-DD.md` | 市場話題（人工確認流程，不在每日自動更新範圍內） |
| `requirements.txt` | 依賴：streamlit、pandas、numpy、scipy、matplotlib、yfinance、google-genai、Pillow、openpyxl |

## 1. 每天執行的順序（缺一不可，某步失敗要記錄、不要編造數字）

### 步驟 1：拉最新版

```bash
git pull origin main
```

### 步驟 2：更新國際盤勢 / VIX / 匯率（yfinance）

```bash
python macro_dashboard.py
```

- 抓：台股加權 `^TWII`、S&P500 `^GSPC`、Nasdaq `^IXIC`、道瓊 `^DJI`、費半 `^SOX`、日經 `^N225`、恆生 `^HSI`、VIX `^VIX`、美元兌台幣 `TWD=X`、美元指數 `DX-Y.NYB`、美元兌日圓 `JPY=X`
- 算：1/5/20 日漲跌、20 日高/低、20 日區間位置（0%＝下緣、100%＝上緣）、SMA20/SMA60、布林上下軌
- 輸出：覆蓋 `macro_snapshot.csv`、`macro_snapshot.md`
- 若某個代號抓不到：該列沿用舊值，在當日 log 註明，絕對不要編一個數字填進去

### 步驟 3：重畫台股布林日線圖

```bash
python macro_chart.py
```

- 輸出：覆蓋 `twii_bollinger.png`（日線收盤、月線 SMA20、布林上下軌、20 日高/低橫線、最新收盤區間位置）

### 步驟 4：更新選擇權 P/C（期交所 TAIFEX，每天都要做）

來源：期交所「臺指選擇權 Put/Call 比」

- 頁面：`https://www.taifex.com.tw/cht/3/pcRatio`
- 下載端點（POST）：`https://www.taifex.com.tw/cht/3/pcRatioDown`
- POST 欄位：`queryStartDate`、`queryEndDate`，格式 `yyyy/MM/dd`（例如前一個交易日到今天）
- 取最新一個交易日的列，欄位：日期、賣權成交量、買權成交量、成交量 P/C%、賣權未平倉量、買權未平倉量、未平倉 P/C%
- 寫入：附加到 `options_pc.csv` 最後一列（不要重複寫同一天；若當天尚未公布，沿用前一日並在 log 註明）
- 注意：`options_m2_charts.py` 目前是把 2026/11/10–2026/12/9 的 22 列寫死在程式裡的 `PC_DATA`，本地端要先改成「讀 `options_pc.csv`、畫圖、寫回 CSV」的流程，之後每天只要補 CSV 就好，不要再改程式碼
- 驗收：2026/12/9 最新一列為未平倉 P/C 52.61%（前一日 50.57%，差 +2.04 百分點）、成交量 P/C 90.92%（前一日 95.05%，差 -4.13 百分點），新補的列必須符合同一格式

### 步驟 5：更新 M2-M1B（每月一次，不是每天）

- 來源：中央銀行每月「金融情況」新聞稿，每月約 23–27 日公布上月數字
- 每天跑時先檢查：有沒有新月份？沒有就跳過，圖會平著走，這是正常的
- 有新月份時，把 M1B 年增率、M2 年增率、M1B-M2 差（百分點）附加到 `m2_m1b.csv` 最後一列
- 現況：2026-01 至 2026-10 已齊全，最新 2026-10 為 M1B 7.08%、M2 7.11%、差 -0.04

### 步驟 6：重畫選擇權與 M2 圖

```bash
python options_m2_charts.py
```

- 輸出：覆蓋 `options_pc.png`、`m2_m1b.png`，並更新 `options_pc.csv`、`m2_m1b.csv`（含每日/每月與前值相比的差）
- 呈現規則：上層折線圖、下層每日與前一日相比的差（長條圖），這是用戶已確認的格式，不要改

### 步驟 7：重組一頁式儀表板

```bash
python build_macro_dashboard.py
```

- 輸出：覆蓋 `macro_dashboard_integrated.html`
- 注意：此程式已改成動態日期（快照日、P/C 區間、M2 區間、美元指數/日圓、月線上/下皆自動算），跑完後檢查頁面標頭的快照日期是不是今天

### 步驟 8：更新 Excel 檔案（用戶本地另有 Excel 專案）

- 用戶本地端另有一個以 Excel 呈現的專案：把要跑的參數跑完後生成一個 Excel 檔案
- 做法：沿用該 Excel 專案既有的流程與格式，輸入改為當天更新後的 `macro_snapshot.csv`、`options_pc.csv`、`m2_m1b.csv`（以及三張 PNG，如該專案有用到）
- 輸出的 Excel 檔案放在 `量化投資與智能知識助手/` 資料夾內，一併列入步驟 9 的 commit
- 若該 Excel 專案的格式或參數定義與本文件有出入，以該專案既有的定義為準，不要擅自改欄位

### 步驟 9：推上 GitHub

```bash
git add -A
git commit -m "Daily macro update YYYY-MM-DD"
git push origin main
```

- 直接推 `main`，用戶已確認不需要開分支
- 本地 git push 可以包含 PNG 與 Excel（雲端做不到這點，這正是搬到本地的原因之一）
- 驗收：GitHub 上 `macro_snapshot.csv` 的台股加權日期是今天，`options_pc.csv` 最後一列是最新交易日

### 步驟 10：驗收（每次跑完都要做）

1. `macro_dashboard_integrated.html` 用瀏覽器打開，標頭快照日期是今天，台股加權收盤價與 `macro_snapshot.csv` 一致
2. `streamlit run app.py` 能啟動，第 5 頁總經儀表板、第 6 頁市場話題正常顯示（原來 4 個分頁不要動）
3. `options_pc.csv` 最後一列日期＝最新交易日；`m2_m1b.csv` 最後一列月份＝央行最新公布月
4. Excel 檔案已更新且能正常開啟

## 2. 排程方式

- 用戶電腦長期開著，建議用 Windows 工作排程器每天早上約 08:00 執行上述步驟（或每天早上在 Antigravity 手動觸發一次）
- 08:00 的理由：美股前一日收盤數字已出，台股當日尚未開盤，前一日收盤數字齊全
- 每次執行要留一份 log（日期、每步成功/失敗、失敗原因），失敗時不要用舊數據假裝是新的

## 3. 不做的事

- 不做買賣建議：所有輸出只呈現數據與位置
- 不動回測邏輯：`reversal_backtest.py` 的日線反轉規則已定版，不要改
- 不動市場話題的人工確認流程：話題仍需「二家以上不同媒體報導同一件事」人工確認，不在此每日自動更新內
- 不編造數字：任何來源抓不到時，沿用舊值並註明，絕對不要填一個看起來合理的數字
- 不改檔案結構：不要搬移檔案、不要改分頁順序、不要改圖表呈現格式

## 4. 與雲端排程的交接

- 雲端目前有一條排程 `daily-macro-refresh`，每天早上約 08:35 做同樣的事（但抓不到 TAIFEX、推不上 PNG）
- 本地端照本文件跑通一次、驗收通過後，告訴用戶，由用戶請雲端 Muse 停用該排程，避免兩邊重複更新
- 雲端排程的腳本 `daily_macro_refresh.sh` 與 venv（Streamlit 1.68.0）僅供對照，本地以 Windows 環境為準
