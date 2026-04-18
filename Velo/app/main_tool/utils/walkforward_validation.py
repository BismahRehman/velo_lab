import pandas as pd
from .simple_split import percent_split
from .logger import logger

def walkforward_validation(df, in_sample, out_of_sample):
    try:
        # Create lists to hold all in-sample (train) and out-of-sample (test) sets for concatenation
        all_is = []
        all_oos = []
        # Loop through each unique ticker in the DataFrame
        tickers = df['Ticker'].unique()

        for ticker in tickers:
            # Filter data for the current ticker
            ticker_data = df[df['Ticker'] == ticker].copy().reset_index(drop=True)

            # Iteration counter
            iteration = 1

            # Loop over the data to create rolling in-sample and out-of-sample windows
            for start in range(0, len(ticker_data) - in_sample, out_of_sample):
                # In-sample window
                train = ticker_data.iloc[start:start + in_sample].copy()

                # Out-of-sample window: ensure you capture the last part even if it's smaller than out_of_sample
                test = ticker_data.iloc[start + in_sample:start + in_sample + out_of_sample].copy()

                # Stop if no more data
                if len(test) == 0:
                    break

                # Add 'Iteration' column to both train and test DataFrames
                train['Iteration'] = iteration
                test['Iteration'] = iteration

                # Add train and test sets to the respective lists for final concatenation
                all_is.append(train)
                all_oos.append(test)

                # Increment the iteration counter
                iteration += 1

        # Concatenate all in-sample (train) and out-of-sample (test) sets vertically
        is_wf = pd.concat(all_is).reset_index(drop=True)
        oos_wf = pd.concat(all_oos).reset_index(drop=True)

        return is_wf, oos_wf
    except ValueError as e:
        if "No objects to concatenate" in str(e):
                        # Fall back to percent split
            total = in_sample + out_of_sample
            is_pct = in_sample/total
            oos_pct = out_of_sample/total

            logger.warning(
                f"Insufficient data for walkforward validation ({len(df)} rows). "
                f"Falling back to percent split (train: {is_pct*100}%, test: {oos_pct*100}%)",
                extra={"original_error": str(e), "fallback_method": "percent_split"}
            )

            return percent_split(df, is_pct, oos_pct)
        else:
            # Re-raise other validation errors
            raise
    # Example usage:
    # is_wf, oos_wf = walkforward_validation(df, in_sample=100, out_of_sample=10)