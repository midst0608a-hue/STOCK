# -*- coding: utf-8 -*-
"""
總經儀表板 — Streamlit 第 5 個分頁
=====================================
給原來的 app.py 用的模組，不動原來 4 個分頁。
在 app.py 裡只要加三行：
    from macro_tab import render_macro_tab
    tab_digest, tab_monte, tab_chain, tab_report, tab_macro = st.tabs([
        "📄 知識消化與截圖解讀", "📊 平行宇宙機率模擬",
        "🔍 產業鏈供應鏈反查", "✍️ 投資決策報告生成",
        "📈 總經儀表板"])
    with tab_macro:
        render_macro_tab()

資料來源（只呈現數據，不構成買賣建議）：
  - 國際盤勢 / VIX / 匯率：yfinance，日頻，macro_snapshot.csv
  - 台股布林：macro_chart.py 算出，twii_bollinger.png
  - 選擇權 P/C：期交所 TAIFEX 官方表，options_pc.csv / options_pc.png
  - M2-M1B：央行每月「金融情況」，m2_m1b.csv / m2_m1b.png
    2026-01 至 2026-10 已補齊，3-6 月數字見 options_m2_charts.py
"""
from __future__ import annotations

import os

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

BASE = os.path.dirname(os.path.abspath(__file__))


def _csv(name: str) -> pd.DataFrame | None:
    path = os.path.join(BASE, name)
    if not os.path.exists(path):
        return None
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.read_csv(path)


def _img(name: str) -> str | None:
    path = os.path.join(BASE, name)
    return path if os.path.exists(path) else None


def _plot_pc_from_csv(pc: pd.DataFrame):
    """PNG 不在時，用 CSV 現畫選擇權圖。"""
    df = pc.copy()
    df["日期"] = pd.to_datetime(df["日期"])
    df = df.sort_values("日期")
    df["未平倉P/C差_百分點"] = df["未平倉P/C%"].diff()
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    ax1.plot(df["日期"], df["未平倉P/C%"], color="#1f4e79", linewidth=1.8, marker="o", markersize=3, label="未平倉量 P/C %")
    ax1.plot(df["日期"], df["成交量P/C%"], color="#e67e22", linewidth=1.4, marker="s", markersize=3, label="成交量 P/C %")
    ax1.axhline(100, color="gray", linewidth=1, linestyle="--", alpha=0.7)
    ax1.set_title("台指選擇權 Put/Call 比 — 每日與前一日相比", fontsize=13, weight="bold")
    ax1.set_ylabel("P/C %")
    ax1.grid(True, alpha=0.25)
    ax1.legend(fontsize=9, loc="upper left")
    ax2.bar(df["日期"], df["未平倉P/C差_百分點"], color=["#c0392b" if v >= 0 else "#27ae60" for v in df["未平倉P/C差_百分點"].fillna(0)], width=0.7)
    ax2.axhline(0, color="black", linewidth=0.8)
    ax2.set_ylabel("每日差 百分點")
    ax2.grid(True, alpha=0.25)
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()
    return fig


def _plot_m2_from_csv(m2: pd.DataFrame):
    """PNG 不在時，用 CSV 現畫 M2-M1B 圖。"""
    df = m2.copy()
    df["月份"] = pd.to_datetime(df["月份"])
    df = df.sort_values("月份")
    df["M1B-M2差_百分點"] = df["M1B-M2_百分點"].diff()
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.0), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    ax1.plot(df["月份"], df["M1B年增率%"], color="#1f4e79", linewidth=1.8, marker="o", label="M1B 年增率 %")
    ax1.plot(df["月份"], df["M2年增率%"], color="#e67e22", linewidth=1.8, marker="s", label="M2 年增率 %")
    ax1.plot(df["月份"], df["M1B-M2_百分點"], color="#7e57c2", linewidth=1.6, marker="^", label="M1B-M2 百分點")
    ax1.axhline(0, color="gray", linewidth=1, linestyle="--", alpha=0.7)
    ax1.set_title("貨幣供給 M2-M1B — 每月與前值相比", fontsize=13, weight="bold")
    ax1.set_ylabel("年增率 % / 百分點")
    ax1.grid(True, alpha=0.25)
    ax1.legend(fontsize=9, loc="upper left")
    ax2.bar(df["月份"], df["M1B-M2差_百分點"], color=["#c0392b" if v >= 0 else "#27ae60" for v in df["M1B-M2差_百分點"].fillna(0)], width=20)
    ax2.axhline(0, color="black", linewidth=0.8)
    ax2.set_ylabel("與前值差 百分點")
    ax2.grid(True, alpha=0.25)
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()
    return fig


