#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STOCK 專案 Step 3「市場話題整合」原型程式 v1
================================================
目標：每天產出「近一日市場話題」清單，只列出「二家以上不同媒體報導同一件事」的話題。

流程（已獲用戶認可）：
    1. CMoney 股市爆料同學會熱門討論 -> 話題候選（熱度，不算媒體確認）
    2. 優分析 UAnalyze 首頁/今日內容 -> 今日盤勢與產業重點（算一間媒體來源）
    3. 對每個候選話題，用搜尋查今天是否有至少二家不同媒體報導同一件事
    4. 只輸出通過二家確認的話題

使用方式：
    python topics_prototype.py            # 印出今日話題候選清單（骨架輸出）
    python topics_prototype.py --date 2026-12-10

目前狀態（2026-12-10 實測）：
    - 步驟 1、2 可用 requests + BeautifulSoup 抓到頁面文字，但 CMoney 熱門頁
      是動態載入，實測抓到的內容可能只有部分討論串，且抓取時間可能落後
      （本次用 browser 讀取時，頁面快取為 2026-12-09 04:48 UTC）。
      建議：先以 requests 嘗試，失敗或內容過少時標記「未取得」，不要硬編。
    - 步驟 3「二家以上媒體確認」目前還需人工：自動判斷「兩篇報導是否為同一件事」
      還不準（標題用詞不同、同一集團不同子媒體、轉載同一通稿都容易誤判）。
      本程式只做到：對每個候選自動組出搜尋關鍵字、輸出待查清單；
      「是否通過二家確認」由人工在 topics_YYYY-MM-DD.md 中記錄。
    - Instagram @moneyinallday 限時動態：公開頁面抓不到，本程式不嘗試抓取，
      直接在輸出中註明「未取得」，只能當補充、不能當媒體確認。

本程式不做投資建議，只輸出話題候選與來源。
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - 讓使用者知道缺什麼套件
    requests = None
    BeautifulSoup = None

# ---------------------------------------------------------------------------
# 來源設定
# ---------------------------------------------------------------------------
CMONEY_HOT_URL = "https://www.cmoney.tw/forum/popular/buzz?tab=popular"
UANALYZE_HOME_URL = "https://www.uanalyze.com.tw"
INSTAGRAM_HANDLE = "@moneyinallday"  # 限動抓不到，僅註明，不列入確認

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}
TIMEOUT = 20

# 2026-12-10 實測得到的候選話題（人工查證後結果見 topics_2026-12-10.md）。
# 放在這裡當作「已知候選種子」：未來每天跑時，若自動抓取失敗，至少還有
# 一份可對照的清單；正式流程仍以當天抓到的內容為準，不要直接沿用舊種子。
SEED_CANDIDATES_2026_12_10 = [
    {"topic": "博通財報超預期，上修 AI 營收展望", "stocks": ["AVGO"], "source": "優分析美股頭條"},
    {"topic": "輝達補交季報，台灣出貨複查恐面臨罰款", "stocks": ["NVDA"], "source": "優分析美股頭條"},
    {"topic": "台積電除息秒填息，下午公布 11 月營收", "stocks": ["2330"], "source": "優分析午盤精選"},
    {"topic": "貨櫃三雄 11 月營收淡季不淡", "stocks": ["2603", "2609", "2615"], "source": "CMoney 熱門討論（長榮）"},
    {"topic": "緯創 11 月營收創歷史新高", "stocks": ["3231", "2382"], "source": "優分析今日頭條"},
    {"topic": "台玻 11 月營收創新高，盤中攻漲停", "stocks": ["1802"], "source": "優分析午盤精選"},
    {"topic": "工業電腦族群 11 月營收報捷", "stocks": ["2395", "6166", "3022", "8234", "6414"], "source": "優分析焦點 + CMoney 熱門討論"},
]

# 常見媒體（查證時優先看這些；同一集團的不同子媒體不重複計數，見下方說明）
KNOWN_MEDIA = [
    "中央社", "工商時報", "經濟日報", "中時新聞網", "自由時報",
    "鉅亨網", "MoneyDJ", "今周刊", "鏡新聞", "TVBS", "NOWnews",
    "優分析", "理財周刊", "FTNN", "台視財經",
]


# ---------------------------------------------------------------------------
# 抓取
# ---------------------------------------------------------------------------
def fetch_text(url: str) -> str | None:
    """抓一個頁面，回傳純文字；失敗回傳 None（不要編造內容）。"""
    if requests is None:
        print("[警告] 未安裝 requests / beautifulsoup4，請先 pip install requests beautifulsoup4", file=sys.stderr)
        return None
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except Exception as exc:  # 連線逾時、被擋、404 等都視為未取得
        print(f"[未取得] {url}：{exc}", file=sys.stderr)
        return None
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    # 清掉大量空白行
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text or None


