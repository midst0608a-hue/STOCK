# -*- coding: utf-8 -*-
"""
總經儀表板原型 v1 — STOCK 專案
================================
目的：把大盤要看的總經資訊集中在一頁，只呈現數據與位置，不做買賣建議。

包含（2026-12-10 使用者確認的清單）：
  大盤：國際盤勢、選擇權變化、技術分析區間上下緣、恐慌指標、
        貨幣供給額 M2-M1B、匯率變化
  個股層面的成交量、技術點位、MACD、市場話題不在此檔，
  留在回測與話題模組。

資料來源與更新頻率：
  - 日頻（yfinance）：台股加權 ^TWII、S&P500 ^GSPC、Nasdaq ^IXIC、
    道瓊 ^DJI、費半 ^SOX、日經 ^N225、恆生 ^HSI、
    恐慌 VIX ^VIX、美元兌台幣 TWD=X、美元指數 DX-Y.NYB、日圓 JPY=X
  - 月頻／需手動更新：M2-M1B（央行每月公布，見下方說明）
  - 日頻／需官方開放資料：台指選擇權 P/C、未平倉量、最大未平倉履約價
    （期交所 TAIFEX 開放資料，yfinance 沒有，需另外接）

用法：
    python3 macro_dashboard.py
    python3 macro_dashboard.py --days 90
輸出：終端機表格 + ~/workspace/stock/macro_snapshot.csv
      + ~/workspace/stock/macro_snapshot.md
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime

import numpy as np
import pandas as pd
import yfinance as yf

# --------------------------------------------------------------------------
# 設定
# --------------------------------------------------------------------------
INDICES = {
    "^TWII": "台股加權",
    "^GSPC": "S&P 500",
    "^IXIC": "Nasdaq",
    "^DJI": "道瓊",
    "^SOX": "費城半導體",
    "^N225": "日經 225",
    "^HSI": "恆生",
}
FEAR = {
    "^VIX": "VIX 恐慌指數",
}
FX = {
    "TWD=X": "美元兌台幣",
    "DX-Y.NYB": "美元指數 DXY",
    "JPY=X": "美元兌日圓",
}

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
os.makedirs(CACHE_DIR, exist_ok=True)


def fetch_close(ticker: str, days: int = 120) -> pd.Series:
    """用 Ticker.history 抓收盤價，處理 MultiIndex，失敗就報錯不編造。"""
    tk = yf.Ticker(ticker)
    hist = tk.history(period=f"{days + 10}d", auto_adjust=False)
    if hist is None or hist.empty:
        raise ValueError(f"無法取得 {ticker} 的資料")
    if "Close" not in hist.columns:
        raise ValueError(f"{ticker} 缺少 Close 欄位")
    close = hist["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close = pd.to_numeric(close, errors="coerce").dropna()
    return close


def summarise(name: str, ticker: str, close: pd.Series) -> dict:
    """算出最後收盤、漲跌幅、20 日區間位置、均線位置。"""
    last = float(close.iloc[-1])
    last_date = close.index[-1].date().isoformat()
    def pct(n: int) -> float | None:
        if len(close) <= n:
            return None
        return (last / float(close.iloc[-1 - n]) - 1.0) * 100.0
    sma20 = float(close.tail(20).mean()) if len(close) >= 20 else None
    sma60 = float(close.tail(60).mean()) if len(close) >= 60 else None
    hi20 = float(close.tail(20).max())
    lo20 = float(close.tail(20).min())
    # 在 20 日區間的位置，0 = 下緣，100 = 上緣
    pos20 = (last - lo20) / (hi20 - lo20) * 100.0 if hi20 > lo20 else 50.0
    std20 = float(close.tail(20).std()) if len(close) >= 20 else None
    bb_up = sma20 + 2 * std20 if sma20 is not None and std20 is not None else None
    bb_lo = sma20 - 2 * std20 if sma20 is not None and std20 is not None else None
    return {
        "名稱": name,
        "代號": ticker,
        "日期": last_date,
        "收盤": round(last, 2),
        "1日%": round(pct(1), 2) if pct(1) is not None else None,
        "5日%": round(pct(5), 2) if pct(5) is not None else None,
        "20日%": round(pct(20), 2) if pct(20) is not None else None,
        "20日高": round(hi20, 2),
        "20日低": round(lo20, 2),
        "區間位置%": round(pos20, 1),
        "月線 SMA20": round(sma20, 2) if sma20 is not None else None,
        "季線 SMA60": round(sma60, 2) if sma60 is not None else None,
        "布林上軌": round(bb_up, 2) if bb_up is not None else None,
        "布林下軌": round(bb_lo, 2) if bb_lo is not None else None,
        "在月線之上": bool(last > sma20) if sma20 is not None else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    args = ap.parse_args()

    old_by_ticker = {}
    snap_csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "macro_snapshot.csv")
    if os.path.exists(snap_csv_path):
        try:
            old_df = pd.read_csv(snap_csv_path, encoding="utf-8-sig")
            for _, orow in old_df.iterrows():
                old_by_ticker[str(orow["代號"]).strip()] = orow.to_dict()
        except Exception:
            pass

    rows: list[dict] = []
    print("總經儀表板 v1")
    print(f"抓取日期：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("資料來源：Yahoo Finance（yfinance），僅呈現數據")
    print()

    for group_name, group in [
        ("國際盤勢 + 台股加權", INDICES),
        ("恐慌指標", FEAR),
        ("匯率", FX),
    ]:
        print(f"--- {group_name} ---")
        for ticker, name in group.items():
            try:
                close = fetch_close(ticker, days=args.days)
                r = summarise(name, ticker, close)
                rows.append(r)
                print(
                    f"{r['名稱']:10s} {r['代號']:10s} {r['日期']} 收 {r['收盤']:>12,.2f} "
                    f"1日 {r['1日%']:+.2f}%  5日 {r['5日%']:+.2f}%  20日 {r['20日%']:+.2f}%  "
                    f"區間位置 {r['區間位置%']:.1f}%  月線之上={r['在月線之上']}"
                )
            except Exception as e:  # noqa: BLE001
                print(f"{name} {ticker} 抓取失敗：{e}")
                if ticker in old_by_ticker:
                    print(f"  -> 沿用舊快照數值（日期 {old_by_ticker[ticker].get('日期', '未知')}），不編造數字")
                    rows.append(old_by_ticker[ticker])
        print()

    # 台股加權的區間上下緣，單獨列出來方便對照
    try:
        tw = fetch_close("^TWII", days=args.days)
        hi20 = float(tw.tail(20).max())
        lo20 = float(tw.tail(20).min())
        last = float(tw.iloc[-1])
        print("--- 台股加權 區間上下緣（20 日）---")
        print(f"上緣（20 日高）：{hi20:,.2f}")
        print(f"下緣（20 日低）：{lo20:,.2f}")
        print(f"最新收盤：{last:,.2f}，在區間中的位置：{(last - lo20) / (hi20 - lo20) * 100:.1f}%")
        print()
    except Exception as e:  # noqa: BLE001
        print(f"台股區間計算失敗：{e}")

    print("--- 尚未自動接入（需手動／官方資料）---")
    print("1. 選擇權變化：台指選 P/C Ratio、未平倉量、最大未平倉履約價")
    print("   來源：期交所 TAIFEX 開放資料，每日收盤後更新，yfinance 沒有。")
    print("   做法：先從期交所網站下載 CSV，手動放進來，或之後寫 TAIFEX 抓取模組。")
    print("2. 貨幣供給 M2-M1B：央行每月公布，M1B 年增率 - M2 年增率。")
    print("   來源：中央銀行網站／FRED，月頻、有約 1 個月落後，不能跟日線混用。")
    print("   做法：每月公布後手動更新一筆，或之後寫央行開放資料抓取。")
    print("3. 市場話題（近一日、2 家以上媒體）：CMoney、優分析、IG 限動等")
    print("   做法在話題模組，不在此檔。")
    print()
    print("提醒：此表只呈現數據與位置，不構成買賣建議。")

    if rows:
        df = pd.DataFrame(rows)
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "macro_snapshot")
        df.to_csv(base + ".csv", index=False, encoding="utf-8-sig")
        lines = ["# 總經儀表板快照 v1", "", f"更新：{datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
        lines.append("| " + " | ".join(df.columns) + " |")
        lines.append("| " + " | ".join(["---"] * len(df.columns)) + " |")
        for _, row in df.iterrows():
            lines.append("| " + " | ".join(str(v) for v in row.values) + " |")
        with open(base + ".md", "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"已存：{base}.csv、{base}.md")


if __name__ == "__main__":
    main()
