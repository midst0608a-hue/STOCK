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


def load_spot_price(stock_dir: str) -> tuple[float | None, str]:
    """從 macro_snapshot.csv 讀取最新台股加權收盤價與日期，供選擇權 OI 視窗置中與現價線標示。"""
    snap_path = os.path.join(stock_dir, "macro_snapshot.csv")
    if not os.path.exists(snap_path):
        return None, ""
    try:
        df = pd.read_csv(snap_path, encoding="utf-8-sig")
        tw = df[df["名稱"].astype(str).str.contains("台股加權", na=False)]
        if not tw.empty:
            val = float(tw.iloc[0]["收盤"])
            d = str(tw.iloc[0].get("日期", "")).strip()
            if val > 0:
                return val, d
    except Exception:
        pass
    return None, ""


def compute_effective_support_resistance(
    tbl: pd.DataFrame,
    spot_price: float | None = None,
    band_pct: float = 0.15,
) -> dict:
    """計算近價外有效支撐（Put <= spot）與有效壓力（Call >= spot），同時保留全合約最大未平倉參考。"""
    if tbl.empty:
        return {
            "eff_put_strike": None, "eff_put_oi": 0,
            "eff_call_strike": None, "eff_call_oi": 0,
            "all_max_put_strike": None, "all_max_put_oi": 0,
            "all_max_call_strike": None, "all_max_call_oi": 0,
        }

    all_p_idx = int(tbl["賣權未平倉"].idxmax())
    all_c_idx = int(tbl["買權未平倉"].idxmax())
    all_p_strike = tbl.loc[all_p_idx, "履約價"]
    all_p_oi = int(tbl.loc[all_p_idx, "賣權未平倉"])
    all_c_strike = tbl.loc[all_c_idx, "履約價"]
    all_c_oi = int(tbl.loc[all_c_idx, "買權未平倉"])

    eff_p_strike, eff_p_oi = all_p_strike, all_p_oi
    eff_c_strike, eff_c_oi = all_c_strike, all_c_oi

    if spot_price and spot_price > 0:
        lo_bound = spot_price * (1.0 - band_pct)
        hi_bound = spot_price * (1.0 + band_pct)

        put_band = tbl[(tbl["履約價"] <= spot_price) & (tbl["履約價"] >= lo_bound) & (tbl["賣權未平倉"] > 0)]
        if put_band.empty:
            put_band = tbl[(tbl["履約價"] <= spot_price) & (tbl["賣權未平倉"] > 0)]
        if not put_band.empty:
            idx = int(put_band["賣權未平倉"].idxmax())
            eff_p_strike = put_band.loc[idx, "履約價"]
            eff_p_oi = int(put_band.loc[idx, "賣權未平倉"])

        call_band = tbl[(tbl["履約價"] >= spot_price) & (tbl["履約價"] <= hi_bound) & (tbl["買權未平倉"] > 0)]
        if call_band.empty:
            call_band = tbl[(tbl["履約價"] >= spot_price) & (tbl["買權未平倉"] > 0)]
        if not call_band.empty:
            idx = int(call_band["買權未平倉"].idxmax())
            eff_c_strike = call_band.loc[idx, "履約價"]
            eff_c_oi = int(call_band.loc[idx, "買權未平倉"])

    return {
        "eff_put_strike": int(eff_p_strike) if float(eff_p_strike).is_integer() else eff_p_strike,
        "eff_put_oi": eff_p_oi,
        "eff_call_strike": int(eff_c_strike) if float(eff_c_strike).is_integer() else eff_c_strike,
        "eff_call_oi": eff_c_oi,
        "all_max_put_strike": int(all_p_strike) if float(all_p_strike).is_integer() else all_p_strike,
        "all_max_put_oi": all_p_oi,
        "all_max_call_strike": int(all_c_strike) if float(all_c_strike).is_integer() else all_c_strike,
        "all_max_call_oi": all_c_oi,
    }


