# -*- coding: utf-8 -*-
"""
日線級別反轉回測原型 v1 — STOCK 專案
============================================================
來源：midst0608a-hue/STOCK「量化投資與智能知識助手」
本檔案是獨立原型，不修改原 repo，只放在 ~/workspace/stock/。

規則（用戶 2026-12-10 認可的 v1 草稿，原封不動實作）：
  * 日線、台股、只看收盤價判斷訊號，隔日收盤確認、再隔日開盤進場。
  * 底部反轉（做多）：下跌趨勢 + 位置在下緣 + 至少 2 個轉折訊號。
  * 頂部反轉（偏空／出場）：上漲趨勢 + 位置在上緣 + 至少 2 個轉折訊號。
  * 只在區間上下緣附近交易，中間盤整不交易。
  * 出場：停損 = 前低 × 0.99；目標 = 前高（但不超過 1:2 風險報酬）；
    最長持有 holding_days 天（預設 10，可調 5/10/20）。
  * 成本：手續費 0.1425%（買賣各收一次）＋ 證交稅 0.3%（賣出）。

前視偏差（look-ahead）檢查：
  * 所有指標（均線、布林、RSI、MACD、量、背離）只用當日（含）以前的資料計算。
  * 訊號日 T 只用 T 收盤價；確認用 T+1 收盤價；進場用 T+2 開盤價。
  * 停損／目標價位取自訊號日 T 已知的波段高低點，進場時已知。
  * 回測以日線收盤／開盤價執行，不使用當日盤中最高最低價以外的未來資訊；
    停損／目標觸發以當日 High/Low 判斷（假設盤中觸及即成交，屬樂觀假設，
    見下方「限制」）。

用法：
    python3 reversal_backtest.py                 # 預設 2317.TW、0050.TW，2020-01-01 至今
    python3 reversal_backtest.py --symbols 2330.TW --holding-days 5
    python3 reversal_backtest.py --csv data/2317.csv   # 用本機 CSV 離線跑
    python3 reversal_backtest.py --refresh      # 忽略快取，重新下載

依賴：yfinance、pandas、numpy（與原專案 requirements.txt 一致，不新增套件）。
資料來源：Yahoo Finance（yfinance 為主；失敗時改用 Yahoo Chart API v8 直連，
同一份 Yahoo 資料，只是換了客戶端；兩者都失敗才報錯，絕不編造數據）。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# 參數（集中在這裡，方便調校；改數字即可，不用改邏輯）
# --------------------------------------------------------------------------
PARAMS = {
    # 指標參數
    "macd_fast": 12, "macd_slow": 26, "macd_signal": 9,
    "rsi_period": 14, "rsi_low": 35, "rsi_high": 70,
    "sma_short": 5, "sma_mid": 20,
    "bb_period": 20, "bb_std": 2.0,
    # 趨勢 / 位置
    "lookback": 10,          # 背離與新高／新低的觀察窗（日）
    "trend_days": 10,        # 趨勢漲跌幅的觀察窗（日）
    "drop_pct": 0.05,        # 10 日跌幅超過 5% 視為下跌趨勢（上漲對稱）
    "edge_tol": 0.02,        # 收盤價距離區間上下緣 ±2% 內視為「在邊緣」
    # 轉折訊號
    "vol_mult": 1.3,         # 當日量 > 1.3 倍 20 日均量視為量增
    "min_signals": 2,        # 至少 2 個轉折訊號才成立
    # 交易
    "holding_days": 10,      # 最長持有天數（可調 5 / 10 / 20）
    "commission": 0.001425,  # 台股手續費 0.1425%，買賣各收
    "tax": 0.003,            # 證交稅 0.3%，賣出時收
    "stop_pct": 0.01,        # 停損 = 前低 × (1 - 1%)
}

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

# --------------------------------------------------------------------------
# 資料取得
# --------------------------------------------------------------------------

def _normalise_ohlcv(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """把 yfinance / Chart API 的原始資料整理成標準 OHLCV（仿 simulation_engine.py 的做法）。"""
    df = raw.copy()
    # 處理 MultiIndex 欄位（yfinance 單一標的也可能回傳 MultiIndex）
    if isinstance(df.columns, pd.MultiIndex):
        if "Close" in df.columns.get_level_values(0):
            close_df = df["Close"]
            df = pd.DataFrame(index=df.index)
            df["Close"] = close_df[symbol] if symbol in close_df.columns else close_df.iloc[:, 0]
            for col in ("Open", "High", "Low", "Volume"):
                if col in raw.columns.get_level_values(0):
                    sub = raw[col]
                    df[col] = sub[symbol] if symbol in sub.columns else sub.iloc[:, 0]
        else:
            raise ValueError(f"找不到 Close 欄位：{symbol}")
    # 欄位名稱正規化（大小寫）
    df.columns = [c.capitalize() if isinstance(c, str) else c for c in df.columns]
    need = ["Open", "High", "Low", "Close", "Volume"]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise ValueError(f"{symbol} 缺少欄位：{missing}，現有欄位：{list(df.columns)}")
    df = df[need].apply(pd.to_numeric, errors="coerce").dropna()
    # 指數去時區、轉成日期
    if isinstance(df.index, pd.DatetimeIndex) and df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df.index = pd.to_datetime(df.index).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if df.empty:
        raise ValueError(f"{symbol} 處理後資料為空")
    return df


def _fetch_yfinance(symbol: str, start: str, end: str) -> pd.DataFrame:
    """主路徑：yfinance（與原專案相同套件）。"""
    import yfinance as yf
    tk = yf.Ticker(symbol)
    raw = tk.history(start=start, end=end, auto_adjust=False)
    if raw is None or raw.empty:
        raise ValueError(f"yfinance 回傳空資料：{symbol}")
    return _normalise_ohlcv(raw, symbol)


def _fetch_chart_api(symbol: str, start: str, end: str) -> pd.DataFrame:
    """備援路徑：Yahoo Chart API v8 直連（同一份 Yahoo 資料，免 crumb）。"""
    p1 = int(datetime.strptime(start, "%Y-%m-%d").timestamp())
    p2 = int((datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={p2}&interval=1d&events=history")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    err = payload.get("chart", {}).get("error")
    if err:
        raise ValueError(f"Chart API 錯誤：{err}")
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    idx = pd.to_datetime(res["timestamp"], unit="s")
    raw = pd.DataFrame({
        "Open": q.get("open"), "High": q.get("high"), "Low": q.get("low"),
        "Close": q.get("close"), "Volume": q.get("volume"),
    }, index=idx)
    return _normalise_ohlcv(raw, symbol)


def fetch_data(symbol: str, start: str, end: str, refresh: bool = False) -> pd.DataFrame:
    """取價：先讀 24 小時內快取 → yfinance → Chart API；全部失敗才報錯。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, f"{symbol.replace('.', '_')}.csv")
    if not refresh and os.path.exists(cache_path):
        age_h = (time.time() - os.path.getmtime(cache_path)) / 3600
        if age_h < 24:
            try:
                df = pd.read_csv(cache_path, index_col=0, parse_dates=True)
                df.index = pd.to_datetime(df.index).normalize()
                print(f"  [快取] {symbol}：使用 {age_h:.1f} 小時前快取（{df.index[0].date()} ~ {df.index[-1].date()}，{len(df)} 根）")
                return df
            except Exception as e:  # 快取損壞就重新下載
                print(f"  [快取] {symbol} 快取損壞（{e}），重新下載")
    errors = []
    for name, fn in (("yfinance", _fetch_yfinance), ("Chart API", _fetch_chart_api)):
        try:
            df = fn(symbol, start, end)
            df.to_csv(cache_path)
            print(f"  [下載] {symbol}：經 {name} 取得 {len(df)} 根（{df.index[0].date()} ~ {df.index[-1].date()}）")
            return df
        except Exception as e:
            errors.append(f"{name}：{e}")
            print(f"  [失敗] {symbol} 經 {name} 失敗：{e}")
    raise RuntimeError(f"{symbol} 兩種資料來源皆失敗：{'；'.join(errors)}")


