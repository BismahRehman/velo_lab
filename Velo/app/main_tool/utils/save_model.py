CURRENT_MODELS = {}

def set_current_model(model_name: str, ticker: str):
    CURRENT_MODELS["CURRENT"] = {"model_name": model_name, "ticker": ticker}


def get_current_model():
    return CURRENT_MODELS.get("CURRENT", {"model_name": None, "ticker": None})
