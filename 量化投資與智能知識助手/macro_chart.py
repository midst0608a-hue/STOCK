# -*- coding: utf-8 -*-
"""
總經儀表板 - 布林軌道日線圖
畫出：日線收盤價、月線 SMA20、布林上下軌（SMA20 ± 2σ）
      再用橫線畫出 20 日區間上下緣（20 日高 / 20 日低），
      標出最新收盤在區間中的位置。
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import yfinance as yf
import pandas as pd
import os

from matplotlib.font_manager import FontProperties, fontManager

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

FONT = _setup_cjk_font()
plt.rcParams["axes.unicode_minus"] = False

def make_chart(ticker="^TWII", name="台股加權", days=120, out=None):
    tk = yf.Ticker(ticker)
    hist = tk.history(period=f"{days+10}d", auto_adjust=False)
    close = hist["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close = pd.to_numeric(close, errors="coerce").dropna()
    # 只取最近 90 天畫圖，比較清楚
    close = close.tail(90)
    sma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    bb_up = sma20 + 2 * std20
    bb_lo = sma20 - 2 * std20

    hi20 = float(close.tail(20).max())
    lo20 = float(close.tail(20).min())
    last = float(close.iloc[-1])
    last_date = close.index[-1].date().isoformat()
    pos = (last - lo20) / (hi20 - lo20) * 100 if hi20 > lo20 else 50

    fig, ax = plt.subplots(figsize=(10, 5.2))
    ax.fill_between(close.index, bb_lo, bb_up, color="#7aa8d8", alpha=0.18, label="布林通道")
    ax.plot(close.index, close, color="#1f4e79", linewidth=1.8, label="日線收盤價")
    ax.plot(close.index, sma20, color="#e67e22", linewidth=1.2, linestyle="--", label="月線 SMA20")
    ax.plot(close.index, bb_up, color="#5b8db8", linewidth=1.0, label="布林上軌")
    ax.plot(close.index, bb_lo, color="#5b8db8", linewidth=1.0, label="布林下軌")

    # 橫線：20 日區間上下緣
    ax.axhline(hi20, color="#c0392b", linewidth=1.4, linestyle="-", alpha=0.9)
    ax.axhline(lo20, color="#27ae60", linewidth=1.4, linestyle="-", alpha=0.9)
    ax.axhline(last, color="#1f4e79", linewidth=1.0, linestyle=":", alpha=0.7)

    ax.text(close.index[-1], hi20, f"  20日高 {hi20:,.0f}", va="bottom", ha="left", fontsize=9, color="#c0392b", weight="bold")
    ax.text(close.index[-1], lo20, f"  20日低 {lo20:,.0f}", va="top", ha="left", fontsize=9, color="#27ae60", weight="bold")
    ax.text(close.index[0], last, f"最新 {last:,.0f}（{last_date}）", va="bottom", ha="left", fontsize=9, color="#1f4e79")

    ax.set_title(f"{name} 日線圖 — 布林軌道 + 20日區間位置 {pos:.1f}%", fontsize=13, weight="bold", pad=12)
    ax.set_ylabel("收盤價", fontsize=10)
    ax.grid(True, alpha=0.25)
    ax.legend(loc="upper left", fontsize=9, framealpha=0.9)
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()

    if out is None:
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "twii_bollinger.png")
    fig.savefig(out, dpi=180)
    plt.close(fig)
    print(f"已存：{out}")
    print(f"{name} {ticker} {last_date} 收 {last:,.2f}，20日高 {hi20:,.2f}，20日低 {lo20:,.2f}，區間位置 {pos:.1f}%")
    print(f"布林上軌 {float(bb_up.iloc[-1]):,.2f}，布林下軌 {float(bb_lo.iloc[-1]):,.2f}，月線 {float(sma20.iloc[-1]):,.2f}")
    return out

if __name__ == "__main__":
    make_chart()
