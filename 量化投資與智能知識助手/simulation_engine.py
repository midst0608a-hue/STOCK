import numpy as np
import pandas as pd
import yfinance as yf
from scipy.optimize import minimize
from scipy.special import gamma
import time

class GarchSimulator:
    """
    量化投資波動度建模與路徑生成引擎 (VT-GARCH-t / skew-t 蒙地卡羅模擬器)
    """
    
    @staticmethod
    def fetch_stock_data(symbol: str, start_date: str = "2020-01-01") -> pd.DataFrame:
        """
        利用 yfinance 抓取股票歷史數據，並計算每日對數報酬率
        """
        # 下載歷史股價
        df = yf.download(symbol, start=start_date, progress=False)
        if df.empty:
            raise ValueError(f"無法獲取標的代號 {symbol} 的數據，請檢查代號是否正確。")
            
        # 建立乾淨的 DataFrame 只包含 Close
        new_df = pd.DataFrame(index=df.index)
        
        # 處理 MultiIndex 列 (如 yfinance v0.2.x 單一標的也可能用 MultiIndex)
        if isinstance(df.columns, pd.MultiIndex):
            if 'Close' in df.columns.levels[0]:
                close_df = df['Close']
                if symbol in close_df.columns:
                    new_df['Close'] = close_df[symbol]
                else:
                    new_df['Close'] = close_df.iloc[:, 0]
            else:
                raise ValueError(f"找不到 'Close' 欄位，請檢查數據格式。")
        else:
            if 'Close' in df.columns:
                new_df['Close'] = df['Close']
            else:
                raise ValueError(f"找不到 'Close' 欄位，請檢查數據格式。")
                
        # 確保資料是數值型態並計算對數報酬率
        new_df['Close'] = pd.to_numeric(new_df['Close'], errors='coerce')
        new_df = new_df.dropna()
        
        if new_df.empty:
            raise ValueError(f"處理後股價數據為空，請檢查時間區間與代號。")
            
        new_df['Log_Return'] = np.log(new_df['Close'] / new_df['Close'].shift(1))
        new_df = new_df.dropna()
        return new_df

    @staticmethod
    def fit_vt_garch(returns: np.ndarray) -> dict:
        """
        波動度標靶 (Volatility-Targeting) GARCH(1,1) 模型參數估計。
        對數報酬率：r_t = mu + epsilon_t
        條件變異數：sigma_t^2 = omega + alpha * epsilon_{t-1}^2 + beta * sigma_{t-1}^2
        其中 Volatility-Targeting 限制式：omega = V_L * (1 - alpha - beta)，
        V_L 為歷史樣本變異數，故只需最佳化 alpha, beta 與平均值 mu。
        """
        # 樣本大小與歷史變異數
        n = len(returns)
        sample_var = np.var(returns)
        sample_mean = np.mean(returns)
        
        # 定義負對數概似函數 (假設殘差服從常態分配以求配適穩定性)
        def loss_func(params):
            mu, alpha, beta = params
            
            # 限制式檢查
            if alpha < 0 or beta < 0 or (alpha + beta) >= 0.999:
                return 1e10
                
            omega = sample_var * (1.0 - alpha - beta)
            
            # 初始化變異數數列 (第一天設為樣本變異數)
            sigmas_sq = np.zeros(n)
            sigmas_sq[0] = sample_var
            
            eps = returns - mu
            
            for t in range(1, n):
                sigmas_sq[t] = omega + alpha * (eps[t-1]**2) + beta * sigmas_sq[t-1]
                
            # 計算常態分佈負對數概似值
            # 加上防數值溢位處理
            sigmas_sq = np.clip(sigmas_sq, 1e-10, None)
            likelihood = 0.5 * np.sum(np.log(2 * np.pi * sigmas_sq) + (eps**2) / sigmas_sq)
            return likelihood

        # 初始值設定
        init_params = [sample_mean, 0.05, 0.90]
        # 參數邊界 (mu 無限制, alpha 在 [0.001, 0.2] 間, beta 在 [0.01, 0.98] 間)
        bounds = [(None, None), (1e-4, 0.3), (1e-3, 0.98)]
        
        try:
            res = minimize(loss_func, init_params, bounds=bounds, method='L-BFGS-B')
            if res.success:
                mu_fit, alpha_fit, beta_fit = res.x
                omega_fit = sample_var * (1.0 - alpha_fit - beta_fit)
            else:
                # 最佳化失敗，使用極具代表性的預設金融時間序列參數 (波動度持續性高)
                mu_fit, alpha_fit, beta_fit = sample_mean, 0.06, 0.92
                omega_fit = sample_var * (1.0 - alpha_fit - beta_fit)
        except Exception:
            # 發生例外時的防呆 fallback
            mu_fit, alpha_fit, beta_fit = sample_mean, 0.06, 0.92
            omega_fit = sample_var * (1.0 - alpha_fit - beta_fit)

        # 計算最後一天的變異數作為預測未來起點 (sigma_N^2)
        eps = returns - mu_fit
        last_sigma_sq = sample_var
        for t in range(1, n):
            last_sigma_sq = omega_fit + alpha_fit * (eps[t-1]**2) + beta_fit * last_sigma_sq

        return {
            "mu": mu_fit,
            "alpha": alpha_fit,
            "beta": beta_fit,
            "omega": omega_fit,
            "last_sigma_sq": last_sigma_sq,
            "unconditional_vol": np.sqrt(sample_var) # 長期歷史年化波動度起點
        }

    @staticmethod
    def generate_skew_t_innovations(df: float, skew: float, size: int) -> np.ndarray:
        """
        採用 Fernandez & Steel (1998) 方法，生成服從 Skewed Student-t 分配的隨機數。
        當 skew = 1.0 時，退化為標準對稱 Student-t。
        當 skew < 1.0 時，為負偏態 (適合美股等有大跌緩漲特性的市場)。
        回傳已標準化 (期望值 0, 變異數 1) 的隨機數陣列。
        """
        # df 必須大於 2 變異數才存在
        df = max(2.01, df)
        
        # 1. 抽樣 Uniform (0, 1) 用於決定正負區間
        u = np.random.uniform(0, 1, size)
        
        # 2. 抽樣對稱的標準 Student-t
        t_shocks = np.random.standard_t(df, size)
        abs_t = np.abs(t_shocks)
        
        # 3. 根據偏態參數 skew (lambda) 進行 Fernandez-Steel 轉換
        y = np.zeros(size)
        cutoff = 1.0 / (1.0 + skew**2)
        
        # 左尾 (負向波動倍數加大)
        left_mask = u < cutoff
        y[left_mask] = -skew * abs_t[left_mask]
        
        # 右尾 (正向波動縮小)
        y[~left_mask] = (1.0 / skew) * abs_t[~left_mask]
        
        # 4. 標準化處理 (減去期望值，除以標準差)
        # 期望值常數 m1 = E(|X|) 其中 X 服從對稱 t 分配
        m1 = (2.0 * np.sqrt(df - 2.0) * gamma((df + 1.0) / 2.0)) / (
            np.sqrt(np.pi) * (df - 1.0) * gamma(df / 2.0)
        )
        
        # E(Y)
        mean_y = m1 * ((1.0 / skew) - skew)
        
        # Var(Y)
        var_y = (skew**2 + (1.0 / skew**2) - 1.0) * (df / (df - 2.0)) - (mean_y**2)
        
        # 標準化 z
        z = (y - mean_y) / np.sqrt(var_y)
        return z

    @classmethod
    def simulate_paths(cls, 
                       last_price: float, 
                       garch_params: dict, 
                       days: int = 60, 
                       num_paths: int = 1000, 
                       df: float = 5.0, 
                       skew: float = 1.0) -> np.ndarray:
        """
        利用蒙地卡羅方法，依據配適好的 GARCH 模型參數模擬未來的價格路徑。
        - df: 自由度 (Student-t 超參數，通常設在 4~8 之間代表肥尾程度)
        - skew: 偏態參數 (1.0 為對稱，小於 1.0 為左偏/負偏，代表大跌機率高)
        回傳維度為 (days + 1, num_paths) 的價格矩陣，第一列皆為 last_price。
        """
        mu = garch_params["mu"]
        alpha = garch_params["alpha"]
        beta = garch_params["beta"]
        omega = garch_params["omega"]
        
        # 初始化價格與變異數矩陣
        price_matrix = np.zeros((days + 1, num_paths))
        price_matrix[0, :] = last_price
        
        sigmas_sq = np.zeros((days + 1, num_paths))
        sigmas_sq[0, :] = garch_params["last_sigma_sq"]
        
        # 前一日的隨機干擾初始化 (以最後一日變異數與均值估算初始 eps)
        last_eps = np.random.normal(0, np.sqrt(garch_params["last_sigma_sq"]), num_paths)
        
        # 逐日進行模擬
        for t in range(1, days + 1):
            # 1. 繪製標準化 Student-t / Skew-t 隨機項
            z = cls.generate_skew_t_innovations(df, skew, num_paths)
            
            # 2. 更新變異數 (GARCH(1,1) 方程式)
            sigmas_sq[t, :] = omega + alpha * (last_eps**2) + beta * sigmas_sq[t-1, :]
            
            # 3. 計算今日對數報酬率： r_t = mu + z * sigma
            sigma = np.sqrt(sigmas_sq[t, :])
            log_returns = mu + z * sigma
            
            # 4. 更新股價
            price_matrix[t, :] = price_matrix[t-1, :] * np.exp(log_returns)
            
            # 5. 儲存今日的殘差供明日變異數更新使用
            last_eps = z * sigma
            
        return price_matrix

    @staticmethod
    def calculate_probabilities(paths: np.ndarray, 
                                target_price: float = None, 
                                stop_loss_price: float = None) -> dict:
        """
        平行宇宙條件機率計算器：
        1. 觸及目標價的機率 (不論中間是否跌破停損)
        2. 「達標勝率」：在觸及停損價之前，先觸及目標價的機率
        3. 跌破停損價的機率
        4. 最終結算日高於起點的機率
        """
        num_paths = paths.shape[1]
        days = paths.shape[0] - 1
        start_price = paths[0, 0]
        
        # 標記路徑是否觸及
        touched_target = np.zeros(num_paths, dtype=bool)
        touched_stop = np.zeros(num_paths, dtype=bool)
        target_first = np.zeros(num_paths, dtype=bool) # 先達標
        
        for p in range(num_paths):
            path = paths[:, p]
            
            # 尋找首次觸及索引 (0為第一天起點)
            target_idx = np.where(path >= target_price)[0] if target_price else []
            stop_idx = np.where(path <= stop_loss_price)[0] if stop_loss_price else []
            
            has_target = len(target_idx) > 0
            has_stop = len(stop_idx) > 0
            
            touched_target[p] = has_target
            touched_stop[p] = has_stop
            
            if has_target and not has_stop:
                target_first[p] = True
            elif has_target and has_stop:
                # 比較時間先後
                if target_idx[0] < stop_idx[0]:
                    target_first[p] = True
                    
        prob_target = np.sum(touched_target) / num_paths
        prob_stop = np.sum(touched_stop) / num_paths
        prob_success_ratio = np.sum(target_first) / num_paths
        prob_end_higher = np.sum(paths[-1, :] > start_price) / num_paths
        
        # 統計資訊
        final_prices = paths[-1, :]
        return {
            "prob_touch_target": prob_target,
            "prob_touch_stop": prob_stop,
            "prob_success_ratio": prob_success_ratio, # 先碰目標未碰停損
            "prob_end_higher": prob_end_higher,
            "final_mean": np.mean(final_prices),
            "final_median": np.median(final_prices),
            "final_min": np.min(final_prices),
            "final_max": np.max(final_prices),
            "final_std": np.std(final_prices)
        }
