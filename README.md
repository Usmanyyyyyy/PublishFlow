# PublishFlow — Automated Product Video Scheduling and YouTube Publishing
Course project implementation: Flask, SQLite, Cloudflare R2 (S3 API), Google OAuth 2.0, YouTube Data API v3, and a separate persistent polling worker.

## Run locally (Windows / macOS / Linux)
1. Install Python 3.11 or newer. Open a terminal in this folder.
2. `python -m venv .venv` then activate (`.venv\Scripts\activate` on Windows; `source .venv/bin/activate` on macOS/Linux).
3. `pip install -r requirements.txt`.
4. Copy `.env.example` to `.env`. Generate secrets:
   - `python -c "import secrets; print(secrets.token_hex(32))"` for SECRET_KEY.
   - `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` for TOKEN_KEY.
5. Run `python app.py`. Open http://localhost:5000 and register. Local storage works without cloud credentials for drafts and previews.
6. In a second terminal with the same virtual environment run `python worker.py`. Keep both processes running.

## Google / YouTube configuration
In Google Cloud Console create a project, enable YouTube Data API v3, configure the OAuth consent screen, add your account as a test user if needed, and create a Web application OAuth client. Add `http://localhost:5000/oauth/callback` as an authorized redirect URI. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in `.env`. For local HTTP development only set environment variable `OAUTHLIB_INSECURE_TRANSPORT=1` (PowerShell: `$env:OAUTHLIB_INSECURE_TRANSPORT="1"`; bash: `export OAUTHLIB_INSECURE_TRANSPORT=1`) before running app.py. Never use it for production. Connect YouTube from the dashboard and grant upload permission. Unverified API projects may be restricted to private uploads; public publishing may require Google's compliance audit. OAuth test-user refresh tokens may expire after seven days. Use a channel you own for testing.

## Cloudflare R2 configuration
Create an R2 bucket and an object read/write API token limited to that bucket. Set STORAGE=r2, R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET. Restart both processes. Keep the bucket private. The app creates short-lived signed preview URLs. Free-tier limits apply; usage beyond them may incur fees. Switch storage before uploading any media; existing local objects are not migrated automatically.

## Workflow
Register → create project → upload product images → make video externally → upload finished video → set title, description, tags, thumbnail, privacy → connect YouTube → schedule in UTC → worker claims due job → YouTube upload → dashboard status/link. Saving as draft cancels an existing schedule. Deleting a project removes app files, not the YouTube video. A failed job may be edited and rescheduled after verifying no video was already uploaded.

## Architecture
Browser → Flask routes → SQLite (users and posts) and R2 (media). Google OAuth credentials are encrypted with Fernet. The worker polls SQLite every 10 seconds, atomically claims a scheduled job, downloads media, refreshes credentials, uploads with a resumable YouTube request, and stores the result. Passwords are hashed, POST forms use CSRF tokens, and records/media are user-scoped. SQLite is appropriate for a single-host course prototype; use a shared database and durable job queue for multi-host production.

## Limitations and deployment
Upload starts at scheduled time, not guaranteed public availability at that instant; processing, quotas and network delays apply. If the worker crashes after claiming a job, it may remain pending; inspect YouTube before resetting manually to avoid duplicates. No automated video generation (out of scope). No live cloud/API test was possible without your credentials. For real deployment use HTTPS, a production WSGI server, persistent storage, process supervision, backups, rate limits and stronger file validation. Local storage mode is for development only. Do not commit .env or data/. Disconnect removes local credentials and cancels queued jobs; revoke Google access separately if desired. In-flight jobs can continue. The platform does not automatically recover uncertain uploads.

## Demonstration checklist
- Register and log in; create a draft with multiple product images and finished MP4.
- Preview video and edit title, description and tags.
- Connect Google, schedule a private video a few minutes ahead in UTC, and run worker.
- Verify scheduled → pending → successful and open the YouTube link.
- Test deleting a draft and rescheduling; check another account cannot view its media.
- Verify R2 objects and thumbnail on YouTube after configuring real services.

Run `python -m unittest test_app` for a local draft workflow smoke test after installing dependencies (use STORAGE=local).
