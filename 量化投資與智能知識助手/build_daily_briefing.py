# -*- coding: utf-8 -*-
"""
籌碼 × 總經 × 市場觀點 — 每日一頁式互動戰情日報產生器
========================================================
直接讀取當日整合後的 `籌碼雷達YYYYMMDD.xlsx`（保留 Excel 作為完整資料庫），
將 16 個分頁重組為「4 大閱讀區塊」的單一 HTML 互動日報（所有圖片與 K 線以 Base64 內嵌，
電腦／手機瀏覽器直接開啟即可閱讀，無需外掛伺服器）。

4 大區塊設計（依決策閱讀動線由大到小）：
  區塊 1｜🌍 總經與大盤溫度計（6 張關鍵 KPI 卡 + 可切換圖表區：台股布林／選擇權OI／P/C／M1B-M2／國際盤勢表）
  區塊 2｜🎯 今日焦點籌碼與布林位置（紅綠選股＋籌碼張數＋布林 %B 視覺條＋K線圖合體表，另附主力與 00981A 異動）
  區塊 3｜🗣️ 市場觀點與新聞情報（自動偵測「籌碼×話題×達人」多方共振 + 確認新聞卡片 + 多位達人觀點切換區）
  區塊 4｜📚 延伸附錄（可摺疊：低本益比產業篩選、00981A 完整持股明細）

用法：
    python build_daily_briefing.py --excel "C:\\Temp\\籌碼雷達報表\\籌碼雷達20261215.xlsx"
    python build_daily_briefing.py --date 20261215

只呈現數據、位置與各來源原話，不做買賣建議。
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import openpyxl


def esc(val) -> str:
    return html.escape("" if val is None else str(val))


def fmt_num(val, decimals: int = 2, signed: bool = False) -> str:
    if val is None or val == "":
        return "—"
    try:
        f = float(val)
        if decimals == 0:
            return f"{int(round(f)):+,}" if signed else f"{int(round(f)):,}"
        return f"{f:+,.{decimals}f}" if signed else f"{f:,.{decimals}f}"
    except Exception:
        return str(val)


def img_to_data_uri(xl_img) -> str:
    raw = xl_img._data()
    fmt = (getattr(xl_img, "format", None) or "png").lower()
    if fmt == "jpg":
        fmt = "jpeg"
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/{fmt};base64,{b64}"


def extract_sheet_images_by_row(ws) -> dict[int, list[str]]:
    """回傳 {1-based row: [data_uri, ...]}，依錨點列號精準對應。"""
    out: dict[int, list[str]] = {}
    for im in getattr(ws, "_images", []):
        try:
            row_idx = im.anchor._from.row + 1
            out.setdefault(row_idx, []).append(img_to_data_uri(im))
        except Exception:
            pass
    return out


def find_header_row(ws, keyword: str = "股票名稱", max_scan: int = 6) -> int:
    """自動偵測欄位標題列（相容第 1 列插入網頁連結橫幅的情境）。"""
    for r in range(1, min(ws.max_row, max_scan) + 1):
        vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, min(ws.max_column, 25) + 1)]
        if keyword in vals:
            return r
    return 1


def read_table(ws, header_row: int = 1) -> tuple[list[str], list[dict]]:
    headers = [str(ws.cell(header_row, c).value or "").strip() for c in range(1, ws.max_column + 1)]
    rows = []
    for r in range(header_row + 1, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, len(headers) + 1)]
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        rec = {headers[i]: vals[i] for i in range(len(headers)) if headers[i]}
        rec["_row"] = r
        rows.append(rec)
    return headers, rows


def parse_margin_banner(banner_text: str) -> dict:
    """解析 00981A 分頁第 2 列的大盤信用交易資訊。"""
    text = str(banner_text or "")
    res = {"raw": text, "date": "", "margin_bal": "", "margin_chg": "", "short_bal": "", "short_chg": ""}
    m_d = re.search(r"\((\d{4}/\d{2}/\d{2})\)", text)
    if m_d:
        res["date"] = m_d.group(1)
    m_mb = re.search(r"大盤融資餘額：([\d,\.]+)\s*億元\s*\(([^)]+)\)", text)
    if m_mb:
        res["margin_bal"] = m_mb.group(1) + " 億"
        res["margin_chg"] = m_mb.group(2).strip()
    m_sb = re.search(r"融券餘額：([\d,]+)\s*張\s*\(([^)]+)\)", text)
    if m_sb:
        res["short_bal"] = m_sb.group(1) + " 張"
        res["short_chg"] = m_sb.group(2).strip()
    return res


def extract_code_and_name(stock_label: str) -> tuple[str, str]:
    s = str(stock_label or "").strip()
    m = re.match(r"^(\d{4,6})(.*)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    m2 = re.search(r"(\d{4,6})", s)
    return (m2.group(1) if m2 else ""), s


def build_briefing_html(excel_path: str, stock_dir: str | None = None) -> tuple[str, dict]:
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    m_fn = re.search(r"(\d{8})", os.path.basename(excel_path))
    date_compact = m_fn.group(1) if m_fn else dt.date.today().strftime("%Y%m%d")
    date_pretty = f"{date_compact[:4]}/{date_compact[4:6]}/{date_compact[6:]}"

    # ------------------------------------------------------------------
    # 1. 讀取總經儀表板、選擇權 PC、M1B-M2、選擇權 OI
    # ------------------------------------------------------------------
    macro_rows = []
    macro_subtitle = ""
    twii_chart_uri = ""
    if "總經儀表板" in wb.sheetnames:
        ws_m = wb["總經儀表板"]
        macro_subtitle = str(ws_m.cell(2, 1).value or "")
        _, macro_rows = read_table(ws_m, header_row=4)
        imgs_m = extract_sheet_images_by_row(ws_m)
        for lst in imgs_m.values():
            if lst:
                twii_chart_uri = lst[0]
                break

    def find_macro(keyword: str) -> dict:
        for r in macro_rows:
            if keyword in str(r.get("名稱", "")):
                return r
        return {}

    twii = find_macro("台股加權")
    sp500 = find_macro("S&P 500")
    sox = find_macro("費城半導體")
    vix = find_macro("VIX")
    usdtwd = find_macro("美元兌台幣")
    dxy = find_macro("美元指數")
    jpy = find_macro("美元兌日圓")

    pc_rows = []
    pc_chart_uri = ""
    pc_sheet_name = "選擇權PC" if "選擇權PC" in wb.sheetnames else ("選擇權P/C" if "選擇權P/C" in wb.sheetnames else None)
    if pc_sheet_name:
        ws_pc = wb[pc_sheet_name]
        _, pc_rows = read_table(ws_pc, header_row=4)
        for lst in extract_sheet_images_by_row(ws_pc).values():
            if lst:
                pc_chart_uri = lst[0]
                break
    pc_last = pc_rows[-1] if pc_rows else {}

    m2_rows = []
    m2_chart_uri = ""
    m2_sheet_name = "M1B-M2" if "M1B-M2" in wb.sheetnames else ("M2-M1B" if "M2-M1B" in wb.sheetnames else None)
    if m2_sheet_name:
        ws_m2 = wb[m2_sheet_name]
        _, m2_rows = read_table(ws_m2, header_row=4)
        for lst in extract_sheet_images_by_row(ws_m2).values():
            if lst:
                m2_chart_uri = lst[0]
                break
    m2_last = m2_rows[-1] if m2_rows else {}

    oi_subtitle = ""
    oi_weekly_uri = ""
    oi_monthly_uri = ""
    oi_summary = {
        "weekly": "", "monthly": "",
        "w_eff_p": None, "w_eff_c": None,
        "m_eff_p": None, "m_eff_c": None,
        "w_all_p": None,
    }
    try:
        spot_twii = float(twii.get("收盤")) if twii.get("收盤") is not None else 0.0
    except Exception:
        spot_twii = 0.0

    if "選擇權OI分布" in wb.sheetnames:
        ws_oi = wb["選擇權OI分布"]
        oi_subtitle = str(ws_oi.cell(2, 1).value or "")
        oi_imgs_sorted = sorted(extract_sheet_images_by_row(ws_oi).items(), key=lambda x: x[0])
        flat_oi = [u for _, lst in oi_imgs_sorted for u in lst]
        if len(flat_oi) >= 1:
            oi_weekly_uri = flat_oi[0]
        if len(flat_oi) >= 2:
            oi_monthly_uri = flat_oi[1]
        m_w = re.search(r"週選：([^\s｜、]+)", oi_subtitle)
        m_mo = re.search(r"月選：([^\s｜、]+)", oi_subtitle)
        if m_w:
            oi_summary["weekly"] = m_w.group(1)
        if m_mo:
            oi_summary["monthly"] = m_mo.group(1)

        def _pick_effective_sr(rows_sp: list[tuple[float, int, int]], band_pct: float):
            if not rows_sp:
                return None, None, None
            all_p = max(rows_sp, key=lambda x: x[1])
            all_c = max(rows_sp, key=lambda x: x[2])
            eff_p = (all_p[1], int(all_p[0]) if float(all_p[0]).is_integer() else all_p[0])
            eff_c = (all_c[2], int(all_c[0]) if float(all_c[0]).is_integer() else all_c[0])
            if spot_twii > 0:
                lo_b, hi_b = spot_twii * (1.0 - band_pct), spot_twii * (1.0 + band_pct)
                p_cands = [x for x in rows_sp if lo_b <= x[0] <= spot_twii and x[1] > 0]
                if not p_cands:
                    p_cands = [x for x in rows_sp if x[0] <= spot_twii and x[1] > 0]
                if p_cands:
                    bp = max(p_cands, key=lambda x: x[1])
                    eff_p = (bp[1], int(bp[0]) if float(bp[0]).is_integer() else bp[0])
                c_cands = [x for x in rows_sp if spot_twii <= x[0] <= hi_b and x[2] > 0]
                if not c_cands:
                    c_cands = [x for x in rows_sp if x[0] >= spot_twii and x[2] > 0]
                if c_cands:
                    bc = max(c_cands, key=lambda x: x[2])
                    eff_c = (bc[2], int(bc[0]) if float(bc[0]).is_integer() else bc[0])
            all_p_out = (all_p[1], int(all_p[0]) if float(all_p[0]).is_integer() else all_p[0])
            return eff_p, eff_c, all_p_out

        w_list, m_list = [], []
        for r in range(6, ws_oi.max_row + 1):
            sp_w, wp, wc = ws_oi.cell(r, 1).value, ws_oi.cell(r, 2).value, ws_oi.cell(r, 4).value
            if isinstance(sp_w, (int, float)):
                w_list.append((float(sp_w), int(wp or 0), int(wc or 0)))
            sp_m, mp, mc = ws_oi.cell(r, 7).value, ws_oi.cell(r, 8).value, ws_oi.cell(r, 10).value
            if isinstance(sp_m, (int, float)):
                m_list.append((float(sp_m), int(mp or 0), int(mc or 0)))

        w_ep, w_ec, w_ap = _pick_effective_sr(w_list, 0.08)
        m_ep, m_ec, _ = _pick_effective_sr(m_list, 0.15)
        oi_summary["w_eff_p"] = w_ep
        oi_summary["w_eff_c"] = w_ec
        oi_summary["w_all_p"] = w_ap
        oi_summary["m_eff_p"] = m_ep
        oi_summary["m_eff_c"] = m_ec

    # ------------------------------------------------------------------
    # 2. 讀取籌碼總覽、1天明細、紅綠布林、00981A、低本益比
    # ------------------------------------------------------------------
    overview_rows = []
    kline_by_stock: dict[str, str] = {}
    if "總覽看板" in wb.sheetnames:
        ws0 = wb["總覽看板"]
        ov_hdr_row = find_header_row(ws0, "股票名稱")
        _, overview_rows = read_table(ws0, header_row=ov_hdr_row)
        imgs0 = extract_sheet_images_by_row(ws0)
        for rec in overview_rows:
            r_idx = rec["_row"]
            if r_idx in imgs0 and imgs0[r_idx]:
                kline_by_stock[str(rec.get("股票名稱", "")).strip()] = imgs0[r_idx][0]

    day1_by_stock: dict[str, dict] = {}
    day1_rows = []
    if "1天明細" in wb.sheetnames:
        ws1 = wb["1天明細"]
        _, day1_rows = read_table(ws1, header_row=1)
        for rec in day1_rows:
            day1_by_stock[str(rec.get("股票名稱", "")).strip()] = rec

    overview_by_stock = {str(r.get("股票名稱", "")).strip(): r for r in overview_rows}

    rg_rows = []
    if "紅綠選股布林分析" in wb.sheetnames:
        ws_rg = wb["紅綠選股布林分析"]
        _, rg_rows = read_table(ws_rg, header_row=4)

    margin_info = {}
    etf_headers = []
    etf_rows = []
    if "00981A持股增減" in wb.sheetnames:
        ws_etf = wb["00981A持股增減"]
        margin_info = parse_margin_banner(ws_etf.cell(2, 1).value)
        etf_headers, etf_rows = read_table(ws_etf, header_row=3)

    low_pe_rows = []
    if "低本益比(PE<=10)產業特搜" in wb.sheetnames:
        _, low_pe_rows = read_table(wb["低本益比(PE<=10)產業特搜"], header_row=1)

    # ------------------------------------------------------------------
    # 3. 讀取市場話題、Threads 達人觀點、IG 限時動態
    # ------------------------------------------------------------------
    topics_subtitle = ""
    topics_rows = []
    if "市場話題" in wb.sheetnames:
        ws_tp = wb["市場話題"]
        topics_subtitle = str(ws_tp.cell(2, 1).value or "")
        _, topics_rows = read_table(ws_tp, header_row=4)

    threads_rows = []
    if "UncleBrentThreads" in wb.sheetnames:
        _, threads_rows = read_table(wb["UncleBrentThreads"], header_row=3)

    ig_stories = []
    if "IG限時動態" in wb.sheetnames:
        ws_ig = wb["IG限時動態"]
        imgs_ig = extract_sheet_images_by_row(ws_ig)
        for r_idx, uris in sorted(imgs_ig.items()):
            lbl = str(ws_ig.cell(r_idx, 1).value or f"第{len(ig_stories)+1}則").replace("\n", " ")
            for u in uris:
                ig_stories.append({"label": lbl, "uri": u})

    # 讀取 @jimmmmy_futures 近 30 天滾動疊加影片重點
    jimmy_videos: list[dict] = []
    jimmy_retention_days = 30
    briefing_date_obj = dt.date(int(date_compact[:4]), int(date_compact[4:6]), int(date_compact[6:]))
    cand_json_paths = []
    if stock_dir:
        cand_json_paths.append(os.path.join(stock_dir, "jimmmmy_futures_summaries.json"))
    cand_json_paths.extend([
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "jimmmmy_futures_summaries.json"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "STOCK", "量化投資與智能知識助手", "jimmmmy_futures_summaries.json"),
    ])
    for jp in cand_json_paths:
        if os.path.exists(jp):
            try:
                jdata = json.load(open(jp, "r", encoding="utf-8"))
                jimmy_retention_days = int(jdata.get("retention_days") or 30)
                for it in jdata.get("items") or []:
                    pd_str = str(it.get("published_date") or it.get("added_date") or "")
                    m_d = re.match(r"(\d{4})-(\d{2})-(\d{2})", pd_str)
                    if m_d:
                        d_obj = dt.date(int(m_d.group(1)), int(m_d.group(2)), int(m_d.group(3)))
                        age_days = (briefing_date_obj - d_obj).days
                        if age_days > jimmy_retention_days:
                            continue
                        it = dict(it)
                        it["_age_days"] = max(age_days, 0)
                        it["_expire_date"] = (d_obj + dt.timedelta(days=jimmy_retention_days)).strftime("%m/%d")
                    else:
                        it = dict(it)
                        it["_age_days"] = 0
                        it["_expire_date"] = ""
                    jimmy_videos.append(it)
                jimmy_videos.sort(key=lambda x: str(x.get("published_at") or x.get("published_date") or ""), reverse=True)
            except Exception:
                pass
            break

    # ------------------------------------------------------------------
    # 4. 自動計算「籌碼 × 市場話題 × 達人觀點」多方共振！
    # ------------------------------------------------------------------
    # 蒐集今日籌碼焦點（🔴合買、🟢合賣、🟠互砍、00981A 異動、主力 Top5）
    signal_map: dict[str, dict] = {}
    for rec in overview_rows:
        sname = str(rec.get("股票名稱", "")).strip()
        sig = str(rec.get("即時訊號", "")).strip()
        code, pure_name = extract_code_and_name(sname)
        if not code:
            continue
        if any(k in sig for k in ("🔴合買", "🟢合賣", "🟠互砍")):
            signal_map[code] = {"code": code, "name": pure_name, "full": sname, "chip_sig": sig, "topics": [], "kols": []}

    # 加上 00981A 有持股增減的標的
    etf_changes = []
    for er in etf_rows:
        c = str(er.get("標的代號", "")).strip()
        n = str(er.get("標的名稱", "")).strip()
        chg = er.get("持股增減", 0)
        pct = er.get("持股增減(%)", 0)
        if c in ("CASH", "MARGIN", "RDI_NTD", "RECEIVABLES", ""):
            continue
        is_changed = (isinstance(chg, (int, float)) and chg != 0) or pct in ("新進", "剔除")
        if is_changed:
            etf_changes.append(er)

    # 比對市場話題與達人貼文（僅採計 紅/綠/橘 明確法人訊號，並用邊界正則避免「南亞」誤中「南亞科」）
    all_check_stocks: dict[str, dict] = dict(signal_map)
    for tp in topics_rows:
        rel = str(tp.get("相關股票", ""))
        for m in re.finditer(r"([\u4e00-\u9fffA-Za-z0-9\-\*]+)\s+(\d{4})", rel):
            nm, cd = m.group(1), m.group(2)
            if cd not in all_check_stocks:
                ov = next((r for r in overview_rows if str(r.get("股票名稱", "")).startswith(cd)), None)
                ov_sig = str(ov.get("即時訊號", "")) if ov else ""
                meaningful_sig = ov_sig if any(k in ov_sig for k in ("🔴合買", "🟢合賣", "🟠互砍")) else ""
                all_check_stocks[cd] = {
                    "code": cd,
                    "name": nm,
                    "full": ov.get("股票名稱") if ov else f"{cd}{nm}",
                    "chip_sig": meaningful_sig,
                    "topics": [],
                    "kols": [],
                }

    def _mentions_stock(text: str, code: str, name: str) -> bool:
        if code and re.search(rf"(?<!\d){re.escape(code)}(?!\d)", text):
            return True
        if name and len(name) >= 2:
            if re.search(rf"(?<![\u4e00-\u9fff]){re.escape(name)}(?![\u4e00-\u9fff])", text):
                return True
        return False

    for cd, info in all_check_stocks.items():
        nm = info["name"].replace("*", "")
        for idx_t, tp in enumerate(topics_rows, start=1):
            blob = f"{tp.get('話題', '')} {tp.get('相關股票', '')} {tp.get('摘要', '')}"
            if _mentions_stock(blob, cd, nm):
                info["topics"].append(f"話題 #{idx_t}：{str(tp.get('話題', ''))[:26]}")
        for tr in threads_rows:
            content = str(tr.get("貼文內容", ""))
            if _mentions_stock(content, cd, nm):
                info["kols"].append(f"@real.uncle.brent ({str(tr.get('發文時間', ''))[5:16]})")
        for jv in jimmy_videos:
            # 僅近 3 天內的新影片計入「今日共振」，避免舊片重複觸發
            if jv.get("_age_days", 99) <= 3:
                j_blob = " ".join([
                    str(jv.get("title", "")),
                    " ".join(jv.get("summary_bullets") or []),
                    " ".join(jv.get("mentioned_symbols") or []),
                ])
                if _mentions_stock(j_blob, cd, nm):
                    info["kols"].append(f"@jimmmmy_futures 影片 ({str(jv.get('published_date', ''))[5:]})")

    # 篩出「跨 2 維度以上共振」的焦點股（例如：有籌碼紅綠訊號 + 話題或達人提及，或話題 + 達人同時提及）
    resonances = []
    for cd, info in all_check_stocks.items():
        dims = (1 if info["chip_sig"] else 0) + (1 if info["topics"] else 0) + (1 if info["kols"] else 0)
        if dims >= 2:
            resonances.append((dims, info))
    resonances.sort(key=lambda x: (-x[0], 0 if "🔴" in x[1]["chip_sig"] else (1 if "🟢" in x[1]["chip_sig"] else 2), x[1]["code"]))

    res_by_code = {info["code"]: (dims, info) for dims, info in resonances}

    # ------------------------------------------------------------------
    # 5. 整理焦點籌碼統計：主力買賣超 Top 5、互砍、成交值增、週融資增
    # ------------------------------------------------------------------
    def safe_float(v, default=0.0):
        try:
            return float(v)
        except Exception:
            return default

    zhuli_buy_top = sorted(
        [r for r in day1_rows if safe_float(r.get("主力動向")) > 0],
        key=lambda r: safe_float(r.get("主力動向")),
        reverse=True,
    )[:6]
    zhuli_sell_top = sorted(
        [r for r in day1_rows if safe_float(r.get("主力動向")) < 0],
        key=lambda r: safe_float(r.get("主力動向")),
    )[:6]
    split_rows = [r for r in overview_rows if "🟠互砍" in str(r.get("即時訊號", ""))][:8]
    val_inc_rows = [r for r in day1_rows if str(r.get("今日成交值增", "")).strip()][:8]
    margin_inc_rows = [r for r in day1_rows if str(r.get("一周融資增加", "")).strip()][:8]

    # ------------------------------------------------------------------
    # 6. 建構 HTML 卡片與區塊
    # ------------------------------------------------------------------
    def chg_class(val) -> str:
        f = safe_float(val, 0.0)
        if f > 0:
            return "up"
        if f < 0:
            return "down"
        return "flat"

    # KPI 卡片數值
    tw_close = fmt_num(twii.get("收盤"), 2)
    tw_1d = safe_float(twii.get("1日%"))
    tw_pos = safe_float(twii.get("區間位置%"))
    tw_sma_str = "站上月線" if str(twii.get("在月線之上")) == "True" else "跌破月線"
    tw_sma_cls = "badge-up" if str(twii.get("在月線之上")) == "True" else "badge-down"

    sp_1d = safe_float(sp500.get("1日%"))
    sox_1d = safe_float(sox.get("1日%"))

    vix_val = fmt_num(vix.get("收盤"), 2)
    vix_1d = safe_float(vix.get("1日%"))
    twd_val = fmt_num(usdtwd.get("收盤"), 2)
    dxy_val = fmt_num(dxy.get("收盤"), 2)

    pc_oi_val = fmt_num(pc_last.get("未平倉P/C%"), 2)
    pc_oi_diff = safe_float(pc_last.get("未平倉P/C差_百分點"))
    pc_vol_val = fmt_num(pc_last.get("成交量P/C%"), 2)
    pc_date = str(pc_last.get("日期", ""))

    m2_val = safe_float(m2_last.get("M1B-M2_百分點"))
    m2_month = str(m2_last.get("月份", ""))[:7]

    w_p_s = f"{oi_summary['w_eff_p'][1]:,}P ({oi_summary['w_eff_p'][0]:,})" if oi_summary["w_eff_p"] and oi_summary["w_eff_p"][1] else "—"
    w_c_s = f"{oi_summary['w_eff_c'][1]:,}C ({oi_summary['w_eff_c'][0]:,})" if oi_summary["w_eff_c"] and oi_summary["w_eff_c"][1] else "—"
    m_p_s = f"{oi_summary['m_eff_p'][1]:,}P" if oi_summary["m_eff_p"] and oi_summary["m_eff_p"][1] else "—"
    m_c_s = f"{oi_summary['m_eff_c'][1]:,}C" if oi_summary["m_eff_c"] and oi_summary["m_eff_c"][1] else "—"

    # 國際盤勢表 HTML
    macro_table_html = ""
    for r in macro_rows:
        c1 = safe_float(r.get("1日%"))
        c5 = safe_float(r.get("5日%"))
        c20 = safe_float(r.get("20日%"))
        pos = safe_float(r.get("區間位置%"))
        above = str(r.get("在月線之上")) == "True"
        macro_table_html += f"""
        <tr>
          <td class="fw-bold">{esc(r.get('名稱'))}</td>
          <td class="muted">{esc(r.get('日期'))}</td>
          <td class="num fw-bold">{fmt_num(r.get('收盤'), 2)}</td>
          <td class="num {chg_class(c1)}">{fmt_num(c1, 2, True)}%</td>
          <td class="num {chg_class(c5)}">{fmt_num(c5, 2, True)}%</td>
          <td class="num {chg_class(c20)}">{fmt_num(c20, 2, True)}%</td>
          <td class="num">{fmt_num(r.get('20日低'), 0)} ~ {fmt_num(r.get('20日高'), 0)}</td>
          <td class="num">
            <div class="pos-bar-wrap"><span>{pos:.1f}%</span><div class="pos-bar"><div style="width:{min(max(pos, 0), 100):.1f}%"></div></div></div>
          </td>
          <td class="center"><span class="pill {'badge-up' if above else 'badge-down'}">{'月線上' if above else '月線下'}</span></td>
        </tr>"""

    # 紅綠選股 × 籌碼 × 布林 × K線 整合卡片
    rg_cards_html = ""
    for rg in rg_rows:
        sname = str(rg.get("股票名稱", "")).strip()
        code = str(rg.get("代號", "")).strip()
        sig = str(rg.get("訊號", "")).strip()
        is_red = "🔴" in sig
        ov = overview_by_stock.get(sname, {})
        d1 = day1_by_stock.get(sname, {})
        k_uri = kline_by_stock.get(sname, "")

        pct_b_raw = rg.get("%B")
        pct_b_pct = safe_float(pct_b_raw) * 100.0 if isinstance(pct_b_raw, (int, float)) else None
        pct_b_clamped = min(max(pct_b_pct, 0.0), 100.0) if pct_b_pct is not None else 50.0
        pos_lbl = str(rg.get("位置", ""))
        above_sma = str(rg.get("在月線之上", ""))

        f1 = ov.get("1D_外資動向", d1.get("外資動向", 0))
        t1 = ov.get("1D_投信動向", d1.get("投信動向", 0))
        z1 = ov.get("1D_主力動向", d1.get("主力動向", 0))
        vol = ov.get("今日成交量(張)", d1.get("今日成交量(張)", ""))
        val_inc = str(d1.get("今日成交值增", "") or "").strip()
        mrg_inc = str(d1.get("一周融資增加", "") or "").strip()

        res_badge = ""
        if code in res_by_code:
            dims, rinfo = res_by_code[code]
            hit_parts = []
            if rinfo["topics"]:
                hit_parts.append(f"新聞({len(rinfo['topics'])})")
            if rinfo["kols"]:
                hit_parts.append(f"達人({len(rinfo['kols'])})")
            if hit_parts:
                res_badge = f'<span class="pill pill-fire">🔥 共振：{" ＋ ".join(hit_parts)}</span>'

        extra_badges = ""
        if val_inc:
            extra_badges += f'<span class="pill pill-amber">成交值增 {esc(val_inc)}</span>'
        if mrg_inc:
            extra_badges += f'<span class="pill pill-purple">週融資 {esc(mrg_inc)}</span>'

        kline_html = (
            f'<img class="kline-thumb zoomable" src="{k_uri}" alt="{esc(sname)} K線與布林" title="點擊放大檢視 K 線與布林軌道">'
            if k_uri else '<div class="kline-empty">無 K 線圖</div>'
        )

        rg_cards_html += f"""
        <article class="stock-card {'card-red' if is_red else 'card-green'}" data-search="{esc(sname)} {esc(code)} {esc(sig)} {esc(pos_lbl)}">
          <div class="stock-card-main">
            <div class="stock-card-head">
              <div class="stock-title-group">
                <span class="sig-tag {'sig-red' if is_red else 'sig-green'}">{esc(sig)}</span>
                <strong class="stock-name">{esc(sname)}</strong>
                {res_badge}
                {extra_badges}
              </div>
              <div class="stock-price-box">
                <span class="price-val">{fmt_num(rg.get('收盤價'), 2)}</span>
                <span class="pill {'badge-up' if above_sma == '是' else 'badge-down'}">{esc(pos_lbl)}</span>
              </div>
            </div>

            <div class="bb-meter-row">
              <div class="bb-labels">
                <span>下軌 {fmt_num(rg.get('布林下軌'), 2)}</span>
                <span>月線 {fmt_num(rg.get('月線 SMA20'), 2)}</span>
                <span>上軌 {fmt_num(rg.get('布林上軌'), 2)}</span>
              </div>
              <div class="bb-track">
                <div class="bb-mid-tick"></div>
                <div class="bb-dot" style="left:{pct_b_clamped:.1f}%" title="%B = {pct_b_pct:.1f}%"></div>
              </div>
              <div class="bb-pctb">布林 <strong>%B = {f'{pct_b_pct:.1f}%' if pct_b_pct is not None else '—'}</strong></div>
            </div>

            <div class="chip-metrics-grid">
              <div class="chip-cell"><span>外資 1D</span><strong class="{chg_class(f1)}">{fmt_num(f1, 0, True)}</strong></div>
              <div class="chip-cell"><span>投信 1D</span><strong class="{chg_class(t1)}">{fmt_num(t1, 0, True)}</strong></div>
              <div class="chip-cell"><span>主力 1D</span><strong class="{chg_class(z1)}">{fmt_num(z1, 0, True)}</strong></div>
              <div class="chip-cell"><span>成交量(張)</span><strong>{fmt_num(vol, 0)}</strong></div>
            </div>
          </div>
          <div class="stock-card-chart">
            {kline_html}
          </div>
        </article>"""

    # 主力買賣超 + 互砍 + 00981A 異動
    def render_mini_chip_rows(rows_in: list[dict], metric_col: str, extra_col: str | None = None) -> str:
        if not rows_in:
            return '<tr><td colspan="4" class="muted center">今日無資料</td></tr>'
        out_h = ""
        for r in rows_in:
            v = safe_float(r.get(metric_col))
            ex = str(r.get(extra_col, "") or "") if extra_col else str(r.get("本日訊號", r.get("即時訊號", "")) or "")
            out_h += f"""
            <tr>
              <td class="fw-bold">{esc(r.get('股票名稱'))}</td>
              <td class="num {chg_class(v)} fw-bold">{fmt_num(v, 0, True)}</td>
              <td class="num muted">{fmt_num(r.get('今日成交量(張)'), 0)}</td>
              <td class="muted">{esc(ex)}</td>
            </tr>"""
        return out_h

    etf_chg_html = ""
    if etf_changes:
        for er in etf_changes[:10]:
            chg = er.get("持股增減", 0)
            pct = er.get("持股增減(%)", "")
            pct_str = f"{pct*100:+.2f}%" if isinstance(pct, (int, float)) else str(pct)
            cls = "up" if (isinstance(chg, (int, float)) and chg > 0) or pct == "新進" else "down"
            etf_chg_html += f"""
            <tr>
              <td class="fw-bold">{esc(er.get('標的代號'))} {esc(er.get('標的名稱'))}</td>
              <td class="num {cls} fw-bold">{fmt_num(chg, 0, True)}</td>
              <td class="num {cls}">{esc(pct_str)}</td>
            </tr>"""
    else:
        etf_chg_html = '<tr><td colspan="3" class="muted center">今日 00981A 持股無異動（或尚未更新前日快照）</td></tr>'

    # 完整 00981A 持股表（放附錄）
    etf_all_html = ""
    w_col = next((h for h in etf_headers if h.startswith("權重(%)_")), "")
    s_col = next((h for h in etf_headers if h.startswith("持股數_")), "")
    for er in etf_rows:
        c = str(er.get("標的代號", "")).strip()
        if c in ("CASH", "MARGIN", "RDI_NTD", "RECEIVABLES"):
            continue
        chg = er.get("持股增減", 0)
        etf_all_html += f"""
        <tr>
          <td>{esc(c)}</td>
          <td class="fw-bold">{esc(er.get('標的名稱'))}</td>
          <td class="num">{fmt_num(er.get(w_col), 2)}%</td>
          <td class="num">{fmt_num(er.get(s_col), 0)}</td>
          <td class="num {chg_class(chg)}">{fmt_num(chg, 0, True)}</td>
        </tr>"""

    # 共振焦點橫幅 HTML
    resonance_html = ""
    if resonances:
        items_h = ""
        for dims, info in resonances[:8]:
            tags = []
            if info["chip_sig"]:
                tags.append(f'<span class="pill {"sig-red" if "🔴" in info["chip_sig"] else ("sig-green" if "🟢" in info["chip_sig"] else "pill-amber")}">籌碼 {esc(info["chip_sig"])}</span>')
            if info["topics"]:
                tags.append(f'<span class="pill pill-blue">📰 {esc(info["topics"][0])}</span>')
            if info["kols"]:
                tags.append(f'<span class="pill pill-dark">💬 {esc(info["kols"][0])}</span>')
            items_h += f"""
            <div class="res-item">
              <div class="res-stock"><strong>{esc(info['full'])}</strong> <span class="res-dim">{dims} 方共振</span></div>
              <div class="res-tags">{''.join(tags)}</div>
            </div>"""
        resonance_html = f"""
        <div class="resonance-box">
          <div class="res-head">
            <h3>🔥 今日跨來源共振焦點（籌碼 × 媒體話題 × 達人觀點 自動交叉比對）</h3>
            <span>僅標記同時出現在 2 個以上資訊來源的標的，方便優先檢視</span>
          </div>
          <div class="res-grid">{items_h}</div>
        </div>"""

    # 市場話題卡片
    topics_html = ""
    for idx_t, tp in enumerate(topics_rows, start=1):
        title_t = str(tp.get("話題", ""))
        rel_t = str(tp.get("相關股票", ""))
        sum_t = str(tp.get("摘要", ""))
        src_raw = str(tp.get("媒體來源", ""))
        src_lines = [ln.strip() for ln in src_raw.splitlines() if ln.strip()]
        src_html = ""
        for sl in src_lines:
            m_u = re.search(r"(https?://\S+)", sl)
            if m_u:
                u = m_u.group(1)
                lbl = sl.replace(u, "").rstrip(" —-")
                src_html += f'<li><a href="{esc(u)}" target="_blank" rel="noopener noreferrer">{esc(lbl or u)} ↗</a></li>'
            else:
                src_html += f"<li>{esc(sl)}</li>"

        stock_chips = "".join(
            f'<span class="chip-tag">{esc(s.strip())}</span>'
            for s in re.split(r"[、；;]", rel_t) if s.strip()
        )
        topics_html += f"""
        <article class="topic-card" data-search="{esc(title_t)} {esc(rel_t)} {esc(sum_t)}">
          <div class="topic-title">{esc(title_t)}</div>
          <div class="topic-chips">{stock_chips}</div>
          <p class="topic-summary">{esc(sum_t)}</p>
          <details class="topic-sources">
            <summary>查看確認媒體來源（{len(src_lines)} 則）</summary>
            <ul>{src_html}</ul>
          </details>
        </article>"""

    # 達人觀點整合區（Threads + IG 限動，未來新增第 3～4 位只要加 tab & card 即可！）
    threads_html = ""
    for tr in threads_rows:
        t_time = str(tr.get("發文時間", ""))
        t_body = str(tr.get("貼文內容", "")).strip()
        t_url = str(tr.get("貼文連結", "")).strip()
        if "無新增貼文" in t_body:
            continue
        threads_html += f"""
        <article class="kol-card" data-kol="brent" data-search="{esc(t_body)} uncle brent threads">
          <div class="kol-card-head">
            <span class="kol-author kol-brent">@real.uncle.brent · Threads</span>
            <span class="kol-time">{esc(t_time[5:16])}</span>
          </div>
          <div class="kol-body">{esc(t_body).replace(chr(10), '<br>')}</div>
          {f'<div class="kol-foot"><a href="{esc(t_url)}" target="_blank" rel="noopener noreferrer">開啟原貼文 ↗</a></div>' if t_url else ''}
        </article>"""

    ig_html = ""
    for st in ig_stories:
        ig_html += f"""
        <article class="kol-card kol-ig-card" data-kol="moneyinallday" data-search="moneyinallday ig 限時動態 {esc(st['label'])}">
          <div class="kol-card-head">
            <span class="kol-author kol-ig">@moneyinallday · IG 限時動態</span>
            <span class="kol-time">{esc(st['label'])}</span>
          </div>
          <div class="ig-img-wrap">
            <img class="ig-story-img zoomable" src="{st['uri']}" alt="IG 限動 {esc(st['label'])}" title="點擊全螢幕放大閱讀">
          </div>
        </article>"""

    jimmy_html = ""
    for jv in jimmy_videos:
        j_title = str(jv.get("title") or "影片重點")
        j_pub = str(jv.get("published_at") or jv.get("published_date") or "")
        j_url = str(jv.get("url") or "")
        j_dur = int(jv.get("duration_sec") or 0)
        dur_str = f"{j_dur // 60}分{j_dur % 60:02d}秒" if j_dur >= 60 else (f"{j_dur}秒" if j_dur > 0 else "")
        age_d = jv.get("_age_days", 99)
        exp_str = jv.get("_expire_date", "")
        new_pill = '<span class="pill pill-fire" style="margin-left:4px;">🆕 新片</span>' if age_d <= 2 else ""
        exp_pill = f'<span class="kol-expire">保留至 {esc(exp_str)}</span>' if exp_str else ""
        bullets = jv.get("summary_bullets") or []
        bullets_h = "".join(f"<li>{esc(b)}</li>" for b in bullets)
        syms = jv.get("mentioned_symbols") or []
        syms_h = "".join(f'<span class="chip-tag">{esc(s)}</span>' for s in syms)
        search_blob = f"jimmmmy_futures 影片 {j_title} {' '.join(bullets)} {' '.join(syms)}"
        jimmy_html += f"""
        <article class="kol-card kol-video-card" data-kol="jimmmmy" data-search="{esc(search_blob)}">
          <div class="kol-card-head">
            <div><span class="kol-author kol-jimmy">🎬 @jimmmmy_futures · IG 影片</span>{new_pill}</div>
            <span class="kol-time">{esc(j_pub[5:16] if len(j_pub) >= 16 else j_pub)}{f' · {dur_str}' if dur_str else ''} {exp_pill}</span>
          </div>
          <div class="kol-video-title">{esc(j_title)}</div>
          {f'<div class="topic-chips" style="margin-bottom:6px;">{syms_h}</div>' if syms_h else ''}
          <ul class="kol-video-list">{bullets_h}</ul>
          {f'<div class="kol-foot"><a href="{esc(j_url)}" target="_blank" rel="noopener noreferrer">觀看原影片 ↗</a></div>' if j_url else ''}
        </article>"""

    # 低本益比清單（JSON 嵌入，提供前端產業下拉即時篩選）
    low_pe_industries = sorted({str(r.get("產業別", "其他")) for r in low_pe_rows})
    low_pe_clean = [
        {
            "code": str(r.get("標的代號", "")),
            "name": str(r.get("股票名稱", "")),
            "mkt": str(r.get("市場", "")),
            "ind": str(r.get("產業別", "其他")),
            "pe": r.get("本益比(P/E)"),
            "yld": r.get("殖利率(%)"),
            "pb": r.get("股價淨值比(P/B)"),
        }
        for r in low_pe_rows
    ]

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>每日市場戰情日報｜{date_pretty}</title>
<style>
:root {{
  --navy: #142841;
  --navy-2: #1F4E78;
  --bg: #F4F6F9;
  --card: #FFFFFF;
  --ink: #1A2433;
  --muted: #64748B;
  --border: #E2E8F0;
  --up: #C0392B;
  --up-bg: #FDEDEC;
  --down: #1E8449;
  --down-bg: #EAFAF1;
  --amber: #B45309;
  --amber-bg: #FEF3C7;
  --blue: #1D4ED8;
  --blue-bg: #EFF6FF;
  --purple: #6D28D9;
  --purple-bg: #F5F3FF;
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Microsoft JhengHei", "Noto Sans TC", "PingFang TC", sans-serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.55;
}}
/* Sticky Header & Nav */
.topbar {{
  position: sticky; top: 0; z-index: 50;
  background: rgba(20, 40, 65, 0.96);
  backdrop-filter: blur(8px);
  color: #fff;
  border-bottom: 1px solid rgba(255,255,255,0.12);
}}
.topbar-inner {{
  max-width: 1220px; margin: 0 auto; padding: 12px 18px;
  display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
}}
.brand h1 {{ margin: 0; font-size: 18px; letter-spacing: 0.5px; display: flex; align-items: center; gap: 8px; }}
.brand .date-chip {{ background: #F59E0B; color: #111; font-size: 12px; font-weight: 800; padding: 2px 8px; border-radius: 99px; }}
.brand p {{ margin: 2px 0 0; font-size: 12px; color: rgba(255,255,255,0.75); }}
.nav-links {{ display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }}
.nav-links a {{
  color: rgba(255,255,255,0.88); text-decoration: none; font-size: 13px; font-weight: 600;
  padding: 6px 11px; border-radius: 8px; transition: background 0.15s;
}}
.nav-links a:hover {{ background: rgba(255,255,255,0.14); color: #fff; }}
.search-input {{
  background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.25);
  color: #fff; padding: 6px 12px; border-radius: 99px; font-size: 13px; width: 190px; outline: none;
}}
.search-input::placeholder {{ color: rgba(255,255,255,0.6); }}
.search-input:focus {{ background: rgba(255,255,255,0.2); border-color: #F59E0B; }}

.wrap {{ max-width: 1220px; margin: 0 auto; padding: 20px 18px 64px; }}
.section-block {{ margin-bottom: 28px; scroll-margin-top: 78px; }}
.section-head {{
  display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  margin-bottom: 12px; border-left: 5px solid var(--navy-2); padding-left: 12px;
}}
.section-head h2 {{ margin: 0; font-size: 20px; color: var(--navy); }}
.section-head .sec-sub {{ font-size: 12.5px; color: var(--muted); }}

/* KPI Cards */
.kpi-grid {{
  display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 16px;
}}
.kpi-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 15px; box-shadow: 0 1px 3px rgba(15,23,42,0.04);
}}
.kpi-label {{ font-size: 12px; color: var(--muted); font-weight: 600; display: flex; justify-content: space-between; align-items: center; }}
.kpi-val {{ font-size: 22px; font-weight: 800; margin: 5px 0 4px; font-variant-numeric: tabular-nums; }}
.kpi-sub {{ font-size: 12px; color: var(--muted); line-height: 1.5; }}

.up {{ color: var(--up); }}
.down {{ color: var(--down); }}
.flat {{ color: var(--muted); }}
.fw-bold {{ font-weight: 700; }}
.muted {{ color: var(--muted); }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.center {{ text-align: center; }}

.pill {{
  display: inline-block; font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 99px; white-space: nowrap;
}}
.badge-up {{ background: var(--up-bg); color: var(--up); }}
.badge-down {{ background: var(--down-bg); color: var(--down); }}
.pill-fire {{ background: #FEF2F2; color: #B91C1C; border: 1px solid #FCA5A5; }}
.pill-amber {{ background: var(--amber-bg); color: var(--amber); }}
.pill-blue {{ background: var(--blue-bg); color: var(--blue); }}
.pill-purple {{ background: var(--purple-bg); color: var(--purple); }}
.pill-dark {{ background: #1E293B; color: #fff; }}

/* Panel & Tabs */
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  padding: 16px 18px; box-shadow: 0 1px 3px rgba(15,23,42,0.04);
}}
.tabs-bar {{ display: flex; gap: 6px; flex-wrap: wrap; border-bottom: 1px solid var(--border); padding-bottom: 10px; margin-bottom: 14px; }}
.tab-btn {{
  border: 1px solid var(--border); background: #F8FAFC; color: var(--ink);
  padding: 6px 13px; border-radius: 8px; font-size: 13px; font-weight: 700; cursor: pointer; font-family: inherit;
}}
.tab-btn.is-active {{ background: var(--navy-2); color: #fff; border-color: var(--navy-2); }}
.tab-pane {{ display: none; }}
.tab-pane.is-active {{ display: block; }}
.chart-img {{ width: 100%; max-height: 540px; object-fit: contain; border-radius: 8px; border: 1px solid var(--border); background: #fff; }}
.oi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 14px; }}
.zoomable {{ cursor: zoom-in; transition: transform 0.12s; }}
.zoomable:hover {{ opacity: 0.94; }}

/* Tables */
.table-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ padding: 8px 8px; border-bottom: 1px solid #EEF2F6; text-align: left; }}
th {{ background: #F1F5F9; color: var(--navy); font-weight: 700; white-space: nowrap; }}
.pos-bar-wrap {{ display: inline-flex; align-items: center; gap: 6px; }}
.pos-bar {{ width: 52px; height: 6px; background: #E2E8F0; border-radius: 99px; overflow: hidden; }}
.pos-bar > div {{ height: 100%; background: var(--navy-2); }}

/* Stock Focus Cards (Block 2) */
.stock-cards-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(520px, 1fr)); gap: 14px; margin-bottom: 16px; }}
.stock-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px; display: grid; grid-template-columns: 1fr 195px; gap: 14px; align-items: center;
  box-shadow: 0 1px 3px rgba(15,23,42,0.04);
}}
.stock-card.card-red {{ border-left: 5px solid var(--up); }}
.stock-card.card-green {{ border-left: 5px solid var(--down); }}
.stock-card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }}
.stock-title-group {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.sig-tag {{ font-size: 12px; font-weight: 800; padding: 2px 8px; border-radius: 6px; }}
.sig-red {{ background: var(--up-bg); color: var(--up); }}
.sig-green {{ background: var(--down-bg); color: var(--down); }}
.stock-name {{ font-size: 16px; color: var(--navy); }}
.stock-price-box {{ display: flex; align-items: center; gap: 6px; }}
.price-val {{ font-size: 18px; font-weight: 800; font-variant-numeric: tabular-nums; }}

.bb-meter-row {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px 10px; margin-bottom: 10px; }}
.bb-labels {{ display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); margin-bottom: 5px; font-variant-numeric: tabular-nums; }}
.bb-track {{ position: relative; height: 8px; background: linear-gradient(90deg, #BBF7D0 0%, #E2E8F0 50%, #FECACA 100%); border-radius: 99px; }}
.bb-mid-tick {{ position: absolute; left: 50%; top: -2px; bottom: -2px; width: 2px; background: #64748B; }}
.bb-dot {{ position: absolute; top: 50%; width: 12px; height: 12px; border-radius: 50%; background: var(--navy); border: 2px solid #fff; box-shadow: 0 0 0 1.5px var(--navy); transform: translate(-50%, -50%); }}
.bb-pctb {{ font-size: 11.5px; color: var(--muted); margin-top: 5px; text-align: right; }}
.bb-pctb strong {{ color: var(--navy); }}

.chip-metrics-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }}
.chip-cell {{ background: #F8FAFC; border-radius: 6px; padding: 6px 8px; text-align: center; }}
.chip-cell span {{ display: block; font-size: 10.5px; color: var(--muted); }}
.chip-cell strong {{ font-size: 13px; font-variant-numeric: tabular-nums; }}
.kline-thumb {{ width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #fff; display: block; }}
.kline-empty {{ text-align: center; font-size: 12px; color: var(--muted); padding: 28px 8px; background: #F8FAFC; border-radius: 8px; }}

.two-col {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 14px; }}
.sub-card-title {{ margin: 0 0 10px; font-size: 15px; color: var(--navy); display: flex; justify-content: space-between; align-items: center; }}

/* Resonance Box */
.resonance-box {{
  background: linear-gradient(135deg, #FFFBEB 0%, #FEF2F2 100%);
  border: 1.5px solid #F59E0B; border-radius: 12px; padding: 14px 16px; margin-bottom: 16px;
}}
.res-head {{ display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
.res-head h3 {{ margin: 0; font-size: 15.5px; color: #92400E; }}
.res-head span {{ font-size: 12px; color: #78350F; }}
.res-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 10px; }}
.res-item {{ background: #fff; border: 1px solid #FDE68A; border-radius: 8px; padding: 10px 12px; }}
.res-stock {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 14.5px; }}
.res-dim {{ font-size: 11px; font-weight: 800; color: #B91C1C; background: #FEE2E2; padding: 1px 7px; border-radius: 99px; }}
.res-tags {{ display: flex; flex-wrap: wrap; gap: 5px; }}

/* Block 3: Topics + KOL Views */
.intel-grid {{ display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; align-items: start; }}
.topic-card {{
  background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 13px 15px; margin-bottom: 10px;
}}
.topic-title {{ font-size: 15px; font-weight: 800; color: var(--navy); margin-bottom: 6px; }}
.topic-chips {{ display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px; }}
.chip-tag {{ font-size: 11.5px; background: #EEF2FF; color: #3730A3; padding: 2px 8px; border-radius: 6px; font-weight: 600; }}
.topic-summary {{ margin: 0 0 8px; font-size: 13.5px; color: #334155; }}
.topic-sources summary {{ font-size: 12px; color: var(--navy-2); cursor: pointer; font-weight: 700; }}
.topic-sources ul {{ margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: var(--muted); }}
.topic-sources a {{ color: var(--blue); text-decoration: none; }}
.topic-sources a:hover {{ text-decoration: underline; }}

.kol-filter-bar {{ display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }}
.kol-pill {{
  border: 1px solid var(--border); background: #fff; padding: 5px 11px; border-radius: 99px;
  font-size: 12px; font-weight: 700; cursor: pointer; font-family: inherit; color: var(--ink);
}}
.kol-pill.is-active {{ background: var(--navy); color: #fff; border-color: var(--navy); }}
.kol-card {{
  background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin-bottom: 10px;
}}
.kol-card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
.kol-author {{ font-size: 12px; font-weight: 800; padding: 2px 8px; border-radius: 6px; }}
.kol-brent {{ background: #111827; color: #fff; }}
.kol-ig {{ background: #FCE7F3; color: #9D174D; }}
.kol-jimmy {{ background: #CCFBF1; color: #0F766E; }}
.kol-video-card {{ border-left: 4px solid #0F766E; }}
.kol-video-title {{ font-size: 14.5px; font-weight: 800; color: var(--navy); margin-bottom: 6px; }}
.kol-video-list {{ margin: 4px 0 0; padding-left: 18px; font-size: 13px; color: #1E293B; }}
.kol-video-list li {{ margin-bottom: 4px; }}
.kol-expire {{ font-size: 10.5px; background: #F1F5F9; color: #475569; padding: 1px 6px; border-radius: 99px; margin-left: 4px; }}
.kol-time {{ font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }}
.kol-body {{ font-size: 13.5px; color: #1E293B; word-break: break-word; }}
.kol-foot {{ margin-top: 8px; text-align: right; font-size: 12px; }}
.kol-foot a {{ color: var(--blue); text-decoration: none; font-weight: 600; }}
.ig-img-wrap {{ text-align: center; background: #0F172A; border-radius: 8px; padding: 8px; }}
.ig-story-img {{ max-width: 100%; max-height: 440px; border-radius: 6px; object-fit: contain; }}
.kol-placeholder {{
  border: 1.5px dashed #CBD5E1; border-radius: 10px; padding: 12px 14px; font-size: 12.5px; color: var(--muted); background: #F8FAFC;
}}

/* Appendix Details */
details.appendix-box {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 16px; margin-bottom: 10px;
}}
details.appendix-box summary {{ font-size: 15px; font-weight: 800; color: var(--navy); cursor: pointer; }}
.filter-row {{ display: flex; gap: 10px; align-items: center; margin: 12px 0; flex-wrap: wrap; }}
.filter-row select {{ padding: 6px 10px; border: 1px solid var(--border); border-radius: 8px; font-family: inherit; font-size: 13px; }}

/* Lightbox Modal */
.lightbox {{
  position: fixed; inset: 0; z-index: 999; background: rgba(15, 23, 42, 0.88);
  display: none; align-items: center; justify-content: center; padding: 20px; cursor: zoom-out;
}}
.lightbox.is-open {{ display: flex; }}
.lightbox img {{ max-width: 96vw; max-height: 92vh; border-radius: 8px; box-shadow: 0 12px 40px rgba(0,0,0,0.5); background: #fff; }}

footer {{
  margin-top: 28px; padding-top: 16px; border-top: 1px solid var(--border);
  font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px;
}}

@media (max-width: 900px) {{
  .intel-grid {{ grid-template-columns: 1fr; }}
  .stock-cards-grid {{ grid-template-columns: 1fr; }}
  .stock-card {{ grid-template-columns: 1fr; }}
  .oi-grid {{ grid-template-columns: 1fr; }}
  .search-input {{ width: 100%; }}
}}
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <h1>📊 每日市場戰情日報 <span class="date-chip">{date_pretty}</span></h1>
      <p>整合籌碼雷達 × 總經儀表板 × 期交所選擇權 × 市場觀點與確認新聞（僅呈現數據與觀點，不做買賣建議）</p>
    </div>
    <nav class="nav-links">
      <a href="#sec-macro">🌍 總經溫度計</a>
      <a href="#sec-chips">🎯 焦點籌碼</a>
      <a href="#sec-intel">🗣️ 觀點與新聞</a>
      <a href="#sec-appendix">📚 延伸附錄</a>
      <a href="https://midst0608a-hue.github.io/STOCK/archive.html" target="_blank" rel="noopener noreferrer">📅 歷日日報</a>
      <input id="globalSearch" class="search-input" type="search" placeholder="🔍 篩選股票 / 話題 / 關鍵字...">
    </nav>
  </div>
</header>

<main class="wrap">
  <!-- 區塊 1：總經與大盤溫度計 -->
  <section id="sec-macro" class="section-block">
    <div class="section-head">
      <h2>🌍 區塊 1｜總經與大盤溫度計</h2>
      <span class="sec-sub">{esc(macro_subtitle)}</span>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label"><span>台股加權</span><span class="pill {tw_sma_cls}">{tw_sma_str}</span></div>
        <div class="kpi-val {chg_class(tw_1d)}">{tw_close}</div>
        <div class="kpi-sub">1日 <strong class="{chg_class(tw_1d)}">{fmt_num(tw_1d, 2, True)}%</strong>｜20日區間 <strong>{tw_pos:.1f}%</strong><br>區間 {fmt_num(twii.get('20日低'), 0)} ~ {fmt_num(twii.get('20日高'), 0)}</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>美股風向</span><span class="muted">{esc(sp500.get('日期', ''))}</span></div>
        <div class="kpi-val {chg_class(sox_1d)}">費半 {fmt_num(sox_1d, 2, True)}%</div>
        <div class="kpi-sub">S&amp;P 500：{fmt_num(sp500.get('收盤'), 1)}（<strong class="{chg_class(sp_1d)}">{fmt_num(sp_1d, 2, True)}%</strong>）<br>費半：{fmt_num(sox.get('收盤'), 1)}（20日 {fmt_num(sox.get('20日%'), 2, True)}%）</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>恐慌 VIX 與匯率</span><span class="muted">避險溫度</span></div>
        <div class="kpi-val">VIX {vix_val}</div>
        <div class="kpi-sub">VIX 1日 {fmt_num(vix_1d, 2, True)}%｜DXY <strong>{dxy_val}</strong><br>美元兌台幣 <strong>{twd_val}</strong>｜日圓 {fmt_num(jpy.get('收盤'), 2)}</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>大盤信用交易</span><span class="muted">{esc(margin_info.get('date', ''))}</span></div>
        <div class="kpi-val">{esc(margin_info.get('margin_bal') or '—')}</div>
        <div class="kpi-sub">融資增減：<strong>{esc(margin_info.get('margin_chg') or '—')}</strong><br>融券餘額：{esc(margin_info.get('short_bal') or '—')}（{esc(margin_info.get('short_chg') or '—')}）</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>選擇權未平倉 P/C</span><span class="muted">{esc(pc_date)}</span></div>
        <div class="kpi-val">{pc_oi_val}%</div>
        <div class="kpi-sub">較前日 <strong class="{chg_class(pc_oi_diff)}">{fmt_num(pc_oi_diff, 2, True)} 百分點</strong><br>成交量 P/C：{pc_vol_val}%</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>週選 OI 有效撐/壓</span><span class="muted">{esc(oi_summary['weekly'])}</span></div>
        <div class="kpi-val" style="font-size:15.5px; line-height:1.45;">
          <span class="up">撐 {esc(w_p_s)}</span><br>
          <span class="down">壓 {esc(w_c_s)}</span>
        </div>
        <div class="kpi-sub">月選撐/壓：{esc(m_p_s)} / {esc(m_c_s)}<br>M1B-M2 ({esc(m2_month)})：<strong>{fmt_num(m2_val, 2, True)} 百分點</strong></div>
      </div>
    </div>

    <div class="panel">
      <div class="tabs-bar" data-tab-group="macro">
        <button class="tab-btn is-active" data-target="tab-twii">📈 台股布林日線</button>
        <button class="tab-btn" data-target="tab-oi">📊 選擇權 OI 分布（週選＋月選）</button>
        <button class="tab-btn" data-target="tab-pc">📉 選擇權 P/C 走勢</button>
        <button class="tab-btn" data-target="tab-m2">💰 貨幣供給 M1B-M2</button>
        <button class="tab-btn" data-target="tab-global">🌐 國際盤勢與匯率全表</button>
      </div>
      <div id="tab-twii" class="tab-pane is-active">
        {f'<img class="chart-img zoomable" src="{twii_chart_uri}" alt="台股布林日線圖">' if twii_chart_uri else '<p class="muted">無圖表</p>'}
      </div>
      <div id="tab-oi" class="tab-pane">
        <p class="muted" style="margin:0 0 10px; font-size:12.5px;">{esc(oi_subtitle)}</p>
        <div class="oi-grid">
          {f'<img class="chart-img zoomable" src="{oi_weekly_uri}" alt="週選 OI 分布圖">' if oi_weekly_uri else ''}
          {f'<img class="chart-img zoomable" src="{oi_monthly_uri}" alt="月選 OI 分布圖">' if oi_monthly_uri else ''}
        </div>
      </div>
      <div id="tab-pc" class="tab-pane">
        {f'<img class="chart-img zoomable" src="{pc_chart_uri}" alt="選擇權 P/C 走勢圖">' if pc_chart_uri else '<p class="muted">無圖表</p>'}
      </div>
      <div id="tab-m2" class="tab-pane">
        {f'<img class="chart-img zoomable" src="{m2_chart_uri}" alt="貨幣供給 M1B-M2 圖">' if m2_chart_uri else '<p class="muted">無圖表</p>'}
      </div>
      <div id="tab-global" class="tab-pane">
        <div class="table-wrap">
          <table>
            <thead><tr><th>名稱</th><th>日期</th><th class="num">收盤</th><th class="num">1日%</th><th class="num">5日%</th><th class="num">20日%</th><th class="num">20日低~高</th><th class="num">區間位置</th><th class="center">月線</th></tr></thead>
            <tbody>{macro_table_html}</tbody>
          </table>
        </div>
      </div>
    </div>
  </section>

  <!-- 區塊 2：今日焦點籌碼與布林位置 -->
  <section id="sec-chips" class="section-block">
    <div class="section-head">
      <h2>🎯 區塊 2｜今日焦點籌碼 × 布林通道 × K 線整合</h2>
      <span class="sec-sub">外資投信同買（🔴合買）與同賣（🟢合賣）共 {len(rg_rows)} 檔，依布林 %B 由高到低排序（點擊 K 線圖可放大）</span>
    </div>

    <div class="stock-cards-grid">
      {rg_cards_html if rg_cards_html else '<div class="panel muted">今日無 🔴合買 / 🟢合賣標的</div>'}
    </div>

    <div class="two-col">
      <div class="panel">
        <h3 class="sub-card-title"><span>⚡ 主力 1 日買超 / 賣超 Top 6</span><span class="muted" style="font-size:12px;">單位：張</span></h3>
        <div class="tabs-bar" data-tab-group="zhuli">
          <button class="tab-btn is-active" data-target="tab-zb">🔴 主力買超 Top 6</button>
          <button class="tab-btn" data-target="tab-zs">🟢 主力賣超 Top 6</button>
          <button class="tab-btn" data-target="tab-split">🟠 法人互砍 ({len(split_rows)})</button>
        </div>
        <div id="tab-zb" class="tab-pane is-active table-wrap">
          <table><thead><tr><th>股票</th><th class="num">主力張數</th><th class="num">成交量</th><th>訊號</th></tr></thead><tbody>{render_mini_chip_rows(zhuli_buy_top, '主力動向')}</tbody></table>
        </div>
        <div id="tab-zs" class="tab-pane table-wrap">
          <table><thead><tr><th>股票</th><th class="num">主力張數</th><th class="num">成交量</th><th>訊號</th></tr></thead><tbody>{render_mini_chip_rows(zhuli_sell_top, '主力動向')}</tbody></table>
        </div>
        <div id="tab-split" class="tab-pane table-wrap">
          <table><thead><tr><th>股票</th><th class="num">外資 1D</th><th class="num">成交量</th><th>訊號</th></tr></thead><tbody>{render_mini_chip_rows(split_rows, '1D_外資動向')}</tbody></table>
        </div>
      </div>

      <div class="panel">
        <h3 class="sub-card-title"><span>🏦 00981A 異動 &amp; 資金異動排行</span><span class="muted" style="font-size:12px;">成交值增 / 週融資</span></h3>
        <div class="tabs-bar" data-tab-group="flow">
          <button class="tab-btn is-active" data-target="tab-etf">🏦 00981A 增減 ({len(etf_changes)})</button>
          <button class="tab-btn" data-target="tab-valinc">🔥 成交值增 ({len(val_inc_rows)})</button>
          <button class="tab-btn" data-target="tab-mrginc">📈 週融資增 ({len(margin_inc_rows)})</button>
        </div>
        <div id="tab-etf" class="tab-pane is-active table-wrap">
          <table><thead><tr><th>標的</th><th class="num">持股增減</th><th class="num">變動%</th></tr></thead><tbody>{etf_chg_html}</tbody></table>
        </div>
        <div id="tab-valinc" class="tab-pane table-wrap">
          <table><thead><tr><th>股票</th><th class="num">主力 1D</th><th class="num">成交量</th><th>成交值增排名</th></tr></thead><tbody>{render_mini_chip_rows(val_inc_rows, '主力動向', '今日成交值增')}</tbody></table>
        </div>
        <div id="tab-mrginc" class="tab-pane table-wrap">
          <table><thead><tr><th>股票</th><th class="num">主力 1D</th><th class="num">成交量</th><th>週融資增加</th></tr></thead><tbody>{render_mini_chip_rows(margin_inc_rows, '主力動向', '一周融資增加')}</tbody></table>
        </div>
      </div>
    </div>
  </section>

  <!-- 區塊 3：市場觀點與新聞情報 -->
  <section id="sec-intel" class="section-block">
    <div class="section-head">
      <h2>🗣️ 區塊 3｜市場觀點 × 確認新聞情報（整合多來源）</h2>
      <span class="sec-sub">整合追蹤達人貼文、IG 限動截圖與二家以上媒體確認之市場話題</span>
    </div>

    {resonance_html}

    <div class="intel-grid">
      <div>
        <h3 class="sub-card-title"><span>📰 確認市場話題（共 {len(topics_rows)} 則）</span><span class="muted" style="font-size:12px;">二家以上獨立媒體確認</span></h3>
        {topics_html if topics_html else '<div class="panel muted">尚無市場話題資料</div>'}
      </div>

      <div>
        <h3 class="sub-card-title"><span>💬 追蹤達人觀點整合</span><span class="muted" style="font-size:12px;">影片重點近 {jimmy_retention_days} 天滾動疊加</span></h3>
        <div class="kol-filter-bar">
          <button class="kol-pill is-active" data-kol-filter="all">全部觀點 ({len(threads_rows) + len(ig_stories) + len(jimmy_videos)})</button>
          <button class="kol-pill" data-kol-filter="jimmmmy">🎬 @jimmmmy_futures ({len(jimmy_videos)})</button>
          <button class="kol-pill" data-kol-filter="brent">@real.uncle.brent ({len(threads_rows)})</button>
          <button class="kol-pill" data-kol-filter="moneyinallday">@moneyinallday IG ({len(ig_stories)})</button>
        </div>
        {jimmy_html}
        {ig_html}
        {threads_html}
        <div class="kol-placeholder">
          💡 <strong>@jimmmmy_futures 影片重點</strong>採「近 {jimmy_retention_days} 天滾動疊加制」：每次發新片自動整理重點並置頂疊加，期滿 {jimmy_retention_days} 天自動移出。另預留第 4 位達人擴充槽。
        </div>
      </div>
    </div>
  </section>

  <!-- 區塊 4：延伸附錄 -->
  <section id="sec-appendix" class="section-block">
    <div class="section-head">
      <h2>📚 區塊 4｜延伸明細資料庫（預設收合，需要再展開）</h2>
      <span class="sec-sub">完整 1/3/5/10/20 天期籌碼明細仍保存於同日 Excel 檔</span>
    </div>

    <details class="appendix-box">
      <summary>💎 低本益比（PE ≤ 10）產業特搜清單（共 {len(low_pe_rows)} 檔，點此展開篩選）</summary>
      <div class="filter-row">
        <label for="indFilter" class="fw-bold" style="font-size:13px;">篩選產業別：</label>
        <select id="indFilter">
          <option value="ALL">全部產業（前 50 檔低 PE）</option>
          {''.join(f'<option value="{esc(ind)}">{esc(ind)}</option>' for ind in low_pe_industries)}
        </select>
        <span id="peCountHint" class="muted" style="font-size:12px;"></span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>代號</th><th>股票名稱</th><th>市場</th><th>產業別</th><th class="num">本益比 P/E</th><th class="num">殖利率%</th><th class="num">股價淨值比 P/B</th></tr></thead>
          <tbody id="lowPeTbody"></tbody>
        </table>
      </div>
    </details>

    <details class="appendix-box">
      <summary>🏦 00981A 主動式 ETF 完整持股一覽（共 {len(etf_rows)} 筆）</summary>
      <div class="table-wrap" style="margin-top:10px;">
        <table>
          <thead><tr><th>代號</th><th>標的名稱</th><th class="num">最新權重</th><th class="num">最新持股數</th><th class="num">持股增減</th></tr></thead>
          <tbody>{etf_all_html}</tbody>
        </table>
      </div>
    </details>
  </section>

  <footer>
    <span>資料來源檔：{esc(os.path.basename(excel_path))}｜產生時間：{dt.datetime.now().strftime('%Y/%m/%d %H:%M')}</span>
    <span>免責提醒：本戰情日報僅整合公開市場數據與各來源原始觀點，不構成任何投資或買賣建議。</span>
  </footer>
</main>

<div id="lightbox" class="lightbox" title="點擊任意處關閉"><img id="lightboxImg" src="" alt="放大檢視"></div>

<script>
// Tab switching
document.querySelectorAll('.tabs-bar').forEach(bar => {{
  bar.querySelectorAll('.tab-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      const panel = bar.parentElement;
      bar.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      const targetId = btn.dataset.target;
      panel.querySelectorAll(':scope > .tab-pane').forEach(p => {{
        p.classList.toggle('is-active', p.id === targetId);
      }});
    }});
  }});
}});

// KOL filter pills
document.querySelectorAll('.kol-pill').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.kol-pill').forEach(b => b.classList.remove('is-active'));
    btn.classList.add('is-active');
    const f = btn.dataset.kolFilter;
    document.querySelectorAll('.kol-card').forEach(c => {{
      c.style.display = (f === 'all' || c.dataset.kol === f) ? '' : 'none';
    }});
  }});
}});

// Global live search across stock cards, topics, and KOL posts
const searchEl = document.getElementById('globalSearch');
searchEl.addEventListener('input', () => {{
  const q = searchEl.value.trim().toLowerCase();
  document.querySelectorAll('[data-search]').forEach(el => {{
    const hay = (el.dataset.search || '').toLowerCase() + ' ' + el.textContent.toLowerCase();
    el.style.display = (!q || hay.includes(q)) ? '' : 'none';
  }});
}});

// Click-to-zoom lightbox for all charts, K-lines, and IG stories
const lb = document.getElementById('lightbox');
const lbImg = document.getElementById('lightboxImg');
document.querySelectorAll('.zoomable').forEach(img => {{
  img.addEventListener('click', () => {{
    lbImg.src = img.src;
    lb.classList.add('is-open');
  }});
}});
lb.addEventListener('click', () => lb.classList.remove('is-open'));
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') lb.classList.remove('is-open'); }});

// Low P/E filterable table
const LOW_PE_DATA = {json.dumps(low_pe_clean, ensure_ascii=False)};
function renderLowPe(ind) {{
  const tbody = document.getElementById('lowPeTbody');
  const hint = document.getElementById('peCountHint');
  let list = ind === 'ALL' ? [...LOW_PE_DATA].sort((a,b) => (a.pe||999)-(b.pe||999)).slice(0, 50)
                           : LOW_PE_DATA.filter(x => x.ind === ind).sort((a,b) => (a.pe||999)-(b.pe||999));
  hint.textContent = `顯示 ${{list.length}} 檔`;
  tbody.innerHTML = list.map(x => `
    <tr>
      <td>${{x.code}}</td><td class="fw-bold">${{x.name}}</td><td>${{x.mkt}}</td><td>${{x.ind}}</td>
      <td class="num fw-bold">${{x.pe ?? '—'}}</td><td class="num">${{x.yld ?? '—'}}%</td><td class="num">${{x.pb ?? '—'}}</td>
    </tr>`).join('');
}}
document.getElementById('indFilter').addEventListener('change', e => renderLowPe(e.target.value));
renderLowPe('ALL');
</script>
</body>
</html>"""

    meta = {
        "date": date_compact,
        "rg_count": len(rg_rows),
        "topics_count": len(topics_rows),
        "threads_count": len(threads_rows),
        "ig_count": len(ig_stories),
        "jimmy_video_count": len(jimmy_videos),
        "resonance_count": len(resonances),
        "resonance_stocks": [info["full"] for _, info in resonances[:8]],
    }
    return html_doc, meta


