def restructure_summary_results(stocks_results):
    summary_data = {
        'summary': {}
    }
    
    for stock_symbol, stock_data in stocks_results.items():
        models_data = stock_data.get('models', {})
        summary_data['summary'][stock_symbol] = {'models': {}}
        
        for model_name, model_data in models_data.items():
            # Access the relevant metrics directly
            metrics = model_data.get('metrics', {})
            equity_curve = model_data.get('equity_curve', {}).get('metrics', {})

            # Get the last values from model and buy_and_hold metrics
            model_metrics = equity_curve.get('model', {})
            bh_metrics = equity_curve.get('buy_and_hold', {})
            
            summary_data['summary'][stock_symbol]['models'][model_name] = {
                'accuracy': metrics.get('out_of_sample', {}).get('accuracy', None),
                'model_value': model_metrics.get('ending_value', None),  # Using ending_value from equity_curve
                'buy_hold_value': bh_metrics.get('ending_value', None)   # Using ending_value from equity_curve
            }
    
    
    return summary_data