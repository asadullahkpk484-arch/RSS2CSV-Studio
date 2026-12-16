import os
import secrets
from urllib.parse import urlencode
from fastapi import Request
from fastapi.responses import RedirectResponse
import httpx
import asyncio
import csv
import io
import json
import os
import secrets
import time
from urllib.parse import urlparse
from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from core.db import (
    delete_history_item,
    get_user_history,
    init_mysql_db,
    login_user, 
    register_user,
    save_scrape_history,
)
from core.rss_finder import discover_rss_feeds, normalize_url
from core.rss_parser import parse_all_rss_feeds
from core.sitemap_parser import extract_clean_from_sitemaps, is_clean_ml_article

load_dotenv()

app = FastAPI(title="RSS2CSV Studio")
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY", "rss2csv_secret_key_2026"),
)

if os.path.exists("assets"):
  app.mount("/assets", StaticFiles(directory="assets"), name="assets")

templates = Jinja2Templates(directory="templates")

ACTIVE_JOBS: dict[str, dict] = {}


@app.on_event("startup")
def on_startup():
  init_mysql_db()


def get_current_user(request: Request) -> dict | None:
  return request.session.get("user")


@app.get("/", response_class=HTMLResponse)
def page_home(request: Request):
  user = get_current_user(request)
  history = get_user_history(user["email"])[:6] if user else []
  return templates.TemplateResponse(
      request,
      "index.html",
      {"request": request, "user": user, "history": history, "active": "home"},
  )


@app.get("/about", response_class=HTMLResponse)
def page_about(request: Request):
  return templates.TemplateResponse(
      request,
      "about.html",
      {
          "request": request,
          "user": get_current_user(request),
          "active": "about",
      },
  )


@app.get("/legal", response_class=HTMLResponse)
def page_legal(request: Request):
  return templates.TemplateResponse(
      request,
      "legal.html",
      {
          "request": request,
          "user": get_current_user(request),
          "active": "legal",
      },
  )
@app.get("/auth", response_class=HTMLResponse)
def page_auth(request: Request, error: str = "", success: str = ""):
  if get_current_user(request):
    return RedirectResponse(url="/", status_code=302)
  return templates.TemplateResponse(
      request,
      "auth.html",
      {
          "request": request,
          "user": None,
          "error": error,
          "success": success,
          "active": "auth",
      },
  )


@app.post("/auth/login")
def handle_login(
    request: Request, email: str = Form(...), password: str = Form(...)
):
  ok, res = login_user(email, password)
  if ok:
    request.session["user"] = res
    return RedirectResponse(url="/", status_code=302)
  return RedirectResponse(url=f"/auth?error={res}", status_code=302)


@app.post("/auth/signup")
def handle_signup(
    full_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
):
  ok, msg = register_user(full_name, email, password)
  if ok:
    return RedirectResponse(url=f"/auth?success={msg}", status_code=302)
  return RedirectResponse(url=f"/auth?error={msg}", status_code=302)


@app.get("/logout")
def handle_logout(request: Request):
  request.session.clear()
  return RedirectResponse(url="/", status_code=302)


@app.get("/history", response_class=HTMLResponse)
def page_history(request: Request):
  user = get_current_user(request)
  if not user:
    return RedirectResponse(
        url="/auth?error=Please login to view saved history.", status_code=302
    )
  history = get_user_history(user["email"])
  return templates.TemplateResponse(
      request,
      "history.html",
      {
          "request": request,
          "user": user,
          "history": history,
          "active": "history",
      },
  )


@app.post("/api/history/{history_id}/delete")

def api_delete_history(request: Request, history_id: int):
  user = get_current_user(request)
  if not user:
    raise HTTPException(status_code=401, detail="Not logged in")
  deleted = delete_history_item(history_id, user["email"])
  return {"ok": deleted}

