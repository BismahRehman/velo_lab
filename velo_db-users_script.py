import os
import psycopg2
import pandas as pd
import boto3
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

POSTGRES_HOST = os.getenv("POSTGRES_HOST")
POSTGRES_PORT = os.getenv("POSTGRES_PORT")
POSTGRES_DB = os.getenv("POSTGRES_DB")
POSTGRES_USER = os.getenv("POSTGRES_USER")  # can be 'postgres'
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD")

AWS_REGION = os.getenv("AWS_REGION")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME")
S3_FILE_PREFIX = "exports/users"

today = datetime.now().strftime("%Y-%m-%d")
csv_filename = f"/tmp/user_data_{today}.csv"
s3_key = f"{S3_FILE_PREFIX}/user_data_{today}.csv"

def export_users_to_csv():
    try:
        conn = psycopg2.connect(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            database=POSTGRES_DB,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD
        )
        query = "SELECT * FROM users;"
        df = pd.read_sql(query, conn)
        df.to_csv(csv_filename, index=False)
        print(f"[✓] Exported user data to {csv_filename}")
    except Exception as e:
        print("[✗] PostgreSQL export error:", e)
    finally:
        if conn:
            conn.close()

def upload_to_s3():
    try:
        s3 = boto3.client("s3", region_name=AWS_REGION)  # Uses IAM role
        s3.upload_file(csv_filename, S3_BUCKET_NAME, s3_key)
        print(f"[✓] Uploaded file to s3://{S3_BUCKET_NAME}/{s3_key}")
    except Exception as e:
        print("[✗] S3 upload error:", e)

if __name__ == "__main__":
    export_users_to_csv()
    upload_to_s3()
    if os.path.exists(csv_filename):
        os.remove(csv_filename)
