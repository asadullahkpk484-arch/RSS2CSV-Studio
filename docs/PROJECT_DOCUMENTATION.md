# RSS2CSV Studio - Project Documentation

## 1. Overview

RSS2CSV Studio is a FastAPI web application that discovers public RSS/Atom feeds and XML sitemaps, collects article metadata, filters records for quality and English language, and exports the results as UTF-8 CSV. The primary application entry point is `main.py`; `app.py` is a legacy Streamlit interface.

The app does not crawl arbitrary page content or bypass authentication, paywalls, robots restrictions, or a publisher's access controls. It uses public feeds and sitemaps, plus article-page metadata when sitemap records need enrichment. A publisher may reject cloud-hosted requests; HTTP 403 from a site means that server denied the request, and the app cannot guarantee access.

## 2. Features

- RSS and Atom feed discovery from homepage links and common paths.
- XML sitemap discovery from conventional sitemap names and `robots.txt` declarations.
- Article metadata parsing and page-head enrichment for incomplete sitemap entries.
- Duplicate URL/title, non-article page, missing-description, and hub-page filtering.
- English-language filtering using `langdetect`; uncertain or short records are discarded.
- CSV download with a UTF-8 byte-order mark for spreadsheet compatibility.
- Email/password signup and login, Google OAuth sign-in, and per-user scrape history.
- Responsive Jinja2 web interface and progress updates over Server-Sent Events.

## 3. Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTML forms and fetch| F[FastAPI: main.py]
    F -->|start job| J[In-memory scrape worker]
    J --> R[RSS finder]
    R --> P[RSS parser]
    J --> S[Sitemap parser]
    P --> C[Deduplicate, clean, detect English]
    S --> C
    C --> X[In-memory job results]
    X -->|SSE progress| U
    X -->|CSV download| U
    F -->|users and history| D[(MySQL-compatible DB: TiDB or Railway MySQL)]
```

Scrape jobs and CSV rows live in process memory. MySQL stores account records and scrape-history summaries, not the CSV dataset itself. A process restart loses active jobs and their downloadable results.

## 4. Repository layout

```text
RSS2CSV-Studio/
|-- assets/                  # CSS, logo, avatar, and other static assets
|-- core/
|   |-- db.py                # Database connection, account and history operations
|   |-- rss_finder.py        # Feed discovery and HTTP response checks
|   |-- rss_parser.py        # RSS/Atom parsing and article-row creation
|   |-- sitemap_parser.py    # Sitemap traversal, metadata enrichment, cleaning
|   |-- auth.py              # Shared/legacy authentication helpers
|   `-- fast_engine.py       # Shared/legacy scraping helpers
|-- database/                # Local database-related files, if used
|-- docs/
|   `-- PROJECT_DOCUMENTATION.md
|-- templates/               # Jinja2 pages: home, auth, history, about, legal
|-- app.py                   # Legacy Streamlit entry point
|-- main.py                  # Primary FastAPI application
|-- requirements.txt         # Python dependencies
`-- README.md                # Project landing page
```

## 5. Scraping workflow

