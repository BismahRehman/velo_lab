from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class APIError(Exception):
    def __init__(self, status_code: int, message: str, data=None):
        self.status_code = status_code
        self.message = message
        self.data = data if data else []


def validate_recipe_parameters(start_date, end_date, pred_horizon, in_sample, out_of_sample):
    """
    Validates recipe parameters and provides clear error messages.
    Returns (is_valid: bool, error_message: str, suggestions: dict)
    """
    from datetime import datetime, timedelta
    
    errors = []
    suggestions = {}
    
    # Convert dates to datetime if they're strings
    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, "%Y-%m-%d")
    if isinstance(end_date, str):
        end_date = datetime.strptime(end_date, "%Y-%m-%d")
    
    # Calculate total days
    total_days = (end_date - start_date).days
    # Check if we have enough data for the prediction horizon
    min_required_days = pred_horizon * 2  # Need at least 2x pred_horizon for meaningful predictions
    if total_days < min_required_days:
        errors.append(f"Insufficient data for prediction horizon of {pred_horizon} days. Need at least {min_required_days} days.")
        suggested_horizon = max(1, total_days // 2)
        suggestions["pred_horizon"] = min(suggested_horizon, 7)  # Cap at 7 as it's known to work well
    
    # Check if we have enough data for in_sample and out_of_sample
    required_training_days = in_sample + out_of_sample
    if total_days < required_training_days:
        errors.append(f"Insufficient data for training. Have {total_days} days, need {required_training_days} days.")
        # Suggest adjusted values maintaining the ratio
        ratio = in_sample / (in_sample + out_of_sample)
        suggested_in_sample = int(total_days * ratio * 0.8)  # Leave some buffer
        suggested_out_sample = int(total_days * (1 - ratio) * 0.8)
        suggestions["in_sample"] = max(1, suggested_in_sample)
        suggestions["out_of_sample"] = max(1, suggested_out_sample)
    
    # Check if prediction horizon is reasonable compared to in_sample
    if pred_horizon > in_sample / 3:  # Rule of thumb: pred_horizon should be <= 1/3 of in_sample
        errors.append(f"Prediction horizon ({pred_horizon}) is too large compared to in-sample period ({in_sample}).")
        suggestions["pred_horizon"] = max(1, in_sample // 3)
    
    return len(errors) == 0, errors, suggestions

def create_validation_error_response(errors, suggestions):
    """
    Creates a structured error response for the frontend.
    """
    return {
        "status": "error",
        "message": "Parameter validation failed",
        "details": {
            "errors": errors,
            "suggestions": suggestions,
            "help": "Consider adjusting your parameters based on the suggestions."
        }
    }
