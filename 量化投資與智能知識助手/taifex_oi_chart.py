# -*- coding: utf-8 -*-
"""
期交所 TAIFEX 臺指選擇權（TXO）履約價未平倉量（OI）分布圖與每日快照模組
=======================================================================
資料來源：期交所 OpenAPI DailyMarketReportOpt
  https://openapi.taifex.com.tw/v1/DailyMarketReportOpt

功能：
  1. 抓取最新交易日「一般」交易時段之 TXO 各到期別、各履約價買權/賣權未平倉量
  2. 每日儲存一份完整快照至 oi_snapshots/oi_YYYYMMDD.csv（便於隔日計算增減口數）
  3. 自動選出主力「週選」與「月選」合約，比對前一個快照交易日算出增減口數
  4. 產出兩份表格 CSV（options_oi_weekly.csv、options_oi_monthly.csv）
     欄位：履約價、賣權未平倉、賣權增減、買權未平倉、買權增減
  5. 產出兩張雙向橫條圖 PNG（options_oi_weekly.png、options_oi_monthly.png）：
     - 中間為履約價
     - 左側紅色長條＝賣權（Put）未平倉量，標示口數與 [+增/-減]
     - 右側綠色長條＝買權（Call）未平倉量，標示口數與 [+增/-減]
     - 醒目標示賣權／買權最大未平倉履約價

只呈現數據與分布，不構成買賣建議。
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties, fontManager
import pandas as pd
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE = os.path.dirname(os.path.abspath(__file__))
TAIFEX_OPT_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportOpt"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def _setup_cjk_font():
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        r"C:\Windows\Fonts\msjh.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\mingliu.ttc",
    ]
    for fp in candidates:
        if os.path.exists(fp):
            try:
                fontManager.addfont(fp)
                prop = FontProperties(fname=fp)
                plt.rcParams["font.family"] = [prop.get_name(), "Microsoft JhengHei", "DejaVu Sans"]
                return prop
            except Exception:
                pass
    plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans CJK TC", "PingFang TC", "DejaVu Sans"]
    return None


_setup_cjk_font()
plt.rcParams["axes.unicode_minus"] = False


def _to_int(val) -> int:
    s = str(val or "").replace(",", "").strip()
    if not s or s == "-":
        return 0
    try:
        return int(float(s))
    except Exception:
        return 0


def _to_strike(val) -> float:
    s = str(val or "").replace(",", "").strip()
    try:
        return float(s)
    except Exception:
        return 0.0


def fetch_txo_oi_snapshot(stock_dir: str = BASE) -> tuple[str | None, pd.DataFrame | None, str]:
    """抓取期交所 OpenAPI 最新 TXO 一般盤未平倉量並儲存每日快照。"""
    snap_dir = os.path.join(stock_dir, "oi_snapshots")
    os.makedirs(snap_dir, exist_ok=True)

    try:
        resp = requests.get(TAIFEX_OPT_URL, headers=HEADERS, timeout=30, verify=False)
        resp.raise_for_status()
        raw = resp.json()
    except Exception as exc:
        return None, None, f"失敗：無法連線期交所 OpenAPI（{exc}）"

    if not isinstance(raw, list) or not raw:
        return None, None, "失敗：期交所 OpenAPI 回傳空資料"

    # 彙總 TXO 一般時段之買權/賣權未平倉量
    agg: dict[tuple[str, str, float], list[int]] = {}
    dates_seen = set()

    for row in raw:
        if str(row.get("Contract", "")).strip() != "TXO":
            continue
        session = str(row.get("TradingSession", "")).strip()
        if session and session != "一般":
            continue
        date_str = str(row.get("Date", "")).strip()
        cm = str(row.get("ContractMonth(Week)", "")).strip()
        cp = str(row.get("CallPut", "")).strip()
        strike = _to_strike(row.get("StrikePrice"))
        oi = _to_int(row.get("OpenInterest"))
        if not date_str or not cm or strike <= 0:
            continue
        dates_seen.add(date_str)
        key = (date_str, cm, strike)
        if key not in agg:
            agg[key] = [0, 0]  # [PutOI, CallOI]
        if cp in ("賣權", "Put", "P"):
            agg[key][0] += oi
        elif cp in ("買權", "Call", "C"):
            agg[key][1] += oi

    if not agg or not dates_seen:
        return None, None, "失敗：解析不到 TXO 一般盤未平倉資料"

    latest_date = max(dates_seen)
    rows = []
    for (d, cm, strike), (put_oi, call_oi) in agg.items():
        if d != latest_date:
            continue
        if put_oi == 0 and call_oi == 0:
            continue
        strike_fmt = int(strike) if strike.is_integer() else strike
        rows.append({
            "Date": d,
            "ContractMonth": cm,
            "StrikePrice": strike_fmt,
            "PutOI": put_oi,
            "CallOI": call_oi,
        })

    if not rows:
        return None, None, f"失敗：{latest_date} 無有效 TXO 未平倉資料"

    df = pd.DataFrame(rows).sort_values(["ContractMonth", "StrikePrice"]).reset_index(drop=True)
    snap_path = os.path.join(snap_dir, f"oi_{latest_date}.csv")
    df.to_csv(snap_path, index=False, encoding="utf-8-sig")
    return latest_date, df, f"成功：取得 {latest_date} TXO 未平倉快照（{len(df)} 列），已存至 {os.path.basename(snap_path)}"


def load_previous_snapshot(stock_dir: str, current_date: str) -> tuple[str | None, pd.DataFrame | None]:
    """讀取嚴格早於 current_date 的最近一份快照 CSV，供計算較前一日增減。"""
    snap_dir = os.path.join(stock_dir, "oi_snapshots")
    files = sorted(glob.glob(os.path.join(snap_dir, "oi_*.csv")))
    prev_candidates = []
    for f in files:
        m = re.search(r"oi_(\d{8})\.csv$", os.path.basename(f))
        if m and m.group(1) < current_date:
            prev_candidates.append((m.group(1), f))
    if not prev_candidates:
        return None, None
    prev_date, prev_path = prev_candidates[-1]
    try:
        return prev_date, pd.read_csv(prev_path, encoding="utf-8-sig")
    except Exception:
        return None, None


def pick_weekly_and_monthly_contracts(df: pd.DataFrame) -> tuple[str | None, str | None]:
    """從所有 TXO 到期別中自動挑選主力週選與主力月選合約代碼。"""
    totals = df.groupby("ContractMonth")[["PutOI", "CallOI"]].sum()
    totals["TotalOI"] = totals["PutOI"] + totals["CallOI"]

    weekly_cands = [cm for cm in totals.index if re.match(r"^\d{6}[WF]\d$", str(cm))]
    monthly_cands = sorted([cm for cm in totals.index if re.match(r"^\d{6}$", str(cm))])

    weekly = None
    if weekly_cands:
        # 優先選總未平倉量最大的週選合約（如 202612W2，結算日當天自動切換下一主力週選）
        weekly = max(weekly_cands, key=lambda cm: int(totals.loc[cm, "TotalOI"]))

    monthly = None
    if monthly_cands:
        # 從最近兩個月選中取總未平倉量較大者（確保月選結算日當天切換順暢）
        front_two = monthly_cands[:2]
        monthly = max(front_two, key=lambda cm: int(totals.loc[cm, "TotalOI"]))

    return weekly, monthly


def build_contract_table(
    cur_df: pd.DataFrame,
    prev_df: pd.DataFrame | None,
    contract_month: str,
) -> pd.DataFrame:
    """產出單一到期別的完整履約價表格（含較前一日增減口數）。"""
    sub_cur = cur_df[cur_df["ContractMonth"] == contract_month][["StrikePrice", "PutOI", "CallOI"]].copy()
    sub_cur = sub_cur.sort_values("StrikePrice").reset_index(drop=True)

    prev_map: dict[float, tuple[int, int]] = {}
    has_prev = False
    if prev_df is not None and not prev_df.empty:
        sub_prev = prev_df[prev_df["ContractMonth"] == contract_month]
        if not sub_prev.empty:
            has_prev = True
            for _, r in sub_prev.iterrows():
                prev_map[float(r["StrikePrice"])] = (int(r["PutOI"]), int(r["CallOI"]))

    records = []
    for _, r in sub_cur.iterrows():
        sp = r["StrikePrice"]
        put_oi = int(r["PutOI"])
        call_oi = int(r["CallOI"])
        if has_prev:
            p_old, c_old = prev_map.get(float(sp), (0, 0))
            put_diff = put_oi - p_old
            call_diff = call_oi - c_old
        else:
            put_diff = None
            call_diff = None
        records.append({
            "履約價": int(sp) if float(sp).is_integer() else sp,
            "賣權未平倉": put_oi,
            "賣權增減": put_diff,
            "買權未平倉": call_oi,
            "買權增減": call_diff,
        })

    return pd.DataFrame(records)


def select_core_strikes_for_chart(tbl: pd.DataFrame, max_rows: int = 26) -> pd.DataFrame:
    """挑選最核心的履約價區間繪圖（保留最大賣權與最大買權履約價與周圍集中區）。"""
    if len(tbl) <= max_rows:
        return tbl.copy().reset_index(drop=True)

    total_oi = tbl["賣權未平倉"] + tbl["買權未平倉"]
    # 以加權平均履約價為中心，同時確保涵蓋最大 Put 與最大 Call 履約價
    weighted_center = (tbl["履約價"] * total_oi).sum() / max(total_oi.sum(), 1)
    center_idx = int((tbl["履約價"] - weighted_center).abs().idxmin())
    max_put_idx = int(tbl["賣權未平倉"].idxmax())
    max_call_idx = int(tbl["買權未平倉"].idxmax())

    half = max_rows // 2
    lo = max(0, min(center_idx - half, max_put_idx - 2, max_call_idx - 2))
    hi = min(len(tbl), max(lo + max_rows, max_put_idx + 3, max_call_idx + 3))
    if hi - lo > max_rows:
        # 過濾極低量外圍履約價，優先保留高量列
        top_idx = sorted(total_oi.nlargest(max_rows).index.tolist())
        return tbl.iloc[top_idx].reset_index(drop=True)
    return tbl.iloc[lo:hi].reset_index(drop=True)


def _fmt_diff(val) -> str:
    if val is None or pd.isna(val):
        return ""
    iv = int(val)
    return f" [{iv:+,}]"


def draw_oi_distribution_chart(
    tbl: pd.DataFrame,
    title: str,
    subtitle: str,
    out_path: str,
) -> dict:
    """繪製中間履約價、左紅 Put / 右綠 Call 雙向未平倉量分布圖。"""
    chart_df = select_core_strikes_for_chart(tbl, max_rows=26)
    chart_df = chart_df.sort_values("履約價", ascending=True).reset_index(drop=True)

    strikes = chart_df["履約價"].tolist()
    put_ois = chart_df["賣權未平倉"].astype(int).tolist()
    call_ois = chart_df["買權未平倉"].astype(int).tolist()
    put_diffs = chart_df["賣權增減"].tolist()
    call_diffs = chart_df["買權增減"].tolist()

    n = len(chart_df)
    y_pos = list(range(n))

    max_put_val = max(put_ois) if put_ois else 0
    max_call_val = max(call_ois) if call_ois else 0
    max_put_strike = strikes[put_ois.index(max_put_val)] if put_ois else None
    max_call_strike = strikes[call_ois.index(max_call_val)] if call_ois else None

    max_side = max(max_put_val, max_call_val, 1)
    # 預留中間履約價文字帶寬度 + 左右文字標籤空間
    gap = max_side * 0.14
    x_lim = max_side * 1.48 + gap

    fig_h = max(6.2, n * 0.34 + 1.8)
    fig, ax = plt.subplots(figsize=(11.5, fig_h))
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FAFBFC")

    # 繪製左側紅色 Put 長條與右側綠色 Call 長條
    put_colors = ["#B71C1C" if v == max_put_val and v > 0 else "#E53935" for v in put_ois]
    call_colors = ["#1B5E20" if v == max_call_val and v > 0 else "#2E7D32" for v in call_ois]

    ax.barh(y_pos, [-v for v in put_ois], left=[-gap] * n, height=0.68, color=put_colors, alpha=0.9, edgecolor="none")
    ax.barh(y_pos, call_ois, left=[gap] * n, height=0.68, color=call_colors, alpha=0.9, edgecolor="none")

    # 中間履約價背景帶
    ax.axvspan(-gap * 0.92, gap * 0.92, color="#EDF2F7", zorder=0)
    ax.axvline(-gap, color="#CBD5E1", linewidth=0.9)
    ax.axvline(gap, color="#CBD5E1", linewidth=0.9)

    for i in range(n):
        sp = strikes[i]
        p_val, c_val = put_ois[i], call_ois[i]
        is_max_p = (p_val == max_put_val and p_val > 0)
        is_max_c = (c_val == max_call_val and c_val > 0)

        # 中間履約價數字
        sp_weight = "bold" if (is_max_p or is_max_c) else "normal"
        sp_color = "#1F4E78" if (is_max_p or is_max_c) else "#2D3748"
        ax.text(0, i, f"{sp:,}", ha="center", va="center", fontsize=9.2, fontweight=sp_weight, color=sp_color)

        # 左側 Put 數值 + [增減]
        if p_val > 0 or (put_diffs[i] is not None and not pd.isna(put_diffs[i]) and int(put_diffs[i]) != 0):
            p_txt = f"{'★ ' if is_max_p else ''}{p_val:,}{_fmt_diff(put_diffs[i])}"
            ax.text(
                -gap - p_val - max_side * 0.018, i, p_txt,
                ha="right", va="center",
                fontsize=8.6 if is_max_p else 8.0,
                fontweight="bold" if is_max_p else "normal",
                color="#991B1B" if is_max_p else "#4A5568",
            )

        # 右側 Call 數值 + [增減]
        if c_val > 0 or (call_diffs[i] is not None and not pd.isna(call_diffs[i]) and int(call_diffs[i]) != 0):
            c_txt = f"{c_val:,}{_fmt_diff(call_diffs[i])}{' ★' if is_max_c else ''}"
            ax.text(
                gap + c_val + max_side * 0.018, i, c_txt,
                ha="left", va="center",
                fontsize=8.6 if is_max_c else 8.0,
                fontweight="bold" if is_max_c else "normal",
                color="#14532D" if is_max_c else "#4A5568",
            )

    # 頂部左右圖例標示
    ax.text(-gap - max_side * 0.55, n - 0.15, f"◀ 賣權 (Put) 未平倉  [最大: {max_put_strike:,}P = {max_put_val:,} 口]",
            ha="center", va="bottom", fontsize=9.8, fontweight="bold", color="#B71C1C")
    ax.text(0, n - 0.15, "履約價", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#1F4E78")
    ax.text(gap + max_side * 0.55, n - 0.15, f"買權 (Call) 未平倉 ▶  [最大: {max_call_strike:,}C = {max_call_val:,} 口]",
            ha="center", va="bottom", fontsize=9.8, fontweight="bold", color="#1B5E20")

    ax.set_xlim(-x_lim, x_lim)
    ax.set_ylim(-0.7, n + 0.55)
    ax.set_yticks([])
    ax.set_xticks([])
    for spine in ("top", "right", "left", "bottom"):
        ax.spines[spine].set_visible(False)

    fig.suptitle(title, fontsize=13.5, fontweight="bold", color="#1F4E78", y=0.975)
    fig.text(0.5, 0.935, subtitle, ha="center", va="top", fontsize=9.2, color="#5A6B7C")
    fig.tight_layout(rect=[0, 0.01, 1, 0.91])
    fig.savefig(out_path, dpi=170)
    plt.close(fig)

    return {
        "max_put_strike": max_put_strike,
        "max_put_oi": max_put_val,
        "max_call_strike": max_call_strike,
        "max_call_oi": max_call_val,
        "put_total": int(tbl["賣權未平倉"].sum()),
        "call_total": int(tbl["買權未平倉"].sum()),
    }


def update_oi_charts(stock_dir: str = BASE) -> tuple[bool, str, dict]:
    """完整執行：抓取快照 -> 算增減 -> 產出週選/月選 CSV 與 PNG。"""
    latest_date, cur_df, msg = fetch_txo_oi_snapshot(stock_dir)
    if cur_df is None or latest_date is None:
        return False, msg, {}

    prev_date, prev_df = load_previous_snapshot(stock_dir, latest_date)
    weekly_cm, monthly_cm = pick_weekly_and_monthly_contracts(cur_df)

    date_fmt = f"{latest_date[:4]}/{latest_date[4:6]}/{latest_date[6:]}"
    prev_fmt = f"{prev_date[:4]}/{prev_date[4:6]}/{prev_date[6:]}" if prev_date else "首次快照（尚無前日對比）"

    meta = {
        "date": latest_date,
        "date_fmt": date_fmt,
        "prev_date": prev_date,
        "prev_date_fmt": prev_fmt,
        "weekly_contract": weekly_cm,
        "monthly_contract": monthly_cm,
    }

    if weekly_cm:
        w_tbl = build_contract_table(cur_df, prev_df, weekly_cm)
        w_csv = os.path.join(stock_dir, "options_oi_weekly.csv")
        w_png = os.path.join(stock_dir, "options_oi_weekly.png")
        w_tbl.to_csv(w_csv, index=False, encoding="utf-8-sig")
        w_stats = draw_oi_distribution_chart(
            w_tbl,
            title=f"臺指選擇權【週選 {weekly_cm}】各履約價未平倉量分布",
            subtitle=f"資料日期：{date_fmt}｜增減對比：{prev_fmt}｜來源：期交所 TAIFEX OpenAPI（僅呈現數據，不做買賣建議）",
            out_path=w_png,
        )
        meta["weekly_stats"] = w_stats

    if monthly_cm:
        m_tbl = build_contract_table(cur_df, prev_df, monthly_cm)
        m_csv = os.path.join(stock_dir, "options_oi_monthly.csv")
        m_png = os.path.join(stock_dir, "options_oi_monthly.png")
        m_tbl.to_csv(m_csv, index=False, encoding="utf-8-sig")
        m_stats = draw_oi_distribution_chart(
            m_tbl,
            title=f"臺指選擇權【月選 {monthly_cm}】各履約價未平倉量分布",
            subtitle=f"資料日期：{date_fmt}｜增減對比：{prev_fmt}｜來源：期交所 TAIFEX OpenAPI（僅呈現數據，不做買賣建議）",
            out_path=m_png,
        )
        meta["monthly_stats"] = m_stats

    meta_path = os.path.join(stock_dir, "options_oi_meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    summary = (
        f"{msg}｜週選 {weekly_cm} (最大P={meta.get('weekly_stats', {}).get('max_put_strike')}, "
        f"最大C={meta.get('weekly_stats', {}).get('max_call_strike')})｜"
        f"月選 {monthly_cm} (最大P={meta.get('monthly_stats', {}).get('max_put_strike')}, "
        f"最大C={meta.get('monthly_stats', {}).get('max_call_strike')})"
    )
    print(summary)
    return True, summary, meta


if __name__ == "__main__":
    ok, summary, _ = update_oi_charts(BASE)
    raise SystemExit(0 if ok else 1)