async def _run_scrape_worker(
    job_id: str,
    clean_url: str,
    domain: str,
    mode: str,
    max_limit: int,
    user_email: str | None,
):
  job = ACTIVE_JOBS[job_id]
  stop_event: asyncio.Event = job["stop_event"]
  start_time = time.perf_counter()

  seen_urls = set()
  seen_titles = set()
  articles: list[dict] = job["articles"]
  sources_count = 0
  used_method = "RSS + Sitemap"

  try:
    if mode in ("auto", "rss") and not stop_event.is_set():
      job["status_text"] = f"Discovering RSS feeds on {domain}..."
      feeds = await discover_rss_feeds(clean_url)
      if feeds and not stop_event.is_set():
        sources_count += len(feeds)
        job["sources"] = sources_count
        job["status_text"] = f"Parsing {len(feeds)} RSS feeds..."
        rss_articles = await parse_all_rss_feeds(feeds, clean_url)
        for item in rss_articles:
          if len(articles) >= max_limit or stop_event.is_set():
            break
          u = item.get("Article_URL", "")
          if u not in seen_urls and is_clean_ml_article(item, seen_titles):
            seen_urls.add(u)
            seen_titles.add(item["Title"].strip().lower())
            articles.append(item)
        used_method = "RSS"
    if (
        mode in ("auto", "sitemap")
        and len(articles) < max_limit
        and not stop_event.is_set()
    ):
      job["status_text"] = (
          f"Scanning XML sitemaps for clean articles ({len(articles)} /"
          f" {max_limit})..."
      )
      remaining = max_limit - len(articles)

      def _on_new_article(item: dict):
        articles.append(item)
        job["status_text"] = (
            f"Extracting & cleaning articles: {len(articles):,} /"
            f" {max_limit:,}..."
        )

      sm_count, _ = await extract_clean_from_sitemaps(
          clean_url,
          target_clean_count=remaining,
          existing_urls=seen_urls,
          existing_titles=seen_titles,
          stop_event=stop_event,
          on_article_collected=_on_new_article,
      )
      if sm_count:
        sources_count += sm_count
        job["sources"] = sources_count
        used_method = (
            "RSS + Sitemap"
            if mode == "auto" and used_method == "RSS"
            else "Sitemap"
        )

    elapsed = round(time.perf_counter() - start_time, 2)
    job["elapsed"] = elapsed
    job["method"] = used_method
    job["stopped_early"] = stop_event.is_set()
    job["done"] = True
    job["status_text"] = (
        f"Stopped early — kept {len(articles):,} clean articles!"
        if stop_event.is_set()
        else f"Completed — {len(articles):,} clean ML articles ready!"
    )

    if articles and user_email:
      save_scrape_history(
          user_email, domain, used_method, len(articles), elapsed
      )

  except Exception as exc:
    job["error"] = str(exc)
    job["done"] = True


@app.post("/api/scrape/start")
async def api_start_scrape(
    request: Request,
    url: str = Form(...),
    mode: str = Form("auto"),
    limit: int = Form(1500),
):
  cleaned_input = url.lstrip("•-* \t\n")
  if not cleaned_input:
    raise HTTPException(status_code=400, detail="Please enter a valid URL.")

  clean_url = normalize_url(cleaned_input)
  domain = urlparse(clean_url).netloc or clean_url
  user = get_current_user(request)
  user_email = user["email"] if user else None

  if len(ACTIVE_JOBS) > 25:
    oldest_key = next(iter(ACTIVE_JOBS))
    del ACTIVE_JOBS[oldest_key]

  job_id = secrets.token_hex(8)
  ACTIVE_JOBS[job_id] = {
      "domain": domain,
      "limit": limit,
      "articles": [],
      "sources": 0,
      "elapsed": 0.0,
      "method": "Auto",
      "status_text": f"Connecting to {domain}...",
      "done": False,
      "stopped_early": False,
      "error": None,
      "stop_event": asyncio.Event(),
  }

  asyncio.create_task(
      _run_scrape_worker(job_id, clean_url, domain, mode, limit, user_email)
  )
  return {"job_id": job_id, "domain": domain}


@app.post("/api/scrape/{job_id}/stop")
async def api_stop_scrape(job_id: str):
  job = ACTIVE_JOBS.get(job_id)
  if not job:
    raise HTTPException(status_code=404, detail="Job not found")
  job["stop_event"].set()
  job["status_text"] = (
      f"Stopping... keeping {len(job['articles']):,} collected articles!"
  )
  return {"ok": True, "collected": len(job["articles"])}


