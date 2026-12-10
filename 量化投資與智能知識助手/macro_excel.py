# -*- coding: utf-8 -*-
"""
總經儀表板整合進籌碼雷達 Excel — 本地每日更新用
====================================================
目的：把總經儀表板（國際盤勢、VIX、匯率、布林圖、選擇權 P/C、M2-M1B）
寫進當天的籌碼雷達 Excel（radar_v3.py 產出的 籌碼雷達YYYYMMDD.xlsx），
讓它跟雷達一起每天更新。

執行時機：每天 21:35 雷達跑完之後再跑（例如工作排程器加第二個動作 21:45，
或用 .bat 先跑 radar_v3.py 再跑本程式）。不要跟雷達同時跑，
Excel 檔被佔用時會存檔失敗。

流程：
  1. 抓期交所 TAIFEX 最新 P/C 列，補進 options_pc.csv（本地網路抓得到；
     雲端 VM 直接 POST 會逾時，所以這步只能在本地做；抓不到就沿用舊 CSV，
     不要編數字）
  2. 跑 macro_dashboard.py（yfinance）、macro_chart.py（布林圖）、
     options_m2_charts.py（選擇權與 M2 圖，現在是讀 CSV，不用改程式）
  3. 打開當天雷達 Excel，新增／覆蓋三個工作表：
     「總經儀表板」「選擇權P/C」「M2-M1B」，並嵌入三張圖
  4. 存檔（原檔被 Excel 開著佔用時，自動改存 籌碼雷達YYYYMMDD_最新.xlsx），
     再複製一份到 OneDrive / Google Drive 同步資料夾（跟 radar_v3.py 相同邏輯）

用法（Windows，檔案放在 STOCK 專案的 量化投資與智能知識助手/ 資料夾內）：
    python macro_excel.py
    python macro_excel.py --excel "C:\\Temp\\籌碼雷達報表\\籌碼雷達20261210.xlsx"
    python macro_excel.py --stock-dir "D:\\STOCK\\量化投資與智能知識助手"

需要套件：pandas、yfinance、matplotlib、openpyxl、requests
（openpyxl 若無：pip install openpyxl）
只呈現數據與位置，不做買賣建議。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))

try:
    import pandas as pd
except ImportError:
    pd = None

TAIFEX_PC_DOWN = "https://www.taifex.com.tw/cht/3/pcRatioDown"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

LOG_LINES: list[str] = []


def log(msg: str) -> None:
    line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    LOG_LINES.append(line)
    print(line, flush=True)


# ---------------------------------------------------------------------------
# 1. TAIFEX P/C：抓最新列補進 options_pc.csv
# ---------------------------------------------------------------------------
def fetch_taifex_pc(stock_dir: str) -> str:
    """回傳狀態字串。抓不到時回傳失敗原因，呼叫端沿用舊 CSV。"""
    try:
        import requests
    except ImportError:
        return "失敗：未安裝 requests"
    csv_path = os.path.join(stock_dir, "options_pc.csv")
    last_date = None
    if os.path.exists(csv_path):
        try:
            old = pd.read_csv(csv_path, encoding="utf-8-sig")
            last_date = str(old["日期"].iloc[-1])
        except Exception:
            pass
    today = dt.date.today()
    start = today - dt.timedelta(days=7)
    if last_date:
        m = re.match(r"(\d{4})/(\d{2})/(\d{2})", last_date)
        if m:
            last_d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            start = max(start, last_d + dt.timedelta(days=1))
    if start > today:
        return f"無新交易日（CSV 已到 {last_date}）"
    data = {"queryStartDate": start.strftime("%Y/%m/%d"),
            "queryEndDate": today.strftime("%Y/%m/%d")}
    try:
        resp = requests.post(TAIFEX_PC_DOWN, data=data, headers=HEADERS, timeout=25)
        resp.raise_for_status()
    except Exception as exc:
        return f"失敗：期交所下載端點連不上（{exc}），沿用舊 CSV"
    text = None
    for enc in ("utf-8", "cp950", "big5"):
        try:
            text = resp.content.decode(enc)
            break
        except Exception:
            continue
    if not text:
        return "失敗：回應無法解碼，沿用舊 CSV"
    # 逐列找日期開頭的資料列：日期,賣權成交量,買權成交量,成交量P/C%,賣權未平倉,買權未平倉,未平倉P/C%
    import csv as csv_mod
    import io
    new_rows = []
    for row in csv_mod.reader(io.StringIO(text)):
        if not row or not re.match(r"\d{4}/\d{2}/\d{2}", (row[0] or "").strip()):
            continue
        try:
            vals = [float(str(c).replace(",", "").replace("%", "").strip()) for c in row[1:7]]
        except Exception:
            continue
        new_rows.append((row[0].strip(), int(vals[0]), int(vals[1]), vals[2],
                         int(vals[3]), int(vals[4]), vals[5]))
    if not new_rows:
        return "失敗：下載內容解析不到資料列，沿用舊 CSV"
    cols = ["日期", "賣權成交量", "買權成交量", "成交量P/C%", "賣權未平倉", "買權未平倉", "未平倉P/C%"]
    if os.path.exists(csv_path):
        old = pd.read_csv(csv_path, encoding="utf-8-sig")
        old = old[cols]
    else:
        old = pd.DataFrame(columns=cols)
    new_df = pd.DataFrame(new_rows, columns=cols)
    merged = pd.concat([old, new_df], ignore_index=True)
    merged = merged.drop_duplicates(subset=["日期"], keep="last")
    merged["日期"] = pd.to_datetime(merged["日期"])
    merged = merged.sort_values("日期")
    merged["日期"] = merged["日期"].dt.strftime("%Y/%m/%d")
    merged.to_csv(csv_path, index=False, encoding="utf-8-sig")
    added = [r[0] for r in new_rows if r[0] not in set(old["日期"].astype(str))]
    if added:
        return f"成功：補進 {len(added)} 列（{added[0]} 至 {added[-1]}），最新 {merged.iloc[-1]['日期']} 未平倉 P/C {merged.iloc[-1]['未平倉P/C%']}%"
    return f"無新列（最新仍為 {merged.iloc[-1]['日期']}）"


# ---------------------------------------------------------------------------
# 2. 跑總經三支程式
# ---------------------------------------------------------------------------
def run_step(name: str, script: str, stock_dir: str) -> bool:
    path = os.path.join(stock_dir, script)
    log(f"執行 {script} ...")
    try:
        r = subprocess.run([sys.executable, path], cwd=stock_dir,
                           capture_output=True, text=True, timeout=300)
        tail = (r.stdout or "").strip().splitlines()[-2:]
        for ln in tail:
            log(f"  {ln}")
        if r.returncode != 0:
            log(f"  [警告] {script} 退出碼 {r.returncode}：{(r.stderr or '')[-300:]}")
            return False
        return True
    except Exception as exc:
        log(f"  [警告] {script} 執行失敗：{exc}")
        return False


# ---------------------------------------------------------------------------
# 3. 寫進雷達 Excel
# ---------------------------------------------------------------------------
def find_radar_excel(date_str: str) -> str | None:
    fname = f"籌碼雷達{date_str}.xlsx"
    candidates = []
    if os.name == "nt":
        candidates += [
            os.path.join(r"C:\Temp\籌碼雷達報表", fname),
            os.path.join(os.path.expanduser("~"), "Downloads", "籌碼雷達報表", fname),
            os.path.join(os.path.expanduser("~"), "OneDrive", "桌面", "youanalysis_notes", fname),
        ]
    else:
        candidates += [
            os.path.join(os.path.expanduser("~"), "Downloads", "籌碼雷達報表", fname),
            os.path.join(BASE, fname),
        ]
    for p in candidates:
        if os.path.exists(p):
            return p
    log(f"找不到當天雷達 Excel（找過：{'; '.join(candidates)}）")
    return None


def write_sheet(wb, title: str, subtitle: str, headers: list[str],
                rows: list[list], img_path: str | None, img_w: int = 950, img_h: int = 500):
    """新增或覆蓋一個工作表：標題＋表格＋圖片。"""
    from openpyxl.styles import Font, PatternFill, Alignment
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)
    title_font = Font(size=14, bold=True, color="1F4E78")
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(len(headers), 2))
    ws.cell(row=1, column=1, value=title).font = title_font
    ws.cell(row=2, column=1, value=subtitle).font = Font(size=10, color="5A6B7C")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(len(headers), 2))
    r0 = 4
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=r0, column=c, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for i, row in enumerate(rows):
        for c, v in enumerate(row, start=1):
            ws.cell(row=r0 + 1 + i, column=c, value=v)
    for c in range(1, len(headers) + 1):
        width = max((len(str(ws.cell(row=r, column=c).value or "")) for r in range(r0, r0 + 1 + len(rows))), default=10)
        ws.column_dimensions[ws.cell(row=r0, column=c).column_letter].width = min(max(width + 2, 12), 22)
    if img_path and os.path.exists(img_path):
        from openpyxl.drawing.image import Image as XLImage
        img = XLImage(img_path)
        img.width, img.height = img_w, img_h
        ws.add_image(img, f"A{r0 + 2 + len(rows)}")
    return ws


def sync_copy(excel_path: str) -> list[str]:
    """複製一份到雲端硬碟同步資料夾（跟 radar_v3.py 相同邏輯）。"""
    import shutil
    user_home = os.path.expanduser("~")
    fname = os.path.basename(excel_path)
    dirs = []
    if os.name == "nt":
        dirs = [
            os.path.join(user_home, "OneDrive", "桌面", "youanalysis_notes", "每日籌碼"),
            r"G:\我的雲端硬碟\每日籌碼雷達報表",
            os.path.join(user_home, "Downloads", "每日籌碼雷達報表"),
        ]
    else:
        dirs = [os.path.join(user_home, "Downloads", "每日籌碼雷達報表")]
    copied = []
    for d in dirs:
        try:
            if os.path.exists(os.path.dirname(d)) or os.path.exists(d):
                os.makedirs(d, exist_ok=True)
                dest = os.path.join(d, fname)
                shutil.copy2(excel_path, dest)
                copied.append(dest)
        except Exception:
            pass
    return copied


def main() -> int:
    ap = argparse.ArgumentParser(description="把總經儀表板寫進當天籌碼雷達 Excel")
    ap.add_argument("--stock-dir", default=BASE, help="STOCK 專案資料夾（內有 macro_*.py 與 CSV）")
    ap.add_argument("--excel", default=None, help="雷達 Excel 路徑，未指定時自動找當天的檔")
    ap.add_argument("--date", default=dt.date.today().strftime("%Y%m%d"), help="雷達檔日期 YYYYMMDD，預設今天")
    ap.add_argument("--skip-taifex", action="store_true", help="跳過期交所抓取")
    args = ap.parse_args()

    if pd is None:
        print("缺少 pandas，請先 pip install pandas")
        return 1
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        print("缺少 openpyxl，請先 pip install openpyxl")
        return 1

    stock_dir = args.stock_dir
    log(f"總經整合進 Excel — {args.date}，STOCK 資料夾：{stock_dir}")

    # 步驟 1：TAIFEX
    if args.skip_taifex:
        log("TAIFEX P/C：跳過（--skip-taifex）")
    else:
        log("TAIFEX P/C：" + fetch_taifex_pc(stock_dir))

    # 步驟 2：總經三支程式
    ok1 = run_step("國際盤勢/VIX/匯率", "macro_dashboard.py", stock_dir)
    ok2 = run_step("布林圖", "macro_chart.py", stock_dir)
    ok3 = run_step("選擇權與 M2 圖", "options_m2_charts.py", stock_dir)
    if not (ok1 and ok2 and ok3):
        log("[提醒] 有步驟失敗，下方表格將沿用舊 CSV / 舊圖，不編造數字")

    # 步驟 3：找雷達 Excel
    excel_path = args.excel or find_radar_excel(args.date)
    if not excel_path or not os.path.exists(excel_path):
        log("找不到雷達 Excel，無法寫入總經分頁（請確認雷達已跑完，或用 --excel 指定路徑）")
        return 1
    log(f"寫入：{excel_path}")

    import openpyxl
    snap = pd.read_csv(os.path.join(stock_dir, "macro_snapshot.csv"), encoding="utf-8-sig")
    pc = pd.read_csv(os.path.join(stock_dir, "options_pc.csv"), encoding="utf-8-sig")
    m2 = pd.read_csv(os.path.join(stock_dir, "m2_m1b.csv"), encoding="utf-8-sig")
    snap_date = str(snap["日期"].max())
    twii = snap[snap["名稱"].str.contains("台股加權")].iloc[0]
    vix = snap[snap["名稱"].str.contains("VIX")].iloc[0]

    wb = openpyxl.load_workbook(excel_path)
    write_sheet(
        wb, "總經儀表板",
        f"快照日期 {snap_date}｜來源：yfinance（國際盤勢、VIX、匯率）｜台股加權 {twii['收盤']:,.2f}（{twii['1日%']:+.2f}%）20日區間位置 {twii['區間位置%']:.1f}%｜VIX {vix['收盤']:.2f}｜只呈現數據，不構成買賣建議",
        list(snap.columns),
        snap.values.tolist(),
        os.path.join(stock_dir, "twii_bollinger.png"),
    )
    write_sheet(
        wb, "選擇權P/C",
        f"來源：期交所 TAIFEX 官方 P/C 表，{pc['日期'].iloc[0]} 至 {pc['日期'].iloc[-1]}，共 {len(pc)} 個交易日｜最新未平倉 P/C {pc['未平倉P/C%'].iloc[-1]:.2f}%（差 {pc['未平倉P/C差_百分點'].iloc[-1]:+.2f} 百分點）",
        list(pc.columns),
        pc.values.tolist(),
        os.path.join(stock_dir, "options_pc.png"),
    )
    write_sheet(
        wb, "M2-M1B",
        f"來源：中央銀行每月「金融情況」新聞稿，{str(m2['月份'].iloc[0])[:7]} 至 {str(m2['月份'].iloc[-1])[:7]}｜最新 M1B-M2 {m2['M1B-M2_百分點'].iloc[-1]:+.2f} 百分點",
        list(m2.columns),
        m2.values.tolist(),
        os.path.join(stock_dir, "m2_m1b.png"),
    )
    try:
        wb.save(excel_path)
        saved_path = excel_path
    except PermissionError:
        alt = excel_path.replace(".xlsx", "_最新.xlsx")
        wb.save(alt)
        saved_path = alt
        log(f"[提醒] 原檔被 Excel 開著佔用，改存為 {alt}")
    log(f"已寫入 3 個總經分頁：{saved_path}")
    copied = sync_copy(saved_path)
    for c in copied:
        log(f"已同步複製至：{c}")
    log(f"摘要：快照 {snap_date}｜台股 {twii['收盤']:,.2f}（{twii['1日%']:+.2f}%）區間 {twii['區間位置%']:.1f}%｜VIX {vix['收盤']:.2f}｜P/C 最新 {pc['日期'].iloc[-1]} 未平倉 {pc['未平倉P/C%'].iloc[-1]:.2f}%｜M2-M1B 最新 {str(m2['月份'].iloc[-1])[:7]} {m2['M1B-M2_百分點'].iloc[-1]:+.2f}")
    with open(os.path.join(stock_dir, "macro_excel_log.txt"), "a", encoding="utf-8") as f:
        f.write(f"=== {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} ===\n" + "\n".join(LOG_LINES) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
