# -*- coding: utf-8 -*-
"""
總經儀表板整合進籌碼雷達 Excel — 本地每日完整更新引擎
======================================================
遵循 SPEC-excel-integration.md 與 SPEC-local-daily-update.md：
  1. (可選) git pull origin main 拉取最新市場話題與程式
  2. 抓期交所 TAIFEX 最新 P/C 列，補進 options_pc.csv（去重防重複）
  3. 跑 macro_dashboard.py（yfinance）、macro_chart.py（台股布林圖）、
     options_m2_charts.py（選擇權 P/C 與 M2-M1B 圖）
  4. 跑 taifex_oi_chart.py（期交所 OpenAPI 履約價 OI 分布快照、計算增減、週選/月選雙圖）
  5. 跑 build_macro_dashboard.py（更新一頁式 HTML 供本機與 Streamlit 第 5 分頁使用）
  6. 開啟當天籌碼雷達 Excel（完全保留原分頁與 K 線圖），於最後新增／覆蓋 6 個分頁：
     2.1 「總經儀表板」
     2.2 「選擇權P/C」
     2.3 「M2-M1B」
     2.4 「選擇權OI分布」（週選＋月選表格與紅左 Put / 綠右 Call 雙向圖）
     2.5 「市場話題」（僅列最新 topics_YYYY-MM-DD.md 通過二家媒體確認之話題）
     2.6 「紅綠選股布林分析」（總覽看板 🔴合買 與 🟢合賣 日線 SMA20/布林上下軌/%B，由高到低排序）
  7. 存檔（原檔被 Excel 佔用時改存 _最新.xlsx），同步複製至工作目錄、OneDrive「每日籌碼」與 Google Drive
  8. 寫入 macro_excel_log.txt，並將更新後的 CSV / PNG / HTML 推上 GitHub STOCK (main)

只呈現數據與位置，不做買賣建議。
"""
from __future__ import annotations

import argparse
import csv as csv_mod
import datetime as dt
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(BASE)

import pandas as pd
import requests
import urllib3
import yfinance as yf

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TAIFEX_PC_DOWN = "https://www.taifex.com.tw/cht/3/pcRatioDown"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

LOG_LINES: list[str] = []


def log(msg: str) -> None:
    line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    LOG_LINES.append(line)
    print(line, flush=True)


# ---------------------------------------------------------------------------
# 0. Git 工具（使用 OpenSSL 後端避免 Windows Schannel 憑證誤判）
# ---------------------------------------------------------------------------
def run_git(args_list: list[str], cwd: str) -> tuple[bool, str]:
    cmd = ["git", "-c", "http.sslBackend=openssl"] + args_list
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        return r.returncode == 0, out
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------------------
# 1. TAIFEX P/C：抓最新列補進 options_pc.csv
# ---------------------------------------------------------------------------
def fetch_taifex_pc(stock_dir: str) -> str:
    """抓期交所 TAIFEX 最新 P/C 列補進 options_pc.csv，抓不到沿用舊值絕不編造。"""
    csv_path = os.path.join(stock_dir, "options_pc.csv")
    last_date = None
    if os.path.exists(csv_path):
        try:
            old = pd.read_csv(csv_path, encoding="utf-8-sig")
            if not old.empty:
                last_date = str(old["日期"].iloc[-1]).strip()
        except Exception:
            pass

    today = dt.date.today()
    start = today - dt.timedelta(days=10)
    if last_date:
        m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", last_date)
        if m:
            last_d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            start = max(start, last_d + dt.timedelta(days=1))
    if start > today:
        return f"無新交易日（CSV 已到 {last_date}）"

    data = {
        "queryStartDate": start.strftime("%Y/%m/%d"),
        "queryEndDate": today.strftime("%Y/%m/%d"),
    }
    try:
        resp = requests.post(TAIFEX_PC_DOWN, data=data, headers=HEADERS, timeout=25, verify=False)
        resp.raise_for_status()
    except Exception as exc:
        return f"失敗：期交所下載端點連不上（{exc}），沿用舊 CSV"

    text = None
    for enc in ("cp950", "big5", "utf-8-sig", "utf-8"):
        try:
            cand = resp.content.decode(enc)
            if "賣權" in cand or re.search(r"\d{4}/\d{1,2}/\d{1,2}", cand):
                text = cand
                break
        except Exception:
            continue
    if not text:
        return "失敗：回應無法解碼或尚未公布新資料，沿用舊 CSV"

    new_rows = []
    for row in csv_mod.reader(io.StringIO(text)):
        if not row or not re.match(r"\d{4}/\d{1,2}/\d{1,2}", (row[0] or "").strip()):
            continue
        try:
            vals = [float(str(c).replace(",", "").replace("%", "").strip()) for c in row[1:7]]
        except Exception:
            continue
        d_norm = pd.to_datetime(row[0].strip()).strftime("%Y-%m-%d")
        new_rows.append((d_norm, int(vals[0]), int(vals[1]), vals[2], int(vals[3]), int(vals[4]), vals[5]))

    if not new_rows:
        return f"無新資料（期交所尚未公布 {start.strftime('%Y/%m/%d')} 後資料，沿用至 {last_date}）"

    cols = ["日期", "賣權成交量", "買權成交量", "成交量P/C%", "賣權未平倉", "買權未平倉", "未平倉P/C%"]
    if os.path.exists(csv_path):
        old = pd.read_csv(csv_path, encoding="utf-8-sig")
        old = old[cols].copy()
        old["日期"] = pd.to_datetime(old["日期"]).dt.strftime("%Y-%m-%d")
    else:
        old = pd.DataFrame(columns=cols)

    old_dates = set(old["日期"].astype(str))
    new_df = pd.DataFrame(new_rows, columns=cols)
    merged = pd.concat([old, new_df], ignore_index=True)
    merged = merged.drop_duplicates(subset=["日期"], keep="last")
    merged["日期_dt"] = pd.to_datetime(merged["日期"])
    merged = merged.sort_values("日期_dt").drop(columns=["日期_dt"]).reset_index(drop=True)
    merged.to_csv(csv_path, index=False, encoding="utf-8-sig")

    added = sorted([r[0] for r in new_rows if r[0] not in old_dates])
    if added:
        return (
            f"成功：補進 {len(added)} 列（{added[0]} 至 {added[-1]}），"
            f"最新 {merged.iloc[-1]['日期']} 未平倉 P/C {merged.iloc[-1]['未平倉P/C%']:.2f}%、"
            f"成交量 P/C {merged.iloc[-1]['成交量P/C%']:.2f}%"
        )
    return f"無新列（最新仍為 {merged.iloc[-1]['日期']}）"


