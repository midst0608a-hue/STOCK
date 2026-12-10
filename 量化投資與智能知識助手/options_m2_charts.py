# -*- coding: utf-8 -*-
"""
總經儀表板 - 選擇權 P/C 與 M2-M1B 圖表
================================================
1. 選擇權：台指選擇權 Put/Call 比
   來源：期交所 TAIFEX「臺指選擇權 Put/Call 比」
   https://www.taifex.com.tw/cht/3/pcRatio
   下載端點（POST）：https://www.taifex.com.tw/cht/3/pcRatioDown
   欄位 queryStartDate / queryEndDate，格式 yyyy/MM/dd
   注意：本機 VM 直接 POST 會逾時，改用 browser 抓頁面，
   資料以 2026-12-10 抓到的 2026/11/10-2026/12/9 為準，
   之後每天抓一次、補一列即可。
   呈現：折線圖（未平倉量 P/C、成交量 P/C）
         + 長條圖（每日與前一日相比的差，百分點）

2. M2-M1B：央行每月公布，M1B 年增率 - M2 年增率
   來源：中央銀行「金融情況」新聞稿，每月約 23-27 日公布上月
   資料以 2026-01 至 2026-10 為準（來源：央行新聞稿 / vcdemy 整理）
   每天抓也沒關係，沒出新月份時數值不變，圖會平著走。
   呈現：折線圖（M1B、M2、M1B-M2）+ 與前值相比的差
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties, fontManager
import pandas as pd
import os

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

BASE = os.path.dirname(os.path.abspath(__file__))

# --- 1. TAIFEX P/C，2026/11/10-2026/12/9，browser 抓取 2026-12-10 ---
PC_DATA = [
    ("2026/11/10", 245968, 207818, 118.36, 102261, 153672, 66.54),
    ("2026/11/11", 433737, 405048, 107.08, 57877, 88811, 65.17),
    ("2026/11/12", 213349, 217330, 98.17, 85188, 127738, 66.69),
    ("2026/11/13", 473795, 480228, 98.66, 61300, 106148, 57.75),
    ("2026/11/16", 189812, 234311, 81.01, 82026, 152498, 53.79),
    ("2026/11/17", 218602, 276899, 78.95, 104833, 193859, 54.08),
    ("2026/11/18", 428932, 466402, 91.97, 35515, 89241, 39.80),
    ("2026/11/19", 173524, 236469, 73.38, 56147, 136941, 41.00),
    ("2026/11/20", 348206, 440990, 78.96, 28549, 95013, 30.05),
    ("2026/11/23", 87845, 162043, 54.21, 43378, 140388, 30.90),
    ("2026/11/24", 116592, 178544, 65.30, 75094, 163394, 45.96),
    ("2026/11/25", 424378, 504421, 84.13, 36114, 90639, 39.84),
    ("2026/11/26", 151782, 176676, 85.91, 73367, 139680, 52.53),
    ("2026/11/27", 237611, 289506, 82.07, 39714, 85100, 46.67),
    ("2026/11/30", 120277, 123283, 97.56, 68306, 113015, 60.44),
    ("2026/12/01", 176268, 152162, 115.84, 92929, 128328, 72.42),
    ("2026/12/02", 369704, 379895, 97.32, 49074, 85931, 57.11),
    ("2026/12/03", 163922, 135571, 120.91, 80475, 112034, 71.83),
    ("2026/12/04", 410297, 414267, 99.04, 48919, 84482, 57.90),
    ("2026/12/07", 118282, 148921, 79.43, 68712, 125246, 54.86),
    ("2026/12/08", 159827, 168144, 95.05, 81589, 161354, 50.57),
    ("2026/12/09", 274217, 301608, 90.92, 53894, 102450, 52.61),
]

# --- 2. M2-M1B，2026-01 至 2026-10，央行，已補齊 ---
# 來源：中央銀行每月「金融情況」新聞稿
#  03月：M1B 7.83%、M2 5.79%，差 2.04
#  04月：M1B 8.25%、M2 6.45%，差 1.80
#  05月：M1B 9.56%、M2 7.83%，差 1.73
#  06月：M1B 9.40%、M2 8.13%，差 1.27
M2_DATA = [
    ("2026-01", 5.59, 5.16, 0.43),
    ("2026-02", 7.12, 5.38, 1.74),
    ("2026-03", 7.83, 5.79, 2.04),
    ("2026-04", 8.25, 6.45, 1.80),
    ("2026-05", 9.56, 7.83, 1.73),
    ("2026-06", 9.40, 8.13, 1.27),
    ("2026-07", 7.34, 7.42, -0.08),
    ("2026-08", 6.65, 6.79, -0.13),
    ("2026-09", 7.20, 7.24, -0.04),
    ("2026-10", 7.08, 7.11, -0.04),
]

def load_pc_data():
    """優先讀 options_pc.csv（每日補列後的新數據），讀不到才用程式內建 PC_DATA。

    這是為了讓本地每日更新可以只補 CSV 就好，不用再改程式碼。
    CSV 欄位：日期,賣權成交量,買權成交量,成交量P/C%,賣權未平倉,買權未平倉,未平倉P/C%
    （後面兩欄每日差由 chart_pc() 重新算，不讀舊值）。
    """
    csv_path = os.path.join(BASE, "options_pc.csv")
    cols = ["日期", "賣權成交量", "買權成交量", "成交量P/C%", "賣權未平倉", "買權未平倉", "未平倉P/C%"]
    if os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path, encoding="utf-8-sig")
            if all(c in df.columns for c in cols):
                rows = [tuple(r) for r in df[cols].values.tolist()]
                if rows:
                    print(f"[讀取] options_pc.csv：{len(rows)} 列，{rows[0][0]} 至 {rows[-1][0]}")
                    return rows
        except Exception as exc:
            print(f"[警告] 讀取 options_pc.csv 失敗，改用程式內建資料：{exc}")
    return PC_DATA


def load_m2_data():
    """優先讀 m2_m1b.csv（央行新月份補列後的新數據），讀不到才用程式內建 M2_DATA。"""
    csv_path = os.path.join(BASE, "m2_m1b.csv")
    cols = ["月份", "M1B年增率%", "M2年增率%", "M1B-M2_百分點"]
    if os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path, encoding="utf-8-sig")
            if all(c in df.columns for c in cols):
                rows = [tuple(r) for r in df[cols].values.tolist()]
                if rows:
                    print(f"[讀取] m2_m1b.csv：{len(rows)} 個月，{rows[0][0]} 至 {rows[-1][0]}")
                    return rows
        except Exception as exc:
            print(f"[警告] 讀取 m2_m1b.csv 失敗，改用程式內建資料：{exc}")
    return M2_DATA


def chart_pc():
    df = pd.DataFrame(load_pc_data(), columns=["日期", "賣權成交量", "買權成交量", "成交量P/C%", "賣權未平倉", "買權未平倉", "未平倉P/C%"])
    df["日期"] = pd.to_datetime(df["日期"])
    df = df.drop_duplicates(subset=["日期"], keep="last").sort_values("日期").reset_index(drop=True)
    df["未平倉P/C差_百分點"] = df["未平倉P/C%"].diff().round(2)
    df["成交量P/C差_百分點"] = df["成交量P/C%"].diff().round(2)
    df_out = df.copy()
    df_out["日期"] = df_out["日期"].dt.strftime("%Y-%m-%d")
    df_out.to_csv(os.path.join(BASE, "options_pc.csv"), index=False, encoding="utf-8-sig")
    print(f"選擇權最新 {df.iloc[-1]['日期'].strftime('%Y/%m/%d')}：")
    print(f"  未平倉 P/C {df.iloc[-1]['未平倉P/C%']:.2f}%，前一日 {df.iloc[-2]['未平倉P/C%']:.2f}%，差 {df.iloc[-1]['未平倉P/C差_百分點']:+.2f} 百分點")
    print(f"  成交量 P/C {df.iloc[-1]['成交量P/C%']:.2f}%，前一日 {df.iloc[-2]['成交量P/C%']:.2f}%，差 {df.iloc[-1]['成交量P/C差_百分點']:+.2f} 百分點")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True, gridspec_kw={"height_ratios":[3,2]})
    ax1.plot(df["日期"], df["未平倉P/C%"], color="#1f4e79", linewidth=1.8, marker="o", markersize=3, label="未平倉量 P/C %")
    ax1.plot(df["日期"], df["成交量P/C%"], color="#e67e22", linewidth=1.4, marker="s", markersize=3, label="成交量 P/C %")
    ax1.axhline(100, color="gray", linewidth=1, linestyle="--", alpha=0.7)
    ax1.set_title("台指選擇權 Put/Call 比 — 每日與前一日相比", fontsize=13, weight="bold", pad=10)
    ax1.set_ylabel("P/C %", fontsize=10)
    ax1.grid(True, alpha=0.25)
    ax1.legend(fontsize=9, loc="upper left")
    ax2.bar(df["日期"], df["未平倉P/C差_百分點"], color=["#c0392b" if v >= 0 else "#27ae60" for v in df["未平倉P/C差_百分點"].fillna(0)], width=0.7, label="未平倉 P/C 每日差（百分點）")
    ax2.axhline(0, color="black", linewidth=0.8)
    ax2.set_ylabel("每日差 百分點", fontsize=10)
    ax2.grid(True, alpha=0.25)
    ax2.legend(fontsize=9, loc="upper left")
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()
    out = os.path.join(BASE, "options_pc.png")
    fig.savefig(out, dpi=180)
    plt.close(fig)
    print(f"已存：{out}")
    return out

def chart_m2():
    df = pd.DataFrame(load_m2_data(), columns=["月份", "M1B年增率%", "M2年增率%", "M1B-M2_百分點"])
    df["月份"] = pd.to_datetime(df["月份"])
    df = df.drop_duplicates(subset=["月份"], keep="last").sort_values("月份").reset_index(drop=True)
    df["M1B-M2差_百分點"] = df["M1B-M2_百分點"].diff().round(2)
    df_out = df.copy()
    df_out["月份"] = df_out["月份"].dt.strftime("%Y-%m-%d")
    df_out.to_csv(os.path.join(BASE, "m2_m1b.csv"), index=False, encoding="utf-8-sig")
    print(f"M2-M1B 最新 {df.iloc[-1]['月份'].strftime('%Y-%m')}：")
    print(f"  M1B 年增率 {df.iloc[-1]['M1B年增率%']:.2f}%，M2 {df.iloc[-1]['M2年增率%']:.2f}%，M1B-M2 {df.iloc[-1]['M1B-M2_百分點']:+.2f} 百分點，前值 {df.iloc[-2]['M1B-M2_百分點']:+.2f}，差 {df.iloc[-1]['M1B-M2差_百分點']:+.2f} 百分點")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.0), sharex=True, gridspec_kw={"height_ratios":[3,2]})
    ax1.plot(df["月份"], df["M1B年增率%"], color="#1f4e79", linewidth=1.8, marker="o", label="M1B 年增率 %")
    ax1.plot(df["月份"], df["M2年增率%"], color="#e67e22", linewidth=1.8, marker="s", label="M2 年增率 %")
    ax1.plot(df["月份"], df["M1B-M2_百分點"], color="#7e57c2", linewidth=1.6, marker="^", label="M1B-M2 百分點")
    ax1.axhline(0, color="gray", linewidth=1, linestyle="--", alpha=0.7)
    ax1.set_title("貨幣供給 M2-M1B — 每月與前值相比（每天抓，沒新月時不變）", fontsize=13, weight="bold", pad=10)
    ax1.set_ylabel("年增率 % / 百分點", fontsize=10)
    ax1.grid(True, alpha=0.25)
    ax1.legend(fontsize=9, loc="upper left")
    ax2.bar(df["月份"], df["M1B-M2差_百分點"], color=["#c0392b" if v >= 0 else "#27ae60" for v in df["M1B-M2差_百分點"].fillna(0)], width=20, label="M1B-M2 與前月差（百分點）")
    ax2.axhline(0, color="black", linewidth=0.8)
    ax2.set_ylabel("與前值差 百分點", fontsize=10)
    ax2.grid(True, alpha=0.25)
    ax2.legend(fontsize=9, loc="upper left")
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()
    out = os.path.join(BASE, "m2_m1b.png")
    fig.savefig(out, dpi=180)
    plt.close(fig)
    print(f"已存：{out}")
    return out

if __name__ == "__main__":
    chart_pc()
    print()
    chart_m2()
