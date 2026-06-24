from simulation_engine import GarchSimulator
from datetime import datetime

symbol = "2317.TW"
start_date = datetime(2020, 1, 1)

try:
    print("Step 1: Fetching data...")
    df_stock = GarchSimulator.fetch_stock_data(symbol, start_date.strftime("%Y-%m-%d"))
    print("df_stock shape:", df_stock.shape)
    print("df_stock columns:", df_stock.columns)
    
    print("Step 2: Fitting GARCH...")
    returns = df_stock['Log_Return'].values
    last_price = float(df_stock['Close'].iloc[-1])
    garch_params = GarchSimulator.fit_vt_garch(returns)
    print("GARCH fitted successfully.")
    
    print("Step 3: Simulating paths...")
    paths = GarchSimulator.simulate_paths(
        last_price=last_price,
        garch_params=garch_params,
        days=60,
        num_paths=1000,
        df=5.0,
        skew=1.0
    )
    print("Paths shape:", paths.shape)
    
    print("Step 4: Calculating probabilities...")
    stats = GarchSimulator.calculate_probabilities(
        paths=paths,
        target_price=last_price*1.1,
        stop_loss_price=last_price*0.9
    )
    print("Stats calculated successfully.")
    
except Exception as e:
    import traceback
    print("Error occurred!")
    traceback.print_exc()