def select_core_strikes_for_chart(
    tbl: pd.DataFrame,
    max_rows: int = 26,
    spot_price: float | None = None,
    is_weekly: bool = True,
) -> pd.DataFrame:
    """以大盤現價為中心上下對稱挑選最核心履約價（排除極遠價外與低量50點雜訊，確保上下有效撐壓都完整呈現）。"""
    if len(tbl) <= max_rows:
        return tbl.copy().reset_index(drop=True)

    df = tbl.copy().sort_values("履約價").reset_index(drop=True)
    df["_total"] = df["賣權未平倉"] + df["買權未平倉"]

    if spot_price and spot_price > 0:
        band_pct = 0.065 if is_weekly else 0.12
        lo_s = spot_price * (1.0 - band_pct)
        hi_s = spot_price * (1.0 + band_pct)
        in_band = df[(df["履約價"] >= lo_s) & (df["履約價"] <= hi_s)].copy()
        if len(in_band) >= 8:
            below = in_band[in_band["履約價"] <= spot_price].copy()
            above = in_band[in_band["履約價"] > spot_price].copy()

            def _pick_side(side_df: pd.DataFrame, limit: int, prefer_col: str, near_top: bool) -> list[int]:
                if len(side_df) <= limit:
                    return side_df.index.tolist()
                chosen: set[int] = set()
                for idx in side_df.nlargest(min(6, limit), prefer_col).index:
                    chosen.add(int(idx))
                for idx in side_df.nlargest(min(4, limit), "_total").index:
                    if len(chosen) < limit:
                        chosen.add(int(idx))
                hundreds = side_df[side_df["履約價"] % 100 == 0]
                near_pool = hundreds if len(hundreds) >= 4 else side_df
                near_sorted = near_pool.sort_values("履約價", ascending=not near_top)
                for idx in near_sorted.index:
                    if len(chosen) >= limit:
                        break
                    chosen.add(int(idx))
                for idx in side_df.sort_values("_total", ascending=False).index:
                    if len(chosen) >= limit:
                        break
                    chosen.add(int(idx))
                return sorted(chosen)

            half = max_rows // 2
            b_lim = min(len(below), half)
            a_lim = min(len(above), max_rows - b_lim)
            if a_lim < max_rows - b_lim:
                b_lim = min(len(below), max_rows - a_lim)

            picked = _pick_side(below, b_lim, "賣權未平倉", near_top=True) + _pick_side(above, a_lim, "買權未平倉", near_top=False)
            out = df.loc[sorted(set(picked))].drop(columns=["_total"]).reset_index(drop=True)
            return out

    total_oi = df["_total"]
    weighted_center = (df["履約價"] * total_oi).sum() / max(total_oi.sum(), 1)
    center_idx = int((df["履約價"] - weighted_center).abs().idxmin())
    max_put_idx = int(df["賣權未平倉"].idxmax())
    max_call_idx = int(df["買權未平倉"].idxmax())

    half = max_rows // 2
    lo = max(0, min(center_idx - half, max_put_idx - 2, max_call_idx - 2))
    hi = min(len(df), max(lo + max_rows, max_put_idx + 3, max_call_idx + 3))
    if hi - lo > max_rows:
        top_idx = sorted(total_oi.nlargest(max_rows).index.tolist())
        return df.iloc[top_idx].drop(columns=["_total"]).reset_index(drop=True)
    return df.iloc[lo:hi].drop(columns=["_total"]).reset_index(drop=True)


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
    spot_price: float | None = None,
    spot_date: str = "",
    is_weekly: bool = True,
) -> dict:
    """繪製中間履約價、左紅 Put / 右綠 Call 雙向未平倉量分布圖，並標示大盤現價虛線與近價外有效撐壓。"""
    band_pct = 0.08 if is_weekly else 0.15
    sr = compute_effective_support_resistance(tbl, spot_price=spot_price, band_pct=band_pct)

    chart_df = select_core_strikes_for_chart(tbl, max_rows=26, spot_price=spot_price, is_weekly=is_weekly)
    chart_df = chart_df.sort_values("履約價", ascending=True).reset_index(drop=True)

    strikes = chart_df["履約價"].tolist()
    put_ois = chart_df["賣權未平倉"].astype(int).tolist()
    call_ois = chart_df["買權未平倉"].astype(int).tolist()
    put_diffs = chart_df["賣權增減"].tolist()
    call_diffs = chart_df["買權增減"].tolist()

    n = len(chart_df)
    y_pos = list(range(n))

    eff_put_strike = sr["eff_put_strike"]
    eff_put_oi = sr["eff_put_oi"]
    eff_call_strike = sr["eff_call_strike"]
    eff_call_oi = sr["eff_call_oi"]

    max_put_val = max(put_ois) if put_ois else 0
    max_call_val = max(call_ois) if call_ois else 0
    max_side = max(max_put_val, max_call_val, 1)
    gap = max_side * 0.15
    x_lim = max_side * 1.50 + gap

    fig_h = max(6.4, n * 0.35 + 1.9)
    fig, ax = plt.subplots(figsize=(11.8, fig_h))
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FAFBFC")

    put_colors = [
        "#B71C1C" if (strikes[i] == eff_put_strike and put_ois[i] > 0) else "#E53935"
        for i in range(n)
    ]
    call_colors = [
        "#1B5E20" if (strikes[i] == eff_call_strike and call_ois[i] > 0) else "#2E7D32"
        for i in range(n)
    ]

    ax.barh(y_pos, [-v for v in put_ois], left=[-gap] * n, height=0.66, color=put_colors, alpha=0.9, edgecolor="none", zorder=2)
    ax.barh(y_pos, call_ois, left=[gap] * n, height=0.66, color=call_colors, alpha=0.9, edgecolor="none", zorder=2)

    ax.axvspan(-gap * 0.92, gap * 0.92, color="#EDF2F7", zorder=0)
    ax.axvline(-gap, color="#CBD5E1", linewidth=0.9, zorder=1)
    ax.axvline(gap, color="#CBD5E1", linewidth=0.9, zorder=1)

    # 繪製「目前大盤現價」水平虛線（線上看綠壓、線下看紅撐）
    if spot_price and spot_price > 0 and n >= 2:
        y_spot = None
        if spot_price <= strikes[0]:
            y_spot = -0.45
        elif spot_price >= strikes[-1]:
            y_spot = n - 0.55
        else:
            for k in range(n - 1):
                if strikes[k] <= spot_price <= strikes[k + 1]:
                    # 放在兩履約價正中間，避免虛線壓到履約價文字或長條數字
                    y_spot = k + 0.5
                    break
        if y_spot is not None:
            ax.axhline(y_spot, color="#D97706", linestyle="--", linewidth=1.8, zorder=4, alpha=0.95)
            spot_tag = f"目前大盤 {spot_price:,.0f}" + (f" ({spot_date[5:]})" if len(spot_date) >= 10 else "")
            ax.text(
                -x_lim * 0.96, y_spot + 0.08,
                f"▼ {spot_tag}｜線下看紅撐 (Put)",
                ha="left", va="bottom", fontsize=8.3, fontweight="bold", color="#B45309",
                bbox=dict(boxstyle="round,pad=0.22", facecolor="#FFFBEB", edgecolor="#F59E0B", linewidth=0.9, alpha=0.95),
                zorder=5,
            )
            ax.text(
                x_lim * 0.96, y_spot + 0.08,
                "線上看綠壓 (Call) ▲",
                ha="right", va="bottom", fontsize=8.3, fontweight="bold", color="#14532D",
                bbox=dict(boxstyle="round,pad=0.22", facecolor="#F0FDF4", edgecolor="#22C55E", linewidth=0.9, alpha=0.95),
                zorder=5,
            )

    for i in range(n):
        sp = strikes[i]
        p_val, c_val = put_ois[i], call_ois[i]
        is_eff_p = (sp == eff_put_strike and p_val > 0)
        is_eff_c = (sp == eff_call_strike and c_val > 0)

        sp_weight = "bold" if (is_eff_p or is_eff_c) else "normal"
        sp_color = "#1F4E78" if (is_eff_p or is_eff_c) else "#2D3748"
        ax.text(0, i, f"{sp:,}", ha="center", va="center", fontsize=9.1, fontweight=sp_weight, color=sp_color, zorder=3)

        if p_val > 0 or (put_diffs[i] is not None and not pd.isna(put_diffs[i]) and int(put_diffs[i]) != 0):
            p_txt = f"{'★撐 ' if is_eff_p else ''}{p_val:,}{_fmt_diff(put_diffs[i])}"
            ax.text(
                -gap - p_val - max_side * 0.018, i, p_txt,
                ha="right", va="center",
                fontsize=8.6 if is_eff_p else 7.9,
                fontweight="bold" if is_eff_p else "normal",
                color="#991B1B" if is_eff_p else "#4A5568",
                zorder=3,
            )

        if c_val > 0 or (call_diffs[i] is not None and not pd.isna(call_diffs[i]) and int(call_diffs[i]) != 0):
            c_txt = f"{c_val:,}{_fmt_diff(call_diffs[i])}{' 壓★' if is_eff_c else ''}"
            ax.text(
                gap + c_val + max_side * 0.018, i, c_txt,
                ha="left", va="center",
                fontsize=8.6 if is_eff_c else 7.9,
                fontweight="bold" if is_eff_c else "normal",
                color="#14532D" if is_eff_c else "#4A5568",
                zorder=3,
            )

    put_hdr = f"◀ 賣權 (Put) 未平倉  [有效支撐: {eff_put_strike:,}P = {eff_put_oi:,} 口]" if eff_put_strike else "◀ 賣權 (Put) 未平倉"
    call_hdr = f"買權 (Call) 未平倉 ▶  [有效壓力: {eff_call_strike:,}C = {eff_call_oi:,} 口]" if eff_call_strike else "買權 (Call) 未平倉 ▶"
    ax.text(-gap - max_side * 0.56, n - 0.12, put_hdr, ha="center", va="bottom", fontsize=9.6, fontweight="bold", color="#B71C1C")
    ax.text(0, n - 0.12, "履約價", ha="center", va="bottom", fontsize=9.4, fontweight="bold", color="#1F4E78")
    ax.text(gap + max_side * 0.56, n - 0.12, call_hdr, ha="center", va="bottom", fontsize=9.6, fontweight="bold", color="#1B5E20")

    ax.set_xlim(-x_lim, x_lim)
    ax.set_ylim(-0.75, n + 0.62)
    ax.set_yticks([])
    ax.set_xticks([])
    for spine in ("top", "right", "left", "bottom"):
        ax.spines[spine].set_visible(False)

    fig.suptitle(title, fontsize=13.5, fontweight="bold", color="#1F4E78", y=0.978)
    fig.text(0.5, 0.938, subtitle, ha="center", va="top", fontsize=9.0, color="#5A6B7C")
    fig.tight_layout(rect=[0, 0.01, 1, 0.91])
    fig.savefig(out_path, dpi=170)
    plt.close(fig)

    return {
        "max_put_strike": eff_put_strike,
        "max_put_oi": eff_put_oi,
        "max_call_strike": eff_call_strike,
        "max_call_oi": eff_call_oi,
        "all_max_put_strike": sr["all_max_put_strike"],
        "all_max_put_oi": sr["all_max_put_oi"],
        "all_max_call_strike": sr["all_max_call_strike"],
        "all_max_call_oi": sr["all_max_call_oi"],
        "spot_price": spot_price,
        "put_total": int(tbl["賣權未平倉"].sum()),
        "call_total": int(tbl["買權未平倉"].sum()),
    }


