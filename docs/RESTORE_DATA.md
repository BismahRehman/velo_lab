🗄️ RESTORE_DATA.md

## Purpose

This script restores all database data from the latest JSON backup.

It is **safe to run only on a new database** — it will **not overwrite existing data** if records already exist.

---

## ⚙️ Steps to Run Restore Script

1. **Open AWS Session Manager**
   * Navigate to your EC2 instance via the AWS console.
   * Choose **“Connect” → “Session Manager”** to open a shell.
2. **Login to the Ubuntu user**
   ```bash
   sudo su - ubuntu
   ```
3. **Navigate to project directory**
   ```bash
   cd velo-be
   ```
4. **Activate virtual environment**
   ```bash
   source venv/bin/activate
   ```
5. **Run the restore script**
   ```bash
   python Velo/app/database/restore.py
   ```

---

## 🧩 Notes

* The script **automatically detects existing data** and only restores if the database does not have that data.
* If restoring to a  **new DB instance** , verify that environment variables (`.env`) are configured correctly.
* Logs will display the restoration progress and completion status.