def load_csv(path: str) -> pd.DataFrame:
    """離線模式：讀本機 CSV（需含 Open/High/Low/Close/Volume，日期為 index 或 Date 欄）。"""
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    if "Date" in df.columns:
        df = df.set_index(pd.to_datetime(df["Date"]))
    return _normalise_ohlcv(df, symbol="CSV")

# --------------------------------------------------------------------------
# 指標計算（全部只用當日以前的資料，無前視偏差）
# --------------------------------------------------------------------------

def compute_indicators(df: pd.DataFrame, p: dict = PARAMS) -> pd.DataFrame:
    """計算 SMA、布林通道、RSI、MACD、量均、K 線影線等指標。"""
    d = df.copy()
    close, high, low, vol = d["Close"], d["High"], d["Low"], d["Volume"]
    d["SMA5"] = close.rolling(p["sma_short"]).mean()
    d["SMA20"] = close.rolling(p["sma_mid"]).mean()
    mid = close.rolling(p["bb_period"]).mean()
    sd = close.rolling(p["bb_period"]).std(ddof=0)
    d["BB_mid"], d["BB_up"], d["BB_low"] = mid, mid + p["bb_std"] * sd, mid - p["bb_std"] * sd
    d["High20"] = high.rolling(20).max()
    d["Low20"] = low.rolling(20).min()
    d["Ret10"] = close / close.shift(p["trend_days"]) - 1.0
    d["VolMA20"] = vol.rolling(20).mean()
    d["VolRatio"] = vol / d["VolMA20"]
    # RSI（Wilder 平滑，14 日）
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / p["rsi_period"], adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / p["rsi_period"], adjust=False).mean()
    d["RSI"] = 100 - 100 / (1 + avg_gain / avg_loss.replace(0, np.nan))
    # MACD（12, 26, 9）
    ema_f = close.ewm(span=p["macd_fast"], adjust=False).mean()
    ema_s = close.ewm(span=p["macd_slow"], adjust=False).mean()
    d["DIF"] = ema_f - ema_s
    d["DEA"] = d["DIF"].ewm(span=p["macd_signal"], adjust=False).mean()
    d["MACD_hist"] = d["DIF"] - d["DEA"]
    # K 線結構
    body = (close - d["Open"]).abs()
    d["Body"] = body
    d["UpperShadow"] = high - pd.concat([close, d["Open"]], axis=1).max(axis=1)
    d["LowerShadow"] = pd.concat([close, d["Open"]], axis=1).min(axis=1) - low
    d["Range"] = (high - low).replace(0, np.nan)
    return d


