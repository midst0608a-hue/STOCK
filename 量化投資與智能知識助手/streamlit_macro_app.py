# -*- coding: utf-8 -*-
"""
總經儀表板 — Streamlit 獨立測試版
================================
先在這裡看第 5 個分頁長什麼樣子，確認沒問題再合進原來的 app.py。
跑法（在本機 / Antigravity）：
    streamlit run streamlit_macro_app.py
"""
import streamlit as st

from macro_tab import render_macro_tab
from topics_tab import render_topics_tab

st.set_page_config(
    page_title="總經儀表板 — STOCK",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("## AI 智能量化投資分析與知識助手")
st.markdown("測試版：第 5 個分頁「總經儀表板」和第 6 個分頁「市場話題」，原來 4 個分頁不動。")

tab_digest, tab_monte, tab_chain, tab_report, tab_macro, tab_topics = st.tabs([
    "📄 知識消化與截圖解讀",
    "📊 平行宇宙機率模擬",
    "🔍 產業鏈供應鏈反查",
    "✍️ 投資決策報告生成",
    "📈 總經儀表板",
    "📰 市場話題",
])

with tab_digest:
    st.info("原來的第 1 個分頁，這裡是測試版，先放著不動。")
with tab_monte:
    st.info("原來的第 2 個分頁，這裡是測試版，先放著不動。")
with tab_chain:
    st.info("原來的第 3 個分頁，這裡是測試版，先放著不動。")
with tab_report:
    st.info("原來的第 4 個分頁，這裡是測試版，先放著不動。")
with tab_macro:
    render_macro_tab()
with tab_topics:
    render_topics_tab()
