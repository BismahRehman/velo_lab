import numpy as np
import pandas as pd


def calculate_binned_return_analysis(df_model_specific, ticker="All", model="All"):
    """
    Calculates mean next day return (%) and counts for binned prediction probabilities.
    Returns structured data instead of plotting directly.
    """

    if df_model_specific is None or df_model_specific.empty:
        return None

    # Apply filters
    df_filtered = df_model_specific.copy()

    # Drop missing values
    df_filtered = df_filtered.dropna(subset=["Next_Day_Return", "Prediction_Prob"])
    if df_filtered.empty:
        return None

    # Define bins
    min_prob = df_filtered["Prediction_Prob"].min()
    max_prob = df_filtered["Prediction_Prob"].max()

    if min_prob == max_prob:
        bins = np.linspace(min_prob - 0.05, max_prob + 0.05, 11)
    else:
        bins = np.linspace(min_prob, max_prob, 11)

    # Bin probabilities
    df_filtered["Prob_Bin"] = pd.cut(df_filtered["Prediction_Prob"], bins=bins, include_lowest=True)

    # Aggregate stats
    binned_data = (
        df_filtered.groupby("Prob_Bin", observed=True)
        .agg({"Next_Day_Return": ["mean", "count"]})
        .dropna()
    )
    binned_data.columns = ["mean_return", "count"]

    # Convert mean return to percentage
    binned_data["mean_return"] = binned_data["mean_return"] * 100

    # Calculate bin centers for plotting
    bin_centers = [interval.mid for interval in binned_data.index]
    width = (bins[1] - bins[0]) * 0.9 if len(bins) > 1 else 0

    return {
        "bin_centers": bin_centers,
        "mean_return": binned_data["mean_return"].tolist(),
        "counts": binned_data["count"].tolist(),
        "width": width,
    }


def calculate_scatter_plot_data(df_model_specific):
    """Calculates scatter plot data and regression line from model prediction data."""
    if df_model_specific is None or df_model_specific.empty:
        return None

    x_data = df_model_specific["Prediction_Prob"]
    y_data = df_model_specific["Next_Day_Return"]

    scatter_data = {
        "Prediction_Prob": x_data.tolist(),
        "Actual": y_data.tolist(),
    }

    # Drop NaN/inf values for regression calculation
    valid_data = pd.DataFrame({'x': x_data, 'y': y_data}).replace([np.inf, -np.inf], np.nan).dropna()
    
    if len(valid_data) > 1:
        x_fit = valid_data['x']
        y_fit = valid_data['y']
        slope, intercept = np.polyfit(x_fit, y_fit, 1)
        line_x = np.array([x_fit.min(), x_fit.max()])
        line_y = slope * line_x + intercept
        scatter_data["regression_line"] = {
            "x": line_x.tolist(),
            "y": line_y.tolist(),
            "slope": slope,
        }
    
    return scatter_data
