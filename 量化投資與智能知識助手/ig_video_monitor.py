# -*- coding: utf-8 -*-
"""
IG 影音達人重點自動追蹤模組（近 30 天滾動疊加制）
==================================================
預設追蹤：@jimmmmy_futures (https://www.instagram.com/jimmmmy_futures/reels/)

運作規則：
  1. 復用本機既有的無頭 Chrome IG 登入檔 (C:\\Temp\\radar_ig_profile) 掃描最新 Reels 清單，
     不動 radar_v3.py，也不需重複登入。
  2. 僅對「尚未分析過」且「發布日期在近 30 天內」的新影片下載並呼叫 Gemini 多模態看片
     （一次讀懂口說語音、字幕與畫面圖表），沒發新片時零下載、零 API 消耗。
  3. 新影片重點以「疊加」方式寫入 jimmmmy_futures_summaries.json（最新在最上），
     每次執行自動淘汰發布已滿 30 天的舊影片，維持近一個月滾動視窗。
  4. 嚴格只整理原影片口述與畫面呈現的觀點、數據與提及商品／個股，不做任何買賣建議。
  5. 若缺少 GEMINI_API_KEY 或網路／IG 暫時異常，僅記錄告警並沿用現有快取，絕不中斷主流程。

API Key 讀取順序（絕不寫死在程式碼、絕不推上 GitHub）：
  1. 環境變數 GEMINI_API_KEY（或 GOOGLE_API_KEY）
  2. 本機檔案 C:\\Temp\\籌碼雷達報表\\gemini_api_key.txt
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_HANDLE = "jimmmmy_futures"
DEFAULT_RETENTION_DAYS = 30
DEFAULT_MODEL = "gemini-3-flash-preview"
FALLBACK_MODELS = [
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-flash-latest",
    "gemini-2.5-pro",
    "gemini-4-hydrogen",
]
CHROME_PROFILE_DIR = r"C:\Temp\radar_ig_profile"
LOCAL_KEY_FILE = r"C:\Temp\籌碼雷達報表\gemini_api_key.txt"


def load_gemini_api_key() -> str | None:
    """從本機環境變數或本機私密文字檔讀取 Gemini API Key（嚴禁寫入 repo）。"""
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val
    # 額外讀取 Windows 使用者環境變數（避免排程未重啟前遺漏）
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
                for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
                    try:
                        val, _ = winreg.QueryValueEx(k, env_name)
                        if str(val).strip():
                            return str(val).strip()
                    except FileNotFoundError:
                        pass
        except Exception:
            pass
    if os.path.exists(LOCAL_KEY_FILE):
        try:
            val = open(LOCAL_KEY_FILE, "r", encoding="utf-8").read().strip()
            if val:
                return val
        except Exception:
            pass
    return None


def _parse_date_str(s: str | None) -> dt.date | None:
    if not s:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(s))
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except Exception:
        return None


def prune_expired_items(items: list[dict], retention_days: int = DEFAULT_RETENTION_DAYS, today: dt.date | None = None) -> tuple[list[dict], int]:
    """移除發布（或收錄）超過 retention_days 天的影片，並依發布時間由新到舊排序。"""
    today = today or dt.date.today()
    kept = []
    removed = 0
    for it in items:
        d = _parse_date_str(it.get("published_date")) or _parse_date_str(it.get("added_date"))
        if d is None:
            kept.append(it)
            continue
        age_days = (today - d).days
        if age_days > retention_days:
            removed += 1
        else:
            kept.append(it)

    kept.sort(key=lambda x: (str(x.get("published_at") or x.get("published_date") or ""), str(x.get("shortcode") or "")), reverse=True)
    return kept, removed


def _extract_reel_data_from_html(html_text: str, shortcode: str) -> dict:
    """從已登入瀏覽器載入的單一 Reel 頁面 HTML 中提取發布時間、片長、文案與直連 MP4 網址。"""
    scripts = re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html_text, re.DOTALL)
    out = {
        "taken_at": None,
        "duration_sec": 0,
        "caption": "",
        "video_urls": [],
    }

    def _walk(obj):
        if isinstance(obj, dict):
            if obj.get("code") == shortcode or obj.get("shortcode") == shortcode:
                if obj.get("taken_at") and not out["taken_at"]:
                    out["taken_at"] = int(obj["taken_at"])
                if obj.get("video_duration") and not out["duration_sec"]:
                    try:
                        out["duration_sec"] = int(round(float(obj["video_duration"])))
                    except Exception:
                        pass
                cap_obj = obj.get("caption")
                if isinstance(cap_obj, dict) and cap_obj.get("text") and not out["caption"]:
                    out["caption"] = str(cap_obj["text"]).strip()[:1200]
                vv = obj.get("video_versions")
                if isinstance(vv, list) and vv:
                    for v in vv:
                        u = v.get("url") if isinstance(v, dict) else None
                        if u and u not in out["video_urls"]:
                            out["video_urls"].append(u)
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)

    for sc in scripts:
        if shortcode in sc:
            try:
                _walk(json.loads(sc))
            except Exception:
                pass
    return out


def fetch_new_reels_via_browser(
    handle: str,
    existing_codes: set[str],
    skipped_expired: set[str],
    work_dir: str,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_scan: int = 10,
    max_new: int = 5,
) -> tuple[list[dict], list[str], str]:
    """用現有無頭 Chrome IG 設定檔一次完成：掃描 Reels -> 擷取新片發布時間與直連 MP4 -> 下載近 30 天內新片。"""
    if not os.path.exists(CHROME_PROFILE_DIR):
        return [], [], f"找不到本機 IG Chrome 設定檔：{CHROME_PROFILE_DIR}"

    import requests
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By

    opts = Options()
    opts.add_argument(f"--user-data-dir={CHROME_PROFILE_DIR}")
    opts.add_argument("--profile-directory=Default")
    opts.add_argument("--window-size=1280,900")
    opts.add_argument("--disable-notifications")
    opts.add_argument("--headless=new")

    downloaded_reels: list[dict] = []
    newly_expired: list[str] = []
    errors: list[str] = []
    today = dt.date.today()

    driver = None
    try:
        driver = webdriver.Chrome(options=opts)
        driver.set_page_load_timeout(30)
        driver.get(f"https://www.instagram.com/{handle}/reels/")
        time.sleep(4.5)

        reels = []
        seen = set()
        for a in driver.find_elements(By.TAG_NAME, "a"):
            href = a.get_attribute("href") or ""
            m = re.search(r"/(?:reel|p)/([A-Za-z0-9_-]+)/", href)
            if not m:
                continue
            code = m.group(1)
            if code in seen:
                continue
            seen.add(code)
            reels.append({
                "shortcode": code,
                "url": f"https://www.instagram.com/{handle}/reel/{code}/",
            })
            if len(reels) >= max_scan:
                break

        if not reels:
            return [], [], f"未在 @{handle}/reels/ 找到影片連結"

        for reel in reels:
            code = reel["shortcode"]
            if code in existing_codes or code in skipped_expired:
                continue
            if len(downloaded_reels) >= max_new:
                break

            try:
                driver.get(reel["url"])
                time.sleep(3.5)
                html_text = driver.page_source
                info = _extract_reel_data_from_html(html_text, code)

                # 發布時間（優先取 JSON taken_at，其次 <time datetime>）
                pub_dt = None
                if info["taken_at"]:
                    pub_dt = dt.datetime.fromtimestamp(info["taken_at"], tz=dt.timezone(dt.timedelta(hours=8)))
                else:
                    for t_el in driver.find_elements(By.TAG_NAME, "time"):
                        dt_attr = t_el.get_attribute("datetime") or ""
                        if dt_attr:
                            try:
                                parsed_utc = dt.datetime.fromisoformat(dt_attr.replace("Z", "+00:00"))
                                pub_dt = parsed_utc.astimezone(dt.timezone(dt.timedelta(hours=8)))
                                break
                            except Exception:
                                pass

                if pub_dt is not None:
                    age_days = (today - pub_dt.date()).days
                    if age_days > retention_days:
                        newly_expired.append(code)
                        print(f"  ⏭️ {code}: 發布於 {pub_dt.strftime('%Y-%m-%d')}（距今 {age_days} 天，超過 {retention_days} 天），略過")
                        continue

                if not info["video_urls"]:
                    errors.append(f"{code}: 頁面未解析到 video_versions MP4 網址")
                    continue

                # 選最後一個（通常較輕量）或第一個可用直連 MP4 下載
                vid_path = os.path.join(work_dir, f"{code}.mp4")
                dl_ok = False
                for vurl in reversed(info["video_urls"]):
                    try:
                        resp = requests.get(
                            vurl,
                            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.instagram.com/"},
                            timeout=60,
                        )
                        if resp.status_code == 200 and len(resp.content) > 20000:
                            with open(vid_path, "wb") as vf:
                                vf.write(resp.content)
                            dl_ok = True
                            break
                    except Exception:
                        continue

                if not dl_ok:
                    errors.append(f"{code}: MP4 下載失敗")
                    continue

                # 超過 15MB 時壓成 480p 輕量 MP4
                if os.path.getsize(vid_path) > 15 * 1024 * 1024 and shutil.which("ffmpeg"):
                    small_path = os.path.join(work_dir, f"{code}_small.mp4")
                    try:
                        r_ff = subprocess.run(
                            [
                                "ffmpeg", "-y", "-i", vid_path,
                                "-vf", "scale='min(480,iw)':-2",
                                "-c:v", "libx264", "-crf", "30", "-preset", "fast",
                                "-c:a", "aac", "-b:a", "64k",
                                small_path,
                            ],
                            capture_output=True,
                            timeout=120,
                        )
                        if r_ff.returncode == 0 and os.path.exists(small_path) and os.path.getsize(small_path) > 10000:
                            vid_path = small_path
                    except Exception:
                        pass

                downloaded_reels.append({
                    "shortcode": code,
                    "url": reel["url"],
                    "published_date": pub_dt.strftime("%Y-%m-%d") if pub_dt else today.strftime("%Y-%m-%d"),
                    "published_at": pub_dt.strftime("%Y-%m-%d %H:%M") if pub_dt else dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "duration_sec": info["duration_sec"],
                    "caption": info["caption"],
                    "video_path": vid_path,
                })
                print(f"  📥 下載完成 {code}（{pub_dt.strftime('%Y-%m-%d') if pub_dt else '今日'}｜{info['duration_sec']}s｜{os.path.getsize(vid_path)//1024} KB）")
            except Exception as exc:
                errors.append(f"{code}: {exc}")

        msg = f"掃描 @{handle} 共 {len(reels)} 支 Reels，取得 {len(downloaded_reels)} 支近 {retention_days} 天新片"
        if errors:
            msg += f"（{len(errors)} 支失敗：{'; '.join(errors[:2])}）"
        return downloaded_reels, newly_expired, msg
    except Exception as exc:
        return [], [], f"無頭瀏覽器掃描 @{handle} 失敗：{exc}"
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass


def summarize_video_with_gemini(
    video_path: str,
    caption: str,
    handle: str,
    api_key: str,
    model_name: str = DEFAULT_MODEL,
) -> tuple[dict | None, str]:
    """使用 google-genai 上傳影片並請 Gemini 多模態輸出繁體中文結構化重點（不做買賣建議）。"""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    uploaded = None
    try:
        uploaded = client.files.upload(file=video_path)
        # 等待遠端影片轉檔完成（最多 90 秒）
        for _ in range(45):
            state_name = getattr(getattr(uploaded, "state", None), "name", "") or str(getattr(uploaded, "state", ""))
            if "ACTIVE" in state_name.upper():
                break
            if "FAILED" in state_name.upper():
                return None, "Gemini Files 影片處理失敗"
            time.sleep(2)
            uploaded = client.files.get(name=uploaded.name)

        prompt = f"""你是專業的台股與期貨研究助理，請仔細觀看並聆聽這支來自 Instagram @{handle} 的影片（同時留意口說內容、畫面文字字幕與圖表數字），並搭配下方貼文文案整理重點。

