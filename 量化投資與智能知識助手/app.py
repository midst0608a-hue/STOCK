import streamlit as st
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from datetime import datetime
import os
import tempfile
import time
import re
import urllib.parse

# 載入自訂模組
from simulation_engine import GarchSimulator
from obsidian_connector import ObsidianConnector
try:
    from macro_tab import render_macro_tab
except Exception:
    render_macro_tab = None  # 總經分頁模組缺失時，原來 4 個分頁照常跑
try:
    from topics_tab import render_topics_tab
except Exception:
    render_topics_tab = None  # 市場話題分頁模組缺失時，其他分頁照常跑

# ==========================================
# 繪圖輔助函數 (信賴區間 Fan Chart)
# ==========================================
def plot_simulation(history_prices, simulated_paths, target_price=None, stop_loss_price=None):
    """
    繪製歷史收盤價與未來 GARCH 模擬路徑之信賴區間帶 (Fan Chart)
    """
    # 建立圖表
    fig, ax = plt.subplots(figsize=(10, 5), dpi=300)
    
    # 歷史數據長度
    hist_len = len(history_prices)
    hist_idx = np.arange(-hist_len + 1, 1)
    
    # 繪製歷史股價
    ax.plot(hist_idx, history_prices.values, color="#1E293B", linewidth=2, label="歷史收盤價")
    
    # 模擬天數與路徑
    sim_days = simulated_paths.shape[0] - 1
    sim_idx = np.arange(0, sim_days + 1)
    
    # 計算各分位數路徑
    p10 = np.percentile(simulated_paths, 10, axis=1)
    p25 = np.percentile(simulated_paths, 25, axis=1)
    p50 = np.percentile(simulated_paths, 50, axis=1) # 中位數
    p75 = np.percentile(simulated_paths, 75, axis=1)
    p90 = np.percentile(simulated_paths, 90, axis=1)
    
    # 繪製信賴區間 (Fan Chart)
    ax.fill_between(sim_idx, p10, p90, color="#3B82F6", alpha=0.1, label="10% - 90% 區間")
    ax.fill_between(sim_idx, p25, p75, color="#2563EB", alpha=0.2, label="25% - 75% 區間")
    
    # 繪製中位數路徑
    ax.plot(sim_idx, p50, color="#1D4ED8", linewidth=2.5, linestyle="--", label="模擬中位數")
    
    # 繪製幾條隨機路徑 (如 5 條)
    for i in range(5):
        ax.plot(sim_idx, simulated_paths[:, i], color="#64748B", alpha=0.3, linewidth=0.8, 
                label="隨機模擬路徑" if i == 0 else "")
        
    # 繪製目標價與停損價
    if target_price:
        ax.axhline(target_price, color="#10B981", linestyle=":", linewidth=1.8, 
                   label=f"目標價 ({target_price:,.2f})")
    if stop_loss_price:
        ax.axhline(stop_loss_price, color="#EF4444", linestyle=":", linewidth=1.8, 
                   label=f"停損價 ({stop_loss_price:,.2f})")
        
    # 設定圖表樣式
    ax.set_title("平行宇宙模擬價格路徑 (VT-GARCH-t)", fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel("天數 (相對於今日)", fontsize=10)
    ax.set_ylabel("價格", fontsize=10)
    ax.grid(True, linestyle="--", alpha=0.5, color="#CBD5E1")
    
    # 調整 X 軸範圍
    ax.set_xlim(-min(hist_len, 60), sim_days)
    
    # 圖例
    ax.legend(loc="upper left", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0")
    
    # 邊框與格式化
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color('#94A3B8')
    ax.spines['bottom'].set_color('#94A3B8')
    ax.tick_params(colors='#475569')
    
    plt.tight_layout()
    return fig


# ==========================================
# 頁面配置與精美 UI 樣式
# ==========================================
st.set_page_config(
    page_title="AI 智能量化投資分析與知識助手",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# 套用進階 Vanilla CSS 樣式，增加現代感、圓角與微動畫
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&family=Noto+Sans+TC:wght@300;400;500;700&display=swap');
    
    html, body, [data-testid="stSidebar"], .stApp {
        font-family: 'Outfit', 'Noto Sans TC', sans-serif;
    }
    
    /* 漸層標題 */
    .gradient-text {
        background: linear-gradient(135deg, #2563EB 0%, #7C3AED 50%, #EC4899 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-weight: 800;
        font-size: 2.2rem;
        margin-bottom: 0.5rem;
    }
    
    .subtitle-text {
        color: #64748B;
        font-size: 1.1rem;
        margin-bottom: 2rem;
    }
    
    /* 自訂卡片容器 */
    .custom-card {
        border-radius: 12px;
        background-color: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(226, 232, 240, 0.2);
        padding: 1.5rem;
        margin-bottom: 1.5rem;
        box-shadow: 0 4px 15px rgba(0, 0, 0, 0.05);
        transition: transform 0.2s ease, box-shadow 0.2s ease;
    }
    
    .custom-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 8px 25px rgba(0, 0, 0, 0.1);
    }
    
    /* 按鈕樣式強化 */
    div.stButton > button:first-child {
        background: linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%);
        color: white;
        border: none;
        padding: 0.6rem 1.5rem;
        border-radius: 8px;
        font-weight: 600;
        transition: all 0.3s ease;
        box-shadow: 0 4px 6px rgba(37, 99, 235, 0.2);
    }
    
    div.stButton > button:first-child:hover {
        background: linear-gradient(135deg, #1D4ED8 0%, #1E40AF 100%);
        box-shadow: 0 6px 12px rgba(37, 99, 235, 0.35);
        transform: translateY(-1px);
    }
    
    /* 側邊欄優化 */
    [data-testid="stSidebar"] {
        background-color: #0F172A;
    }
    [data-testid="stSidebar"] .stMarkdown, [data-testid="stSidebar"] label {
        color: #F1F5F9 !important;
    }
    
    /* 標籤頁籤樣式優化 */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        border-bottom: 2px solid #E2E8F0;
    }
    
    .stTabs [data-baseweb="tab"] {
        font-weight: 600;
        font-size: 1rem;
        padding: 0.8rem 1.5rem;
        border-radius: 8px 8px 0 0;
        transition: all 0.2s ease;
        color: #475569;
    }
    
    .stTabs [data-baseweb="tab"]:hover {
        color: #2563EB;
        background-color: rgba(37, 99, 235, 0.05);
    }
    
    .stTabs [aria-selected="true"] {
        color: #2563EB !important;
        border-bottom: 3px solid #2563EB !important;
    }
</style>
""", unsafe_allow_html=True)

# ==========================================
# 狀態初始化與全域變數
# ==========================================
if "api_key" not in st.session_state:
    # 優先從環境變數讀取 API Key
    st.session_state.api_key = os.environ.get("GEMINI_API_KEY", "")

if "obsidian_vault_path" not in st.session_state:
    # 快取 Obsidian Vault 的本機絕對路徑
    st.session_state.obsidian_vault_path = ""

# 儲存跨分頁傳遞的數據
if "last_sim_data" not in st.session_state:
    st.session_state.last_sim_data = None
if "last_symbol" not in st.session_state:
    st.session_state.last_symbol = ""
if "last_chain_data" not in st.session_state:
    st.session_state.last_chain_data = ""

# ==========================================
# 側邊欄設定面板 (API金鑰、Obsidian設定)
# ==========================================
with st.sidebar:
    st.image("https://img.icons8.com/nolan/96/combo-chart.png", width=60)
    st.markdown("<h3 style='margin-top:0;'>⚙️ 系統設定控制台</h3>", unsafe_allow_html=True)
    st.markdown("---")
    
    # 1. Gemini API 金鑰輸入
    placeholder_text = "已從系統環境變數載入金鑰" if os.environ.get("GEMINI_API_KEY") else "請輸入您的 Gemini API 金鑰"
    api_key_input = st.text_input(
        "🔑 Google Gemini API Key",
        type="password",
        value=st.session_state.api_key,
        placeholder=placeholder_text,
        help="前往 Google AI Studio 申請免費/付費 API 金鑰。"
    )
    if api_key_input:
        st.session_state.api_key = api_key_input
        
    # 模型選擇
    model_options = ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-1.5-flash"]
    selected_model = st.selectbox(
        "🤖 AI 驅動模型",
        options=model_options,
        index=0,
        help="一般分析建議選擇 gemini-2.5-flash，速度快且成本低。若需深度報告或產業梳理，可選用 gemini-2.5-pro 獲取更高精度。"
    )
    
    st.markdown("---")
    
    # 2. Obsidian 整合路徑設定
    st.markdown("#### 📂 Obsidian 知識庫設定")
    obsidian_path_input = st.text_input(
        "Vault 絕對路徑",
        value=st.session_state.obsidian_vault_path,
        placeholder="例如 C:\\Users\\User\\Documents\\Vault",
        help="當您在本機點擊「儲存至 Obsidian」時，系統會直接寫入此資料夾的 Quant_Helper 子目錄中。"
    )
    if obsidian_path_input:
        st.session_state.obsidian_vault_path = obsidian_path_input
        
    # 測試 Obsidian 連結
    if st.session_state.obsidian_vault_path:
        if st.button("🔌 測試本機路徑連通性"):
            # 嘗試建立資料夾並寫入測試檔
            test_content = "---\ntags:\n  - quant-helper/test\n---\n# 測試連通性成功\n本文件為 AI 智能量化投資助手自動生成之測試檔。"
            success, msg, abs_p = ObsidianConnector.save_note_locally(
                st.session_state.obsidian_vault_path,
                "Obsidian_Connection_Test",
                test_content
            )
            if success:
                st.success("✅ 連通測試成功！資料夾已建立，測試檔寫入無誤。")
                test_uri = ObsidianConnector.generate_obsidian_uri(
                    st.session_state.obsidian_vault_path,
                    "Obsidian_Connection_Test"
                )
                st.markdown(f"[🔗 點此在 Obsidian 中測試開啟]({test_uri})")
            else:
                st.error(f"❌ 連通測試失敗: {msg}")
                
    st.markdown("---")
    st.caption("AI 智能量化投資分析與知識助手 v1.0.0")
    st.caption("Powered by Gemini SDK & yfinance")

# ==========================================
# 主頁面標題
# ==========================================
st.markdown("<div class='gradient-text'>AI 智能量化投資分析與知識助手</div>", unsafe_allow_html=True)
st.markdown("<div class='subtitle-text'>整合「平行宇宙隨機價格模擬」、「AI 視覺截圖術語解讀」、「聯網產業鏈反查地圖」與「Obsidian 知識庫連動」的全能投資工具。</div>", unsafe_allow_html=True)

# 建立分頁
tab_digest, tab_monte, tab_chain, tab_report, tab_macro, tab_topics = st.tabs([
    "📄 知識消化與截圖解讀",
    "📊 平行宇宙機率模擬",
    "🔍 產業鏈供應鏈反查",
    "✍️ 投資決策報告生成",
    "📈 總經儀表板",
    "📰 市場話題"
])

# ==========================================
# API 呼叫輔助函數 (含429/503重試退避)
# ==========================================
def call_gemini_with_retry(contents, config=None):
    if not st.session_state.api_key:
        raise ValueError("請先在左側控制台輸入您的 Gemini API Key！")
        
    from google import genai
    client = genai.Client(api_key=st.session_state.api_key)
    
    max_retries = 5
    backoff_base = 3
    last_error = None
    
    # 決定使用的模型，如果有 429 降級邏輯
    model_to_use = selected_model
    
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model_to_use,
                contents=contents,
                config=config
            )
            return response
        except Exception as e:
            last_error = e
            err_msg = str(e).upper()
            e_code = getattr(e, 'code', None)
            
            # 判斷是否為額度耗盡 (429 RESOURCE_EXHAUSTED)
            is_quota_exhausted = (e_code == 429) or any(
                ind in err_msg for ind in ["RESOURCE_EXHAUSTED", "LIMIT EXCEEDED", "QUOTA EXCEEDED", "QUOTA_EXCEEDED"]
            )
            
            # 如果是 pro 模型且額度耗盡，自動降級到 flash 模型，不消耗額度且速度極快
            if is_quota_exhausted and "pro" in model_to_use:
                st.warning(f"⚠️ 偵測到模型 {model_to_use} 額度已達上限（或免費帳號受限，limit: 0）。系統已自動降級至高額度且穩定的 gemini-2.5-flash 模型進行查詢...")
                model_to_use = "gemini-2.5-flash"
                time.sleep(2)
                continue
                
            # 判斷是否為暫時性錯誤 (429 Rate Limit / 503 Overloaded)
            is_transient = (e_code in [429, 503]) or any(
                ind in err_msg for ind in ["429", "503", "UNAVAILABLE", "HIGH DEMAND", "TEMPORARY", "SPIKE", "OVERLOADED"]
            )
            
            if is_transient and attempt < max_retries - 1:
                # 嘗試解析 Google API 回傳的精確等待時間 (RetryInfo)
                retry_seconds = 0.0
                retry_match = re.search(r"retryDelay[\'\"]?:\s*[\'\"]?(\d+)s", str(e))
                if retry_match:
                    try:
                        retry_seconds = float(retry_match.group(1))
                    except:
                        pass
                
                # 若有精確時間則使用它（加上 2 秒緩衝），否則使用指數退避
                sleep_time = (retry_seconds + 2.0) if retry_seconds > 0 else (backoff_base * (attempt + 1))
                st.warning(f"⚠️ API 遭遇流量限制或暫時不可用，正在進行第 {attempt+1} 次等待，秒數: {sleep_time:.1f} 秒...")
                time.sleep(sleep_time)
                continue
            else:
                raise e
    raise last_error

# ==========================================
# Obsidian 儲存 UI 組件
# ==========================================
def render_obsidian_save_widget(title_default: str, content: str, tags: list, folder_name: str = "Quant_Helper"):
    st.markdown("#### 📂 知識留存至 Obsidian")
    col1, col2 = st.columns([7, 3])
    
    with col1:
        note_title = st.text_input(
            "設定筆記檔名", 
            value=f"{title_default}_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
            key=f"obs_title_{title_default}"
        )
    with col2:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        # 提供下載 Markdown 檔案 (選項三)
        st.download_button(
            label="📥 下載 .md 檔案",
            data=content,
            file_name=f"{note_title}.md",
            mime="text/markdown",
            key=f"dl_{title_default}",
            use_container_width=True
        )
        
    # 直寫本機 (選項一) 與 URI 跳轉 (選項二)
    if st.session_state.obsidian_vault_path:
        if st.button("💾 儲存至 Obsidian 庫", key=f"save_btn_{title_default}", use_container_width=True):
            # 產生 YAML frontmatter 並與內文合併
            frontmatter = ObsidianConnector.generate_yaml_frontmatter(note_title, tags)
            full_note_content = frontmatter + content
            
            success, msg, abs_path = ObsidianConnector.save_note_locally(
                st.session_state.obsidian_vault_path,
                note_title,
                full_note_content,
                folder_name=folder_name
            )
            
            if success:
                st.success(f"✅ {msg}")
                # 產生開啟連結
                uri = ObsidianConnector.generate_obsidian_uri(
                    st.session_state.obsidian_vault_path,
                    note_title,
                    folder_name=folder_name
                )
                st.markdown(f"👉 **[點此在 Obsidian 中直接打開此筆記]({uri})**")
            else:
                st.error(f"❌ 寫入失敗: {msg}")
    else:
        st.info("💡 提示：若在左側控制台設定「Obsidian Vault 絕對路徑」，即可啟用直寫與一鍵跳轉開啟功能！")


# ==========================================
# TAB 1: 📄 金融知識消化與截圖解讀
# ==========================================
with tab_digest:
    st.markdown("### 📄 財經資訊消化與截圖解讀")
    st.markdown("上傳您看不懂的財經截圖（例如：波動度分析圖、個股籌碼圖、財報表格）或貼上長篇論文/新聞，AI 會自動提煉核心摘要、並為您建立一份專屬的「白話財經術語辭典」。")
    
    col_up, col_txt = st.columns([1, 1])
    
    file_path = None
    uploaded_file = None
    text_input = ""
    
    # 建立暫存目錄
    if "temp_dir" not in st.session_state:
        st.session_state.temp_dir = tempfile.mkdtemp()
        
    with col_up:
        st.markdown("#### 📸 方式一：上傳圖檔/PDF 截圖")
        uploaded_file = st.file_uploader("上傳 PNG, JPG, JPEG 或 PDF 檔案", type=["png", "jpg", "jpeg", "pdf"], key="digest_uploader")
        if uploaded_file:
            # 儲存至安全名稱的暫存檔，防檔名編碼出錯
            file_ext = uploaded_file.name.split(".")[-1].lower()
            safe_filename = f"digest_temp.{file_ext}"
            file_path = os.path.join(st.session_state.temp_dir, safe_filename)
            with open(file_path, "wb") as f:
                f.write(uploaded_file.getbuffer())
            st.image(uploaded_file, caption="上傳的圖片預覽", use_container_width=True)
            
    with col_txt:
        st.markdown("#### ✍️ 方式二：貼上財經段落/文字")
        text_input = st.text_area("請在此貼上財經文章、新聞或名詞列表...", height=300, placeholder="例如：\n什麼是 Volatility-Targeting GARCH 模型？它與傳統常態分配假設有何不同？為什麼在黑天鵝事件中，Student-t 分配更具實用價值？")
        
    # 分析執行
    if st.button("🧠 啟動 AI 知識消化與解讀", type="primary", use_container_width=True):
        if not uploaded_file and not text_input.strip():
            st.error("請提供圖片截圖或貼上文字段落後再點擊執行！")
        elif not st.session_state.api_key:
            st.error("請在左側控制台輸入您的 Gemini API Key！")
        else:
            with st.spinner("AI 正在深度閱讀、查詢與提煉中，請稍候..."):
                prompt = """你是一個專業的金融投資分析與知識消化助理。
請仔細閱讀並分析使用者提供的截圖或文字（包含財經圖表、市場報告、專有名詞等）。

請為使用者提供以下結構的繁體中文分析：
# 📄 金融知識消化與圖表解讀報告

## 🎯 核心概念摘要
(用白話且清晰的語言總結這張截圖或文字的主要內容與核心含意，幫助一般投資人快速理解)

## 📖 財經專有名詞白話辭典
(列出所有出現在該資料中，或與之密切相關的專業術語與指標，如：波動度標靶、GARCH、布林通道、先進封裝、毛利率等。請給出通俗易懂的解釋，並說明它在投資決策中的作用與解讀方式。請使用條列式呈現)

## 💡 關鍵見解與投資啟示
(從這份資料中，我們可以得到什麼對投資決策、勝率提升有幫助的啟示或解讀？請指出潛在的機會或風險)

## 🔍 後續追蹤指引
(建議使用者後續可以關注哪些指標、產業或公司來驗證本報告中的論點)
"""
                try:
                    from google import genai
                    
                    if file_path:
                        client = genai.Client(api_key=st.session_state.api_key)
                        ext = file_path.split('.')[-1].lower()
                        mime_type = "application/pdf" if ext == "pdf" else f"image/{ext}"
                        if ext in ["jpg", "jpeg"]:
                            mime_type = "image/jpeg"
                            
                        # 上傳檔案至 API 暫存
                        uploaded_api_file = client.files.upload(
                            file=file_path,
                            config={'mime_type': mime_type}
                        )
                        
                        # 等待 ACTIVE
                        start_time = time.time()
                        while True:
                            if time.time() - start_time > 120:
                                raise TimeoutError("API 檔案處理超時")
                            file_info = client.files.get(name=uploaded_api_file.name)
                            state_str = str(file_info.state)
                            if "ACTIVE" in state_str:
                                break
                            elif "FAILED" in state_str:
                                raise ValueError(f"API 檔案處理失敗 (狀態: {state_str})")
                            time.sleep(2)
                            
                        contents = [file_info, prompt]
                    else:
                        contents = [text_input, prompt]
                        
                    response = call_gemini_with_retry(contents)
                    
                    st.session_state.digest_result = response.text
                    st.success("✅ 解讀生成成功！")
                    
                    # 嘗試清理上傳的 API 暫存檔
                    if file_path and uploaded_api_file:
                        try:
                            client.files.delete(name=uploaded_api_file.name)
                        except:
                            pass
                            
                except Exception as e:
                    st.error(f"❌ 發生錯誤：{str(e)}")
                    
    # 顯示解讀結果
    if "digest_result" in st.session_state:
        st.markdown("---")
        st.markdown(st.session_state.digest_result)
        st.markdown("---")
        
        # Obsidian 儲存組件
        render_obsidian_save_widget(
            title_default="金融知識消化",
            content=st.session_state.digest_result,
            tags=["finance-digest", "concept-learning"]
        )


# ==========================================
# TAB 2: 📊 平行宇宙機率模擬 (VT-GARCH-t)
# ==========================================
with tab_monte:
    st.markdown("### 📊 平行宇宙價格路徑隨機模擬 (VT-GARCH-t)")
    st.markdown("傳統投資工具常假設回報為常態分佈，這低估了金融市場「大跌緩漲、肥尾極端事件」的特徵。本模擬器使用 **Volatility-Targeted GARCH(1,1)** 波動度建模，並採用 **Student-t / Skew-t (Fernandez-Steel 偏態)** 模型生成創新，模擬 1,000 種不同的未來走勢平行宇宙，精確計算出「達標勝率」（即股價**先碰到目標價且不碰到停損價**的條件機率）。")
    
    with st.container(border=True):
        col_m1, col_m2, col_m3 = st.columns(3)
        with col_m1:
            symbol = st.text_input("股票標的代碼 (Symbol)", value="0050.TW", help="台股請加上尾綴 .TW (如 0050.TW, 2330.TW)。美股直接輸入代號 (如 SPY, AAPL, QQQ)")
            start_date = st.date_input("歷史資料開始日期", value=datetime(2020, 1, 1))
        with col_m2:
            days = st.slider("預測未來天數 (交易日)", min_value=5, max_value=120, value=60, step=5)
            num_paths = st.slider("模擬平行宇宙路徑數量", min_value=100, max_value=2000, value=1000, step=100)
        with col_m3:
            dist_type = st.selectbox("隨機干擾分配", ["對稱肥尾 (Student-t) - 適用台股", "偏態肥尾 (FS Skew-t) - 適用美股"])
            df_param = st.slider("Student-t 自由度 (df)", min_value=2.1, max_value=30.0, value=5.0, step=0.5, help="自由度越小，代表尾巴越肥，發生暴跌或暴漲等極端黑天鵝事件的機率越高。一般金融市場設在 4~8 之間最為貼近真實。")
            if dist_type == "偏態肥尾 (FS Skew-t) - 適用美股":
                skew_param = st.slider("偏態參數 (skew/lambda)", min_value=0.5, max_value=1.5, value=0.9, step=0.05, help="小於 1.0 為負偏態 (左偏)，代表『緩漲急跌』，大跌機率高；大於 1.0 為右偏。")
            else:
                skew_param = 1.0

    # 動態獲取最新股價以輔助設定目標與停損價
    current_price_val = 100.0
    price_fetched = False
    
    if symbol:
        try:
            # 快速下載最後一天數據 (用 robust 函數確保處理了 MultiIndex)
            df_temp = GarchSimulator.fetch_stock_data(symbol, (datetime.now() - pd.Timedelta(days=15)).strftime("%Y-%m-%d"))
            if not df_temp.empty:
                current_price_val = float(df_temp['Close'].iloc[-1])
                price_fetched = True
        except Exception as e:
            pass
            
    with st.container(border=True):
        st.markdown(f"#### 🎯 目標與停損臨界設定 (目前最新收盤價約為: **{current_price_val:,.2f}**)")
        col_t1, col_t2 = st.columns(2)
        with col_t1:
            target_price = st.number_input(
                "設定獲利目標價 (Target Price)", 
                value=current_price_val * 1.10, 
                step=current_price_val * 0.01,
                format="%.2f"
            )
        with col_t2:
            stop_loss_price = st.number_input(
                "設定風控停損價 (Stop Loss)", 
                value=current_price_val * 0.90, 
                step=current_price_val * 0.01,
                format="%.2f"
            )

    if st.button("🚀 執行隨機平行宇宙路徑模擬", type="primary", use_container_width=True):
        if not symbol:
            st.error("請先輸入股票標的代號！")
        else:
            with st.spinner(f"正在串接 Yahoo Finance 獲取 {symbol} 歷史數據並估計 GARCH 波動度..."):
                try:
                    # 1. 抓取歷史對數報酬率
                    df_stock = GarchSimulator.fetch_stock_data(symbol, start_date.strftime("%Y-%m-%d"))
                    returns = df_stock['Log_Return'].values
                    last_price = float(df_stock['Close'].iloc[-1])
                    
                    # 2. 配適 VT-GARCH 模型參數
                    garch_params = GarchSimulator.fit_vt_garch(returns)
                    
                    # 3. 進行蒙地卡羅模擬
                    paths = GarchSimulator.simulate_paths(
                        last_price=last_price,
                        garch_params=garch_params,
                        days=days,
                        num_paths=num_paths,
                        df=df_param,
                        skew=skew_param
                    )
                    
                    # 4. 計算機率統計
                    stats = GarchSimulator.calculate_probabilities(
                        paths=paths,
                        target_price=target_price,
                        stop_loss_price=stop_loss_price
                    )
                    
                    # 5. 儲存結果到 session_state 供跨分頁報告使用
                    st.session_state.last_symbol = symbol
                    st.session_state.last_sim_data = {
                        "target": target_price,
                        "stop": stop_loss_price,
                        "victory_rate": stats["prob_success_ratio"],
                        "stop_rate": stats["prob_touch_stop"],
                        "higher_rate": stats["prob_end_higher"],
                        "median_price": stats["final_median"],
                        "last_price": last_price,
                        "garch": garch_params
                    }
                    
                    # 保存繪圖用的對象
                    st.session_state.sim_history = df_stock['Close']
                    st.session_state.sim_paths = paths
                    st.session_state.sim_stats = stats
                    
                    st.success("✅ 隨機模擬運算完成！")
                except Exception as e:
                    import traceback
                    st.error(f"❌ 模擬運算出錯: {str(e)}")
                    st.code(traceback.format_exc(), language="text")
                    
    # 顯示模擬結果
    if "sim_stats" in st.session_state:
        stats = st.session_state.sim_stats
        last_price = st.session_state.last_sim_data["last_price"]
        
        st.markdown("---")
        st.markdown("### 📊 模擬結果與條件機率統計")
        
        # 統計指標看板 (Gradients & Cards)
        col_s1, col_s2, col_s3, col_s4 = st.columns(4)
        
        with col_s1:
            st.metric(
                label="👑 達標勝率 (先達標未碰停損)",
                value=f"{stats['prob_success_ratio']:.2%}",
                help="在所有模擬路徑中，股價『先觸及目標價，且中途從未跌破停損價』的機率。此為衡量交易勝率的核心指標。"
            )
        with col_s2:
            st.metric(
                label="📈 觸及目標價總機率",
                value=f"{stats['prob_touch_target']:.2%}",
                help="不論中途是否跌破停損，在模擬期間內只要有任何一天觸碰或突破目標價的機率。"
            )
        with col_s3:
            st.metric(
                label="📉 跌破停損價總機率",
                value=f"{stats['prob_touch_stop']:.2%}",
                help="在模擬期間內，有任何一天價格低於或等於停損臨界線的機率。"
            )
        with col_s4:
            st.metric(
                label="🎈 期末收紅機率",
                value=f"{stats['prob_end_higher']:.2%}",
                help="第 N 天期末結算價格，高於今日最新收盤起點價格的機率。"
            )
            
        # 繪製圖表
        fig = plot_simulation(
            history_prices=st.session_state.sim_history,
            simulated_paths=st.session_state.sim_paths,
            target_price=target_price,
            stop_loss_price=stop_loss_price
        )
        st.pyplot(fig)
        
        # 配適模型參數顯示
        with st.expander("🛠️ 查看 VT-GARCH-t 模型配適參數"):
            gp = st.session_state.last_sim_data["garch"]
            df_params_show = pd.DataFrame({
                "參數": ["平均對數報酬率 (mu)", "ARCH係數 (alpha)", "GARCH係數 (beta)", "長期年化波動度 (unconditional vol)", "最後一日條件波動度"],
                "估計值": [
                    f"{gp['mu']:.6f}",
                    f"{gp['alpha']:.4f}",
                    f"{gp['beta']:.4f}",
                    f"{gp['unconditional_vol'] * np.sqrt(252):.2%}",
                    f"{np.sqrt(gp['last_sigma_sq']) * np.sqrt(252):.2%}"
                ]
            })
            st.table(df_params_show)
            st.caption("註：長期年化波動度反映歷史平均值；最後一日條件波動度為模型預測未來模擬起點的當前市場波動強度。")
            
        # 產生 markdown 報告內容
        gp = st.session_state.last_sim_data["garch"]
        sim_report_md = f"""# 📊 {symbol} 平行宇宙隨機模擬報告 (VT-GARCH-t)

## 📌 模擬基本設定
- **分析標的**：{symbol}
- **起始價格**：{last_price:,.2f}
- **設定目標價**：{target_price:,.2f}
- **設定停損價**：{stop_loss_price:,.2f}
- **模擬區間**：{days} 交易日
- **隨機平行宇宙路徑數**：{num_paths} 條
- **模型分佈**：{dist_type} (自由度 df={df_param:.1f}, 偏態={skew_param:.2f})

## 🏆 關鍵機率指標
- **達標勝率 (先達標未碰停損)**：**{stats['prob_success_ratio']:.2%}**
- **觸及目標價機率**：{stats['prob_touch_target']:.2%}
- **觸及停損價機率**：{stats['prob_touch_stop']:.2%}
- **期末價格高於今日機率**：{stats['prob_end_higher']:.2%}

## 📈 價格預測統計
- **期末平均價格**：{stats['final_mean']:,.2f}
- **期末中位價格**：{stats['final_median']:,.2f}
- **期末最大價格**：{stats['final_max']:,.2f}
- **期末最小價格**：{stats['final_min']:,.2f}
- **期末價格標準差**：{stats['final_std']:,.2f}

## ⚙️ 模型波動度估計
- **平均對數報酬率 (mu)**：{gp['mu']:.6f}
- **ARCH 係數 (alpha)**：{gp['alpha']:.4f}
- **GARCH 係數 (beta)**：{gp['beta']:.4f}
- **長期年化波動度 (Unconditional Vol)**：{gp['unconditional_vol'] * np.sqrt(252):.2%}
- **期末最新條件年化波動度**：{np.sqrt(gp['last_sigma_sq']) * np.sqrt(252):.2%}
"""
        # Obsidian 儲存組件
        render_obsidian_save_widget(
            title_default=f"{symbol}_量化模擬報告",
            content=sim_report_md,
            tags=["quant-simulation", symbol.replace(".", "_")]
        )


# ==========================================
# TAB 3: 🔍 產業鏈供應鏈反查 (Google Search Grounding)
# ==========================================
with tab_chain:
    st.markdown("### 🔍 產業鏈與供應鏈定位反查 (聯網搜尋 Grounding)")
    st.markdown("輸入產業關鍵字（如：`導線架`、`CoWoS`）或上市櫃公司名稱（如：`長華`、`日月光`），AI 將結合 **Google Search 聯網即時搜尋技術 (Grounding)**，搜尋 2026 最新市場資訊，列出該產業的上、中、下游關係、相關代表公司、核心技術、潛在成長動能與目前的短缺瓶頸，並能自動定位公司所在的防守角色與競爭壁壘。")
    
    chain_keyword = st.text_input("輸入公司名稱或產業關鍵字", value="導線架", placeholder="例如：導線架、長華、先進光、CoWoS、散熱模組...")
    
    if st.button("🔍 開始產業深度反查與連網搜尋", type="primary", use_container_width=True):
        if not chain_keyword.strip():
            st.error("請輸入關鍵字！")
        elif not st.session_state.api_key:
            st.error("請在左側控制台輸入您的 Gemini API Key！")
        else:
            with st.spinner(f"正在啟動 Google Search 聯網查詢並梳理『{chain_keyword}』的台灣產業鏈上下游關係..."):
                prompt = f"""你是一個專業的台灣半導體與產業供應鏈分析大師。
請針對使用者提供的產業關鍵字或公司名稱（關鍵字：'{chain_keyword}'）進行深入剖析。

請利用你的搜尋工具獲取最新資訊（當前時間是2026年，請多參考最新台股產業概況與技術發展），並提供以下結構化報告：

# 🔍 產業鏈與供應鏈分析報告：{chain_keyword}

## 1. 公司與產業定位反查
(如果輸入是公司，請查明它是做什麼的、屬於哪一個產業、在供應鏈中的上中下游位置，以及市佔率、競爭壁壘與客戶防守位置；如果輸入是產業/設備/材料，請列出代表性的台股上市櫃公司及其所屬的位置與特徵)

## 2. 產業鏈結構圖 (上、中、下游)
(請整理出該產業的上、中、下游供應鏈，建議用 Markdown 表格或文字樹狀圖呈現)
* **上游 (原料、關鍵組件或設計)**：核心技術、代工廠或主要代表公司。
* **中游 (製造、加工或設備)**：製造工藝、封裝或組件代表公司。
* **下游 (封裝測試、系統整合與終端應用)**：應用場景與系統整合廠。

## 3. 核心技術與進入壁壘
(此產業或公司的核心技術是什麼？有哪些高門檻與專利壁壘？例如：導線架中的超高精密電鍍、蝕刻技術等)

## 4. 產業成長動能 (2026 最新趨勢)
(分析目前的產業成長動能，例如 AI 伺服器、車用電子、先進封裝 CoWoS 等帶來的拉貨效應)

## 5. 短缺瓶頸與產能挑戰
(目前面臨的材料短缺、產能限制、設備交期、地緣政治風險或技術升級瓶頸)
"""
                try:
                    from google.genai import types
                    
                    # 啟用 Google 搜尋工具進行資訊接地 (Grounding)
                    grounding_tool = types.Tool(
                        google_search=types.GoogleSearch()
                    )
                    config = types.GenerateContentConfig(
                        tools=[grounding_tool]
                    )
                    
                    response = call_gemini_with_retry(prompt, config=config)
                    
                    # 讀取 grounding 元數據
                    queries = []
                    sources = []
                    
                    candidate = response.candidates[0]
                    if candidate.grounding_metadata:
                        meta = candidate.grounding_metadata
                        if meta.web_search_queries:
                            queries = list(meta.web_search_queries)
                        if meta.grounding_chunks:
                            for chunk in meta.grounding_chunks:
                                if chunk.web:
                                    sources.append({
                                        "title": chunk.web.title,
                                        "url": chunk.web.uri
                                    })
                                    
                    st.session_state.last_chain_data = response.text
                    st.session_state.chain_queries = queries
                    st.session_state.chain_sources = sources
                    st.success("✅ 產業鏈反查完成！")
                    
                except Exception as e:
                    st.error(f"❌ 查詢失敗: {str(e)}")
                    
    # 顯示反查結果
    if "last_chain_data" in st.session_state and st.session_state.last_chain_data:
        st.markdown("---")
        st.markdown(st.session_state.last_chain_data)
        st.markdown("---")
        
        # 顯示 Google Grounding 搜尋軌跡與文獻參考
        if st.session_state.get("chain_queries") or st.session_state.get("chain_sources"):
            with st.container(border=True):
                st.markdown("#### 🔍 Google Search 聯網搜尋軌跡 (Grounding)")
                if st.session_state.get("chain_queries"):
                    st.markdown("**AI 生成的搜尋關鍵字：**")
                    for q in st.session_state.chain_queries:
                        st.markdown(f"- `\"{q}\"`")
                        
                if st.session_state.get("chain_sources"):
                    st.markdown("**參考的即時文獻來源：**")
                    for s in st.session_state.chain_sources:
                        st.markdown(f"- [{s['title']}]({s['url']})")
            st.markdown("---")
            
        # Obsidian 儲存組件
        render_obsidian_save_widget(
            title_default=f"{chain_keyword}_產業分析",
            content=st.session_state.last_chain_data,
            tags=["industry-map", chain_keyword.replace(" ", "_")]
        )


# ==========================================
# TAB 4: ✍️ 投資決策報告生成
# ==========================================
with tab_report:
    st.markdown("### ✍️ 投資決策建議書綜合生成")
    st.markdown("本模組能將您在 **分頁二 (平行宇宙模擬)** 的量化概率結論、以及 **分頁三 (產業鏈反查)** 得到的產業特徵相結合，並融入您的個人交易心得與催化劑觀察，自動生成一份機構等級、邏輯完整的個股投資決策建議書。")
    
    # 自動代入前述步驟的成果
    symbol_default = st.session_state.last_symbol if st.session_state.last_symbol else "0050.TW"
    
    with st.container(border=True):
        col_r1, col_r2 = st.columns([1, 1])
        with col_r1:
            report_symbol = st.text_input("分析標的代號 (Symbol)", value=symbol_default, key="rep_sym")
            
            # 量化數據自動或手動代入
            if st.session_state.last_sim_data:
                sd = st.session_state.last_sim_data
                st.info(f"📊 已自動偵測到 **{sd['last_price']:.2f}** 的 GARCH 模擬數據（達標勝率 {sd['victory_rate']:.2%}）。")
                use_auto_sim = st.checkbox("採用自動偵測到的量化數據", value=True)
            else:
                st.warning("⚠️ 偵測不到 GARCH 模擬數據。您可以先到分頁二執行模擬，或在此手動輸入。")
                use_auto_sim = False
                
            if not use_auto_sim:
                target_p_rep = st.number_input("手動設定目標價", value=current_price_val * 1.1)
                stop_p_rep = st.number_input("手動設定停損價", value=current_price_val * 0.9)
                victory_r_rep = st.slider("手動設定勝率 (%)", 0, 100, 50) / 100.0
            else:
                target_p_rep = sd['target']
                stop_p_rep = sd['stop']
                victory_r_rep = sd['victory_rate']
                
        with col_r2:
            # 產業資訊自動或手動代入
            if st.session_state.last_chain_data:
                st.info("🔍 已自動偵測到分頁三的產業鏈分析報告。")
                use_auto_chain = st.checkbox("採用自動偵測到的產業鏈報告", value=True)
            else:
                st.warning("⚠️ 偵測不到產業鏈分析數據。您可以先到分頁三執行查詢，或在下方補充。")
                use_auto_chain = False
                
            if not use_auto_chain:
                chain_text_rep = st.text_area("補充產業基本面資訊...", height=120, placeholder="在此輸入相關產業上下游、動能或瓶頸...")
            else:
                chain_text_rep = st.session_state.last_chain_data[:1000] + "\n...(以下略，AI 會以完整報告為參考)"

    # 使用者心得
    user_notes = st.text_area("✍️ 您的交易觀察或催化劑心得", height=150, placeholder="例如：\n1. 長華在導線架市佔高，近期法說會提及高精密蝕刻產能已被 AI 晶片封裝包下，具有高度催化空間。\n2. 大盤目前高檔震盪，需防範融資餘額過高的回檔風險。")
    
    if st.button("📝 生成完整投資決策報告", type="primary", use_container_width=True):
        if not report_symbol.strip():
            st.error("請填寫分析標的！")
        elif not st.session_state.api_key:
            st.error("請在左側控制台輸入您的 Gemini API Key！")
        else:
            with st.spinner("策略分析師正在撰寫報告，整合量化模型與基本面研究..."):
                sim_meta = {}
                if use_auto_sim and st.session_state.last_sim_data:
                    sd = st.session_state.last_sim_data
                    sim_meta = {
                        "target": sd["target"],
                        "stop": sd["stop"],
                        "victory_rate": sd["victory_rate"],
                        "stop_rate": sd["stop_rate"],
                        "higher_rate": sd["higher_rate"],
                        "median_price": sd["median_price"]
                    }
                else:
                    sim_meta = {
                        "target": target_p_rep,
                        "stop": stop_p_rep,
                        "victory_rate": victory_r_rep,
                        "stop_rate": 1.0 - victory_r_rep, # 防呆
                        "higher_rate": 0.50,
                        "median_price": target_p_rep * 0.95
                    }
                    
                prompt = f"""你是一個專業的首席投資策略分析師。請結合以下提供的量化模擬數據、產業鏈研究報告與使用者筆記，生成一份高規格的繁體中文投資決策建議書。

【輸入資訊】
- 標的名稱/代號：{report_symbol}
- 量化模擬數據 (VT-GARCH-t)：
  * 目標價/停損價：{sim_meta['target']:,.2f} / {sim_meta['stop']:,.2f}
  * 先達標勝率：{sim_meta['victory_rate']:.2%}
  * 觸及停損機率：{sim_meta['stop_rate']:.2%}
  * 期末收紅機率：{sim_meta['higher_rate']:.2%}
  * 模擬期末中位價：{sim_meta['median_price']:,.2f}
- 產業鏈分析報告摘要：
  {chain_text_rep}
- 使用者觀察筆記：
  {user_notes}

請以這些豐富資訊，產出一份格式完整、語氣客觀嚴謹的 Markdown 報告，包含以下單元：
# 📈 {report_symbol} 智能量化投資分析與決策建議書

## 一、 量化模擬與隨機機率評估
(詳細分析蒙地卡羅模擬結果。探討在 GARCH 變時波動度下，該標的在模擬期間觸及目標價與停損價的機率，以及達標勝率 {sim_meta['victory_rate']:.2%} 的涵義。評估風險報酬比是否合適)

## 二、 產業鏈定位與基本面核心動能
(整合產業鏈反查報告，分析該標的或所屬產業在上中下游的防守位置，以及 2026 年最新成長動能與產能短缺瓶頸)

## 三、 使用者觀點與催化劑分析
(結合使用者的筆記，分析可能觸發股價上漲或下跌的關鍵事件或催化劑)

## 四、 綜合評等與操作策略建議
1. **投資評等**：(強力買進 / 買進 / 中立 / 避險)
2. **操作策略**：(具體的進場區間、加碼點、停損出場與目標出場策略)
3. **風險提示**：(列出最壞情況下的風控防線與市場下行風險)
"""
                try:
                    response = call_gemini_with_retry([prompt])
                    st.session_state.proposal_result = response.text
                    st.success("✅ 投資決策報告生成成功！")
                except Exception as e:
                    st.error(f"❌ 生成失敗: {str(e)}")
                    
    # 顯示報告結果
    if "proposal_result" in st.session_state:
        st.markdown("---")
        st.markdown(st.session_state.proposal_result)
        st.markdown("---")
        
        # Obsidian 儲存組件
        render_obsidian_save_widget(
            title_default=f"{report_symbol}_決策建議書",
            content=st.session_state.proposal_result,
            tags=["investment-proposal", report_symbol.replace(".", "_")]
        )

# ==========================================
# TAB 5: 📈 總經儀表板
# ==========================================
with tab_macro:
    if render_macro_tab is not None:
        render_macro_tab()
    else:
        st.warning("找不到 macro_tab.py，請確認 macro_tab.py、macro_snapshot.csv、options_pc.csv、m2_m1b.csv 和三張圖都在同一個資料夾。")

# ==========================================
# TAB 6: 📰 市場話題
# ==========================================
with tab_topics:
    if render_topics_tab is not None:
        render_topics_tab()
    else:
        st.warning("找不到 topics_tab.py，請確認 topics_tab.py 和 topics_YYYY-MM-DD.md 在同一個資料夾。")
