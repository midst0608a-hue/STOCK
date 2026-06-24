@echo off
chcp 65001 >nul
echo ==========================================
echo    正在啟動「AI 智能量化投資與知識助手」...
echo ==========================================
echo.
echo 正在檢查並安裝必要的 Python 套件 (如 yfinance, streamlit, scipy)...
python -m pip install -r requirements.txt --quiet
if %errorlevel% neq 0 (
    echo.
    echo 警告：套件自動安裝失敗，嘗試手動安裝或確認網路連接。
)
echo.
echo 正在啟動網頁介面，並會自動為您開啟瀏覽器...
echo (若瀏覽器未自動跳出，請手動複製終端機畫面的網址貼到瀏覽器)
echo.
cd /d "%~dp0"
python -m streamlit run app.py
pause
