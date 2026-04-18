import pandas as pd
import numpy as np

def target_column(df, pred_horizon):

    # Create a copy of the DataFrame to avoid modifying the original
    result_df = df.copy()

    # Define column names dynamically based on pred_horizon
    return_col = f'Return_{pred_horizon}d'
    up_or_down_col = 'Up_or_Down'
    up_or_down_shifted_col = 'Up_or_Down_Shifted'

    # Loop through each unique ticker in the DataFrame
    tickers = result_df['Ticker'].unique()
    for ticker in tickers:
        # Filter data for the current ticker
        ticker_data = result_df[result_df['Ticker'] == ticker].copy()

        # Calculate returns based on 'Close' and pred_horizon
        ticker_data[return_col] = (ticker_data['Close'] - ticker_data['Close'].shift(pred_horizon)) / ticker_data['Close'].shift(pred_horizon)

        # Add a binary column indicating if the price went up (1) or down (0) based on pred_horizon returns
        ticker_data[up_or_down_col] = ticker_data[return_col].apply(lambda x: 1 if pd.notna(x) and x > 0 else (0 if pd.notna(x) else np.nan))

        # Shift the 'Up_or_Down' column up by pred_horizon to align with the next period's movement
        ticker_data[up_or_down_shifted_col] = ticker_data[up_or_down_col].shift(-pred_horizon)

        # Assign the calculated columns back to the main DataFrame
        result_df.loc[result_df['Ticker'] == ticker, return_col] = ticker_data[return_col]
        result_df.loc[result_df['Ticker'] == ticker, up_or_down_col] = ticker_data[up_or_down_col]
        result_df.loc[result_df['Ticker'] == ticker, up_or_down_shifted_col] = ticker_data[up_or_down_shifted_col]

    return result_df