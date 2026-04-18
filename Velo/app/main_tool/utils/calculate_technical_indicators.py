import pandas as pd
import numpy as np
import pandas_ta as ta

def _ensure_fast_slow(fast: int, slow: int) -> tuple:
    # pandas_ta expects fast < slow for MACD/PPO; if the user supplies fast >= slow,
    # swap them so the output column naming and calculations are consistent.
    return (fast, slow) if fast < slow else (slow, fast)

def calculate_technical_indicators(df, indicators):
    result_df = pd.DataFrame()

    # Iterate over each Ticker and compute indicators
    for ticker in df['Ticker'].unique():
        ticker_data = df[df['Ticker'] == ticker].copy()

        # Calculate technical indicators for the current ticker
        for indicator_name, periods in indicators.items():
            for period in periods:

                if indicator_name == 'SMA':
                    ticker_data[f'SMA_{period}'] = ta.sma(ticker_data['Close'], length=period)

                elif indicator_name == 'EMA':
                    ticker_data[f'EMA_{period}'] = ta.ema(ticker_data['Close'], length=period)

                elif indicator_name == 'RSI':
                    ticker_data[f'RSI_{period}'] = ta.rsi(ticker_data['Close'], length=period)

                elif indicator_name == 'MOM':
                    ticker_data[f'MOM_{period}'] = ta.mom(ticker_data['Close'], length=period)

                elif indicator_name == 'PPO':
                    fast, slow = _ensure_fast_slow(int(period), 70)
                    ppo = ta.ppo(ticker_data['Close'], fast=fast, slow=slow, signal=9)
                    if ppo is None or getattr(ppo, "empty", False):
                        ticker_data[f'PPO_line_{period}'] = np.nan
                        ticker_data[f'PPO_signal_{period}'] = np.nan
                        ticker_data[f'PPO_histogram_{period}'] = np.nan
                    else:
                        ppo_line_col = next((c for c in ppo.columns if c.startswith("PPO_") and not c.startswith(("PPOh_", "PPOs_"))), None)
                        ppo_signal_col = next((c for c in ppo.columns if c.startswith("PPOs_")), None)
                        ppo_hist_col = next((c for c in ppo.columns if c.startswith("PPOh_")), None)
                        if not (ppo_line_col and ppo_signal_col and ppo_hist_col):
                            raise KeyError(f"Unexpected PPO output columns: {list(ppo.columns)}")
                        ticker_data[f'PPO_line_{period}'] = ppo[ppo_line_col]         # PPO line
                        ticker_data[f'PPO_signal_{period}'] = ppo[ppo_signal_col]     # Signal line
                        ticker_data[f'PPO_histogram_{period}'] = ppo[ppo_hist_col]    # Histogram

                elif indicator_name == 'ATR':
                    ticker_data[f'ATR_{period}'] = ta.atr(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], length=period)

                elif indicator_name == 'ADX':
                    adx_result = ta.adx(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], length=period)
                    adx_column = f"ADX_{period}"  # Dynamically identify the correct column
                    ticker_data[f'ADX_{period}'] = adx_result[adx_column]

                elif indicator_name == 'Open Return':
                    ticker_data[f'Return_{period}'] = ticker_data['Open'].pct_change(periods=period)

                elif indicator_name == 'High Return':
                    ticker_data[f'Return_{period}'] = ticker_data['High'].pct_change(periods=period)

                elif indicator_name == 'Low Return':
                    ticker_data[f'Return_{period}'] = ticker_data['Low'].pct_change(periods=period)

                elif indicator_name == 'Close Return':
                    ticker_data[f'Return_{period}'] = ticker_data['Close'].pct_change(periods=period)

                elif indicator_name == 'Volume Return':
                    ticker_data[f'Return_{period}'] = ticker_data['Volume'].pct_change(periods=period)

                elif indicator_name == 'ADOSC':
                    ticker_data[f'ADOSC_{period}'] = ta.adosc(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], ticker_data['Volume'])

                elif indicator_name == 'MACD':
                    fast, slow = _ensure_fast_slow(int(period), 70)
                    macd = ta.macd(ticker_data['Close'], fast=fast, slow=slow, signal=9)
                    if macd is None or getattr(macd, "empty", False):
                        ticker_data[f'MACD_{period}'] = np.nan
                        ticker_data[f'MACD_Signal_{period}'] = np.nan
                        ticker_data[f'MACD_Hist_{period}'] = np.nan
                    else:
                        macd_line_col = next((c for c in macd.columns if c.startswith("MACD_") and not c.startswith(("MACDh_", "MACDs_"))), None)
                        macd_signal_col = next((c for c in macd.columns if c.startswith("MACDs_")), None)
                        macd_hist_col = next((c for c in macd.columns if c.startswith("MACDh_")), None)
                        if not (macd_line_col and macd_signal_col and macd_hist_col):
                            raise KeyError(f"Unexpected MACD output columns: {list(macd.columns)}")
                        ticker_data[f'MACD_{period}'] = macd[macd_line_col]           # MACD line
                        ticker_data[f'MACD_Signal_{period}'] = macd[macd_signal_col]  # Signal line
                        ticker_data[f'MACD_Hist_{period}'] = macd[macd_hist_col]      # Histogram

                elif indicator_name == 'DMP':
                    adx = df.ta.adx(length=period)
                    ticker_data[f'DMP_{period}'] = adx[f'DMP_{period}']

                elif indicator_name == 'DMN':
                    adx = df.ta.adx(length=period)
                    ticker_data[f'DMN_{period}'] = adx[f'DMN_{period}']

                elif indicator_name == 'ROC':
                    ticker_data[f'ROC_{period}'] = ta.roc(ticker_data['Close'], length=period)

                elif indicator_name == 'STOCH':
                    stoch = ta.stoch(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], k=period)  # Only specify the k period
                    stoch_k_column_name = f"STOCHk_{period}_3_3"
                    stoch_d_column_name = f"STOCHd_{period}_3_3"
                    ticker_data[f'STOCH_K_{period}'] = stoch[stoch_k_column_name]  # %K line
                    ticker_data[f'STOCH_D_{period}'] = stoch[stoch_d_column_name]  # %D line

                elif indicator_name == 'WILLR':
                    ticker_data[f'WILLR_{period}'] = ta.willr(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], length=period)

                elif indicator_name == 'WMA':
                    ticker_data[f'WMA_{period}'] = ta.wma(ticker_data['Close'], length=period)

                elif indicator_name == 'STDEV':
                    ticker_data[f'STDEV_{period}'] = ta.stdev(ticker_data['Close'], length=period)

                elif indicator_name == 'Close/EMA':
                    ema = ta.ema(ticker_data['Close'], length=period)
                    ticker_data[f'Close_EMA_{period}'] = ticker_data['Close'] / ema

                elif indicator_name == 'Close/ATR':
                    atr = ta.atr(ticker_data['High'], ticker_data['Low'], ticker_data['Close'], length=period)
                    ticker_data[f'Close_ATR_{period}'] = ticker_data['Close'] / atr

                elif indicator_name == 'Close/STDEV':
                    stdev = ta.stdev(ticker_data['Close'], length=period)
                    ticker_data[f'Close_STDEV_{period}'] = ticker_data['Close'] / stdev

                elif indicator_name == 'Close/SMA':
                    sma = ta.sma(ticker_data['Close'], length=period)
                    ticker_data[f'Close_SMA_{period}'] = ticker_data['Close'] / sma

                elif indicator_name == 'Close/MOM':
                    mom = ta.mom(ticker_data['Close'], length=period)
                    ticker_data[f'Close_MOM_{period}'] = ticker_data['Close'] / mom

                elif indicator_name == 'Open Lag':
                    ticker_data[f'Open_Lag_{period}'] = ticker_data['Open'].shift(period)

                elif indicator_name == 'High Lag':
                    ticker_data[f'High_Lag_{period}'] = ticker_data['High'].shift(period)

                elif indicator_name == 'Low Lag':
                    ticker_data[f'Low_Lag_{period}'] = ticker_data['Low'].shift(period)

                elif indicator_name == 'Close Lag':
                    ticker_data[f'Close_Lag_{period}'] = ticker_data['Close'].shift(period)

                elif indicator_name == 'Volume Lag':
                    ticker_data[f'Volume_Lag_{period}'] = ticker_data['Volume'].shift(period)

                else:
                    raise ValueError(f"Unsupported indicator: {indicator_name}")

        result_df = pd.concat([result_df, ticker_data], ignore_index=True)

    def replace_infs(dataframe):
        for col in dataframe.columns:
            if dataframe[col].dtype.kind in 'fc':  # Check for float or complex columns
                max_value = dataframe[col][np.isfinite(dataframe[col])].max()  # Max finite value
                min_value = dataframe[col][np.isfinite(dataframe[col])].min()  # Min finite value
                dataframe[col].replace(np.inf, max_value, inplace=True)
                dataframe[col].replace(-np.inf, min_value, inplace=True)

    # Drop rows with NaN values (except 'Up_or_Down_Shifted')
    result_df_dropped = result_df.dropna(subset=[col for col in result_df.columns if col != 'Up_or_Down_Shifted'])

    # Replace infinities only once after dropping NaN values
    replace_infs(result_df_dropped)

    return result_df, result_df_dropped