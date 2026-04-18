def restructure_stocks_results(stocks_results):
            
    restructured_data = {
        'metrics': {},
        'activity': {},
        'equity_curve': {},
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
        restructured_data['latest_predictions'][stock_symbol] = {'models': {}}
        restructured_data['latest_probabilities'][stock_symbol] = {'models': {}}
        restructured_data['latest_dates'][stock_symbol] = {'models': {}},
        restructured_data['total_runtime'][stock_symbol] = {'models': {}}
        
        for model_name, model_data in models_data.items():
            restructured_data['metrics'][stock_symbol]['models'][model_name] = model_data['metrics']
            restructured_data['activity'][stock_symbol]['models'][model_name] = model_data['activity']
            restructured_data['equity_curve'][stock_symbol]['models'][model_name] = model_data['equity_curve']
            restructured_data['latest_predictions'][stock_symbol]['models'][model_name] = model_data['latest_predictions']
            restructured_data['latest_probabilities'][stock_symbol]['models'][model_name] = model_data['latest_probabilities']
            # restructured_data['latest_dates'][stock_symbol]['models'][model_name] = model_data['latest_dates']
            # restructured_data['total_runtime'][stock_symbol]['models'][model_name] = model_data['total_runtime']
    
    return restructured_data