from fastapi.responses import JSONResponse
from datetime import datetime

def validate_walkforward_params(df, in_sample, out_of_sample):
    if 'Ticker' not in df.columns:
        return False,"DataFrame must have a 'Ticker' column"
    
    min_required_length = in_sample + out_of_sample
    
    for ticker in df['Ticker'].unique():
        ticker_data_length = len(df[df['Ticker'] == ticker])
        if ticker_data_length < min_required_length:
            return False,f"Ticker {ticker} has insufficient data ({ticker_data_length} rows). Needs at least {min_required_length} rows (in_sample + out_of_sample)"
    
    return True