# ---------------------------------------------------------------------------
# 2. 跑子腳本
# ---------------------------------------------------------------------------
def run_step(name: str, script: str, stock_dir: str) -> bool:
    path = os.path.join(stock_dir, script)
    if not os.path.exists(path):
        log(f"  [警告] 找不到腳本：{path}")
        return False
    log(f"執行 {script}（{name}）...")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        r = subprocess.run(
            [sys.executable, path],
            cwd=stock_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=300,
        )
        tail = (r.stdout or "").strip().splitlines()[-3:]
        for ln in tail:
            log(f"  {ln}")
        if r.returncode != 0:
            err_tail = (r.stderr or "").strip()[-400:]
            log(f"  [警告] {script} 退出碼 {r.returncode}：{err_tail}")
            return False
        return True
    except Exception as exc:
        log(f"  [警告] {script} 執行失敗：{exc}")
        return False


# ---------------------------------------------------------------------------
# 3. 市場話題搬運（讀取 Google Drive topics_latest.md）與解析
# ---------------------------------------------------------------------------
DRIVE_TOPICS_CANDIDATES = [
    r"G:\我的雲端硬碟\每日籌碼雷達報表\topics_latest.md",
    r"G:\My Drive\每日籌碼雷達報表\topics_latest.md",
]


def _latest_repo_topics_name(stock_dir: str) -> str:
    files = sorted(glob.glob(os.path.join(stock_dir, "topics_????-??-??.md")))
    return os.path.basename(files[-1]) if files else "無舊檔"


def _count_confirmed_cards(md_text: str) -> int:
    """呼叫 topics_tab._parse_topic_cards 計算通過二家媒體確認的卡片數（與 Streamlit 邏輯完全一致）。"""
    try:
        import topics_tab as _tt
        return len(_tt._parse_topic_cards(md_text))
    except Exception:
        # 備援：以相同規則計算 ### N. 標題數
        confirmed = md_text
        start = md_text.find("通過二家以上媒體確認")
        if start != -1:
            confirmed = md_text[start:]
        for marker in ("\n## 候選", "\n## 本週行事曆", "\n## 方法"):
            end = confirmed.find(marker)
            if end != -1:
                confirmed = confirmed[:end]
        blocks = re.split(r"(?m)^###\s+", confirmed)[1:]
        return sum(1 for b in blocks if b.strip() and re.match(r"\d+[.、]", b.strip().splitlines()[0].strip()))


