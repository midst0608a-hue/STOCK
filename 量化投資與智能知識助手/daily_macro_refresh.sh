#!/bin/bash
# 總經儀表板每日自動更新（由排程每天早上 08:00 台北時間執行）
# 流程：yfinance 重抓國際盤勢/VIX/匯率 -> 重畫布林圖 -> 重畫選擇權/M2 圖
#       （用現有 CSV 內的資料，TAIFEX 新 P/C 列與央行新月份需人工補）-> 重組一頁 HTML -> 上傳取新連結
# 任一步失敗不中斷後續：快照舊檔仍在，重組 HTML 會用舊數據，並在摘要註明。
set -u
cd /home/hatch/workspace/stock || exit 1
PY=/home/hatch/workspace/stock/.venv/bin/python

echo "=== 每日總經更新 $(date '+%Y-%m-%d %H:%M %Z') ==="
$PY macro_dashboard.py 2>&1 | tail -3 || echo "WARN: macro_dashboard.py 失敗，沿用舊快照"
$PY macro_chart.py 2>&1 | tail -3 || echo "WARN: macro_chart.py 失敗，沿用舊布林圖"
$PY options_m2_charts.py 2>&1 | tail -6 || echo "WARN: options_m2_charts.py 失敗，沿用舊圖"
$PY build_macro_dashboard.py 2>&1 | tail -3 || { echo "FAIL: build_macro_dashboard.py 失敗，無法產生新頁面"; exit 1; }

echo "=== 上傳新頁面 ==="
/opt/hatch/bin/remote-storage upload-file --path /home/hatch/workspace/stock/macro_dashboard_integrated.html

echo "=== 關鍵數字 ==="
python3 - << 'PY'
import csv
snap = list(csv.DictReader(open("/home/hatch/workspace/stock/macro_snapshot.csv", encoding="utf-8-sig")))
pc = list(csv.DictReader(open("/home/hatch/workspace/stock/options_pc.csv", encoding="utf-8-sig")))
m2 = list(csv.DictReader(open("/home/hatch/workspace/stock/m2_m1b.csv", encoding="utf-8-sig")))
twii = next(r for r in snap if "台股加權" in r["名稱"])
vix = next(r for r in snap if "VIX" in r["名稱"])
print(f"快照日期: {max(r['日期'] for r in snap)}")
print(f"台股加權: {twii['收盤']}（{twii['日期']}，1日 {twii['1日%']}%）區間位置 {twii['區間位置%']}%")
print(f"VIX: {vix['收盤']}（{vix['日期']}，1日 {vix['1日%']}%）")
print(f"選擇權 P/C 最新: {pc[-1]['日期']} 未平倉 {pc[-1]['未平倉P/C%']}%（差 {pc[-1]['未平倉P/C差_百分點']}）")
print(f"M2-M1B 最新: {m2[-1]['月份'][:7]} {m2[-1]['M1B-M2_百分點']}")
PY
echo "=== 完成 ==="