def _divergence(price: pd.Series, ind: pd.Series, i: int, window: int, bullish: bool) -> bool:
    """背離檢查（只用 i 以前的資料）：
    看多：今日創 window 日新低，但指標未創同期新低；
    看空：今日創新高，但指標未創新高。"""
    if i < window:
        return False
    lo, hi = i - window, i
    if bullish:
        prev = price.iloc[lo:hi]
        if price.iloc[i] >= prev.min():  # 今日不是新低
            return False
        j = int(np.argmin(prev.values)) + lo  # 前一個低點所在日
        return bool(ind.iloc[i] > ind.iloc[j]) if pd.notna(ind.iloc[i]) and pd.notna(ind.iloc[j]) else False
    else:
        prev = price.iloc[lo:hi]
        if price.iloc[i] <= prev.max():  # 今日不是新高
            return False
        j = int(np.argmax(prev.values)) + lo
        return bool(ind.iloc[i] < ind.iloc[j]) if pd.notna(ind.iloc[i]) and pd.notna(ind.iloc[j]) else False


def _hammer(d: pd.DataFrame, i: int) -> bool:
    """槌子：下影 > 2 倍實體、上影小、收紅（或小實體）。"""
    if i < 1:
        return False
    r = d.iloc[i]
    return bool(r["LowerShadow"] > 2 * max(r["Body"], 1e-9) and r["UpperShadow"] < r["Body"] * 1.0 + 1e-9
                and r["Close"] >= r["Open"] and r["Range"] > 0)


def _shooting_star(d: pd.DataFrame, i: int) -> bool:
    """流星：上影 > 2 倍實體、下影小、收黑。"""
    if i < 1:
        return False
    r = d.iloc[i]
    return bool(r["UpperShadow"] > 2 * max(r["Body"], 1e-9) and r["LowerShadow"] < r["Body"] * 1.0 + 1e-9
                and r["Close"] <= r["Open"] and r["Range"] > 0)


def _bull_engulfing(d: pd.DataFrame, i: int) -> bool:
    """多頭吞噬：前日黑 K，今日紅 K 且實體完全包住前日實體。"""
    if i < 1:
        return False
    a, b = d.iloc[i - 1], d.iloc[i]
    return bool(a["Close"] < a["Open"] and b["Close"] > b["Open"]
                and b["Open"] <= a["Close"] and b["Close"] >= a["Open"])


