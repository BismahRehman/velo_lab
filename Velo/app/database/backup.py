import os
import io
import json
import boto3
import pandas as pd
from datetime import datetime
from sqlalchemy import create_engine, inspect
from dotenv import load_dotenv

# ------------------- CONFIG -------------------
load_dotenv()

DB_URL = os.getenv("SQLALCHEMY_DATABASE_URL")
AWS_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.getenv("AWS_REGION")
S3_BUCKET = os.getenv("S3_BUCKET_BACKUP")
EXPORT_FORMAT = "csv"  # json-safe export
# ------------------------------------------------


def create_s3_client():
    return boto3.client(
        "s3",
        region_name=AWS_REGION,
    )


def get_sync_db_url(url: str):
    """Ensure synchronous psycopg2 driver is used."""
    if "+asyncpg" in url:
        return url.replace("+asyncpg", "+psycopg2")
    return url


def clean_json_columns(df, engine, table_name):
    """Ensure JSON/JSONB columns are dumped as valid JSON strings."""
    insp = inspect(engine)
    columns = insp.get_columns(table_name)
    json_cols = [
        col["name"]
        for col in columns
        if col["type"].__class__.__name__.lower() in ["json", "jsonb"]
    ]

    if not json_cols:
        return df

    for col in json_cols:
        if col in df.columns:
            df[col] = df[col].apply(
                lambda x: json.dumps(x, ensure_ascii=False)
                if isinstance(x, (dict, list))
                else (x if pd.isna(x) or x is None else str(x))
            )
    return df


def export_table(engine, table_name):
    """Read table, clean JSON, and export to in-memory CSV."""
    df = pd.read_sql_table(table_name, engine)
    df = clean_json_columns(df, engine, table_name)

    buffer = io.BytesIO()
    df.to_csv(buffer, index=False, encoding="utf-8")
    buffer.seek(0)
    return buffer, f"{table_name}.csv"


def backup_database_to_s3():
    sync_url = get_sync_db_url(DB_URL)
    engine = create_engine(sync_url)
    s3 = create_s3_client()
    inspector = inspect(engine)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_folder = f"backup_{timestamp}"

    tables = inspector.get_table_names()
    print(f"📦 Found {len(tables)} tables")

    for table in tables:
        try:
            print(f"⏳ Exporting {table}...")
            buf, key = export_table(engine, table)
            s3.upload_fileobj(buf, S3_BUCKET, f"{backup_folder}/{key}")
            print(f"✅ Uploaded {key} to s3://{S3_BUCKET}/{backup_folder}/{key}")
        except Exception as e:
            print(f"❌ Failed {table}: {e}")

    engine.dispose()
    print(f"\n🎉 Backup complete: s3://{S3_BUCKET}/{backup_folder}")


if __name__ == "__main__":
    backup_database_to_s3()
