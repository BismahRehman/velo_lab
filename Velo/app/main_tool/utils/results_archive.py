import pandas as pd
from datetime import datetime
# import gspread
# from oauth2client.service_account import ServiceAccountCredentials
# from google.colab import auth
# from googleapiclient.discovery import build
import tensorflow as tf
import subprocess

def results_archive(oos_results_yesterday, tickers, start_date, end_date, include_ohlcv, indicators, pred_horizon, in_sample, out_of_sample, initial_investment, models_to_run, hyperparams, model_runtime, total_runtime, trading_fee, prob_threshold, norm_method, enable_pca, pca_variance, pca_type, annual_risk_free_rate, aggregation_method, indicator_comp, saved_data_file, feature_importance_switch,credentials_path=None):

    # def get_user_email():

    #     auth.authenticate_user()
    #     service = build('oauth2', 'v2')
    #     user_info = service.userinfo().get().execute()
    #     return user_info['email']

    # # Google Sheets credentials and setup
    # scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
    # credentials = ServiceAccountCredentials.from_json_keyfile_name(credentials_path, scope)
    # client = gspread.authorize(credentials)
    # sheet = client.open("results_archive").sheet1

    # # Get the Colab user's email address
    # user_email = get_user_email()

    runtime_type = "CPU"  # Default to CPU

    # try:
    #     # Check for GPU
    #     gpu_devices = tf.config.list_physical_devices('GPU')
    #     if gpu_devices:
    #         # Use nvidia-smi to get the exact GPU model name
    #         gpu_info = subprocess.check_output('nvidia-smi --query-gpu=gpu_name --format=csv,noheader', shell=True)
    #         runtime_type = gpu_info.decode('utf-8').strip() + " GPU"
    #     elif tf.config.list_physical_devices('TPU'):
    #         # Check for TPU
    #         runtime_type = "TPU"  # Default to TPU if detected
    #         tpu_name = tf.distribute.cluster_resolver.TPUClusterResolver().get_master()
    #         if "v2" in tpu_name:
    #             runtime_type = "TPU v2"
    #         elif "v3" in tpu_name:
    #             runtime_type = "TPU v3"
    # except Exception as e:
    #     print(f"Error detecting runtime type: {e}")
    # Add parameters as additional columns
    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, '%Y-%m-%d')

    if isinstance(end_date, str):
        end_date = datetime.strptime(end_date, '%Y-%m-%d')

    oos_results_yesterday = oos_results_yesterday.copy()
    oos_results_yesterday['Tickers'] = str(tickers)
    oos_results_yesterday['Start_Date'] = start_date.strftime('%Y-%m-%d')
    oos_results_yesterday['End_Date'] = end_date.strftime('%Y-%m-%d')
    oos_results_yesterday['Include_OHLCV'] = str(include_ohlcv)
    oos_results_yesterday['Indicators'] = str(indicators)
    oos_results_yesterday['Pred_Horizon'] = pred_horizon
    oos_results_yesterday['In_Sample'] = in_sample
    oos_results_yesterday['Out_of_Sample'] = out_of_sample
    oos_results_yesterday['Initial_Investment'] = initial_investment
    oos_results_yesterday['Annual_Risk_Free_Rate'] = annual_risk_free_rate
    oos_results_yesterday['Models_To_Run'] = str(models_to_run)
    oos_results_yesterday['Hyperparams'] = str(hyperparams)
    oos_results_yesterday['Timestamp'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')  # Convert to string format
    oos_results_yesterday['User_Email'] = credentials_path  # Add user's email address
    oos_results_yesterday['Model_Runtime'] = model_runtime
    oos_results_yesterday['Total_Runtime'] = total_runtime
    oos_results_yesterday['Runtime_Type'] = runtime_type
    oos_results_yesterday['Trading_Fee'] = trading_fee
    oos_results_yesterday['Prob_Threshold'] = prob_threshold
    oos_results_yesterday['Norm_Method'] = norm_method
    oos_results_yesterday['Enable_PCA'] = enable_pca
    oos_results_yesterday['PCA_Variance'] = pca_variance
    oos_results_yesterday['PCA_Type'] = pca_type
    oos_results_yesterday['Aggregation_Method'] = aggregation_method
    oos_results_yesterday['Indicator_Computation'] = indicator_comp
    oos_results_yesterday['Saved_Data_File'] = saved_data_file
    oos_results_yesterday['Feature_Importance'] = feature_importance_switch

    # Convert DataFrame to Python-native types for JSON serialization
    oos_results_yesterday = oos_results_yesterday.applymap(
        lambda x: x.isoformat() if isinstance(x, pd.Timestamp) else x
    )  # Convert any remaining Timestamp objects
    oos_results_yesterday = oos_results_yesterday.astype(str)  # Ensure all values are strings

    # Convert DataFrame to list of lists
    rows_to_append = oos_results_yesterday.values.tolist()
    return oos_results_yesterday

    # Append the data to the Google Sheet
    # sheet.append_rows(rows_to_append, value_input_option='USER_ENTERED')