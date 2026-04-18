import pandas as pd
import numpy as np
from sklearn.metrics import roc_auc_score

def backtest(is_wf_pred, oos_wf_pred, initial_investment, pred_horizon, trading_fee, annual_risk_free_rate, backtest_type):
    is_backtest_df = []
    oos_backtest_df = []
    # Drop NaN's (for LSTM)
    is_wf_pred = is_wf_pred.dropna(subset=['Prediction', 'Prediction_Prob'])
    oos_wf_pred = oos_wf_pred.dropna(subset=['Prediction', 'Prediction_Prob'])

    # Calculate backtesting metrics for Ticker-Model-Iteration level
    for ticker in oos_wf_pred['Ticker'].unique():
        # Filter IS and OOS datasets for the current ticker
        ticker_df_oos = oos_wf_pred[oos_wf_pred['Ticker'] == ticker]
        ticker_df_is = is_wf_pred[is_wf_pred['Ticker'] == ticker]

        for model in ticker_df_oos['Model'].unique():
            # Filter IS and OOS datasets for the current model
            model_df_oos = ticker_df_oos[ticker_df_oos['Model'] == model].copy()
            model_df_is = ticker_df_is[ticker_df_is['Model'] == model].copy()

            # Sort by Date
            model_df_oos_sorted = model_df_oos.sort_values(by='Date')
            model_df_is_sorted = model_df_is.sort_values(by='Date')

            # ---- Compute Classification Metrics for IS ----
            true_positives_is = ((model_df_is_sorted['Prediction'] == 1) & (model_df_is_sorted['Up_or_Down_Shifted'] == 1)).sum()
            false_positives_is = ((model_df_is_sorted['Prediction'] == 1) & (model_df_is_sorted['Up_or_Down_Shifted'] == 0)).sum()
            false_negatives_is = ((model_df_is_sorted['Prediction'] == 0) & (model_df_is_sorted['Up_or_Down_Shifted'] == 1)).sum()
            true_negatives_is = ((model_df_is_sorted['Prediction'] == 0) & (model_df_is_sorted['Up_or_Down_Shifted'] == 0)).sum()

            # Compute IS Metrics
            accuracy_is = (true_positives_is + true_negatives_is) / len(model_df_is_sorted)
            recall_is = true_positives_is / (true_positives_is + false_negatives_is) if (true_positives_is + false_negatives_is) > 0 else 0
            precision_is = true_positives_is / (true_positives_is + false_positives_is) if (true_positives_is + false_positives_is) > 0 else 0
            f1score_is = (2 * precision_is * recall_is) / (precision_is + recall_is) if (precision_is + recall_is) > 0 else 0
            try:
                auc_roc_is = roc_auc_score(model_df_is_sorted['Up_or_Down_Shifted'], model_df_is_sorted['Prediction_Prob'])
            except ValueError as e:
                auc_roc_is = None  # Assign a default value or handle as needed

            # Assign IS Metrics
            model_df_is_sorted['Accuracy_All_IS'] = accuracy_is
            model_df_is_sorted['Recall_All_IS'] = recall_is
            model_df_is_sorted['Precision_All_IS'] = precision_is
            model_df_is_sorted['F1 Score_All_IS'] = f1score_is
            model_df_is_sorted['AUC-ROC_All_IS'] = auc_roc_is

            # Append IS processed DataFrame
            is_backtest_df.append(model_df_is_sorted)

            # ---- Compute Backtesting Metrics for OOS ----
            model_df_oos_sorted['Next_Day_Return'] = model_df_oos_sorted[f'Return_{pred_horizon}d'].shift(-1)
            model_df_oos_sorted['Model_Return'] = model_df_oos_sorted['Next_Day_Return'] * model_df_oos_sorted['Prediction']

            # Initialize necessary columns to ensure consistency across both backtest types
            model_df_oos_sorted['BH_Profit'] = 0.0
            model_df_oos_sorted['Model_Profit'] = 0.0
            model_df_oos_sorted['BH_Value'] = initial_investment
            model_df_oos_sorted['Model_Value'] = initial_investment
            model_df_oos_sorted['Excess_Value'] = 0.0

            # Reset index to prevent KeyError issues
            model_df_oos_sorted = model_df_oos_sorted.reset_index(drop=True)

            if backtest_type == 'fixed':
                # Fixed Investment Backtesting (Constant Capital Deployment)
                model_df_oos_sorted['BH_Profit'] = initial_investment * (1 - (2 * trading_fee)) * model_df_oos_sorted['Next_Day_Return']
                model_df_oos_sorted['Model_Profit'] = initial_investment * (1 - (2 * trading_fee)) * model_df_oos_sorted['Model_Return']
                model_df_oos_sorted['BH_Value'] = model_df_oos_sorted['BH_Profit'].cumsum()
                model_df_oos_sorted['Model_Value'] = model_df_oos_sorted['Model_Profit'].cumsum()

            elif backtest_type == 'compounded':
                # Initialize first row explicitly
                model_df_oos_sorted.loc[0, 'BH_Value'] = initial_investment
                model_df_oos_sorted.loc[0, 'Model_Value'] = initial_investment

                # Iterative value computation
                for i in range(1, len(model_df_oos_sorted)):
                    model_df_oos_sorted.loc[i, 'BH_Value'] = (
                        model_df_oos_sorted.loc[i-1, 'BH_Value'] * (1 + model_df_oos_sorted.loc[i, 'Next_Day_Return']) * (1 - 2 * trading_fee)
                    )
                    model_df_oos_sorted.loc[i, 'Model_Value'] = (
                        model_df_oos_sorted.loc[i-1, 'Model_Value'] * (1 + model_df_oos_sorted.loc[i, 'Model_Return']) * (1 - 2 * trading_fee)
                    )

                # Compute profits as daily change in value
                model_df_oos_sorted['BH_Profit'] = model_df_oos_sorted['BH_Value'].diff().fillna(0)
                model_df_oos_sorted['Model_Profit'] = model_df_oos_sorted['Model_Value'].diff().fillna(0)

            # Compute excess value consistently across both versions
            model_df_oos_sorted['Excess_Value'] = model_df_oos_sorted['Model_Value'] - model_df_oos_sorted['BH_Value']

            # Annualized Sharpe Ratio
            risk_free_rate = (annual_risk_free_rate * pred_horizon) / 252
            model_df_oos_sorted['BH_Annualized_Sharpe_Ratio'] = (((model_df_oos_sorted['Next_Day_Return'].mean() - risk_free_rate) / model_df_oos_sorted['Next_Day_Return'].std()) * np.sqrt(252 / pred_horizon))
            model_df_oos_sorted['Model_Annualized_Sharpe_Ratio'] = (((model_df_oos_sorted['Model_Return'].mean() - risk_free_rate) / model_df_oos_sorted['Model_Return'].std()) * np.sqrt(252 / pred_horizon))

            # Drawdown
            if backtest_type == 'fixed':
                # Build fixed equity curves
                model_df_oos_sorted['BH_Equity'] = initial_investment + model_df_oos_sorted['BH_Profit'].cumsum()
                model_df_oos_sorted['Model_Equity'] = initial_investment + model_df_oos_sorted['Model_Profit'].cumsum()

                # Compute drawdowns
                model_df_oos_sorted['BH_Peak'] = model_df_oos_sorted['BH_Equity'].cummax()
                model_df_oos_sorted['BH_Drawdown'] = (
                    model_df_oos_sorted['BH_Peak'] - model_df_oos_sorted['BH_Equity']
                ) / model_df_oos_sorted['BH_Peak']
                model_df_oos_sorted['BH_MDD'] = model_df_oos_sorted['BH_Drawdown'].max()

                model_df_oos_sorted['Model_Peak'] = model_df_oos_sorted['Model_Equity'].cummax()
                model_df_oos_sorted['Model_Drawdown'] = (
                    model_df_oos_sorted['Model_Peak'] - model_df_oos_sorted['Model_Equity']
                ) / model_df_oos_sorted['Model_Peak']
                model_df_oos_sorted['Model_MDD'] = model_df_oos_sorted['Model_Drawdown'].max()

            elif backtest_type == 'compounded':
                # Use compounded equity curves directly
                model_df_oos_sorted['BH_Peak'] = model_df_oos_sorted['BH_Value'].cummax()
                model_df_oos_sorted['BH_Drawdown'] = (
                    model_df_oos_sorted['BH_Peak'] - model_df_oos_sorted['BH_Value']
                ) / model_df_oos_sorted['BH_Peak']
                model_df_oos_sorted['BH_MDD'] = model_df_oos_sorted['BH_Drawdown'].max()

                model_df_oos_sorted['Model_Peak'] = model_df_oos_sorted['Model_Value'].cummax()
                model_df_oos_sorted['Model_Drawdown'] = (
                    model_df_oos_sorted['Model_Peak'] - model_df_oos_sorted['Model_Value']
                ) / model_df_oos_sorted['Model_Peak']
                model_df_oos_sorted['Model_MDD'] = model_df_oos_sorted['Model_Drawdown'].max()

            # Trading Days and Total Invested Capital
            model_df_oos_sorted['Total_Days'] = model_df_oos_sorted['Date'].count() * pred_horizon
            model_df_oos_sorted['Model_Traded_Days'] = model_df_oos_sorted[model_df_oos_sorted['Prediction'] == 1]['Date'].count() * pred_horizon
            model_df_oos_sorted['Model_Do_Nothing_Days'] = model_df_oos_sorted[model_df_oos_sorted['Prediction'] == 0]['Date'].count() * pred_horizon
            model_df_oos_sorted['Model_Active_Trading_Days'] = model_df_oos_sorted['Model_Traded_Days'] / model_df_oos_sorted['Total_Days']
            model_df_oos_sorted['Pred_Horizon_Days_Elapsed'] = np.arange(1, len(model_df_oos_sorted) + 1)

            # Ensure columns exist before processing 'Total_Invested'
            model_df_oos_sorted['BH_Total_Invested'] = 0.0
            model_df_oos_sorted['Model_Total_Invested'] = 0.0

            if backtest_type == 'fixed':
                model_df_oos_sorted['BH_Total_Invested'] = model_df_oos_sorted['Pred_Horizon_Days_Elapsed'] * initial_investment
                model_df_oos_sorted['Model_Total_Invested'] = model_df_oos_sorted['Prediction'].cumsum() * initial_investment

            elif backtest_type == 'compounded':
                # Initialize first row explicitly for consistency
                model_df_oos_sorted.loc[0, 'BH_Total_Invested'] = initial_investment
                model_df_oos_sorted.loc[0, 'Model_Total_Invested'] = initial_investment if model_df_oos_sorted.loc[0, 'Prediction'] else 0

                # Running total of investment at each step
                for i in range(1, len(model_df_oos_sorted)):
                    model_df_oos_sorted.loc[i, 'BH_Total_Invested'] = (
                        model_df_oos_sorted.loc[i-1, 'BH_Total_Invested'] + model_df_oos_sorted.loc[i-1, 'BH_Value'] * (1 - 2 * trading_fee)
                    )
                    model_df_oos_sorted.loc[i, 'Model_Total_Invested'] = (
                        model_df_oos_sorted.loc[i-1, 'Model_Total_Invested'] + model_df_oos_sorted.loc[i-1, 'Model_Value'] * (1 - 2 * trading_fee)
                        if model_df_oos_sorted.loc[i, 'Prediction'] else model_df_oos_sorted.loc[i-1, 'Model_Total_Invested']
                    )

            # Value over Activity
            model_df_oos_sorted['BH_Value_Over_Activity'] = model_df_oos_sorted['BH_Value'] / 1
            model_df_oos_sorted['Model_Value_Over_Activity'] = model_df_oos_sorted['Model_Value'] / model_df_oos_sorted['Model_Active_Trading_Days']

            # ---- Compute Classification Metrics for OOS ----
            # Exclude rows with NaN in 'Up_or_Down_Shifted'
            filtered_oos = model_df_oos_sorted.dropna(subset=['Up_or_Down_Shifted'])

            # Compute overall counts for each case
            true_positives_oos = ((filtered_oos['Prediction'] == 1) & (filtered_oos['Up_or_Down_Shifted'] == 1)).sum()
            false_positives_oos = ((filtered_oos['Prediction'] == 1) & (filtered_oos['Up_or_Down_Shifted'] == 0)).sum()
            false_negatives_oos = ((filtered_oos['Prediction'] == 0) & (filtered_oos['Up_or_Down_Shifted'] == 1)).sum()
            true_negatives_oos = ((filtered_oos['Prediction'] == 0) & (filtered_oos['Up_or_Down_Shifted'] == 0)).sum()

            model_df_oos_sorted['True Positives'] = true_positives_oos
            model_df_oos_sorted['False Positives'] = false_positives_oos
            model_df_oos_sorted['False Negatives'] = false_negatives_oos
            model_df_oos_sorted['True Negatives'] = true_negatives_oos

            # Compute OOS Metrics
            accuracy_oos = (true_positives_oos + true_negatives_oos) / len(filtered_oos) if len(filtered_oos) > 0 else 0.0
            recall_oos = true_positives_oos / (true_positives_oos + false_negatives_oos) if (true_positives_oos + false_negatives_oos) > 0 else 0.0
            precision_oos = true_positives_oos / (true_positives_oos + false_positives_oos) if (true_positives_oos + false_positives_oos) > 0 else 0.0
            f1score_oos = (2 * precision_oos * recall_oos) / (precision_oos + recall_oos) if (precision_oos + recall_oos) > 0 else 0.0

            # Compute AUC-ROC
            try:
                auc_roc_oos = roc_auc_score(filtered_oos['Up_or_Down_Shifted'], filtered_oos['Prediction_Prob'])
            except (ValueError, ZeroDivisionError):
                auc_roc_oos = 0.5  # Default to random classifier score

            # Assign OOS Metrics
            model_df_oos_sorted['Accuracy_All_OOS'] = accuracy_oos
            model_df_oos_sorted['Recall_All_OOS'] = recall_oos
            model_df_oos_sorted['Precision_All_OOS'] = precision_oos
            model_df_oos_sorted['F1 Score_All_OOS'] = f1score_oos
            model_df_oos_sorted['AUC-ROC_All_OOS'] = auc_roc_oos

            # Append OOS processed DataFrame
            oos_backtest_df.append(model_df_oos_sorted)

    # Concatenate IS and OOS DataFrames
    is_backtest_df = pd.concat(is_backtest_df).reset_index(drop=True)
    oos_backtest_df = pd.concat(oos_backtest_df).reset_index(drop=True)

    # Sort by 'Iteration', 'Ticker', 'Model', and 'Date'
    is_backtest_df = is_backtest_df.sort_values(by=['Iteration', 'Ticker', 'Model', 'Date'], ascending=[True, True, True, True])
    oos_backtest_df = oos_backtest_df.sort_values(by=['Iteration', 'Ticker', 'Model', 'Date'], ascending=[True, True, True, True])

    # Return IS and OOS backtest DataFrames
    return is_backtest_df, oos_backtest_df