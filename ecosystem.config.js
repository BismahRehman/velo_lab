const dotenv = require("dotenv");
const path = require("path");

// Load environment variables from .env file
dotenv.config({ path: path.resolve(__dirname, ".env") });

module.exports = {
  apps: [
    {
      name: "velobackend",
      script: "/home/ubuntu/velo-be/venv/bin/python", // run python directly
      args: "-m uvicorn Velo.app.main:app --host 0.0.0.0 --port 8000 --workers 2",
      cwd: "/home/ubuntu/velo-be",
      interpreter: "none", // tell PM2 not to use Node.js
      env: {
        PYTHONPATH: "/home/ubuntu/velo-be", // helps with Velo imports

        // Database Configuration
        POSTGRES_HOST: process.env.POSTGRES_HOST,
        POSTGRES_USER: process.env.POSTGRES_USER,
        POSTGRES_PORT: process.env.POSTGRES_PORT,
        POSTGRES_PASSWORD: process.env.POSTGRES_PASSWORD,
        POSTGRES_DB: process.env.POSTGRES_DB,
        SQLALCHEMY_DATABASE_URL: process.env.SQLALCHEMY_DATABASE_URL,

        // Token Settings
        ACCESS_TOKEN_SECRET: process.env.ACCESS_TOKEN_SECRET,
        REFRESH_TOKEN_SECRET: process.env.REFRESH_TOKEN_SECRET,
        ALGORITHM: process.env.ALGORITHM,
        ACCESS_TOKEN_EXPIRE_MINUTES: process.env.ACCESS_TOKEN_EXPIRE_MINUTES,
        REFRESH_TOKEN_EXPIRE_DAYS: process.env.REFRESH_TOKEN_EXPIRE_DAYS,

        // SSO Settings
        SECRET_KEY: process.env.SECRET_KEY,
        SESSION_COOKIE_NAME: process.env.SESSION_COOKIE_NAME,

        // Google SSO
        GOOGLE_CLIENT_ID: process.env.GOOGLE_CLIENT_ID,
        GOOGLE_CLIENT_SECRET: process.env.GOOGLE_CLIENT_SECRET,
        GOOGLE_REDIRECT_URI: process.env.GOOGLE_REDIRECT_URI,
        FRONTEND_URL: process.env.FRONTEND_URL,

        // Mail
        MAIL_USERNAME: process.env.MAIL_USERNAME,
        MAIL_PASSWORD: process.env.MAIL_PASSWORD,
        MAIL_FROM: process.env.MAIL_FROM,
        MAIL_PORT: process.env.MAIL_PORT,
        MAIL_SERVER: process.env.MAIL_SERVER,
        MAIL_TLS: process.env.MAIL_TLS,
        MAIL_SSL: process.env.MAIL_SSL,

        // AWS
        S3_BUCKET_NAME: process.env.S3_BUCKET_NAME,
        AWS_REGION: process.env.AWS_REGION,

        // PostHog Analytics
        POSTHOG_API_KEY: process.env.POSTHOG_API_KEY,
        POSTHOG_HOST: process.env.POSTHOG_HOST,
        POSTHOG_PROJECT_ID: process.env.POSTHOG_PROJECT_ID,
      },
      instances: 1,
      exec_mode: "fork",
      watch: false,
      max_memory_restart: "1G",
      error_file: "/home/ubuntu/logs/velobackend-error.log",
      out_file: "/home/ubuntu/logs/velobackend-out.log",
      log_file: "/home/ubuntu/logs/velobackend-combined.log",
      time: true,
      autorestart: true,
      max_restarts: 10,
      min_uptime: "10s",
      env_production: {
        NODE_ENV: "production",
      },
    },
  ],
};

