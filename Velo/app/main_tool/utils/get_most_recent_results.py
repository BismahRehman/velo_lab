import pandas as pd

def get_most_recent_results(oos_wf_pred_bt, is_wf_pred_bt):
    # Select the relevant columns from is_wf_pred_bt
    is_metrics = is_wf_pred_bt[
        ['Model', 'Ticker', 'Accuracy_All_IS', 'Recall_All_IS', 'Precision_All_IS', 'F1 Score_All_IS', 'AUC-ROC_All_IS']
    ]

    # Remove duplicates in is_metrics, keeping only the first occurrence for each Model and Ticker pair
    is_metrics = is_metrics.groupby(['Model', 'Ticker'], as_index=False).first()

    # Merge the sorted oos_wf_pred_bt with the selected columns from is_wf_pred_bt
    oos_wf_pred_bt_sorted = oos_wf_pred_bt.merge(
        is_metrics,
        on=['Model', 'Ticker'],
        how='left'
    )

    # Ensure the DataFrame is sorted by Ticker, Model, and Date in descending order
    oos_wf_pred_bt_sorted = oos_wf_pred_bt_sorted.sort_values(
        by=['Ticker', 'Model', 'Date'],
        ascending=[True, True, False]
    )

    # Get the latest and second latest data for each Ticker and Model combination
    def get_latest_and_second_latest(group):
        latest = group.iloc[0] if len(group) > 0 else None
        second_latest = group.iloc[1] if len(group) > 1 else None
        return latest, second_latest

    # Collect results for each Ticker and Model combination
    latest_records = []
    second_latest_records = []

    for (ticker, model), group in oos_wf_pred_bt_sorted.groupby(['Ticker', 'Model']):
        latest, second_latest = get_latest_and_second_latest(group)
        if latest is not None:
            latest_records.append(latest)
        if second_latest is not None:
            second_latest_records.append(second_latest)

    # Convert lists of records back into DataFrames
    oos_results_latest = pd.DataFrame(latest_records)[['Date', 'Ticker', 'Model', 'Iteration', 'Prediction', 'Prediction_Prob']]
    oos_results_yesterday = pd.DataFrame(second_latest_records)[[
        'Date',
        'Ticker',
        'Model',
        'Iteration',
        'BH_Value',
        'Model_Value',
        'Excess_Value',
        'BH_Value_Over_Activity',
        'Model_Value_Over_Activity',
        'BH_Annualized_Sharpe_Ratio',
        'Model_Annualized_Sharpe_Ratio',
        'BH_MDD',
        'Model_MDD',
        'BH_Total_Invested',
        'Model_Total_Invested',
        'Total_Days',
        'Model_Traded_Days',
        'Model_Do_Nothing_Days',
        'Model_Active_Trading_Days',
        'Pred_Horizon_Days_Elapsed',
        'True Positives',
        'False Positives',
        'False Negatives',
        'True Negatives',
        'Accuracy_All_OOS',
        'Recall_All_OOS',
        'Precision_All_OOS',
        'F1 Score_All_OOS',
        'AUC-ROC_All_OOS',
        'Accuracy_All_IS',
        'Recall_All_IS',
        'Precision_All_IS',
        'F1 Score_All_IS',
        'AUC-ROC_All_IS'
    ]]

    # Apply formatting
    oos_results_yesterday['BH_Value'] = oos_results_yesterday['BH_Value'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['Model_Value'] = oos_results_yesterday['Model_Value'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['Excess_Value'] = oos_results_yesterday['Excess_Value'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['BH_Value_Over_Activity'] = oos_results_yesterday['BH_Value_Over_Activity'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['Model_Value_Over_Activity'] = oos_results_yesterday['Model_Value_Over_Activity'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['BH_Annualized_Sharpe_Ratio'] = oos_results_yesterday['BH_Annualized_Sharpe_Ratio'].apply(lambda x: f"{x:.2f}")
    oos_results_yesterday['Model_Annualized_Sharpe_Ratio'] = oos_results_yesterday['Model_Annualized_Sharpe_Ratio'].apply(lambda x: f"{x:.2f}")
    oos_results_yesterday['BH_MDD'] = oos_results_yesterday['BH_MDD'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Model_MDD'] = oos_results_yesterday['Model_MDD'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['BH_Total_Invested'] = oos_results_yesterday['BH_Total_Invested'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['Model_Total_Invested'] = oos_results_yesterday['Model_Total_Invested'].apply(lambda x: f"${x:,.0f}")
    oos_results_yesterday['Model_Active_Trading_Days'] = oos_results_yesterday['Model_Active_Trading_Days'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Accuracy_All_OOS'] = oos_results_yesterday['Accuracy_All_OOS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Recall_All_OOS'] = oos_results_yesterday['Recall_All_OOS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Precision_All_OOS'] = oos_results_yesterday['Precision_All_OOS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['F1 Score_All_OOS'] = oos_results_yesterday['F1 Score_All_OOS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['AUC-ROC_All_OOS'] = oos_results_yesterday['AUC-ROC_All_OOS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Accuracy_All_IS'] = oos_results_yesterday['Accuracy_All_IS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Recall_All_IS'] = oos_results_yesterday['Recall_All_IS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['Precision_All_IS'] = oos_results_yesterday['Precision_All_IS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['F1 Score_All_IS'] = oos_results_yesterday['F1 Score_All_IS'].apply(lambda x: f"{x * 100:.1f}%")
    oos_results_yesterday['AUC-ROC_All_IS'] = oos_results_yesterday['AUC-ROC_All_IS'].apply(lambda x: f"{x * 100:.1f}%")

    return oos_results_latest, oos_results_yesterday