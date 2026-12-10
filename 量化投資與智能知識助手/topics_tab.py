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
  公開頁面抓不到，本次未取得，不列入確認。
資料來源：topics_YYYY-MM-DD.md（人工查證後寫入），
  本次為 topics_2026-12-10.md，7 則通過確認。
只呈現話題與來源，不做投資建議。
"""
from __future__ import annotations

import glob
import os

import streamlit as st

BASE = os.path.dirname(os.path.abspath(__file__))


def _latest_topics_md() -> str | None:
    files = sorted(glob.glob(os.path.join(BASE, "topics_*.md")))
    return files[-1] if files else None


def render_topics_tab(date: str = "2026-12-10") -> None:
    st.markdown("### 📰 市場話題")
    st.markdown(
        "近一日市場話題，只列二家以上不同媒體報導同一件事的。"
        "CMoney 只當熱度候選，優分析算一間媒體，IG 限動僅補充。"
        "只呈現話題與來源，不做投資建議。"
    )

    # ---- 7 則摘要卡片（2026-12-10 已查證）----
    topics = [
        ("1. 博通上修 AI 營收展望", "AVGO｜Q4 營收年增 97%，AI 營收年增 245%，2027 AI 展望上修至 1,250 億美元"),
        ("2. 輝達補交季報", "NVDA｜台灣出貨複查恐面臨重大罰款，黃仁勳年薪降至 1 美元"),
        ("3. 台積電除息秒填息", "2330｜除息 7 元秒填息，下午 13:30 公布 11 月營收（整理時尚未公布）"),
        ("4. 貨櫃三雄 11 月營收", "2603 / 2609 / 2615｜年增均逾六成，長榮 507.25 億、年增 83.57%"),
        ("5. 緯創營收創高", "3231｜11 月 5,608 億、年增 99.86%，創單月新高"),
        ("6. 台玻創新高攻漲停", "1802｜11 月 56.83 億、年增 57.58%，創單月新高"),
        ("7. 工業電腦族群報捷", "2395 / 6166 等｜研華 11 月年增 97.54%，凌華創新高"),
    ]
    for title, summary in topics:
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.markdown(summary)

    st.markdown("---")
    st.markdown("#### 📄 完整清單（含媒體來源連結）")
    md_path = _latest_topics_md()
    if md_path:
        with open(md_path, encoding="utf-8") as f:
            st.markdown(f.read())
        st.caption(f"來源檔案：{os.path.basename(md_path)}｜資料截至 2026-12-10 約 13:15 台北時間。")
    else:
        st.warning("找不到 topics_YYYY-MM-DD.md，請先跑 topics_prototype.py 並完成人工二家媒體確認。")

    st.markdown("---")
    st.caption("更新方式：每天跑 python3 topics_prototype.py 產出候選，人工做二家媒體確認後寫進 topics_YYYY-MM-DD.md，重新整理本頁即可。未通過的候選（鴻海、Nscale、航空等）列在完整清單下方，不進上面 7 則。")
