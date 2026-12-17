# RSS2CSV Studio

RSS2CSV Studio is a FastAPI web application that discovers RSS feeds and XML sitemaps from news websites, filters out section/hub pages, and exports clean article metadata as UTF-8 CSV datasets for Machine Learning and NLP workflows.

See [Full Project Documentation](docs/PROJECT_DOCUMENTATION.md) for setup, architecture, environment variables, OAuth, databases, scraper behavior, API routes, deployment, and troubleshooting.


## Key Features

- **RSS & XML Sitemap Discovery:** Automatically scans news domains for RSS feeds and XML sitemaps to collect clean article records.
- **Hub & Section Filtering:** Filters out index/category hub titles so exported rows focus on individual articles.
- **ML-Ready CSV Export:** Streams UTF-8 (with BOM) CSV files ready for Excel, pandas, and NLP pipelines.
- **Authentication & Google Sign-In:** Supports email/password signup and login alongside Google OAuth 2.0 (`openid email profile`).
- **Cloud MySQL Scrape History:** Saves each logged-in user's scrape runs (domain, method, clean article count, elapsed time, and date) in Cloud MySQL (TiDB Cloud) with one-click row deletion on `/history`.
- **Responsive Multi-Page UI:** Built with Jinja2 templates (`index`, `auth`, `history`, `about`, `legal`) and custom styling in `assets/style.css`.

## Exported CSV Schema

| Column | Description |
| :--- | :--- |
| `Website_Name` | Source publication name |
| `Website_Link` | Source website base URL |
| `Category` | Article section or category label |
| `Title` | Cleaned article headline |
| `Description` | Article summary from page metadata |
| `Author` | Author name when available |
| `Article_URL` | Direct link to the article |
| `Published_Date` | Publication timestamp when available |

## Project Structure

```text
RSS2CSV-Studio/
â”œâ”€â”€ assets/
â”‚   â”œâ”€â”€ avatar.png
â”‚   â”œâ”€â”€ logo.png
â”‚   â””â”€â”€ style.css
â”œâ”€â”€ core/
â”‚   â”œâ”€â”€ auth.py
â”‚   â”œâ”€â”€ db.py
â”‚   â”œâ”€â”€ fast_engine.py
â”‚   â”œâ”€â”€ rss_finder.py
â”‚   â”œâ”€â”€ rss_parser.py
â”‚   â””â”€â”€ sitemap_parser.py
â”œâ”€â”€ database/
â”œâ”€â”€ templates/
â”‚   â”œâ”€â”€ about.html
â”‚   â”œâ”€â”€ auth.html
â”‚   â”œâ”€â”€ base.html
â”‚   â”œâ”€â”€ history.html
â”‚   â”œâ”€â”€ index.html
â”‚   â””â”€â”€ legal.html
â”œâ”€â”€ app.py              # Legacy Streamlit entry point
â”œâ”€â”€ main.py             # Primary FastAPI application
â”œâ”€â”€ requirements.txt
â””â”€â”€ README.md
```

## Main Routes

| Route | Purpose |
| :--- | :--- |
| `GET /` | Main scraper interface |
| `GET /api/scrape/{job_id}/download` | Download scraped articles as CSV |
| `GET /auth` | Email login, signup, and Google Sign-In page |
| `GET /auth/google` | Starts Google OAuth 2.0 login flow |
| `GET /auth/google/callback` | Handles Google OAuth callback and user session |
| `GET /history` | Displays and deletes saved Cloud MySQL scrape records |
| `GET /about` | Project overview page |
| `GET /legal` | Privacy policy and terms page |

## Environment Variables

Create a `.env` file in the project root (excluded from Git via `.gitignore`):

```env
DB_HOST=your-tidb-or-mysql-host
DB_PORT=4000
DB_USER=your-db-user
DB_PASSWORD=your-db-password
DB_NAME=rss2csv_db
SECRET_KEY=your-session-secret
GOOGLE_CLIENT_ID=your-google-oauth-client-id
GOOGLE_CLIENT_SECRET=your-client-secret
GOOGLE_REDIRECT_URI=http://127.0.0.1:8000/auth/google/callback
```

## Local Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Open `http://127.0.0.1:8000` in your browser.

## Developer & Internship Details

- **Developer Name:** Asadullah
- **University:** University of Sargodha
- **Degree Program:** BS Software Engineering
- **Current Semester:** 3rd Semester

### Internship Project

This project was developed as part of an internship at LIMAX. It was assigned as a company internship project and provided practical experience in Python-based web scraping, working with RSS feeds and XML sitemaps, extracting article metadata, cleaning data, and exporting information to CSV files.

- **Project:** Static Website Article Extractor Using Python
- **Project Context:** Internship project at LIMAX
