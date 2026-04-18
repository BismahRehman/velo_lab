from typing import Dict, Any, Union, List
import pandas as pd
import numpy as np


def restructure_stocks_results(stocks_results):
            
    restructured_data = {
        'metrics': {},
        'activity': {},
        'equity_curve': {},
        'return_scatter': {},
        'binned_return': {},    
        'latest_predictions': {},
        'latest_probabilities': {},
        'latest_dates': {},
        'total_runtime':{},
    }
    
    for stock_symbol, stock_data in stocks_results.items():
        models_data = stock_data.get('models', {})
        
        restructured_data['metrics'][stock_symbol] = {'models': {}}
        restructured_data['activity'][stock_symbol] = {'models': {}}
        restructured_data['equity_curve'][stock_symbol] = {'models': {}}
        restructured_data['return_scatter'][stock_symbol] = {'models': {}}
        restructured_data['binned_return'][stock_symbol] = {'models': {}}
        restructured_data['latest_predictions'][stock_symbol] = {'models': {}}
        restructured_data['latest_probabilities'][stock_symbol] = {'models': {}}
        restructured_data['latest_dates'][stock_symbol] = {'models': {}}
        restructured_data['total_runtime'][stock_symbol] = {'models': {}}
        
        for model_name, model_data in models_data.items():
            # Safely skip models missing required sections
            metrics = model_data.get('metrics')
            activity = model_data.get('activity')
            equity_curve = model_data.get('equity_curve')
            if metrics is None or activity is None or equity_curve is None:
                continue
            restructured_data['metrics'][stock_symbol]['models'][model_name] = metrics
            restructured_data['activity'][stock_symbol]['models'][model_name] = activity
            restructured_data['equity_curve'][stock_symbol]['models'][model_name] = equity_curve
            restructured_data['return_scatter'][stock_symbol]['models'][model_name] = model_data.get('return_scatter', {})
            restructured_data['binned_return'][stock_symbol]['models'][model_name] = model_data.get('binned_return', {})
            # restructured_data['latest_predictions'][stock_symbol]['models'][model_name] = model_data['latest_predictions']
            # restructured_data['latest_probabilities'][stock_symbol]['models'][model_name] = model_data['latest_probabilities']
            # restructured_data['latest_dates'][stock_symbol]['models'][model_name] = model_data['latest_dates']
            # restructured_data['total_runtime'][stock_symbol]['models'][model_name] = model_data['total_runtime']
    
    return restructured_data

def dataframe_to_dict_safe(df):
    """Convert DataFrame to dictionary, ensuring timestamps are JSON serializable."""
    if isinstance(df, pd.DataFrame):
        # First convert timestamps
        df_safe = df.applymap(lambda x: x.isoformat() if isinstance(x, pd.Timestamp) else x)
        # Then handle NaN values
        df_safe = df_safe.replace({np.nan: None})
        return df_safe.to_dict()
    return df  # If not a DataFrame

def clean_json_data(data):
    """Replace NaN values with None in JSON data to make it PostgreSQL compatible."""
    if isinstance(data, dict):
        return {k: clean_json_data(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [clean_json_data(item) for item in data]
    elif isinstance(data, (float, np.float64, np.float32)) and (pd.isna(data) or np.isnan(data)):
        return None
    return data