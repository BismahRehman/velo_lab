from pydantic import BaseModel

# Define the SummaryItem schema
class SummaryItem(BaseModel):
    ticker: str
    model: str
    accuracy: float
    model_value: float
    buy_hold_value: float