@app.get("/api/scrape/{job_id}/stream")
async def api_stream_progress(job_id: str):
  async def event_generator():
    while True:
      job = ACTIVE_JOBS.get(job_id)
      if not job:
        yield f"data: {json.dumps({'error': 'Job expired', 'done': True})}\n\n"
        break

      count = len(job["articles"])
      limit = max(job["limit"], 1)
      pct = 100 if job["done"] else min(98, int((count / limit) * 100))

      payload = {
          "count": count,
          "limit": limit,
          "pct": pct,
          "sources": job["sources"],
          "status_text": job["status_text"],
          "done": job["done"],
          "stopped_early": job["stopped_early"],
          "elapsed": job["elapsed"],
          "method": job["method"],
          "error": job["error"],
          "preview": job["articles"][:50] if job["done"] else [],
      }
      yield f"data: {json.dumps(payload)}\n\n"

      if job["done"]:
        break
      await asyncio.sleep(0.4)

  return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/api/scrape/{job_id}/download")
def api_download_csv(job_id: str):
  job = ACTIVE_JOBS.get(job_id)
  if not job or not job["articles"]:
    raise HTTPException(status_code=404, detail="No articles available")

  output = io.StringIO()
  fieldnames = [
      "Website_Name",
      "Website_Link",
      "Category",
      "Title",
      "Description",
      "Author",
      "Article_URL",
      "Published_Date",
  ]
  writer = csv.DictWriter(output, fieldnames=fieldnames)
  writer.writeheader()
  for row in job["articles"]:
    writer.writerow({k: row.get(k, "") for k in fieldnames})

  csv_bytes = ("\ufeff" + output.getvalue()).encode("utf-8")
  filename = f"{job['domain'].replace('.', '_')}_ml_articles.csv"
  return StreamingResponse(
      io.BytesIO(csv_bytes),
      media_type="text/csv",
      headers={"Content-Disposition": f'attachment; filename="{filename}"'},
  )
GOOGLE_AUTH_URL = f"https://accounts.{'google'}.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = f"https://oauth2.{'googleapis'}.com/token"
GOOGLE_USERINFO_URL = f"https://openidconnect.{'googleapis'}.com/v1/userinfo"
DEFAULT_REDIRECT_URI = (
    "https://"
    "rss2csv-studio-production.up.railway.app"
    "/auth/google/callback"
)




@app.get("/auth/google")
def auth_google_start(request: Request):
  client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
  redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", DEFAULT_REDIRECT_URI).strip()
  if not client_id:
    return RedirectResponse(
        url="/auth?error=Google+Sign-In+is+not+configured+yet.",
        status_code=302,
    )
  params = {
      "client_id": client_id,
      "redirect_uri": redirect_uri,
      "response_type": "code",
      "scope": "openid email profile",
      "prompt": "select_account",
  }
  return RedirectResponse(
      url=f"{GOOGLE_AUTH_URL}?{urlencode(params)}",
      status_code=302,
  )


@app.get("/auth/google/callback")
async def auth_google_callback(
    request: Request,
    code: str = "",
    error: str = "",
):
  if error or not code:
    return RedirectResponse(
        url="/auth?error=Google+sign-in+was+cancelled.",
        status_code=302,
    )

  client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
  client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
  redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", DEFAULT_REDIRECT_URI).strip()

  async with httpx.AsyncClient(timeout=10.0) as client:
    token_res = await client.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    if token_res.status_code != 200:
      return RedirectResponse(
          url="/auth?error=Could+not+verify+Google+login.",
          status_code=302,
      )
    access_token = token_res.json().get("access_token", "")
    info_res = await client.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
    )
    if info_res.status_code != 200:
      return RedirectResponse(
          url="/auth?error=Could+not+fetch+Google+profile.",
          status_code=302,
      )
    profile = info_res.json()

  email = (profile.get("email") or "").strip().lower()
  full_name = (profile.get("name") or email.split("@")[0]).strip()
  if not email or not profile.get("email_verified", False):
    return RedirectResponse(
        url="/auth?error=Google+email+is+not+verified.",
        status_code=302,
    )

  register_user(full_name, email, secrets.token_urlsafe(24))
  request.session["user"] = {
      "full_name": full_name,
      "email": email,
  }
  return RedirectResponse(url="/", status_code=302)