def cmoney_candidates(text: str | None, limit: int = 8) -> list[dict]:
    """從 CMoney 熱門討論頁文字中抽話題候選。

    注意：CMoney 熱門頁是動態載入，requests 抓到的常只有部分內容，
    且快取可能落後一天。本函式只做「盡力抽取」，抽不到就回傳空清單，
    呼叫端要明確標示「未取得」，不要用舊資料假裝是今天的。
    """
    if not text:
        return []
    # 頁面文字通常是「股票名 / 標題 / 內文」交錯出現；這裡只取較短的標題行當候選。
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidates: list[dict] = []
    seen: set[str] = set()
    # CMoney 靜態 HTML 混雜大量使用者暱稱與時間戳記，只有帶話題關鍵字的行
    # 才比較可能是討論標題；抓不到實質標題時寧可回傳空清單、標示「未取得」。
    topic_keywords = ("營收", "漲", "跌", "股", "指數", "利多", "利空", "創新高",
                      "法說", "除息", "財報", "AI", "半導體", "航運", "漲停", "跌停",
                      "反轉", "突破", "創高", "年增", "月增")
    for ln in lines:
        if len(ln) < 4 or len(ln) > 40:
            continue
        if "星期" in ln or re.search(r"\d{1,2}:\d{2}", ln):
            continue
        if not any(k in ln for k in topic_keywords):
            continue
        if ln in seen:
            continue
        # 排除網站導覽列文字：requests 抓到的 CMoney 靜態 HTML 常只有導覽，
        # 真正的討論串是動態載入的；這些詞出現時代表沒抓到實質內容。
        if any(k in ln for k in ("股市爆料", "同學會", "登入", "註冊", "更多", "熱門",
                                "股市討論", "社團討論", "追蹤同學討論", "自選股討論",
                                "專欄討論", "延伸討論")):
            continue
        seen.add(ln)
        candidates.append({"topic": ln, "stocks": [], "source": "CMoney 熱門討論"})
        if len(candidates) >= limit:
            break
    return candidates


def uanalyze_highlights(text: str | None, limit: int = 10) -> list[str]:
    """從優分析首頁文字中抽今日重點標題（頭條、午盤精選、美股新聞等）。"""
    if not text:
        return []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: list[str] = []
    for ln in lines:
        if len(ln) < 8 or len(ln) > 60:
            continue
        if any(k in ln for k in ("市場變化日報", "午盤精選", "美股", "產業", "營收", "財報", "法說")):
            if ln not in out:
                out.append(ln)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 二家媒體確認（目前：人工步驟，程式只產出待查清單）
# ---------------------------------------------------------------------------
def build_search_queries(candidate: dict, date_str: str) -> list[str]:
    """為一個候選話題組出搜尋關鍵字，供人工（或未來自動化）查證用。"""
    topic = candidate["topic"]
    stocks = " ".join(candidate.get("stocks", []))
    base = f"{topic} {date_str}".strip()
    queries = [base]
    if stocks:
        queries.append(f"{topic} {stocks} {date_str}".strip())
    return queries


def verify_two_media_note() -> str:
    return (
        "【人工確認步驟】對每個候選話題，用搜尋查同一天是否有至少二家不同媒體\n"
        "報導同一件事，並記錄媒體名稱＋標題＋連結。判斷原則：\n"
        "  1. 兩家媒體須為不同媒體集團（例如工商時報與中時新聞網同屬中時集團，不重複計數）。\n"
        "  2. 轉載同一篇通稿（如中央社通稿被多家轉載）只算一家。\n"
        "  3. 優分析算一間媒體；CMoney 討論區貼文不算媒體；Instagram 限動不算媒體。\n"
        "  4. 只有一家媒體報導、或只有討論區熱度而無媒體報導，列入「候選未通過」，不進清單。\n"
        "自動判斷「是否同一件事」目前還不準，所以這一步先維持人工，\n"
        "確認結果寫進 topics_YYYY-MM-DD.md。"
    )


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="市場話題整合原型 v1：輸出今日話題候選清單骨架")
    ap.add_argument("--date", default=dt.date.today().isoformat(), help="日期 YYYY-MM-DD，預設今天")
    args = ap.parse_args()
    date_str = args.date

    print(f"# 市場話題候選清單（骨架輸出）— {date_str}")
    print()
    print("## 1. CMoney 熱門討論（話題候選，不算媒體確認）")
    cm_text = fetch_text(CMONEY_HOT_URL)
    cands = cmoney_candidates(cm_text)
    if not cands:
        print("未取得：CMoney 熱門討論頁抓不到或內容為空（動態載入／快取落後皆可能）。")
        print("請改用 browser 讀取頁面，或沿用前一日人工記錄並註明日期。")
    for c in cands:
        print(f"- {c['topic']}")

    print()
    print("## 2. 優分析今日重點（算一間媒體來源）")
    ua_text = fetch_text(UANALYZE_HOME_URL)
    highlights = uanalyze_highlights(ua_text)
    if not highlights:
        print("未取得：優分析首頁抓不到或內容為空。")
    for h in highlights:
        print(f"- {h}")

    print()
    print("## 3. 待查證候選（需人工做二家媒體確認）")
    all_candidates = cands + [
        {"topic": h, "stocks": [], "source": "優分析"} for h in highlights
    ]
    if date_str == "2026-12-10" and not all_candidates:
        # 實測當天若自動抓取失敗，至少列出當天人工查證過的種子，避免空手而回；
        # 但要明確標示這是「種子對照」，不是當天自動抓到的。
        print("（自動抓取無結果，以下為 2026-12-10 人工查證過的種子對照，僅供參考）")
        all_candidates = SEED_CANDIDATES_2026_12_10
    if not all_candidates:
        print("無候選話題。")
    for c in all_candidates:
        print(f"- 話題：{c['topic']}（來源：{c.get('source', '未標示')}，相關股票：{', '.join(c.get('stocks', [])) or '未標示'}）")
        for q in build_search_queries(c, date_str):
            print(f"    搜尋關鍵字：{q}")

    print()
    print(f"## 4. Instagram {INSTAGRAM_HANDLE} 限時動態")
    print("未取得：限時動態無法以公開頁面抓取。本次不列入確認，僅當補充。")

    print()
    print("## 5. 二家媒體確認（人工步驟）")
    print(verify_two_media_note())
    print()
    print("完成後把通過確認的話題寫進 topics_YYYY-MM-DD.md，格式見 topics_2026-12-10.md。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