def sync_drive_topics_latest(
    stock_dir: str,
    candidate_paths: list[str] | None = None,
    today_taipei: str | None = None,
) -> tuple[bool, str]:
    """依 SPEC-drive-topics-latest.md 讀取 Google Drive 的 topics_latest.md：
    - 嚴格不動/不刪/不改名來源檔 topics_latest.md
    - 僅當第一行日期 == 台北時間今天 且含「通過二家以上媒體確認」字樣時，原封不動存成 topics_YYYY-MM-DD.md
    - 內容相同時冪等跳過；任何異常皆走 fallback 沿用 repo 最新舊檔並回傳完整 log 訊息
    """
    tz_tpe = dt.timezone(dt.timedelta(hours=8))
    today_str = today_taipei or dt.datetime.now(tz_tpe).strftime("%Y-%m-%d")
    fallback_name = _latest_repo_topics_name(stock_dir)

    paths = candidate_paths if candidate_paths is not None else DRIVE_TOPICS_CANDIDATES
    src_path = next((p for p in paths if os.path.exists(p)), None)
    if not src_path:
        return False, f"市場話題：Drive 未取得當天版（原因：找不到 topics_latest.md，mtime=無），沿用 {fallback_name}"

    try:
        mtime_str = dt.datetime.fromtimestamp(os.path.getmtime(src_path), tz=tz_tpe).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        mtime_str = "未知"

    try:
        with open(src_path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception as exc:
        return False, f"市場話題：Drive 未取得當天版（原因：讀檔失敗 {exc}，mtime={mtime_str}），沿用 {fallback_name}"

    if not text or not text.strip():
        return False, f"市場話題：Drive 未取得當天版（原因：檔案內容為空，mtime={mtime_str}），沿用 {fallback_name}"

    first_nonempty = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    m_date = re.search(r"(\d{4}-\d{2}-\d{2})", first_nonempty)
    if not m_date:
        return False, f"市場話題：Drive 未取得當天版（原因：第一行解析不出日期「{first_nonempty[:40]}」，mtime={mtime_str}），沿用 {fallback_name}"

    file_date = m_date.group(1)
    if file_date != today_str:
        return False, f"市場話題：Drive 未取得當天版（原因：日期={file_date} 非今天 {today_str}，mtime={mtime_str}），沿用 {fallback_name}"

    if "通過二家以上媒體確認" not in text:
        return False, f"市場話題：Drive 未取得當天版（原因：內容缺少「通過二家以上媒體確認」區段，疑似截斷或測試檔，mtime={mtime_str}），沿用 {fallback_name}"

    card_cnt = _count_confirmed_cards(text)
    dest_name = f"topics_{today_str}.md"
    dest_path = os.path.join(stock_dir, dest_name)

    # 冪等檢查：內容完全相同就跳過不重寫
    if os.path.exists(dest_path):
        try:
            with open(dest_path, "r", encoding="utf-8") as ef:
                if ef.read() == text:
                    return True, f"市場話題：來源=Drive topics_latest.md，日期={today_str}，共 {card_cnt} 則，與現有 {dest_name} 內容相同（冪等跳過重寫）"
        except Exception:
            pass

    with open(dest_path, "w", encoding="utf-8", newline="\n") as df:
        df.write(text)

    return True, f"市場話題：來源=Drive topics_latest.md，日期={today_str}，共 {card_cnt} 則，已存 {dest_name} 並隨 Daily macro update 推送"


def parse_latest_topics(stock_dir: str) -> tuple[str | None, list[list[str]]]:
    """尋找最新 topics_YYYY-MM-DD.md，僅解析通過二家媒體確認之話題，排除候選未通過區段。"""
    pattern = os.path.join(stock_dir, "topics_????-??-??.md")
    files = sorted(glob.glob(pattern))
    if not files:
        return None, []
    latest_path = files[-1]
    m_date = re.search(r"topics_(\d{4}-\d{2}-\d{2})\.md$", os.path.basename(latest_path))
    topic_date = m_date.group(1) if m_date else os.path.basename(latest_path)

    with open(latest_path, "r", encoding="utf-8") as f:
        text = f.read()

    # 切出「## 通過二家以上媒體確認的話題」到「## 候選」或「---」之前
    start_m = re.search(r"^##\s+通過二家.*$", text, re.MULTILINE)
    if start_m:
        body = text[start_m.end():]
    else:
        body = text

    stop_m = re.search(r"^(?:---|##\s+候選|##\s+方法與限制)", body, re.MULTILINE)
    if stop_m:
        body = body[:stop_m.start()]

    # 以 ### 編號切分每則話題
    blocks = re.split(r"(?m)^###\s+", body)
    rows: list[list[str]] = []
    for blk in blocks[1:]:
        lines = blk.strip().splitlines()
        if not lines:
            continue
        topic_title = lines[0].strip()
        stocks = ""
        summary = ""
        sources: list[str] = []
        in_sources = False

        for ln in lines[1:]:
            s = ln.strip()
            if s.startswith("- **相關股票**"):
                in_sources = False
                stocks = re.sub(r"^- \*\*相關股票\*\*[：:]\s*", "", s).strip()
            elif s.startswith("- **一句話摘要**") or s.startswith("- **摘要**"):
                in_sources = False
                summary = re.sub(r"^- \*\*(?:一句話)?摘要\*\*[：:]\s*", "", s).strip()
            elif s.startswith("- **媒體來源"):
                in_sources = True
            elif s.startswith("- **"):
                in_sources = False
            elif in_sources and s.startswith("- "):
                # 簡潔呈現媒體名稱＋標題＋連結
                sources.append(s[2:].strip())

        rows.append([topic_title, stocks, summary, "\n".join(sources)])

    return topic_date, rows


# ---------------------------------------------------------------------------
# 4. 紅綠選股布林分析（讀取「總覽看板」🔴合買 與 🟢合賣，抓近 3 個月日線）
# ---------------------------------------------------------------------------
def load_tw_market_suffix_map() -> dict[str, str]:
    """查詢 TWSE/TPEx 開放資料對照上市(.TW)與上櫃(.TWO)代號後綴。"""
    smap: dict[str, str] = {}
    try:
        r1 = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL", headers=HEADERS, timeout=8, verify=False)
        if r1.status_code == 200:
            for item in r1.json():
                c = str(item.get("Code", "")).strip()
                if c:
                    smap[c] = ".TW"
    except Exception:
        pass
    try:
        r2 = requests.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis", headers=HEADERS, timeout=8, verify=False)
        if r2.status_code == 200:
            for item in r2.json():
                c = str(item.get("SecuritiesCompanyCode", "")).strip()
                if c:
                    smap[c] = ".TWO"
    except Exception:
        pass
    return smap


def _find_overview_header_row(ws, max_scan: int = 6) -> int:
    for r in range(1, min(ws.max_row, max_scan) + 1):
        vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, min(ws.max_column, 25) + 1)]
        if "股票名稱" in vals:
            return r
    return 1


def extract_red_green_stocks(wb) -> list[tuple[str, str, str]]:
    """從雷達 Excel「總覽看板」擷取即時訊號為 🔴合買 與 🟢合賣（含 [MACD]）的股票。"""
    if "總覽看板" not in wb.sheetnames:
        return []
    ws = wb["總覽看板"]
    hdr_row = _find_overview_header_row(ws)
    headers = [str(ws.cell(hdr_row, c).value or "").strip() for c in range(1, ws.max_column + 1)]
    try:
        name_col = headers.index("股票名稱") + 1
        sig_col = headers.index("即時訊號") + 1
    except ValueError:
        return []

    targets: list[tuple[str, str, str]] = []
    seen = set()
    for r in range(hdr_row + 1, ws.max_row + 1):
        stock_name = str(ws.cell(r, name_col).value or "").strip()
        sig = str(ws.cell(r, sig_col).value or "").strip()
        if not stock_name or not sig:
            continue
        if ("🔴合買" in sig) or ("🟢合賣" in sig):
            m_code = re.search(r"(\d{4,})", stock_name)
            code = m_code.group(1) if m_code else ""
            key = (stock_name, code)
            if key not in seen:
                seen.add(key)
                targets.append((stock_name, code, sig))
    return targets