1. The browser submits a URL, extraction mode, and article target to `POST /api/scrape/start`.
2. `normalize_url()` adds `https://` when the input has no scheme.
3. In RSS mode, `discover_rss_feeds()` checks the submitted page for alternate-feed tags and feed links, adds common RSS paths (including Dawn's `/feeds/home`), and verifies candidate responses. A candidate is accepted when it returns HTTP 200 and looks like RSS/Atom/XML.
4. `parse_all_rss_feeds()` uses `feedparser` and creates article rows from title, link, summary/description, author, category, and publication date.
5. In sitemap mode, the sitemap parser checks `robots.txt` and common sitemap locations, follows sitemap indexes, and reads article URLs. It may fetch the start of an article page to extract title, description, author, or date metadata.
6. URLs and titles are deduplicated. `is_clean_ml_article()` rejects non-article paths, short/missing titles or descriptions, hub pages, duplicates, non-English text, and language detections below the confidence threshold.
7. The worker stops when it reaches the selected target, exhausts sources, or the user stops it. The target is a maximum, not a guarantee: fewer records are returned when fewer valid English articles are available.
8. The browser receives progress over `EventSource` and can download the completed CSV.

### English-only rule

The shared `is_clean_ml_article()` function checks both RSS and sitemap rows. It evaluates the title plus the first 1,000 characters of the description. Text shorter than 40 characters is rejected; `langdetect` must rank English (`en`) first with probability at least 0.80. Language detection is statistical, so short, mixed-language, or unusual text can be excluded or occasionally misclassified.

### Publisher access errors

A live scrape can behave differently from a local scrape because the publisher sees requests from different network addresses. For example, Railway received HTTP 403 from Dawn's feed paths while local testing returned articles. This means the publisher denied the Railway requests; it is not a MySQL error. Use sources that permit the deployment's requests, run an authorized local scrape, or ask the publisher about access. Do not treat HTTP 403 as a reason to bypass access controls.

## 6. Output CSV

The downloaded CSV contains these columns in order:

| Column | Meaning |
|---|---|
| `Website_Name` | Feed or publication name |
| `Website_Link` | Base website URL |
| `Category` | Feed category, article URL section, or `General` |
| `Title` | Cleaned article headline |
| `Description` | RSS summary/description or sitemap page metadata |
| `Author` | Author when provided; otherwise a fallback value |
| `Article_URL` | Direct article URL |
| `Published_Date` | Published/updated time when provided |

CSV responses are UTF-8 with a BOM. The CSV is streamed from the in-memory job and is not retained as a permanent database file.

## 7. Local development

### Requirements

- Python 3.13 is the current Railway runtime shown for this deployment; Python 3.11+ is recommended for local development.
- Git and PowerShell on Windows, or an equivalent shell on another OS.

### Windows / PowerShell setup

```powershell
cd 'D:\path\to\RSS2CSV-Studio'
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create a root `.env` file using the variable list below, then start the FastAPI app:

```powershell
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The `.env` file is ignored by Git. Never commit real database passwords, OAuth client secrets, or session secrets.

### Environment variables

| Name | Required | Purpose |
|---|---:|---|
| `DB_HOST` | Yes | TiDB/MySQL hostname. Do not set to `localhost` in Railway unless a database runs in the same container. |
| `DB_PORT` | No | Database TCP port; code defaults to `4000`. |
| `DB_USER` | Yes | Database SQL username. |
| `DB_PASSWORD` | Yes | Database SQL password. |
| `DB_NAME` | No | Database name; code defaults to `rss2csv_db`. |
| `SECRET_KEY` | Yes in production | Signs the browser session cookie. Use a long random value. |
| `GOOGLE_CLIENT_ID` | For Google sign-in | OAuth 2.0 Web client ID. |
| `GOOGLE_CLIENT_SECRET` | For Google sign-in | OAuth 2.0 Web client secret. |
| `GOOGLE_REDIRECT_URI` | For Google sign-in | Exact callback URL registered in Google Cloud. |

Example template (replace placeholders; do not use these literal values):

```env
DB_HOST=<database-host>
DB_PORT=4000
DB_USER=<database-user>
DB_PASSWORD=<database-password>
DB_NAME=rss2csv_db
SECRET_KEY=<long-random-session-secret>
GOOGLE_CLIENT_ID=<web-oauth-client-id>
GOOGLE_CLIENT_SECRET=<web-oauth-client-secret>
GOOGLE_REDIRECT_URI=http://127.0.0.1:8000/auth/google/callback
```

For production, set `GOOGLE_REDIRECT_URI` to `https://<your-railway-domain>/auth/google/callback`. The callback must match exactly in Railway and the matching OAuth client under Google Cloud > APIs & Services > Credentials > Authorized redirect URIs. Localhost is for local development only. Do not put the callback under Authorized JavaScript origins.

### Database choices

Configure one database provider at a time:

- **TiDB Cloud:** use the cluster/instance's Connect details for host, port, SQL user, and password. TiDB Cloud requires TLS; the project enables TLS in `core/db.py`.
- **Railway MySQL:** if using the MySQL service displayed in the Railway project, reference its generated values from the app service, for example `${{MySQL.MYSQLHOST}}`, `${{MySQL.MYSQLPORT}}`, `${{MySQL.MYSQLUSER}}`, `${{MySQL.MYSQLPASSWORD}}`, and `${{MySQL.MYSQLDATABASE}}`. The reference prefix must match the Railway service name. Do not mix TiDB host/user values with Railway MySQL credentials.

At startup, `init_mysql_db()` connects without selecting a database, creates `DB_NAME` if needed, and creates the `users` and `scrape_history` tables. The configured SQL account must have the required database/table privileges. A `localhost` connection error on Railway commonly means `DB_HOST` is missing or set incorrectly.

## 8. Authentication and sessions

### Email/password

- Signup: `POST /auth/signup`.
- Login: `POST /auth/login`.
- Passwords are stored as PBKDF2-HMAC-SHA256 hashes with a random salt, not plaintext.
- The session cookie is signed with `SECRET_KEY` via Starlette `SessionMiddleware`.
- Logout: `GET /logout` clears the session.

### Google OAuth

The app uses the server-side authorization-code flow with `openid email profile` scopes:

1. `GET /auth/google` redirects to Google's authorization endpoint.
2. Google returns the browser to `/auth/google/callback` with a code.
3. The server exchanges the code at Google's token endpoint, retrieves the profile, checks `email_verified`, and creates a session.

Production callback format:

```text
https://<your-railway-domain>/auth/google/callback
```

The exact same URI must be configured in Railway's `GOOGLE_REDIRECT_URI` and in the Authorized redirect URIs list of the OAuth Web client whose ID matches `GOOGLE_CLIENT_ID`. Include scheme, hostname, and path exactly. Google may take time to apply credential changes.

**Working-tree note:** the current local uncommitted diff in `main.py` changes the Google endpoint constants to `https://google.com` / `https://googleapis.com` and the fallback callback to `https://railway.app`. These are not the correct OAuth endpoints. Restore the official endpoints (`accounts.google.com/o/oauth2/v2/auth`, `oauth2.googleapis.com/token`, and `openidconnect.googleapis.com/v1/userinfo`) and the intended callback before testing or committing Google sign-in from this local working copy. This note does not imply the currently deployed Railway commit contains that local diff.

## 9. Database schema and history

`core/db.py` initializes two tables:

- `users`: numeric ID, full name, unique email, password hash, creation time.
- `scrape_history`: user email, website domain, source type, clean article count, duration, creation time. Up to the newest 50 history records are retained per user.

A history row is written only when a scrape has collected articles and a logged-in user is associated with the job. It stores summary data, not the CSV rows. History pages and deletion require a logged-in session.

## 10. Web pages and API

### Pages

| Method / path | Purpose |
|---|---|
| `GET /` | Scraper interface |
| `GET /auth` | Signup, email login, Google sign-in |
| `GET /history` | Logged-in user's scrape history |
| `GET /about` | Project overview |
| `GET /legal` | Privacy and terms |
| `GET /logout` | Clear session and return home |

### Scrape API

| Method / path | Purpose |
|---|---|
| `POST /api/scrape/start` | Start an in-memory job; form fields: `url`, `mode` (`auto`, `rss`, `sitemap`), and `limit` |
| `GET /api/scrape/{job_id}/stream` | Server-Sent Events progress and final preview |
| `POST /api/scrape/{job_id}/stop` | Stop the job and keep collected rows |
| `GET /api/scrape/{job_id}/download` | Stream the job CSV |
| `POST /api/history/{history_id}/delete` | Delete one history summary for the signed-in user |

The start response includes `job_id` and normalized domain. SSE messages include `count`, `limit`, `pct`, `sources`, `status_text`, `done`, `stopped_early`, `elapsed`, `method`, `error`, and (on completion) up to 50 preview rows. A CSV download returns 404 if the job has expired or has no rows.

## 11. Railway deployment

1. Connect the GitHub repository and deploy the `main` branch.
2. Ensure the service starts the FastAPI app on Railway's assigned port, typically with `uvicorn main:app --host 0.0.0.0 --port $PORT`.
3. Set the application variables on the **RSS2CSV-Studio app service** in the correct Railway project and production environment. Database variables are not automatically supplied by a separate MySQL service unless referenced/linked.
4. For Google sign-in, generate/confirm the public Railway domain, set the production `GOOGLE_REDIRECT_URI`, and register that exact URI in Google Cloud.
5. Wait for the latest deployment to be Active/Successful. Then open that deployment's domain and verify login, a scrape from an accessible feed, and CSV download.
6. Use the same Railway project and service when checking variables and logs. A different Railway project has separate variables and deployments.

## 12. Troubleshooting

| Symptom | Likely cause and action |
|---|---|
| Deployment crashes with MySQL `localhost` connection refused | Set `DB_HOST` to the real TiDB host or Railway MySQL reference in the same production service/environment, then redeploy. |
| MySQL service says Online but app cannot connect | Service health does not prove credentials/host are correct. Check app service variables and latest startup logs. |
| Dawn returns HTTP 403 from Railway | Dawn is denying the deployment's feed requests. The parser cannot read the feed until access is allowed. Use an accessible source, local authorized run, or contact the publisher. |
| `No clean RSS feeds or Sitemaps found` | Could be feed/sitemap access failure, parse failure, or all records filtered. Check latest logs and test another accessible source. |
| Google `redirect_uri_mismatch` | Compare the `redirect_uri` shown in Google error details with Railway's `GOOGLE_REDIRECT_URI` and the exact Authorized redirect URI on the correct OAuth Web client. |
| Google returns to localhost after production login | Railway is using a local callback value or the deployment did not receive the updated production variable. |
| English scrape returns fewer rows than target | Target is an upper bound. Non-English, short, duplicate, hub, or inaccessible records are excluded. |
| Scrape history is empty | History is saved only for logged-in users and only when at least one article was collected. |
| Local import says `No module named langdetect` | Activate the project `.venv` and run `python -m pip install -r requirements.txt`. |
| Job/download disappears after a restart | Jobs and CSV rows are in memory and are not persisted across process restarts. |

For diagnosis, use logs from the same active deployment immediately after reproducing the issue. Never share `.env` contents, database passwords, OAuth client secrets, authorization codes, or session cookies.

## 13. Security and operational notes

- Keep `.env` out of Git; use Railway Variables for deployment values.
- Credentials previously pasted into chat/screenshots should be rotated; update the corresponding Railway variables afterward.
- Use HTTPS for production OAuth callbacks and a strong random `SECRET_KEY`.
- Public RSS/sitemap access does not grant permission to bypass site restrictions. Respect publisher terms and rate limits.
- Scrape jobs are in-memory and run on the web process; large targets may be limited by source availability, request latency, worker restarts, or platform resource limits.

## 14. Current application limits

- The UI target (500, 1,500, 3,000, or 5,000) is a cap, not a promise of that many records.
- RSS feeds often expose only a recent window of posts; sitemaps and publisher policies vary.
- Language detection uses title and summary text, not the full article body.
- `ACTIVE_JOBS` is process-local; multi-replica deployments do not share job state.
- Article text is not stored in MySQL; only summary history is.
