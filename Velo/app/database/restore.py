import boto3
import os
import pandas as pd
import io
import json
import re
from sqlalchemy import create_engine, inspect
from dotenv import load_dotenv
from datetime import datetime

load_dotenv()

AWS_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.getenv("AWS_REGION")
S3_BUCKET = os.getenv("S3_BUCKET_BACKUP")
DATABASE_URL = os.getenv("SQLALCHEMY_DATABASE_URL")

# --- Convert async URL to sync if needed ---
if DATABASE_URL and DATABASE_URL.startswith("postgresql+asyncpg://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    print("🔄 Converted async DB URL to sync psycopg2 format")


def get_latest_backup_folder():
    """Get the latest S3 backup folder."""
    s3 = boto3.client(
        "s3",
        region_name=AWS_REGION
    )

    response = s3.list_objects_v2(Bucket=S3_BUCKET, Delimiter="/")
    folders = [
        p["Prefix"].rstrip("/")
        for p in response.get("CommonPrefixes", [])
        if p["Prefix"].startswith("backup_")
    ]

    if not folders:
        print("⚠️ No backup folders found.")
        return None

    latest = sorted(
        folders,
        key=lambda x: datetime.strptime(x.replace("backup_", ""), "%Y-%m-%d_%H-%M-%S"),
        reverse=True
    )[0]

    print(f"🕒 Latest backup folder: {latest}")
    return latest


def safe_json(value):
    """Ensure valid JSON for DB insert; wrap plain strings safely."""
    if pd.isna(value):
        return None

    if isinstance(value, (dict, list)):
        return json.dumps(value)

    if isinstance(value, str):
        val = value.strip()
        # Try valid JSON parse
        try:
            json.loads(val)
            return val  # already valid JSON string
        except json.JSONDecodeError:
            # Not valid JSON, wrap safely
            return json.dumps(val)

    return json.dumps(value)


def restore_from_s3_to_db():
    folder = get_latest_backup_folder()
    if not folder:
        return

    s3 = boto3.client(
        "s3",
        region_name=AWS_REGION
    )

    response = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=f"{folder}/")
    if "Contents" not in response:
        print("⚠️ No CSV files found in backup.")
        return

    engine = create_engine(DATABASE_URL)
    conn = engine.connect()
    inspector = inspect(engine)

    all_files = [
        obj["Key"] for obj in response["Contents"] 
        if not obj["Key"].endswith("alembic_version.csv")  # Skip alembic_version table
    ]
    restored_tables = set()
    pending_tables = {os.path.basename(f).replace(".csv", ""): f for f in all_files}
    
    print("ℹ️  Note: Skipping 'alembic_version' table to maintain database version control")

    print(f"📦 Found {len(pending_tables)} tables to restore.")

    progress_made = True
    attempt = 1

    while pending_tables and progress_made:
        print(f"\n🔁 Attempt {attempt}: restoring {len(pending_tables)} pending tables")
        progress_made = False
        failed_tables = {}

        for table_name, key in list(pending_tables.items()):
            try:
                print(f"📥 Restoring {table_name}...")
                csv_obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
                df = pd.read_csv(io.BytesIO(csv_obj["Body"].read()))

                if df.empty:
                    print(f"⚠️ Skipping {table_name} (empty CSV)")
                    restored_tables.add(table_name)
                    del pending_tables[table_name]
                    continue

                # Detect JSON columns dynamically
                json_cols = []
                for col in inspector.get_columns(table_name):
                    coltype = col["type"].__class__.__name__.lower()
                    if coltype in ["json", "jsonb"]:
                        json_cols.append(col["name"])

                # Clean JSON columns
                for col in json_cols:
                    if col in df.columns:
                        df[col] = df[col].apply(safe_json)

                # Write to DB
                df.to_sql(table_name, conn, if_exists="append", index=False)
                restored_tables.add(table_name)
                del pending_tables[table_name]
                progress_made = True
                print(f"✅ Restored {table_name}")

            except Exception as e:
                print(f"❌ Failed restoring {table_name}: {e}")
                failed_tables[table_name] = key

        if not progress_made and failed_tables:
            print("\n⚠️ No progress this round; remaining tables might have unresolved FK dependencies:")
            for t in failed_tables:
                print("   -", t)
        attempt += 1

    conn.close()
    print(f"\n✅ Fully restored tables: {', '.join(sorted(restored_tables))}")
    if pending_tables:
        print(f"⚠️ Could not restore: {', '.join(sorted(pending_tables.keys()))}")


if __name__ == "__main__":
    restore_from_s3_to_db()