def _dark_cloud(d: pd.DataFrame, i: int) -> bool:
    """烏雲蓋頂：前日紅 K，今日黑 K、開盤高於前日收盤、收盤跌破前日實體中點。"""
    if i < 1:
        return False
    a, b = d.iloc[i - 1], d.iloc[i]
    mid_prev = (a["Open"] + a["Close"]) / 2
    return bool(a["Close"] > a["Open"] and b["Close"] < b["Open"]
                and b["Open"] > a["Close"] and b["Close"] < mid_prev)


# --------------------------------------------------------------------------
# 訊號偵測
# --------------------------------------------------------------------------

@dataclass
class Signal:
    kind: str                      # 'bottom' 或 'top'
    date_T: pd.Timestamp           # 訊號日（收盤判斷）
    date_confirm: pd.Timestamp     # 確認日 T+1
    date_entry: pd.Timestamp       # 進場／出場日 T+2（開盤）
    idx_T: int
    idx_confirm: int
    idx_entry: int
    score: int                     # 轉折訊號數
    components: list = field(default_factory=list)
    price_T: float = 0.0
    ref_low: float = 0.0           # 訊號日前 20 日低點（停損基準）
    ref_high: float = 0.0          # 訊號日前 20 日高點（目標基準）


def detect_reversals(d: pd.DataFrame, p: dict = PARAMS) -> list[Signal]:
    """掃描日線，找出底部／頂部反轉訊號（含隔日確認，進場在 T+2 開盤）。"""
    signals: list[Signal] = []
    n, w = len(d), p["lookback"]
    close, low, high = d["Close"], d["Low"], d["High"]
    # 指標需暖機：MACD 慢線 26 日＋布林 20 日，取 40 根後才開始判斷
    start = 40
    for i in range(start, n - 2):  # 需留 T+1 確認、T+2 進場
        r = d.iloc[i]
        if pd.isna(r["SMA20"]) or pd.isna(r["RSI"]) or pd.isna(r["DIF"]):
            continue
        prev_low20 = d["Low20"].iloc[i - 1]   # 用「前一日」的 20 日高低，避免用到當日
        prev_high20 = d["High20"].iloc[i - 1]
        # ---- 底部反轉 ----
        trend_down = bool(r["Close"] < r["SMA20"] and
                          (r["Ret10"] < -p["drop_pct"] or low.iloc[i] <= prev_low20))
        near_low = bool(abs(r["Close"] - prev_low20) / prev_low20 <= p["edge_tol"]
                        or abs(r["Close"] - r["BB_low"]) / r["BB_low"] <= p["edge_tol"])
        if trend_down and near_low:
            comps = []
            if _divergence(low, d["DIF"], i, w, True) or _divergence(low, d["MACD_hist"], i, w, True):
                comps.append("MACD底背離")
            if r["DIF"] > r["DEA"] and d["DIF"].iloc[i - 1] <= d["DEA"].iloc[i - 1]:
                comps.append("MACD金叉")
            if (d["RSI"].iloc[i - 1] <= p["rsi_low"] and r["RSI"] > d["RSI"].iloc[i - 1]) or \
               _divergence(low, d["RSI"], i, w, True):
                comps.append("RSI回升/底背離")
            if r["VolRatio"] > p["vol_mult"] or \
               (d["Volume"].iloc[i - 1] < d["VolMA20"].iloc[i - 1] and
                    d["Volume"].iloc[i] > d["Volume"].iloc[i - 1] * 1.5):
                comps.append("量增")
            if _hammer(d, i) or _bull_engulfing(d, i):
                comps.append("槌子/吞噬")
            if len(comps) >= p["min_signals"]:
                # 確認：T+1 收盤 > T 日高點，或 > T+1 的 SMA5
                c = d.iloc[i + 1]
                if c["Close"] > r["High"] or c["Close"] > c["SMA5"]:
                    signals.append(Signal("bottom", d.index[i], d.index[i + 1], d.index[i + 2],
                                          i, i + 1, i + 2, len(comps), comps,
                                          float(r["Close"]), float(prev_low20), float(prev_high20)))
        # ---- 頂部反轉（對稱） ----
        trend_up = bool(r["Close"] > r["SMA20"] and
                        (r["Ret10"] > p["drop_pct"] or high.iloc[i] >= prev_high20))
        near_high = bool(abs(r["Close"] - prev_high20) / prev_high20 <= p["edge_tol"]
                         or abs(r["Close"] - r["BB_up"]) / r["BB_up"] <= p["edge_tol"])
        if trend_up and near_high:
            comps = []
            if _divergence(high, d["DIF"], i, w, False) or _divergence(high, d["MACD_hist"], i, w, False):
                comps.append("MACD頂背離")
            if r["DIF"] < r["DEA"] and d["DIF"].iloc[i - 1] >= d["DEA"].iloc[i - 1]:
                comps.append("MACD死叉")
            if (d["RSI"].iloc[i - 1] >= p["rsi_high"] and r["RSI"] < d["RSI"].iloc[i - 1]) or \
               _divergence(high, d["RSI"], i, w, False):
                comps.append("RSI回落/頂背離")
            if (high.iloc[i] >= prev_high20 and r["VolRatio"] < 0.8) or \
               (r["VolRatio"] > 2.0 and r["UpperShadow"] > 2 * max(r["Body"], 1e-9)):
                comps.append("量價背離/爆量長上影")
            if _shooting_star(d, i) or _dark_cloud(d, i):
                comps.append("流星/烏雲蓋頂")
            if len(comps) >= p["min_signals"]:
                c = d.iloc[i + 1]
                if c["Close"] < r["Low"] or c["Close"] < c["SMA5"]:
                    signals.append(Signal("top", d.index[i], d.index[i + 1], d.index[i + 2],
                                          i, i + 1, i + 2, len(comps), comps,
                                          float(r["Close"]), float(prev_low20), float(prev_high20)))
    return signals

