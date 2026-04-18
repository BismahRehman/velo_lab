import pandas as pd

def classify_predictions(is_wf_pred, oos_wf_pred, prob_threshold):

    is_wf_pred_class = is_wf_pred.copy()
    oos_wf_pred_class = oos_wf_pred.copy()

    is_wf_pred_class['Prediction'] = (is_wf_pred_class['Prediction_Prob'] >= prob_threshold).astype(int)
    oos_wf_pred_class['Prediction'] = (oos_wf_pred_class['Prediction_Prob'] >= prob_threshold).astype(int)

    return is_wf_pred_class, oos_wf_pred_class