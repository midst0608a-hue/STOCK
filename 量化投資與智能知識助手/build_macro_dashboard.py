# -*- coding: utf-8 -*-
"""
總經儀表板整合版 — 由現有已驗證的檔案組裝成一頁 HTML
輸入（皆為 2026-12-10 已完成且已驗證的檔案，不重新抓取、不編造數字）：
  - macro_snapshot.csv（yfinance，2026-12-10 10:45 快照）
  - twii_bollinger.png（台股加權布林 + 20 日區間）
  - options_pc.png / options_pc.csv（TAIFEX P/C，2026/11/10-2026/12/9）
  - m2_m1b.png / m2_m1b.csv（央行 M2-M1B，2026-01 至 2026-10，已補齊 3-6 月）
輸出：
  - macro_dashboard_integrated.html（單一檔案，圖片以 base64 內嵌）
用法：python3 build_macro_dashboard.py
"""
import base64
import csv
import os

BASE = os.path.dirname(os.path.abspath(__file__))

def img_b64(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()

def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def main():
    snap = read_csv(os.path.join(BASE, "macro_snapshot.csv"))
    pc = read_csv(os.path.join(BASE, "options_pc.csv"))
    m2 = read_csv(os.path.join(BASE, "m2_m1b.csv"))
    pc_last = pc[-1]
    pc_prev = pc[-2]
    m2_last = m2[-1]
    m2_prev = m2[-2]
    twii = next(r for r in snap if "台股加權" in r["名稱"])
    vix = next(r for r in snap if "VIX" in r["名稱"])
    usdtwd = next(r for r in snap if "美元兌台幣" in r["名稱"])
    dxy = next(r for r in snap if "美元指數" in r["名稱"])
    jpy = next(r for r in snap if "美元兌日圓" in r["名稱"])
    snap_date = max(r["日期"] for r in snap)  # 快照日期＝各市場最新收盤日中最晚者
    pc_range = f"{pc[0]['日期']}–{pc[-1]['日期']}，共 {len(pc)} 個交易日"
    m2_range = f"{m2[0]['月份'][:7]} 至 {m2[-1]['月份'][:7]}，共 {len(m2)} 個月"
    twii_vs_sma = "在月線之上" if twii["在月線之上"] == "True" else "在月線之下"

    # 表格列
    rows_html = ""
    for r in snap:
        chg = float(r["1日%"])
        cls = "up" if chg > 0 else ("down" if chg < 0 else "")
        rows_html += (
            f"<tr><td>{r['名稱']}</td><td>{r['日期']}</td>"
            f"<td class='num'>{float(r['收盤']):,.2f}</td>"
            f"<td class='num {cls}'>{chg:+.2f}%</td>"
            f"<td class='num'>{float(r['20日%']):+.2f}%</td>"
            f"<td class='num'>{float(r['20日高']):,.2f}</td>"
            f"<td class='num'>{float(r['20日低']):,.2f}</td>"
            f"<td class='num'>{float(r['區間位置%']):.1f}%</td>"
            f"<td class='num'>{float(r['布林上軌']):,.2f}</td>"
            f"<td class='num'>{float(r['布林下軌']):,.2f}</td></tr>\n"
        )

    html = f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>總經儀表板 v1 — 整合版｜STOCK</title>
<style>
body{{font-family:-apple-system,"Noto Sans TC","Microsoft JhengHei",sans-serif;margin:0;background:#f4f6f8;color:#1c2b3a}}
.wrap{{max-width:1020px;margin:0 auto;padding:24px 16px 48px}}
header{{background:#1f4e79;color:#fff;border-radius:12px;padding:22px 24px}}
header h1{{margin:0;font-size:24px}} header p{{margin:8px 0 0;opacity:.9;line-height:1.6}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0}}
.card{{background:#fff;border-radius:10px;padding:14px 16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
.card .k{{font-size:13px;color:#5a6b7c}} .card .v{{font-size:22px;font-weight:700;margin:4px 0}} .card .s{{font-size:13px;color:#5a6b7c;line-height:1.5}}
.up{{color:#c0392b}} .down{{color:#1e8449}}
section{{background:#fff;border-radius:12px;padding:20px 22px;margin:16px 0;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
h2{{margin:0 0 6px;font-size:18px}} .sub{{color:#5a6b7c;font-size:14px;line-height:1.6;margin:0 0 12px}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{padding:8px 6px;border-bottom:1px solid #e6ebef;text-align:left}} th{{background:#eef3f7}} .num{{text-align:right;font-variant-numeric:tabular-nums}}
img{{width:100%;border-radius:8px;border:1px solid #e6ebef}}
footer{{color:#5a6b7c;font-size:13px;line-height:1.7}}
</style></head><body><div class="wrap">
<header><h1>總經儀表板 v1 — 整合版</h1>
<p>STOCK 專案｜快照日期 {snap_date}｜國際盤勢、區間上下緣、恐慌指標、選擇權、M2-M1B、匯率，全部在一頁。只呈現數據與位置，不構成買賣建議。</p></header>

<div class="cards">
<div class="card"><div class="k">台股加權</div><div class="v">{float(twii['收盤']):,.2f}</div><div class="s">1 日 {float(twii['1日%']):+.2f}%｜20 日區間位置 {float(twii['區間位置%']):.1f}%<br>20 日高 {float(twii['20日高']):,.0f}／低 {float(twii['20日低']):,.0f}｜{twii_vs_sma}</div></div>
<div class="card"><div class="k">VIX 恐慌指數</div><div class="v">{float(vix['收盤']):.2f}</div><div class="s">1 日 {float(vix['1日%']):+.2f}%｜20 日 {float(vix['20日%']):+.2f}%<br>20 日區間位置 {float(vix['區間位置%']):.1f}%</div></div>
<div class="card"><div class="k">美元兌台幣</div><div class="v">{float(usdtwd['收盤']):.2f}</div><div class="s">1 日 {float(usdtwd['1日%']):+.2f}%｜區間位置 {float(usdtwd['區間位置%']):.1f}%<br>美元指數 {float(dxy['收盤']):.2f}｜美元兌日圓 {float(jpy['收盤']):.2f}</div></div>
<div class="card"><div class="k">台指選 未平倉 P/C（{pc_last['日期']}）</div><div class="v">{float(pc_last['未平倉P/C%']):.2f}%</div><div class="s">前一日 {float(pc_prev['未平倉P/C%']):.2f}%，差 {float(pc_last['未平倉P/C差_百分點']):+.2f} 個百分點<br>成交量 P/C {float(pc_last['成交量P/C%']):.2f}%，差 {float(pc_last['成交量P/C差_百分點']):+.2f} 個百分點</div></div>
<div class="card"><div class="k">M1B-M2（{m2_last['月份'][:7]}）</div><div class="v">{float(m2_last['M1B-M2_百分點']):+.2f} 個百分點</div><div class="s">M1B {float(m2_last['M1B年增率%']):.2f}%｜M2 {float(m2_last['M2年增率%']):.2f}%<br>與前月差 {float(m2_last['M1B-M2差_百分點']):+.2f} 個百分點（前值 {float(m2_prev['M1B-M2_百分點']):+.2f}）</div></div>
</div>

<section><h2>1｜國際盤勢、恐慌指標、匯率</h2>
<p class="sub">來源：yfinance（Yahoo Finance），日頻。台股、美股、日經、恆生、VIX、匯率。20 日區間位置 0%＝下緣、100%＝上緣。</p>
<table><tr><th>名稱</th><th>日期</th><th style="text-align:right">收盤</th><th style="text-align:right">1 日</th><th style="text-align:right">20 日</th><th style="text-align:right">20 日高</th><th style="text-align:right">20 日低</th><th style="text-align:right">區間位置</th><th style="text-align:right">布林上軌</th><th style="text-align:right">布林下軌</th></tr>
{rows_html}</table></section>

<section><h2>2｜台股加權日線圖 — 布林軌道＋20 日區間</h2>
<p class="sub">深藍線日線收盤、橘色虛線月線 SMA20、淺藍帶布林通道（月線 ± 2σ）。紅橫線 20 日高 {float(twii['20日高']):,.0f}、綠橫線 20 日低 {float(twii['20日低']):,.0f}，最新收盤區間位置 {float(twii['區間位置%']):.1f}%，布林上軌 {float(twii['布林上軌']):,.0f}、下軌 {float(twii['布林下軌']):,.0f}。</p>
<img src="{img_b64(os.path.join(BASE, 'twii_bollinger.png'))}" alt="台股加權布林軌道日線圖"></section>

<section><h2>3｜台指選擇權 Put/Call 比</h2>
<p class="sub">來源：期交所 TAIFEX 官方 P/C 表，{pc_range}。上層折線圖、下層每日與前一日相比的差。做法：每天抓一次、補一列，差值自動算。注意：本機 VM 直接 POST 期交所下載端點 pcRatioDown 會逾時，之後在本地或 Antigravity 那邊跑會比較穩。</p>
<img src="{img_b64(os.path.join(BASE, 'options_pc.png'))}" alt="台指選擇權 Put/Call 比圖"></section>

<section><h2>4｜貨幣供給 M2-M1B</h2>
<p class="sub">來源：中央銀行每月「金融情況」新聞稿，{m2_range}已補齊。M1B-M2 在 3 月衝到最高 2.04 後一路往下，7 月轉負，10 月 -0.04。每天抓也沒關係，沒出新月份時數值不變。</p>
<img src="{img_b64(os.path.join(BASE, 'm2_m1b.png'))}" alt="貨幣供給 M2-M1B 圖"></section>

<footer><p>資料來源：yfinance（國際盤勢、VIX、匯率）、期交所 TAIFEX（選擇權 P/C）、中央銀行（M2、M1B）。更新頻率：日頻每日收盤後、月頻每月央行公布後。檔案來源：macro_snapshot.csv、twii_bollinger.png、options_pc.csv、m2_m1b.csv。組裝程式：build_macro_dashboard.py。</p>
<p>下一步：這一頁已放進 Streamlit App（第 5 個分頁，GitHub main 上有），市場話題是第 6 個分頁。每天早上自動重抓更新，選擇權 P/C 與 M2 需另外補資料時會在每日訊息中註明。</p></footer>
</div></body></html>
"""
    out = os.path.join(BASE, "macro_dashboard_integrated.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"已存：{out}（{len(html):,} 字元）")
    print(f"台股 {twii['收盤']}｜VIX {vix['收盤']}｜P/C 未平倉 {pc_last['未平倉P/C%']}%（差 {pc_last['未平倉P/C差_百分點']}）｜M1B-M2 {m2_last['M1B-M2_百分點']}")

if __name__ == "__main__":
    main()