# --------------------------------------------------------------------------
# 回測（只做多；頂部反轉訊號作為出場條件）
# --------------------------------------------------------------------------

@dataclass
class Trade:
    entry_date: pd.Timestamp
    exit_date: pd.Timestamp
    entry_price: float
    exit_price: float
    holding_days: int
    reason: str
    signal_date: pd.Timestamp
    gross_ret: float = 0.0
    net_ret: float = 0.0


@dataclass
class BacktestResult:
    symbol: str
    trades: list = field(default_factory=list)
    equity: pd.Series = None
    n_bottom_signals: int = 0
    n_bottom_confirmed: int = 0
    n_top_signals: int = 0
    n_skipped_in_position: int = 0
    n_skipped_gap_stop: int = 0

    @property
    def n_trades(self) -> int:
        return len(self.trades)

    @property
    def win_rate(self) -> float:
        return float(np.mean([t.net_ret > 0 for t in self.trades])) if self.trades else float("nan")

    @property
    def avg_net_ret(self) -> float:
        return float(np.mean([t.net_ret for t in self.trades])) if self.trades else float("nan")

    @property
    def total_net_ret(self) -> float:
        if not self.trades:
            return 0.0
        eq = 1.0
        for t in self.trades:
            eq *= (1 + t.net_ret)
        return eq - 1

    @property
    def total_gross_ret(self) -> float:
        if not self.trades:
            return 0.0
        eq = 1.0
        for t in self.trades:
            eq *= (1 + t.gross_ret)
        return eq - 1

    @property
    def avg_holding(self) -> float:
        return float(np.mean([t.holding_days for t in self.trades])) if self.trades else float("nan")

    @property
    def max_drawdown(self) -> float:
        if self.equity is None or len(self.equity) < 2:
            return 0.0
        peak = self.equity.cummax()
        dd = (self.equity / peak - 1).min()
        return float(dd)