【貼文文案參考】
{caption or "（無文案）"}

【嚴格規則】
1. 只能整理影片與文案裡**實際講到或畫面出現**的觀點、數據、價位、商品或事件，**絕對不可編造**未提及的數字或資訊。
2. **禁止給出任何買賣建議**（以「講者認為…」「影片提到…」「畫面顯示…」等客觀轉述語氣撰寫）。
3. 全部使用繁體中文，條列精簡好讀、直擊核心。
4. 請只輸出純 JSON（不要加 markdown code fence），格式如下：
{{
  "title": "20字以內的一句話核心主題",
  "summary_bullets": [
    "重點 1（盡量保留關鍵數字、點位、條件或邏輯）",
    "重點 2",
    "重點 3"
  ],
  "mentioned_symbols": ["台指期", "台積電 2330"],
  "is_market_related": true
}}
（若影片純屬生活閒聊或與金融市場無關，請將 is_market_related 設為 false，但仍簡短填寫 title 與 1～2 條 summary_bullets。）
"""

        models_to_try = [model_name] + [m for m in FALLBACK_MODELS if m != model_name]
        err_list = []
        resp_text = ""
        used_model = model_name
        for m_name in models_to_try:
            for attempt in range(2):
                try:
                    resp = client.models.generate_content(
                        model=m_name,
                        contents=[uploaded, prompt],
                        config=types.GenerateContentConfig(
                            temperature=0.2,
                            response_mime_type="application/json",
                        ),
                    )
                    resp_text = (resp.text or "").strip()
                    used_model = m_name
                    if resp_text:
                        break
                except Exception as exc:
                    err_s = str(exc)
                    err_list.append(f"{m_name}: {err_s[:120]}")
                    if "503" in err_s and attempt == 0:
                        time.sleep(3)
                        continue
                    break
            if resp_text:
                break

        if not resp_text:
            return None, f"Gemini 生成失敗：{' | '.join(err_list[:3])}"

        # 清理可能出現的 markdown 圍欄
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp_text, flags=re.DOTALL).strip()
        parsed = json.loads(clean)
        return {
            "title": str(parsed.get("title") or "影片重點整理").strip(),
            "summary_bullets": [str(b).strip() for b in (parsed.get("summary_bullets") or []) if str(b).strip()][:8],
            "mentioned_symbols": [str(s).strip() for s in (parsed.get("mentioned_symbols") or []) if str(s).strip()][:12],
            "is_market_related": bool(parsed.get("is_market_related", True)),
            "model": used_model,
        }, f"成功以 {used_model} 解析重點"
    except Exception as exc:
        return None, f"Gemini 解析例外：{exc}"
    finally:
        if uploaded is not None:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass


def update_ig_video_summaries(
    stock_dir: str = BASE,
    handle: str = DEFAULT_HANDLE,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_new_per_run: int = 5,
    max_scan: int = 10,
    model_name: str = DEFAULT_MODEL,
) -> tuple[bool, str, dict]:
    """主流程：載入既有快取 -> 淘汰超過 30 天舊片 -> 掃描新 Reels -> 下載並用 Gemini 疊加重點 -> 存回 JSON。"""
    cache_path = os.path.join(stock_dir, f"{handle}_summaries.json")
    today = dt.date.today()

    data = {
        "handle": handle,
        "profile_url": f"https://www.instagram.com/{handle}/reels/",
        "retention_days": retention_days,
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": [],
        "skipped_expired_codes": [],
    }
    if os.path.exists(cache_path):
        try:
            old = json.load(open(cache_path, "r", encoding="utf-8"))
            if isinstance(old, dict):
                data.update(old)
        except Exception:
            pass

    # 1. 先執行近 30 天過期清理（即使本次 API 未設定或斷網，也能準時移除期滿影片）
    kept_items, pruned_cnt = prune_expired_items(data.get("items", []), retention_days=retention_days, today=today)
    data["items"] = kept_items
    existing_codes = {str(it.get("shortcode")) for it in kept_items}
    skipped_expired = set(data.get("skipped_expired_codes") or [])

    api_key = load_gemini_api_key()
    if not api_key:
        data["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        msg = (
            f"未設定 GEMINI_API_KEY（已保留近 {retention_days} 天快取 {len(kept_items)} 支，淘汰 {pruned_cnt} 支）；"
            f"請設定環境變數 GEMINI_API_KEY 或建立 {LOCAL_KEY_FILE}"
        )
        print(f"⚠️ {msg}")
        return False, msg, data

    # 2. 用已登入的無頭瀏覽器一次掃描並下載近 30 天內的新 Reels
    with tempfile.TemporaryDirectory(prefix="ig_vid_") as tmp_dir:
        downloaded, newly_expired, scan_msg = fetch_new_reels_via_browser(
            handle=handle,
            existing_codes=existing_codes,
            skipped_expired=skipped_expired,
            work_dir=tmp_dir,
            retention_days=retention_days,
            max_scan=max_scan,
            max_new=max_new_per_run,
        )
        print(f"📱 {scan_msg}")
        for ex_code in newly_expired:
            skipped_expired.add(ex_code)

        new_added = 0
        errors = []
        for item in downloaded:
            code = item["shortcode"]
            print(f"  🎬 分析新影片 {code} ({item['published_date']}, {item['duration_sec']}s)...")
            summary_obj, g_msg = summarize_video_with_gemini(
                item["video_path"], item["caption"], handle, api_key, model_name=model_name
            )
            if not summary_obj:
                errors.append(f"{code}: {g_msg}")
                print(f"  ⚠️ {code}: {g_msg}")
                continue

            entry = {
                "shortcode": code,
                "url": item["url"],
                "published_at": item["published_at"],
                "published_date": item["published_date"],
                "added_date": today.strftime("%Y-%m-%d"),
                "duration_sec": item["duration_sec"],
                "caption": item["caption"],
                "title": summary_obj["title"],
                "summary_bullets": summary_obj["summary_bullets"],
                "mentioned_symbols": summary_obj["mentioned_symbols"],
                "is_market_related": summary_obj["is_market_related"],
                "model": summary_obj["model"],
            }
            kept_items.append(entry)
            existing_codes.add(code)
            new_added += 1
            print(f"  ✅ 完成：{entry['title']}（{len(entry['summary_bullets'])} 點重點）")

    # 3. 再次依日期排序與過濾，存回 JSON
    kept_items, pruned_cnt2 = prune_expired_items(kept_items, retention_days=retention_days, today=today)
    data["items"] = kept_items
    data["skipped_expired_codes"] = sorted(skipped_expired)[-60:]
    data["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    total_pruned = pruned_cnt + pruned_cnt2
    msg = (
        f"@{handle} 影片追蹤完成：新增 {new_added} 支、淘汰滿 {retention_days} 天 {total_pruned} 支、"
        f"目前日報累積 {len(kept_items)} 支"
    )
    if errors:
        msg += f"（{len(errors)} 支失敗：{'; '.join(errors[:2])}）"
    print(f"✅ {msg}")
    return True, msg, data


def main() -> int:
    ap = argparse.ArgumentParser(description="追蹤 IG 達人影片並以近 30 天滾動疊加方式產出重點摘要")
    ap.add_argument("--stock-dir", default=BASE)
    ap.add_argument("--handle", default=DEFAULT_HANDLE)
    ap.add_argument("--days", type=int, default=DEFAULT_RETENTION_DAYS, help="保留天數，預設 30 天")
    ap.add_argument("--max-new", type=int, default=5, help="單次最多新解析影片數，預設 5 支")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    ok, _, _ = update_ig_video_summaries(
        stock_dir=args.stock_dir,
        handle=args.handle,
        retention_days=args.days,
        max_new_per_run=args.max_new,
        model_name=args.model,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
