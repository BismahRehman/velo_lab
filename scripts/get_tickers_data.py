import requests
import time
import tempfile
import zipfile
import re
import shutil
import xml.sax.saxutils as saxutils
from datetime import datetime, timedelta
import os
from typing import Optional


def _append_rows_to_xlsx_by_patch(file_path: str, sheet_name_to_row: dict) -> None:

    with zipfile.ZipFile(file_path, "r") as z:
        workbook_xml = z.read("xl/workbook.xml").decode("utf-8")
        rels_xml = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")

    name_to_rid = {}
    for m in re.finditer(r'<sheet\s[^>]*\bname="([^"]*)"[^>]*\br:id="([^"]*)"', workbook_xml):
        name_to_rid[m.group(1)] = m.group(2)

    rid_to_path = {}
    for m in re.finditer(r"<Relationship[^>]+>", rels_xml):
        tag = m.group(0)
        id_m = re.search(r'\bId="([^"]*)"', tag)
        target_m = re.search(r'\bTarget="([^"]*)"', tag)
        if id_m and target_m:
            target = target_m.group(1).lstrip("/")
            rid_to_path[id_m.group(1)] = target if target.startswith("xl") else "xl/" + target

    dir_path = tempfile.mkdtemp()
    try:
        with zipfile.ZipFile(file_path, "r") as z:
            z.extractall(dir_path)

        for sheet_name, row_data in sheet_name_to_row.items():

            ws_path = os.path.join(dir_path, rid_to_path[name_to_rid[sheet_name]])

            with open(ws_path, "r", encoding="utf-8") as f:
                content = f.read()

            new_date = str(row_data[0])

            # Avoid duplicate appends by checking if this date already exists in
            # column A anywhere in the worksheet XML.
            existing_date_match = re.search(
                rf'<c\b[^>]*\br="A\d+"[^>]*>.*?<t>{re.escape(new_date)}</t>.*?</c>',
                content,
                re.DOTALL
            )
            if existing_date_match:
                print(f"⏭ Skipping {sheet_name} — already updated")
                continue

            row_nums = [int(m.group(1)) for m in re.finditer(r'<row\s[^>]*\br="(\d+)"', content)]
            last_row = max(row_nums, default=0)

            next_row = last_row + 1

            def cell_xml(col_letter, value, row):

                if value is None:
                    return f'<c r="{col_letter}{row}"/>'

                if isinstance(value, str):
                    value = saxutils.escape(value)
                    return f'<c r="{col_letter}{row}" t="inlineStr"><is><t>{value}</t></is></c>'

                return f'<c r="{col_letter}{row}"><v>{value}</v></c>'

            cols = ["A","B","C","D","E","F","G"]

            cells = "".join(
                cell_xml(cols[i], row_data[i], next_row)
                for i in range(len(row_data))
            )

            new_row = f'<row r="{next_row}">{cells}</row>'

            content = re.sub(
                r"(</\w*:?sheetData>)",
                f"{new_row}\\1",
                content,
                count=1
            )

            with open(ws_path, "w", encoding="utf-8") as f:
                f.write(content)

        temp_xlsx = file_path + ".tmp"
        with zipfile.ZipFile(temp_xlsx, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(dir_path):
                for name in files:
                    path = os.path.join(root, name)
                    arcname = os.path.relpath(path, dir_path).replace("\\", "/")
                    z.write(path, arcname)

        os.replace(temp_xlsx, file_path)

    finally:
        shutil.rmtree(dir_path, ignore_errors=True)


# ===============================
# MAIN DATA FETCH
# ===============================

def fetch_and_update_tickers_data():

    OUTPUT_FILE = os.path.join(
        os.path.dirname(__file__),
        "..",
        "stock_data.xlsx"
    )

    if not os.path.exists(OUTPUT_FILE):
        print("❌ Excel file not found")
        return False

    URL = "https://stockquote.io/get_data"

    HEADERS = {
        "Content-Type": "application/json",
        "Origin": "https://stockquote.io",
        "Referer": "https://stockquote.io/",
        "User-Agent": "Mozilla/5.0"
    }

    US_STOCKS = [
        "AAPL","MSFT","NVDA","TSLA","AMZN","META","SPY","QQQ","EEM","IWM","BND",
        "BTC-USD","ETH-USD","USDT-USD","EURUSD=X","CADUSD=X","GBPUSD=X","GC=F",
        "CL=F","SI=F","XU100","RELIANCE.NS","INFY.NS","HDFCBANK.NS","ICICIBANK.NS",
        "TCS.NS","BHARTIARTL.NS","ADANIENT.NS","LT.NS","BAJFINANCE.NS","ITC.NS",
        "^NSEI","^BSESN","NIFTYBEES.NS","SETFNIFBK.NS","USDINR=X","EURINR=X",
        "BTC-INR","XU100.IS","^OMX","^KS11","^GSPC","000001.SS","000300.SS"
    ]

    today = datetime.utcnow().date()
    yesterday = today - timedelta(days=1)

    start_date = yesterday.strftime("%Y-%m-%d")
    end_date = today.strftime("%Y-%m-%d")

    appended_rows = {}

    for ticker in US_STOCKS:

        payload = {
            "ticker": ticker,
            "start_date": start_date,
            "end_date": end_date
        }

        try:

            print(f"🔹 Fetching {ticker}")

            r = requests.post(URL, json=payload, headers=HEADERS, timeout=15)

            data = r.json()

            rows = data.get("data")

            if not rows:
                print(f"❌ No data for {ticker}")
                continue

            row = rows[0]

            # ==========================
            # PARSE DATA
            # ==========================

            date = datetime.strptime(row["Date"], "%b %d, %Y").strftime("%Y-%m-%d")

            open_price = float(row["Open"])
            high_price = float(row["High"])
            low_price = float(row["Low"])
            close_price = float(row["Close"])
            adj_close = float(row["Adj Close"])

            volume = int(row["Volume"].replace(",", ""))

            # ==========================
            # ADJUST OHLC
            # ==========================

            factor = adj_close / close_price if close_price != 0 else 1

            open_price *= factor
            high_price *= factor
            low_price *= factor

            close_price = adj_close

            appended_rows[ticker] = [
                date,
                round(open_price, 4),
                round(high_price, 4),
                round(low_price, 4),
                round(close_price, 4),
                volume,
                ticker
            ]

            print(f"✅ {ticker} fetched")

        except Exception as e:
            print(f"❌ {ticker} failed:", e)

        time.sleep(2)

    if not appended_rows:
        print("Nothing to save")
        return True

    print("\n💾 Writing to Excel...")

    start = time.time()

    _append_rows_to_xlsx_by_patch(OUTPUT_FILE, appended_rows)

    for ticker in appended_rows:
        print(f"✓ Appended {ticker}")

    print(f"✅ Saved in {time.time()-start:.2f}s")

    return True


if __name__ == "__main__":
    fetch_and_update_tickers_data()