def compute_red_green_bollinger(targets: list[tuple[str, str, str]]) -> tuple[list[list], str]:
    """用 yfinance 抓取近 3 個月日線收盤價，計算 SMA20、布林上下軌與 %B，依 %B 由高到低排序。"""
    if not targets:
        return [], "總覽看板無 🔴合買 / 🟢合賣標的"

    suffix_map = load_tw_market_suffix_map()
    rows_with_sort: list[tuple[float, list]] = []
    failed_list: list[str] = []

    for stock_name, code, sig in targets:
        if not code:
            failed_list.append(stock_name)
            rows_with_sort.append((-999.0, [stock_name, "", sig, None, None, None, None, None, "", ""]))
            continue

        suffixes = [suffix_map[code]] if code in suffix_map else []
        for s in (".TW", ".TWO"):
            if s not in suffixes:
                suffixes.append(s)

        close_s = None
        for suf in suffixes:
            ticker = code + suf
            try:
                hist = yf.Ticker(ticker).history(period="3mo", auto_adjust=False)
                if hist is not None and not hist.empty and "Close" in hist.columns:
                    c_ser = hist["Close"]
                    if isinstance(c_ser, pd.DataFrame):
                        c_ser = c_ser.iloc[:, 0]
                    c_ser = pd.to_numeric(c_ser, errors="coerce").dropna()
                    if len(c_ser) >= 20:
                        close_s = c_ser
                        break
            except Exception:
                continue

        if close_s is None or len(close_s) < 20:
            failed_list.append(f"{stock_name}({code})")
            rows_with_sort.append((-999.0, [stock_name, code, sig, None, None, None, None, None, "", ""]))
            continue

        last = float(close_s.iloc[-1])
        sma20 = float(close_s.tail(20).mean())
        std20 = float(close_s.tail(20).std())
        bb_up = sma20 + 2.0 * std20
        bb_lo = sma20 - 2.0 * std20
        pct_b = (last - bb_lo) / (bb_up - bb_lo) if bb_up > bb_lo else 0.5

        if last >= bb_up:
            pos_label = "站上上軌"
        elif last >= sma20:
            pos_label = "上半部"
        elif last >= bb_lo:
            pos_label = "下半部"
        else:
            pos_label = "跌破下軌"

        above_sma = "是" if last > sma20 else "否"

        rows_with_sort.append((
            pct_b,
            [
                stock_name,
                code,
                sig,
                round(last, 2),
                round(sma20, 2),
                round(bb_up, 2),
                round(bb_lo, 2),
                round(pct_b, 4),  # Excel 套用 0.00% 格式
                pos_label,
                above_sma,
            ],
        ))

    rows_with_sort.sort(key=lambda x: x[0], reverse=True)
    rows = [r for _, r in rows_with_sort]
    red_cnt = sum(1 for _, _, s in targets if "🔴合買" in s)
    green_cnt = sum(1 for _, _, s in targets if "🟢合賣" in s)
    msg = f"完成 {len(targets)} 檔（🔴合買 {red_cnt} 檔、🟢合賣 {green_cnt} 檔）"
    if failed_list:
        msg += f"；抓不到收盤價 {len(failed_list)} 檔留空：{', '.join(failed_list[:6])}"
    return rows, msg


# ---------------------------------------------------------------------------
# 5. Excel 找檔、格式化寫入與雲端同步
# ---------------------------------------------------------------------------
def find_radar_excel(date_str: str) -> str | None:
    """優先尋找當日最新籌碼雷達 Excel（含 _最新 備用檔）。"""
    fnames = [f"籌碼雷達{date_str}.xlsx", f"籌碼雷達{date_str}_最新.xlsx"]
    base_dirs = []
    if os.name == "nt":
        base_dirs = [
            r"C:\Temp\籌碼雷達報表",
            os.path.join(os.path.expanduser("~"), "OneDrive", "桌面", "youanalysis_notes"),
            os.path.join(os.path.expanduser("~"), "Downloads", "籌碼雷達報表"),
        ]
    else:
        base_dirs = [
            os.path.join(os.path.expanduser("~"), "Downloads", "籌碼雷達報表"),
            BASE,
        ]
    for d in base_dirs:
        for fn in fnames:
            p = os.path.join(d, fn)
            if os.path.exists(p):
                return p
    return None


def _style_header_and_cells(ws, r0: int, headers: list[str], rows: list[list], col_formats: dict[int, str] | None = None, wrap_cols: set[int] | None = None):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    thin = Side(style="thin", color="D9E1F2")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap_cols = wrap_cols or set()
    col_formats = col_formats or {}

    ws.row_dimensions[r0].height = 24
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=r0, column=c, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    for i, row in enumerate(rows):
        rr = r0 + 1 + i
        for c, v in enumerate(row, start=1):
            val = None if (isinstance(v, float) and pd.isna(v)) else v
            cell = ws.cell(row=rr, column=c, value=val)
            cell.border = border
            if c in wrap_cols:
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="center" if c <= 3 else "left", vertical="center")
            if c in col_formats and isinstance(val, (int, float)) and not isinstance(val, bool):
                cell.number_format = col_formats[c]

    for c in range(1, len(headers) + 1):
        if c in wrap_cols:
            continue
        col_letter = get_column_letter(c)
        max_len = len(str(headers[c - 1])) * 2
        for i in range(len(rows)):
            v = ws.cell(row=r0 + 1 + i, column=c).value
            if v is not None:
                s = str(v)
                est = sum(2 if ord(ch) > 127 else 1 for ch in s)
                if est > max_len:
                    max_len = est
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 28)


def write_sheet(
    wb,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list],
    img_path: str | None = None,
    img_w: int = 960,
    img_h: int = 520,
    col_formats: dict[int, str] | None = None,
    wrap_cols: set[int] | None = None,
):
    """新增或覆蓋一個標準工作表（第 1 列標題、第 2 列快照日期與來源、第 4 列起表格、下方嵌圖）。"""
    from openpyxl.styles import Font

    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)

    span = max(len(headers), 4)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
    ws.cell(row=1, column=1, value=title).font = Font(size=14, bold=True, color="1F4E78")
    ws.row_dimensions[1].height = 26

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span)
    ws.cell(row=2, column=1, value=subtitle).font = Font(size=10, color="5A6B7C")
    ws.row_dimensions[2].height = 20

    r0 = 4
    _style_header_and_cells(ws, r0, headers, rows, col_formats=col_formats, wrap_cols=wrap_cols)

    if img_path and os.path.exists(img_path):
        from openpyxl.drawing.image import Image as XLImage
        img = XLImage(img_path)
        img.width, img.height = img_w, img_h
        ws.add_image(img, f"A{r0 + 2 + len(rows)}")

    return ws


