import pandas as pd

def filter_agg(df, pred_horizon):

    aggregated_data = []

    for ticker in df['Ticker'].unique():
        # Filter and sort data for current ticker
        ticker_data = df[df['Ticker'] == ticker].sort_values(by='Date')

        # Only process if we have enough data for at least one period
        if len(ticker_data) < pred_horizon:
            continue

        # Aggregate data by pred_horizon
        for i in range(0, len(ticker_data), pred_horizon):
            horizon_data = ticker_data.iloc[i:i + pred_horizon]

            # Only include complete periods
            if len(horizon_data) < pred_horizon:
                continue

            aggregated_row = {
                'Date': horizon_data['Date'].iloc[0],  # Start date of the horizon
                'Open': horizon_data['Open'].iloc[0],  # Open price of the first day
                'High': horizon_data['High'].max(),    # Highest price in the horizon
                'Low': horizon_data['Low'].min(),      # Lowest price in the horizon
                'Close': horizon_data['Close'].iloc[-1],  # Close price of the last day
                'Volume': horizon_data['Volume'].sum(),   # Total volume in the horizon
                'Ticker': ticker
            }

            # Handle additional columns by taking the last value
            for column in horizon_data.columns:
                if column not in aggregated_row:
                    aggregated_row[column] = horizon_data[column].iloc[-1]

            aggregated_data.append(aggregated_row)

    # Return empty DataFrame if no data
    if not aggregated_data:
        return pd.DataFrame()

    return pd.DataFrame(aggregated_data)