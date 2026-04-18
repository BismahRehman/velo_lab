import pandas as pd

def percent_split(dataset, is_pct, oos_pct=None):
    """
    Splits a dataset into in-sample (IS) and out-of-sample (OOS) sets based on percentages
    """
    if oos_pct is None:
        oos_pct = 1.0 - is_pct

    if (is_pct + oos_pct) != 1.0:
        raise ValueError("is_pct and oos_pct must sum to 1.0")

    all_is = []
    all_oos = []
    tickers = dataset['Ticker'].unique()

    for ticker in tickers:
        ticker_data = dataset[dataset['Ticker'] == ticker].copy()
        
        # Sort by date to ensure chronological split for each ticker
        ticker_data = ticker_data.sort_values(by='Date').reset_index(drop=True)

        split_index = int(len(ticker_data) * is_pct)
        
        is_split = ticker_data.iloc[:split_index].copy()
        oos_split = ticker_data.iloc[split_index:].copy()
        
        # Add a default Iteration column for consistency
        is_split['Iteration'] = 1
        oos_split['Iteration'] = 1
        
        all_is.append(is_split)
        all_oos.append(oos_split)

    # Concatenate all in-sample and out-of-sample sets
    is_final = pd.concat(all_is).reset_index(drop=True)
    oos_final = pd.concat(all_oos).reset_index(drop=True)
    
    return is_final, oos_final

