# -*- coding: utf-8 -*-
"""
市場話題整合 — Streamlit 第 6 個分頁
======================================
給原來的 app.py 用的模組，不動原來 5 個分頁。
在 app.py 裡只要加：
    try:
        from topics_tab import render_topics_tab
    except Exception:
        render_topics_tab = None
    tab_digest, tab_monte, tab_chain, tab_report, tab_macro, tab_topics = st.tabs([
        "📄 知識消化與截圖解讀", "📊 平行宇宙機率模擬",
        "🔍 產業鏈供應鏈反查", "✍️ 投資決策報告生成",
        "📈 總經儀表板", "📰 市場話題"])
    with tab_topics:
        render_topics_tab()

規則（已獲用戶認可）：
  只列「二家以上不同媒體報導同一件事」的話題。
  CMoney 熱門討論只當熱度候選，不算媒體確認；
  優分析算一間媒體；Instagram @moneyinallday 限動僅補充，
  公開頁面抓不到時不列入確認。
資料來源：同資料夾最新的 topics_YYYY-MM-DD.md。
  摘要卡片與完整清單都由該檔即時產生，不再寫死日期或標題，
  每晚新版話題推上來後，重新整理本頁即自動換版。
只呈現話題與來源，不做投資建議。
"""
from __future__ import annotations

import glob
import os
import re

import streamlit as st

BASE = os.path.dirname(os.path.abspath(__file__))


def _latest_topics_md() -> str | None:
    files = sorted(glob.glob(os.path.join(BASE, "topics_*.md")))
    return files[-1] if files else None


def _parse_topic_cards(md_text: str) -> list[tuple[str, str]]:
    """從通過確認區段的 ### 標題與相關股票/摘要產生摘要卡片。

    只取「通過二家以上媒體確認」區段內的編號標題；候選未通過
    區段不進卡片。格式不符時回傳空清單，畫面只顯示完整清單。
    """
    confirmed = md_text
    start = md_text.find("通過二家以上媒體確認")
    if start != -1:
        confirmed = md_text[start:]
    for marker in ("\n## 候選", "\n## 本週行事曆", "\n## 方法"):
        end = confirmed.find(marker)
        if end != -1:
            confirmed = confirmed[:end]

    cards: list[tuple[str, str]] = []
    blocks = re.split(r"(?m)^###\s+", confirmed)[1:]
    for block in blocks:
        lines = block.strip().splitlines()
        if not lines:
            continue
        title = lines[0].strip()
        if not re.match(r"\d+[.、]", title):
            continue
        stocks = ""
        summary = ""
        for line in lines[1:]:
            m = re.match(r"-\s*\*\*相關股票\*\*[：:]\s*(.+)", line.strip())
            if m:
                stocks = m.group(1).strip()
            m = re.match(r"-\s*\*\*一句話摘要\*\*[：:]\s*(.+)", line.strip())
            if m:
                summary = m.group(1).strip()
        body = "｜".join(part for part in (stocks, summary) if part)
        cards.append((title, body))
    return cards


def render_topics_tab(date: str | None = None) -> None:
    # date 參數保留相容舊呼叫；實際顯示以最新 topics 檔為準。
    st.markdown("### 📰 市場話題")
    st.markdown(
        "近一日市場話題，只列二家以上不同媒體報導同一件事的。"
        "CMoney 只當熱度候選，優分析算一間媒體，IG 限動僅補充。"
        "只呈現話題與來源，不做投資建議。"
    )

    md_path = _latest_topics_md()
    if not md_path:
        st.warning("找不到 topics_YYYY-MM-DD.md，請先完成二家媒體確認並寫入當天話題檔。")
        return

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()

    filename = os.path.basename(md_path)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", filename)
    file_date = m.group(1) if m else "未知日期"

    cards = _parse_topic_cards(md_text)
    if cards:
        st.caption(f"最新版：{filename}（{file_date}），共 {len(cards)} 則通過二家媒體確認。")
        for title, summary in cards:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                if summary:
                    st.markdown(summary)
    else:
        st.caption(f"最新版：{filename}（{file_date}）。")

    st.markdown("---")
    st.markdown("#### 📄 完整清單（含媒體來源連結）")
    st.markdown(md_text)
    st.caption(f"來源檔案：{filename}｜話題日期 {file_date}。")

    st.markdown("---")
    st.caption(
        "更新方式：每晚約 20:17 由 Muse 整理當天通過二家媒體確認的話題、"
        "推上 GitHub；本地 21:45 整合 pull 後寫入 Excel，"
        "本頁重新整理即顯示最新版。未通過的候選列在完整清單下方，不進摘要卡片。"
    )