def write_oi_sheet(wb, stock_dir: str):
    """2.4 「選擇權OI分布」：週選＋月選表格與兩張紅左 Put / 綠右 Call 雙向圖。"""
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Font

    title = "選擇權OI分布"
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)

    meta_path = os.path.join(stock_dir, "options_oi_meta.json")
    meta = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            pass

    w_csv = os.path.join(stock_dir, "options_oi_weekly.csv")
    m_csv = os.path.join(stock_dir, "options_oi_monthly.csv")
    w_png = os.path.join(stock_dir, "options_oi_weekly.png")
    m_png = os.path.join(stock_dir, "options_oi_monthly.png")

    w_df = pd.read_csv(w_csv, encoding="utf-8-sig") if os.path.exists(w_csv) else pd.DataFrame()
    m_df = pd.read_csv(m_csv, encoding="utf-8-sig") if os.path.exists(m_csv) else pd.DataFrame()

    date_fmt = meta.get("date_fmt", dt.date.today().strftime("%Y/%m/%d"))
    prev_fmt = meta.get("prev_date_fmt", "無前日快照")
    w_cm = meta.get("weekly_contract", "週選")
    m_cm = meta.get("monthly_contract", "月選")

    ws.merge_cells("A1:K1")
    ws.cell(1, 1, "臺指選擇權履約價未平倉（OI）分布 — 週選 & 月選").font = Font(size=14, bold=True, color="1F4E78")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:K2")
    ws.cell(
        2, 1,
        f"資料日期：{date_fmt}｜增減基準：{prev_fmt}｜週選：{w_cm}、月選：{m_cm}｜來源：期交所 OpenAPI (DailyMarketReportOpt)｜賣權紅、買權綠｜只呈現數據，不構成買賣建議"
    ).font = Font(size=10, color="5A6B7C")
    ws.row_dimensions[2].height = 20

    # 左側 A-E 放週選表格，右側 G-K 放月選表格，下方並排或依序貼兩張圖
    headers = ["履約價", "賣權未平倉", "賣權增減", "買權未平倉", "買權增減"]
    from openpyxl.styles import Alignment, Border, PatternFill, Side
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    put_fill = PatternFill("solid", fgColor="FCE4D6")
    call_fill = PatternFill("solid", fgColor="E2EFDA")
    thin = Side(style="thin", color="D9E1F2")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _write_side(df_part: pd.DataFrame, start_col: int, block_label: str):
        ws.merge_cells(start_row=4, start_column=start_col, end_row=4, end_column=start_col + 4)
        ws.cell(4, start_col, block_label).font = Font(size=12, bold=True, color="1F4E78")
        ws.row_dimensions[4].height = 22
        r_hdr = 5
        ws.row_dimensions[r_hdr].height = 22
        for idx_h, h in enumerate(headers):
            c = ws.cell(r_hdr, start_col + idx_h, h)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border

        if df_part.empty:
            return 0

        max_p = int(df_part["賣權未平倉"].max()) if not df_part.empty else 0
        max_c = int(df_part["買權未平倉"].max()) if not df_part.empty else 0

        for idx_r, (_, row) in enumerate(df_part.iterrows()):
            rr = r_hdr + 1 + idx_r
            vals = [row[h] for h in headers]
            for idx_c, v in enumerate(vals):
                val = None if (isinstance(v, float) and pd.isna(v)) else (int(v) if isinstance(v, float) and v.is_integer() else v)
                cell = ws.cell(rr, start_col + idx_c, val)
                cell.border = border
                cell.alignment = Alignment(horizontal="center" if idx_c == 0 else "right", vertical="center")
                if isinstance(val, (int, float)):
                    cell.number_format = "+#,##0;-#,##0;0" if idx_c in (2, 4) else "#,##0"
                if idx_c == 1 and val == max_p and max_p > 0:
                    cell.fill = put_fill
                    cell.font = Font(bold=True, color="9C0006")
                elif idx_c == 3 and val == max_c and max_c > 0:
                    cell.fill = call_fill
                    cell.font = Font(bold=True, color="006100")

        for idx_c in range(5):
            ws.column_dimensions[get_column_letter(start_col + idx_c)].width = 14
        return len(df_part)

    w_len = _write_side(w_df, 1, f"【週選 {w_cm}】各履約價未平倉明細")
    ws.column_dimensions["F"].width = 4
    m_len = _write_side(m_df, 7, f"【月選 {m_cm}】各履約價未平倉明細")

    img_row = 7 + max(w_len, m_len, 1)
    if os.path.exists(w_png):
        img1 = XLImage(w_png)
        img1.width, img1.height = 880, 560
        ws.add_image(img1, f"A{img_row}")
    if os.path.exists(m_png):
        img2 = XLImage(m_png)
        img2.width, img2.height = 880, 560
        ws.add_image(img2, f"A{img_row + 31}")

    return ws