def backtest(d: pd.DataFrame, signals: list[Signal], p: dict = PARAMS) -> BacktestResult:
    """逐日走訪：底部訊號進場做多；停損／目標／頂部反轉／持有到期出場。
    資金 1.0 起算，每筆交易全額投入、依序複利、不重疊持倉。"""
    res = BacktestResult(symbol="")
    res.n_bottom_signals = sum(1 for s in signals if s.kind == "bottom")
    res.n_top_signals = sum(1 for s in signals if s.kind == "top")
    # 底部訊號都已在 detect_reversals() 內確認過（確認失敗的不會進 list）
    res.n_bottom_confirmed = res.n_bottom_signals
    bottoms = sorted([s for s in signals if s.kind == "bottom"], key=lambda s: s.idx_entry)
    tops = sorted([s for s in signals if s.kind == "top"], key=lambda s: s.idx_entry)
    top_exit_idx = {s.idx_entry: s for s in tops}

    n = len(d)
    equity = pd.Series(1.0, index=d.index, dtype=float)
    cash, shares = 1.0, 0.0
    in_pos = False
    entry_idx = entry_price = stop = target = None
    entry_signal: Signal | None = None
    bi = 0  # 下一個底部訊號的指標
    comm, tax = p["commission"], p["tax"]

    def open_price(i: int) -> float:
        v = d["Open"].iloc[i]
        return float(d["Close"].iloc[i]) if pd.isna(v) else float(v)

    def close_trade(i: int, price: float, reason: str):
        nonlocal cash, shares, in_pos
        proceeds = shares * price * (1 - comm - tax)
        cash = proceeds
        gross = price / entry_price - 1
        # 淨報酬以「本次投入資金」為基準：買進時已扣手續費
        invested = shares * entry_price * (1 + comm)
        net = proceeds / invested - 1 if invested > 0 else 0.0
        res.trades.append(Trade(d.index[entry_idx], d.index[i], entry_price, price,
                                i - entry_idx, reason, entry_signal.date_T, gross, net))
        shares, in_pos = 0.0, False

    for i in range(n):
        if not in_pos:
            # 進場日：用開盤價買進（若開盤已跌破停損，跳過這筆）
            while bi < len(bottoms) and bottoms[bi].idx_entry < i:
                bi += 1
            if bi < len(bottoms) and bottoms[bi].idx_entry == i:
                sig = bottoms[bi]
                bi += 1
                entry_price = open_price(i)
                stop = sig.ref_low * (1 - p["stop_pct"])
                risk = entry_price - stop
                if risk <= 0 or entry_price <= stop:
                    # 開盤已跌破停損：不進場（不 continue，權益仍需在迴圈尾記錄）
                    res.n_skipped_gap_stop += 1
                else:
                    target_2r = entry_price + 2 * risk
                    target = sig.ref_high if sig.ref_high > entry_price else target_2r
                    target = min(target, target_2r) if sig.ref_high > entry_price else target_2r
                    # 同日盤中觸及停損／目標（開盤跳空）→ 當日出場
                    shares = cash / (entry_price * (1 + comm))
                    cash = 0.0
                    in_pos, entry_idx, entry_signal = True, i, sig
                    if d["Low"].iloc[i] <= stop:
                        close_trade(i, stop, "停損（進場當日觸及）")
                    elif d["High"].iloc[i] >= target:
                        close_trade(i, target, "目標價（進場當日觸及）")
        else:
            # 持倉中：先檢查是否已有新的底部訊號在今日進場（重疊 → 跳過）
            while bi < len(bottoms) and bottoms[bi].idx_entry <= i:
                if bottoms[bi].idx_entry == i:
                    res.n_skipped_in_position += 1
                bi += 1
            exited = False
            if d["Low"].iloc[i] <= stop:
                close_trade(i, stop, "停損")
                exited = True
            elif d["High"].iloc[i] >= target:
                close_trade(i, target, "目標價")
                exited = True
            elif i in top_exit_idx:
                close_trade(i, open_price(i), "頂部反轉出場")
                exited = True
            elif i - entry_idx >= p["holding_days"]:
                close_trade(i, float(d["Close"].iloc[i]), f"持有到期（{p['holding_days']} 天）")
                exited = True
            if not exited and i == n - 1:
                close_trade(i, float(d["Close"].iloc[i]), "資料結束強制平倉")
        equity.iloc[i] = cash + shares * float(d["Close"].iloc[i]) if in_pos else cash
    res.equity = equity
    return res


# --------------------------------------------------------------------------
# 報告
# --------------------------------------------------------------------------