def load_latest_local_snapshot(stock_dir: str) -> tuple[str | None, pd.DataFrame | None]:
    """讀取本地 oi_snapshots 中最新一份快照（供 --redraw-only 使用）。"""
    snap_dir = os.path.join(stock_dir, "oi_snapshots")
    files = sorted(glob.glob(os.path.join(snap_dir, "oi_*.csv")))
    if not files:
        return None, None
    latest_path = files[-1]
    m = re.search(r"oi_(\d{8})\.csv$", os.path.basename(latest_path))
    if not m:
        return None, None
    try:
        return m.group(1), pd.read_csv(latest_path, encoding="utf-8-sig")
    except Exception:
        return None, None


def update_oi_charts(stock_dir: str = BASE, redraw_only: bool = False) -> tuple[bool, str, dict]:
    """完整執行：抓取快照 -> 算增減 -> 產出週選/月選 CSV 與 PNG（含大盤現價虛線與近價外有效撐壓）。"""
    if redraw_only:
        latest_date, cur_df = load_latest_local_snapshot(stock_dir)
        msg = f"使用本地快照 {latest_date} 重新繪圖" if latest_date else "失敗：找不到本地 OI 快照"
    else:
        latest_date, cur_df, msg = fetch_txo_oi_snapshot(stock_dir)
        if cur_df is None or latest_date is None:
            return False, msg, {}

    if cur_df is None or latest_date is None:
        return False, msg, {}

    prev_date, prev_df = load_previous_snapshot(stock_dir, latest_date)
    weekly_cm, monthly_cm = pick_weekly_and_monthly_contracts(cur_df)
    spot_price, spot_date = load_spot_price(stock_dir)

    date_fmt = f"{latest_date[:4]}/{latest_date[4:6]}/{latest_date[6:]}"
    prev_fmt = f"{prev_date[:4]}/{prev_date[4:6]}/{prev_date[6:]}" if prev_date else "首次快照（尚無前日對比）"
    spot_note = f"｜台股現價：{spot_price:,.0f}" if spot_price else ""

    meta = {
        "date": latest_date,
        "date_fmt": date_fmt,
        "prev_date": prev_date,
        "prev_date_fmt": prev_fmt,
        "spot_price": spot_price,
        "spot_date": spot_date,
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
            subtitle=f"資料日期：{date_fmt}｜增減對比：{prev_fmt}{spot_note}｜來源：期交所 TAIFEX OpenAPI（僅呈現數據，不做買賣建議）",
            out_path=w_png,
            spot_price=spot_price,
            spot_date=spot_date,
            is_weekly=True,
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
            subtitle=f"資料日期：{date_fmt}｜增減對比：{prev_fmt}{spot_note}｜來源：期交所 TAIFEX OpenAPI（僅呈現數據，不做買賣建議）",
            out_path=m_png,
            spot_price=spot_price,
            spot_date=spot_date,
            is_weekly=False,
        )
        meta["monthly_stats"] = m_stats

    meta_path = os.path.join(stock_dir, "options_oi_meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    summary = (
        f"{msg}｜週選 {weekly_cm} (有效撐={meta.get('weekly_stats', {}).get('max_put_strike')}P, "
        f"有效壓={meta.get('weekly_stats', {}).get('max_call_strike')}C)｜"
        f"月選 {monthly_cm} (有效撐={meta.get('monthly_stats', {}).get('max_put_strike')}P, "
        f"有效壓={meta.get('monthly_stats', {}).get('max_call_strike')}C)"
    )
    print(summary)
    return True, summary, meta


if __name__ == "__main__":
    redraw = "--redraw-only" in sys.argv
    ok, summary, _ = update_oi_charts(BASE, redraw_only=redraw)
    raise SystemExit(0 if ok else 1)