PAGES_BASE_URL = "https://midst0608a-hue.github.io/STOCK"


def publish_briefing_to_docs(html_str: str, date_compact: str, repo_root: str) -> dict:
    """將一頁式日報寫入 GitHub Pages 目錄 (docs/daily/YYYYMMDD.html、docs/index.html、docs/archive.html)。"""
    docs_dir = os.path.join(repo_root, "docs")
    daily_dir = os.path.join(docs_dir, "daily")
    os.makedirs(daily_dir, exist_ok=True)

    # 確保 .nojekyll 存在，讓 GitHub Pages 直接提供靜態 HTML
    nojekyll = os.path.join(docs_dir, ".nojekyll")
    if not os.path.exists(nojekyll):
        with open(nojekyll, "w", encoding="utf-8") as f:
            f.write("")

    daily_path = os.path.join(daily_dir, f"{date_compact}.html")
    with open(daily_path, "w", encoding="utf-8") as f:
        f.write(html_str)

    # 收集所有歷日日報並排序（最新在前）
    all_dates = []
    for fn in os.listdir(daily_dir):
        m = re.match(r"^(\d{8})\.html$", fn)
        if m:
            all_dates.append(m.group(1))
    all_dates = sorted(set(all_dates), reverse=True)

    # 若今日是最新日期，同步更新 docs/index.html
    latest_date = all_dates[0] if all_dates else date_compact
    index_path = os.path.join(docs_dir, "index.html")
    if date_compact == latest_date or not os.path.exists(index_path):
        with open(index_path, "w", encoding="utf-8") as f:
            f.write(html_str)

    # 產出清爽的歷日總覽頁 docs/archive.html
    cards_h = ""
    for i, d in enumerate(all_dates):
        d_pretty = f"{d[:4]}/{d[4:6]}/{d[6:]}"
        badge = '<span class="latest-tag">最新</span>' if i == 0 else ""
        cards_h += (
            f'<a class="day-card" href="./daily/{d}.html">'
            f'<span class="day-date">📊 {d_pretty} 每日戰情日報</span>'
            f'{badge}<span class="day-arrow">開啟閱讀 →</span></a>\n'
        )

    archive_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>每日市場戰情日報｜歷日總覽</title>