def summarize(symbol: str, d: pd.DataFrame, signals: list[Signal],
              res: BacktestResult, p: dict = PARAMS) -> None:
    bottoms = [s for s in signals if s.kind == "bottom"]
    tops = [s for s in signals if s.kind == "top"]
    print(f"\n{'=' * 72}")
    print(f"  {symbol}  日線反轉回測 v1")
    print(f"{'=' * 72}")
    print(f"  資料區間：{d.index[0].date()} ~ {d.index[-1].date()}（{len(d)} 個交易日）")
    print(f"  參數：MACD {p['macd_fast']}/{p['macd_slow']}/{p['macd_signal']}，"
          f"RSI {p['rsi_period']}，量倍數 {p['vol_mult']}x，跌幅門檻 {p['drop_pct']:.0%}，"
          f"邊緣容忍 {p['edge_tol']:.0%}，最少訊號 {p['min_signals']} 個，"
          f"持有上限 {p['holding_days']} 天")
    print(f"  底部訊號：{len(bottoms)} 個（皆已隔日確認）　頂部訊號：{len(tops)} 個")
    print(f"  跳過：持倉重疊 {res.n_skipped_in_position} 筆、開盤已破停損 {res.n_skipped_gap_stop} 筆")
    print(f"  交易筆數：{res.n_trades}")
    if res.trades:
        print(f"  勝率（淨）：{res.win_rate:.1%}　平均每筆淨報酬：{res.avg_net_ret:+.2%}")
        print(f"  累計報酬：毛 {res.total_gross_ret:+.2%}／淨 {res.total_net_ret:+.2%}（含手續費+證交稅，依序複利）")
        print(f"  最大回撤（日權益）：{res.max_drawdown:.2%}　平均持有：{res.avg_holding:.1f} 天")
        from collections import Counter
        print(f"  出場原因：{dict(Counter(t.reason for t in res.trades))}")
        print("  前 5 筆交易：")
        for t in res.trades[:5]:
            print(f"    訊號 {t.signal_date.date()} → 進 {t.entry_date.date()} @{t.entry_price:.2f} → "
                  f"出 {t.exit_date.date()} @{t.exit_price:.2f}（{t.holding_days} 天，{t.reason}）"
                  f"　淨 {t.net_ret:+.2%}")
        # 近一年訊號一覽（供檢查時效性）
        recent = [s for s in bottoms if s.date_T >= d.index[-1] - pd.Timedelta(days=365)]
        if recent:
            print(f"  近一年底部訊號（{len(recent)} 個）：")
            for s in recent[-5:]:
                print(f"    {s.date_T.date()} 價 {s.price_T:.2f}　訊號 {s.score} 個：{'、'.join(s.components)}")
    else:
        print("  無交易：訊號數為 0 或全部被跳過（規則過嚴或該標的波段特性不符）。")


# --------------------------------------------------------------------------
# 主程式
# --------------------------------------------------------------------------

def run_symbol(symbol: str, start: str, end: str, refresh: bool, csv_path: str | None,
               p: dict) -> BacktestResult | None:
    print(f"\n>>> {symbol}")
    try:
        raw = load_csv(csv_path) if csv_path else fetch_data(symbol, start, end, refresh)
    except Exception as e:
        print(f"  [錯誤] {symbol} 取價失敗，跳過此標的：{e}")
        return None
    d = compute_indicators(raw, p)
    signals = detect_reversals(d, p)
    res = backtest(d, signals, p)
    res.symbol = symbol
    summarize(symbol, d, signals, res, p)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="日線級別反轉回測原型 v1（STOCK 專案）")
    ap.add_argument("--symbols", nargs="+", default=["2317.TW", "0050.TW"],
                    help="標的代號（預設 2317.TW 0050.TW）")
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--holding-days", type=int, default=PARAMS["holding_days"], choices=[5, 10, 20])
    ap.add_argument("--csv", default=None, help="本機 CSV 離線資料（單一標的）")
    ap.add_argument("--refresh", action="store_true", help="忽略快取重新下載")
    args = ap.parse_args()

    p = dict(PARAMS)
    p["holding_days"] = args.holding_days
    print("日線反轉回測 v1")
    print(f"區間：{args.start} ~ {args.end}，持有上限：{p['holding_days']} 天")
    results = []
    for sym in args.symbols:
        r = run_symbol(sym, args.start, args.end, args.refresh,
                       args.csv if len(args.symbols) == 1 else None, p)
        if r is not None:
            results.append(r)
    if results:
        tot = sum(r.total_net_ret for r in results)
        print(f"\n--- 彙總：{len(results)} 檔標的皆完成，合計淨報酬（單純相加，僅供參考）：{tot:+.2%} ---")
    print("\n限制提醒：停損／目標以當日 High/Low 觸及即成交計價（樂觀假設，未計滑價）；"
          "未計除權息、未計大盤過濾層；樣本數少時勝率不穩定，請勿直接當作交易建議。")
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
