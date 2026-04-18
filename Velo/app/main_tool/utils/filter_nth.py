import pandas as pd

def filter_nth(df, pred_horizon):

    # Initialize an empty list to store filtered data for each Ticker
    filtered_list = []

    # Loop through each unique Ticker
    for ticker in df['Ticker'].unique():
        # Filter the DataFrame for the current Ticker
        ticker_data = df[df['Ticker'] == ticker]

        # Apply the horizon filter
        filtered_ticker_data = ticker_data.iloc[::pred_horizon]

        # Append the filtered data to the list
        filtered_list.append(filtered_ticker_data)

    # Concatenate the filtered data for all tickers into one DataFrame
    filtered_df = pd.concat(filtered_list, ignore_index=True)

    return filtered_df