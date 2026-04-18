#!/bin/bash

cd /home/ubuntu/velo_backend

source venv/bin/activate

python3 velo_db-users_script.py >> /tmp/user_export.log 2>&1