def render_macro_tab() -> None:
    st.markdown("### 📈 總經儀表板")
    st.markdown(
        "國際盤勢、區間上下緣、恐慌指標、選擇權、M2-M1B、匯率，全部在一頁。"
        "只呈現數據與位置，不構成買賣建議。"
    )

    snap = _csv("macro_snapshot.csv")
    pc = _csv("options_pc.csv")
    m2 = _csv("m2_m1b.csv")

    # ---- 關鍵數字卡片 ----
    if snap is not None and not snap.empty:
        tw = snap[snap["代號"] == "^TWII"]
        vix = snap[snap["代號"] == "^VIX"]
        twd = snap[snap["代號"] == "TWD=X"]
        cols = st.columns(4)
        if not tw.empty:
            r = tw.iloc[0]
            cols[0].metric(
                "台股加權",
                f"{r['收盤']:,.2f}",
                f"1日 {r['1日%']:+.2f}%｜區間位置 {r['區間位置%']:.1f}%",
            )
        if not vix.empty:
            r = vix.iloc[0]
            cols[1].metric("VIX 恐慌指數", f"{r['收盤']:.2f}", f"1日 {r['1日%']:+.2f}%")
        if pc is not None and not pc.empty:
            last = pc.iloc[-1]
            prev = pc.iloc[-2] if len(pc) > 1 else last
            diff = float(last["未平倉P/C%"]) - float(prev["未平倉P/C%"])
            cols[2].metric(
                "台指選 未平倉 P/C",
                f"{float(last['未平倉P/C%']):.2f}%",
                f"前一日差 {diff:+.2f} 百分點",
            )
        if m2 is not None and not m2.empty:
            last = m2.iloc[-1]
            cols[3].metric(
                "M1B-M2",
                f"{float(last['M1B-M2_百分點']):+.2f} 百分點",
                f"{str(last['月份'])[:7]}｜M1B {float(last['M1B年增率%']):.2f}% / M2 {float(last['M2年增率%']):.2f}%",
            )

    st.markdown("---")

    # ---- 國際盤勢表 ----
    st.markdown("#### 🌍 國際盤勢、恐慌指標、匯率")
    if snap is not None:
        st.dataframe(snap, use_container_width=True, hide_index=True)
        st.caption("來源：Yahoo Finance（yfinance），快照日期見表格「日期」欄。台股加權 2026-12-10 收 38,968.68，20 日區間 36,033-43,675，位置 38.4%。")
    else:
        st.warning("找不到 macro_snapshot.csv，請先跑 python3 macro_dashboard.py")

    # ---- 台股布林圖 ----
    st.markdown("#### 📊 台股加權 — 布林軌道日線圖")
    img = _img("twii_bollinger.png")
    if img:
        st.image(img, caption="深藍：日線收盤價｜橘虛線：月線 SMA20｜淺藍帶：布林通道｜紅橫線：20 日高 43,675｜綠橫線：20 日低 36,033", use_container_width=True)
    else:
        st.warning("找不到 twii_bollinger.png，請先跑 python3 macro_chart.py")

    # ---- 選擇權 ----
    st.markdown("#### 🧭 選擇權 — 台指選擇權 Put/Call 比")
    img = _img("options_pc.png")
    if img:
        st.image(img, caption="上：折線圖（未平倉量 P/C、成交量 P/C）｜下：每日與前一日比的差（百分點）", use_container_width=True)
    elif pc is not None and not pc.empty:
        st.pyplot(_plot_pc_from_csv(pc), use_container_width=True)
        st.caption("圖由 options_pc.csv 現畫，PNG 尚未上傳時也會顯示。")
    if pc is not None:
        st.dataframe(pc.tail(10), use_container_width=True, hide_index=True)
        st.caption("來源：期交所 TAIFEX「臺指選擇權 Put/Call 比」，2026/12/9 未平倉 P/C 52.61%（前一日 50.57%，+2.04 百分點），成交量 P/C 90.92%（-4.13 百分點）。")

    # ---- M2-M1B ----
    st.markdown("#### 💰 貨幣供給 — M2-M1B")
    img = _img("m2_m1b.png")
    if img:
        st.image(img, caption="上：折線圖（M1B、M2、M1B-M2）｜下：與前月比的差（百分點）", use_container_width=True)
    elif m2 is not None and not m2.empty:
        st.pyplot(_plot_m2_from_csv(m2), use_container_width=True)
        st.caption("圖由 m2_m1b.csv 現畫，PNG 尚未上傳時也會顯示。")
    if m2 is not None:
        st.dataframe(m2, use_container_width=True, hide_index=True)
        st.caption("來源：中央銀行每月「金融情況」，2026-01 至 2026-10 已補齊。最新 2026-10：M1B 7.08%、M2 7.11%、差 -0.04 百分點。每天抓也沒關係，沒新月時數值不變。")

    st.markdown("---")
    st.caption("資料更新方式：跑 python3 macro_dashboard.py、macro_chart.py、options_m2_charts.py 後重新整理本頁即可。選擇權 TAIFEX 直接 POST 在雲端會逾時，程式裡已寫明下載端點 pcRatioDown，在本地跑較穩。")