def write_topics_sheet(wb, stock_dir: str) -> str:
    """2.5 「市場話題」：僅寫入最新 topics_YYYY-MM-DD.md 通過二家媒體確認的話題。"""
    from openpyxl.styles import Alignment

    topic_date, rows = parse_latest_topics(stock_dir)
    subtitle = (
        f"話題日期：{topic_date or '無檔案'}｜來源：STOCK/量化投資與智能知識助手/topics_{topic_date}.md｜"
        f"規則：僅列二家以上不同媒體確認之話題（共 {len(rows)} 則），排除未確認候選｜只呈現話題與來源，不做投資建議"
    )
    headers = ["話題", "相關股票", "摘要", "媒體來源"]
    ws = write_sheet(wb, "市場話題", subtitle, headers, rows, img_path=None, wrap_cols={1, 2, 3, 4})
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 28
    ws.column_dimensions["C"].width = 58
    ws.column_dimensions["D"].width = 62

    for i, r in enumerate(rows):
        rr = 5 + i
        src_lines = len(str(r[3]).splitlines()) if r[3] else 1
        sum_lines = max(1, len(str(r[2])) // 26 + 1)
        ws.row_dimensions[rr].height = min(220, max(48, max(src_lines, sum_lines) * 18))
        for c in range(1, 5):
            ws.cell(rr, c).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    return f"市場話題：{topic_date}，寫入 {len(rows)} 則通過二家媒體確認話題"


def write_red_green_bollinger_sheet(wb) -> str:
    """2.6 「紅綠選股布林分析」：🔴合買 與 🟢合賣 日線 SMA20 / 布林上下軌 / %B，依 %B 由高到低排序。"""
    from openpyxl.styles import PatternFill

    targets = extract_red_green_stocks(wb)
    rows, msg = compute_red_green_bollinger(targets)
    today_fmt = dt.date.today().strftime("%Y-%m-%d")
    headers = [
        "股票名稱", "代號", "訊號", "收盤價", "月線 SMA20",
        "布林上軌", "布林下軌", "%B", "位置", "在月線之上",
    ]
    col_formats = {
        4: "#,##0.00",
        5: "#,##0.00",
        6: "#,##0.00",
        7: "#,##0.00",
        8: "0.00%",
    }
    ws = write_sheet(
        wb,
        "紅綠選股布林分析",
        f"快照日期：{today_fmt}｜對象：總覽看板 🔴合買 與 🟢合賣 個股（共 {len(rows)} 檔）｜資料來源：yfinance 近 3 個月日線｜依 %B 由高到低排序（K 線圖已同步疊加布林三軌）｜只呈現數據，不構成買賣建議",
        headers,
        rows,
        img_path=None,
        col_formats=col_formats,
    )

    red_fill = PatternFill("solid", fgColor="FFC7CE")
    green_fill = PatternFill("solid", fgColor="C6EFCE")
    for i, r in enumerate(rows):
        rr = 5 + i
        sig = str(r[2] or "")
        fill = red_fill if "🔴合買" in sig else (green_fill if "🟢合賣" in sig else None)
        if fill:
            for c in range(1, len(headers) + 1):
                ws.cell(rr, c).fill = fill

    return f"紅綠選股布林分析：{msg}"


def inject_briefing_banner_to_overview(wb, date_compact: str, daily_url: str, archive_url: str) -> None:
    """在「總覽看板」第 1 列插入（或更新）醒目可點擊的「一頁式互動戰情日報網頁版」超連結橫幅，並同步平移 K 線圖錨點與列高。"""
    if "總覽看板" not in wb.sheetnames:
        return
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    ws = wb["總覽看板"]
    d_pretty = f"{date_compact[:4]}/{date_compact[4:6]}/{date_compact[6:]}"
    already_has_banner = "互動戰情日報" in str(ws.cell(1, 1).value or "")

    if not already_has_banner:
        old_max_row = ws.max_row
        # 備份原本各列高度，insert_rows 後精準還原（確保每檔股票 K 線圖列高 65 不走位）
        old_heights = {r: ws.row_dimensions[r].height for r in range(1, old_max_row + 1) if ws.row_dimensions[r].height is not None}

        ws.insert_rows(1, amount=1)

        # 同步平移所有內嵌 K 線圖片的 TwoCellAnchor / OneCellAnchor 列號
        for im in getattr(ws, "_images", []):
            try:
                if hasattr(im.anchor, "_from") and im.anchor._from is not None:
                    im.anchor._from.row += 1
                if hasattr(im.anchor, "to") and im.anchor.to is not None:
                    im.anchor.to.row += 1
            except Exception:
                pass

        for r in range(old_max_row, 0, -1):
            if r in old_heights:
                ws.row_dimensions[r + 1].height = old_heights[r]

    # 確保合併儲存格乾淨無重複衝突
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row == 1 and rng.max_row == 1:
            ws.unmerge_cells(str(rng))

    ws.row_dimensions[1].height = 34
    ws.merge_cells("A1:M1")
    ws.merge_cells("N1:S1")

    navy_fill = PatternFill("solid", fgColor="142841")
    blue_fill = PatternFill("solid", fgColor="1F4E78")
    gold_side = Side(style="medium", color="F59E0B")
    banner_border = Border(top=gold_side, bottom=gold_side, left=gold_side, right=gold_side)

    c_main = ws.cell(1, 1, f"🌐 點此開啟【{d_pretty} 每日互動戰情日報網頁版】（籌碼 × 總經 × 選擇權 × 市場觀點｜電腦/手機皆可直接閱讀） ↗")
    c_main.hyperlink = daily_url
    c_main.font = Font(name="Microsoft JhengHei", size=12, bold=True, color="FDE68A", underline="single")
    c_main.alignment = Alignment(horizontal="left", vertical="center", indent=1)

    c_arch = ws.cell(1, 14, "📅 開啟歷日日報總覽 / 最新版 ↗")
    c_arch.hyperlink = archive_url
    c_arch.font = Font(name="Microsoft JhengHei", size=11, bold=True, color="FFFFFF", underline="single")
    c_arch.alignment = Alignment(horizontal="center", vertical="center")

    for col in range(1, 14):
        cell = ws.cell(1, col)
        cell.fill = navy_fill
        cell.border = banner_border
    for col in range(14, 20):
        cell = ws.cell(1, col)
        cell.fill = blue_fill
        cell.border = banner_border


def sync_copy(excel_path: str) -> list[str]:
    """複製一份到工作目錄與雲端硬碟同步資料夾（跟 radar_v3.py 相同邏輯）。"""
    user_home = os.path.expanduser("~")
    fname = os.path.basename(excel_path)
    if os.name == "nt":
        dirs = [
            os.path.join(user_home, "OneDrive", "桌面", "youanalysis_notes"),
            os.path.join(user_home, "OneDrive", "桌面", "youanalysis_notes", "每日籌碼"),
            r"G:\我的雲端硬碟\每日籌碼雷達報表",
            os.path.join(user_home, "Downloads", "每日籌碼雷達報表"),
        ]
    else:
        dirs = [os.path.join(user_home, "Downloads", "每日籌碼雷達報表")]

    copied = []
    src_abs = os.path.abspath(excel_path)
    for d in dirs:
        try:
            if os.path.exists(os.path.dirname(d)) or os.path.exists(d):
                os.makedirs(d, exist_ok=True)
                dest = os.path.join(d, fname)
                if os.path.abspath(dest) == src_abs:
                    continue
                shutil.copy2(excel_path, dest)
                copied.append(dest)
        except Exception as exc:
            log(f"  [提醒] 同步複製至 {d} 失敗（若被佔用可忽略）：{exc}")
    return copied


def main() -> int:
    ap = argparse.ArgumentParser(description="總經儀表板＋期交所OI＋市場話題＋紅綠布林 整合進籌碼雷達 Excel")
    ap.add_argument("--stock-dir", default=BASE, help="STOCK 專案資料夾（內有 macro_*.py 與 CSV）")
    ap.add_argument("--excel", default=None, help="雷達 Excel 路徑，未指定時自動找當天的檔")
    ap.add_argument("--date", default=dt.date.today().strftime("%Y%m%d"), help="雷達檔日期 YYYYMMDD，預設今天")
    ap.add_argument("--skip-taifex", action="store_true", help="跳過期交所 P/C 與 OI 抓取")
    ap.add_argument("--no-git", action="store_true", help="跳過 git pull 與 git push")
    args = ap.parse_args()

    import openpyxl

    stock_dir = os.path.abspath(args.stock_dir)
    repo_root = os.path.dirname(stock_dir)
    log(f"=== 開始總經整合流程（{args.date}）｜STOCK 資料夾：{stock_dir} ===")

    # 步驟 0：git pull
    if not args.no_git and os.path.exists(os.path.join(repo_root, ".git")):
        ok_pull, out_pull = run_git(["pull", "origin", "main"], repo_root)
        log(f"Git pull：{'成功' if ok_pull else '失敗（沿用本地檔案）'} — {out_pull.splitlines()[-1] if out_pull else ''}")

    # 步驟 0.5：讀取 Google Drive topics_latest.md（SPEC-drive-topics-latest.md，失敗沿用舊版不中斷）
    _, drive_topics_msg = sync_drive_topics_latest(stock_dir)
    log(drive_topics_msg)

    # 步驟 1：TAIFEX P/C
    if args.skip_taifex:
        log("TAIFEX P/C：跳過（--skip-taifex）")
    else:
        log("TAIFEX P/C：" + fetch_taifex_pc(stock_dir))

    # 步驟 2：總經三支程式
    ok1 = run_step("國際盤勢/VIX/匯率", "macro_dashboard.py", stock_dir)
    ok2 = run_step("台股布林圖", "macro_chart.py", stock_dir)
    ok3 = run_step("選擇權 P/C 與 M2 圖", "options_m2_charts.py", stock_dir)

    # 步驟 3：TAIFEX 選擇權 OI 分布（週選＋月選快照、增減、雙向圖）
    if args.skip_taifex:
        ok4 = True
        log("TAIFEX OI 分布：跳過（--skip-taifex）")
    else:
        ok4 = run_step("選擇權 OI 履約價分布圖", "taifex_oi_chart.py", stock_dir)

    # 步驟 4：重組一頁式整合 HTML
    ok5 = run_step("重組一頁式總經 HTML", "build_macro_dashboard.py", stock_dir)

    if not (ok1 and ok2 and ok3 and ok4 and ok5):
        log("[提醒] 部分步驟有警告或失敗，對應資料沿用舊 CSV／舊圖，不編造任何數字")

    # 步驟 5：開啟當天雷達 Excel 並寫入 6 個新分頁
    excel_path = args.excel or find_radar_excel(args.date)
    if not excel_path or not os.path.exists(excel_path):
        log(f"找不到當天雷達 Excel（date={args.date}），請確認 radar_v3.py 已跑完，或用 --excel 指定檔案")
        _flush_log(stock_dir)
        return 1

    log(f"開啟雷達 Excel 進行整合：{excel_path}")
    snap = pd.read_csv(os.path.join(stock_dir, "macro_snapshot.csv"), encoding="utf-8-sig")
    pc = pd.read_csv(os.path.join(stock_dir, "options_pc.csv"), encoding="utf-8-sig")
    m2 = pd.read_csv(os.path.join(stock_dir, "m2_m1b.csv"), encoding="utf-8-sig")

    snap_date = str(snap["日期"].max())
    twii = snap[snap["名稱"].str.contains("台股加權")].iloc[0]
    vix = snap[snap["名稱"].str.contains("VIX")].iloc[0]

    wb = openpyxl.load_workbook(excel_path)

    # 2.1 總經儀表板
    write_sheet(
        wb,
        "總經儀表板",
        (
            f"快照日期 {snap_date}｜來源：yfinance（國際盤勢、VIX、匯率）｜"
            f"台股加權 {twii['收盤']:,.2f}（{twii['1日%']:+.2f}%）20日區間位置 {twii['區間位置%']:.1f}%｜"
            f"VIX {vix['收盤']:.2f}｜只呈現數據，不構成買賣建議"
        ),
        list(snap.columns),
        snap.values.tolist(),
        os.path.join(stock_dir, "twii_bollinger.png"),
        col_formats={4: "#,##0.00", 5: "+0.00;-0.00;0.00", 6: "+0.00;-0.00;0.00", 7: "+0.00;-0.00;0.00",
                     8: "#,##0.00", 9: "#,##0.00", 10: "0.0", 11: "#,##0.00", 12: "#,##0.00", 13: "#,##0.00", 14: "#,##0.00"},
    )

    # 2.2 選擇權PC（Excel 工作表名稱不允許含 '/' 字元）
    pc_diff_last = pc["未平倉P/C差_百分點"].iloc[-1]
    pc_diff_str = f"{pc_diff_last:+.2f}" if pd.notna(pc_diff_last) else "—"
    write_sheet(
        wb,
        "選擇權PC",
        (
            f"資料區間：{pc['日期'].iloc[0]} 至 {pc['日期'].iloc[-1]}（共 {len(pc)} 個交易日）｜"
            f"來源：期交所 TAIFEX 官方 P/C 表｜最新未平倉 P/C {pc['未平倉P/C%'].iloc[-1]:.2f}%（差 {pc_diff_str} 百分點）｜"
            f"只呈現數據，不構成買賣建議"
        ),
        list(pc.columns),
        pc.values.tolist(),
        os.path.join(stock_dir, "options_pc.png"),
        col_formats={2: "#,##0", 3: "#,##0", 4: "0.00", 5: "#,##0", 6: "#,##0", 7: "0.00", 8: "+0.00;-0.00;0.00", 9: "+0.00;-0.00;0.00"},
    )

    # 2.3 M1B-M2（若舊版曾建過「M2-M1B」分頁一併清除避免重複）
    if "M2-M1B" in wb.sheetnames:
        del wb["M2-M1B"]
    write_sheet(
        wb,
        "M1B-M2",
        (
            f"資料區間：{str(m2['月份'].iloc[0])[:7]} 至 {str(m2['月份'].iloc[-1])[:7]}｜"
            f"來源：中央銀行每月「金融情況」新聞稿（每月 23-27 日檢查更新）｜"
            f"最新 M1B {m2['M1B年增率%'].iloc[-1]:.2f}%、M2 {m2['M2年增率%'].iloc[-1]:.2f}%、M1B-M2 {m2['M1B-M2_百分點'].iloc[-1]:+.2f} 百分點"
        ),
        list(m2.columns),
        m2.values.tolist(),
        os.path.join(stock_dir, "m2_m1b.png"),
        col_formats={2: "0.00", 3: "0.00", 4: "+0.00;-0.00;0.00", 5: "+0.00;-0.00;0.00"},
    )

    # 2.4 選擇權OI分布
    write_oi_sheet(wb, stock_dir)

    # 2.5 市場話題
    log(write_topics_sheet(wb, stock_dir))

    # 2.6 紅綠選股布林分析
    log(write_red_green_bollinger_sheet(wb))

    # 2.7 在「總覽看板」第 1 列塞入一頁式互動戰情日報網頁版超連結（須於 wb.save 前執行，避免 openpyxl 重複存圖關閉串流）
    m_fn_date = re.search(r"(\d{8})", os.path.basename(excel_path))
    date_compact = m_fn_date.group(1) if m_fn_date else args.date
    pages_base = "https://midst0608a-hue.github.io/STOCK"
    daily_url = f"{pages_base}/daily/{date_compact}.html"
    archive_url = f"{pages_base}/archive.html"
    inject_briefing_banner_to_overview(wb, date_compact, daily_url, archive_url)

    # 原子存檔（先寫暫存檔再取代，防原檔被 Excel 佔用或寫入中斷損毀）
    tmp_path = excel_path + ".tmp.xlsx"
    try:
        wb.save(tmp_path)
        try:
            os.replace(tmp_path, excel_path)
            saved_path = excel_path
        except PermissionError:
            alt = excel_path.replace(".xlsx", "_最新.xlsx") if "_最新.xlsx" not in excel_path else excel_path.replace(".xlsx", "_整合.xlsx")
            os.replace(tmp_path, alt)
            saved_path = alt
            log(f"[提醒] 原檔被 Excel 開著佔用，改存為：{alt}")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    log(f"✅ 已完成寫入 6 個總經與整合分頁＋總覽看板網頁超連結：{saved_path}")

    # 步驟 5.4：追蹤 @jimmmmy_futures IG 影片（有新片才看、近 30 天滾動疊加、失敗不中斷）
    run_step("追蹤 @jimmmmy_futures IG 影片（近30天疊加）", "ig_video_monitor.py", stock_dir)

    # 步驟 5.5：由整合後的 Excel 產出「每日一頁式互動戰情日報 HTML」並發佈至 GitHub Pages (docs/)
    try:
        import build_daily_briefing as bdb

        html_str, b_meta = bdb.build_briefing_html(saved_path, stock_dir=stock_dir)
        pub = bdb.publish_briefing_to_docs(html_str, b_meta["date"], repo_root)

        # 同步存一份本機 HTML 到工作目錄與雲端硬碟（OneDrive / Google Drive）
        local_html = os.path.join(
            os.path.expanduser("~"), "OneDrive", "桌面", "youanalysis_notes",
            f"籌碼總經日報_{b_meta['date']}.html",
        )
        os.makedirs(os.path.dirname(local_html), exist_ok=True)
        with open(local_html, "w", encoding="utf-8") as hf:
            hf.write(html_str)
        sync_copy(local_html)
        log(f"🌐 已產出互動戰情日報並同步至 GitHub Pages 目錄：{pub['daily_url']}")
    except Exception as exc:
        log(f"⚠️ 產出一頁式戰情日報時發生異常（不影響原 Excel 資料）：{exc}")

    # 同步複製 Excel 至工作目錄、OneDrive 與 Google Drive
    copied = sync_copy(saved_path)
    for c in copied:
        log(f"  ☁️ 已同步複製至：{c}")

    log(
        f"摘要：快照 {snap_date}｜台股 {twii['收盤']:,.2f}（{twii['1日%']:+.2f}%）區間 {twii['區間位置%']:.1f}%｜"
        f"VIX {vix['收盤']:.2f}｜P/C 最新 {pc['日期'].iloc[-1]} 未平倉 {pc['未平倉P/C%'].iloc[-1]:.2f}%｜"
        f"M1B-M2 最新 {str(m2['月份'].iloc[-1])[:7]} {m2['M1B-M2_百分點'].iloc[-1]:+.2f}"
    )

    _flush_log(stock_dir)

    # 步驟 6：推上 GitHub STOCK main（同步總經圖檔 + GitHub Pages 每日戰情日報 docs/）
    if not args.no_git and os.path.exists(os.path.join(repo_root, ".git")):
        ok_add, _ = run_git(["add", "量化投資與智能知識助手/", "docs/"], repo_root)
        ok_diff, diff_out = run_git(["status", "--porcelain"], repo_root)
        if ok_add and diff_out.strip():
            commit_date = dt.date.today().strftime("%Y-%m-%d")
            ok_cm, cm_out = run_git(["commit", "-m", f"Daily macro & briefing update {commit_date}"], repo_root)
            if ok_cm:
                ok_push, push_out = run_git(["push", "origin", "main"], repo_root)
                log(f"GitHub 同步推送：{'✅ 成功' if ok_push else '⚠️ 失敗'} — {push_out.splitlines()[-1] if push_out else ''}")
            else:
                log(f"Git commit 略過或失敗：{cm_out}")
        else:
            log("GitHub 同步：無新變更需推送")

    return 0


def _flush_log(stock_dir: str) -> None:
    try:
        with open(os.path.join(stock_dir, "macro_excel_log.txt"), "a", encoding="utf-8") as f:
            f.write(f"=== {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} ===\n" + "\n".join(LOG_LINES) + "\n")
    except Exception:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