<style>
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Microsoft JhengHei","Noto Sans TC",sans-serif; background:#F4F6F9; color:#1A2433; }}
header {{ background:#142841; color:#fff; padding:24px 18px; }}
.inner {{ max-width:780px; margin:0 auto; }}
header h1 {{ margin:0 0 6px; font-size:22px; }}
header p {{ margin:0; font-size:13px; color:rgba(255,255,255,0.78); }}
main {{ max-width:780px; margin:22px auto 60px; padding:0 18px; }}
.top-btn {{ display:inline-block; margin-bottom:18px; background:#F59E0B; color:#111; font-weight:800; text-decoration:none; padding:10px 18px; border-radius:10px; }}
.day-card {{ display:flex; align-items:center; justify-content:space-between; gap:10px; background:#fff; border:1px solid #E2E8F0; border-radius:12px; padding:14px 18px; margin-bottom:10px; text-decoration:none; color:#142841; box-shadow:0 1px 3px rgba(15,23,42,0.04); transition:border-color 0.15s, transform 0.12s; }}
.day-card:hover {{ border-color:#1F4E78; transform:translateY(-1px); }}
.day-date {{ font-size:16px; font-weight:800; }}
.latest-tag {{ background:#FEF2F2; color:#B91C1C; border:1px solid #FCA5A5; font-size:11.5px; font-weight:800; padding:2px 8px; border-radius:99px; }}
.day-arrow {{ font-size:13px; color:#1D4ED8; font-weight:700; margin-left:auto; }}
footer {{ margin-top:26px; font-size:12px; color:#64748B; }}
</style>
</head>
<body>
<header><div class="inner">
  <h1>📚 每日市場戰情日報｜歷日總覽</h1>
  <p>籌碼雷達 × 總經儀表板 × 期交所選擇權 × 市場觀點（僅呈現數據與觀點，不做買賣建議）</p>
</div></header>
<main>
  <a class="top-btn" href="./index.html">⚡ 直接開啟最新一日日報（{latest_date[:4]}/{latest_date[4:6]}/{latest_date[6:]}）→</a>
  {cards_h}
  <footer>最後更新：{dt.datetime.now().strftime('%Y/%m/%d %H:%M')}｜共收錄 {len(all_dates)} 個交易日</footer>
</main>
</body>
</html>"""

    archive_path = os.path.join(docs_dir, "archive.html")
    with open(archive_path, "w", encoding="utf-8") as f:
        f.write(archive_html)

    return {
        "daily_path": daily_path,
        "index_path": index_path,
        "archive_path": archive_path,
        "daily_url": f"{PAGES_BASE_URL}/daily/{date_compact}.html",
        "latest_url": f"{PAGES_BASE_URL}/",
        "archive_url": f"{PAGES_BASE_URL}/archive.html",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="由籌碼雷達 Excel 產生一頁式每日戰情日報 HTML")
    ap.add_argument("--excel", default=None, help="輸入的籌碼雷達 Excel 路徑")
    ap.add_argument("--date", default=(dt.date.today() - dt.timedelta(days=1)).strftime("%Y%m%d"), help="日期 YYYYMMDD")
    ap.add_argument("--out", default=None, help="輸出 HTML 路徑")
    args = ap.parse_args()

    excel_path = args.excel
    if not excel_path:
        for d in [r"C:\Temp\籌碼雷達報表", r"c:\Users\midst\OneDrive\桌面\youanalysis_notes"]:
            cand = os.path.join(d, f"籌碼雷達{args.date}.xlsx")
            if os.path.exists(cand):
                excel_path = cand
                break

    if not excel_path or not os.path.exists(excel_path):
        print(f"找不到 Excel 檔案：{excel_path or args.date}")
        return 1

    html_str, meta = build_briefing_html(excel_path)
    out_path = args.out or os.path.join(
        r"c:\Users\midst\OneDrive\桌面\youanalysis_notes",
        f"籌碼總經日報_{meta['date']}.html",
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html_str)

    print(f"✅ 已產出一頁式戰情日報：{out_path} ({len(html_str):,} 字元)")
    print(f"   紅綠選股 {meta['rg_count']} 檔｜確認話題 {meta['topics_count']} 則｜Threads {meta['threads_count']} 篇｜IG限動 {meta['ig_count']} 則")
    print(f"   🔥 自動偵測多方共振（{meta['resonance_count']} 檔）：{', '.join(meta['resonance_stocks'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
