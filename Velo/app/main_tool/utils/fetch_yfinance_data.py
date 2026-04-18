# -*- coding: utf-8 -*-
"""fetch_preloaded_data.py

Modified to use only preloaded data sources, removing Yahoo Finance API dependency.

Supported sources (in order):
1) Explicit CSV path passed via saved_data_file
2) Combined/individual CSVs in new_utils/data_files
3) Excel workbook at velo-be/stock_data.xlsx with one sheet per ticker
"""

import os
import pandas as pd
from datetime import datetime
from typing import List, Union


def _resolve_data_folder() -> str:
    """Return the path to the default data_files folder."""
    return os.path.join(os.path.dirname(__file__), "..", "new_utils", "data_files")


def _resolve_excel_path() -> str:
    """Return the absolute path to the Excel workbook with per-ticker sheets."""
    # This file lives at: velo-be/Velo/app/main_tool/utils/fetch_yfinance_data.py
    # Excel lives at:     velo-be/stock_data.xlsx
    # So we go up 4 directories to reach velo-be/
    excel_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "..", "stock_data.xlsx"
    )
    return os.path.abspath(excel_path)


def _load_from_csv(
    saved_data_file: str,
    tickers: List[str],
    start_date: Union[str, datetime],
    end_date: Union[str, datetime],
) -> pd.DataFrame:
    if not os.path.exists(saved_data_file):
        raise FileNotFoundError(f"Preloaded data file not found: {saved_data_file}")

    df = pd.read_csv(saved_data_file)
    if "Date" not in df.columns:
        raise ValueError("CSV missing required 'Date' column")
    if "Ticker" not in df.columns:
        raise ValueError("CSV missing required 'Ticker' column")

    df["Date"] = pd.to_datetime(df["Date"])

    filtered_frames = []
    for ticker in tickers:
        tdf = df[df["Ticker"] == ticker]
        tdf = tdf[
            (tdf["Date"] >= pd.to_datetime(start_date))
            & (tdf["Date"] <= pd.to_datetime(end_date))
        ]
        tdf = tdf.sort_values(by="Date", ascending=True)
        if not tdf.empty:
            filtered_frames.append(tdf)

    if not filtered_frames:
        raise ValueError(
            f"No data available for any of the requested tickers {tickers} in the date range {start_date} to {end_date}"
        )

    out = pd.concat(filtered_frames, ignore_index=True)
    return out.round(3)


def _load_from_data_files_folder(
    tickers: List[str], start_date: Union[str, datetime], end_date: Union[str, datetime]
) -> pd.DataFrame:
    data_folder = _resolve_data_folder()
    os.makedirs(data_folder, exist_ok=True)

    candidate_files = []
    # Combined file naming convention
    combined_name = f"{'_'.join(tickers).lower()}_2000_2025.csv"
    candidate_files.append(os.path.join(data_folder, combined_name))
    # Individual file naming convention (only when a single ticker is requested)
    if len(tickers) == 1:
        candidate_files.append(
            os.path.join(data_folder, f"{tickers[0].lower()}_2000_2025.csv")
        )

    for path in candidate_files:
        if path and os.path.exists(path):
            return _load_from_csv(path, tickers, start_date, end_date)

    # If nothing matched, raise so caller can try the Excel workbook fallback
    available = (
        [f for f in os.listdir(data_folder) if f.endswith(".csv")]
        if os.path.exists(data_folder)
        else []
    )
    raise FileNotFoundError(
        f"No matching CSV in {data_folder} for tickers {tickers}. Available: {available}"
    )


def _normalize_ohlcv(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    # Ensure standard columns and add Ticker
    # Allow some flexibility in column names (e.g., Adj Close presence)
    columns_map = {
        "date": "Date",
        "open": "Open",
        "high": "High",
        "low": "Low",
        "close": "Close",
        "volume": "Volume",
    }

    # Standardize columns: title case if necessary
    normalized = df.copy()
    normalized.columns = [str(c).strip() for c in normalized.columns]

    # Try to map lowercase to proper case if needed
    lower_to_actual = {c.lower(): c for c in normalized.columns}
    for low_key, proper in columns_map.items():
        if proper not in normalized.columns:
            if low_key in lower_to_actual:
                normalized.rename(
                    columns={lower_to_actual[low_key]: proper}, inplace=True
                )

    required = ["Date", "Open", "High", "Low", "Close"]
    for col in required:
        if col not in normalized.columns:
            raise ValueError(
                f"Excel sheet for {ticker} missing required column '{col}'"
            )

    # Volume optional; if missing, create with NaN
    if "Volume" not in normalized.columns:
        normalized["Volume"] = pd.NA

    # Add ticker and select columns
    normalized["Ticker"] = ticker
    normalized["Date"] = pd.to_datetime(normalized["Date"])
    normalized = normalized[
        ["Date", "Open", "High", "Low", "Close", "Volume", "Ticker"]
    ]
    normalized = normalized.sort_values("Date")
    return normalized


def _load_from_excel(
    tickers: List[str], start_date: Union[str, datetime], end_date: Union[str, datetime]
) -> pd.DataFrame:
    excel_path = _resolve_excel_path()
    if not os.path.exists(excel_path):
        raise FileNotFoundError(f"Excel workbook not found at: {excel_path}")

    xls = pd.ExcelFile(excel_path)
    sheets = set(xls.sheet_names)

    frames = []
    missing = []
    for ticker in tickers:
        sheet_name = ticker
        if sheet_name not in sheets:
            # Also try upper/lower variants
            if ticker.upper() in sheets:
                sheet_name = ticker.upper()
            elif ticker.lower() in sheets:
                sheet_name = ticker.lower()
            else:
                missing.append(ticker)
                continue

        raw = pd.read_excel(xls, sheet_name=sheet_name)
        norm = _normalize_ohlcv(raw, ticker=ticker)
        # Date filter
        mask = (norm["Date"] >= pd.to_datetime(start_date)) & (
            norm["Date"] <= pd.to_datetime(end_date)
        )
        norm = norm.loc[mask]
        if not norm.empty:
            frames.append(norm)

    if missing and not frames:
        raise ValueError(
            f"No data loaded from Excel for requested tickers {tickers}. Missing sheets: {missing}"
        )

    if not frames:
        raise ValueError(
            f"No data available for requested tickers {tickers} in the date range {start_date} to {end_date} from Excel"
        )

    out = pd.concat(frames, ignore_index=True)
    return out.round(3)


def fetch_yfinance_data(
    tickers: List[str],
    start_date: Union[str, datetime],
    end_date: Union[str, datetime],
    saved_data_file: str = "",
) -> pd.DataFrame:
    """
    Fetch stock data from preloaded sources only (no external APIs).

    Priority:
    1) Explicit CSV path (saved_data_file)
    2) CSVs in data_files folder
    3) Excel workbook with one sheet per ticker
    """
    # Try explicit CSV path first
    if saved_data_file:
        return _load_from_csv(saved_data_file, tickers, start_date, end_date)

    # Try CSVs in data_files folder
    try:
        return _load_from_data_files_folder(tickers, start_date, end_date)
    except FileNotFoundError:
        pass

    # Fallback to Excel workbook
    return _load_from_excel(tickers, start_date, end_date)
