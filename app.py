import asyncio
from datetime import datetime
import os
import time
from urllib.parse import urlparse
import pandas as pd
import streamlit as st

from core.auth import (
    get_user_history,
    init_db,
    login_user,
    register_user,
    save_scrape_history,
)
from core.rss_finder import discover_rss_feeds, normalize_url
from core.rss_parser import parse_all_rss_feeds
from core.sitemap_parser import extract_clean_from_sitemaps, is_clean_ml_article

# --- Page Configuration ---
LOGO_PATH = "assets/logo.png" if os.path.exists("assets/logo.png") else None
AVATAR_PATH = (
    "assets/avatar.png"
    if os.path.exists("assets/avatar.png")
    else ("assets/avator.png" if os.path.exists("assets/avator.png") else None)
)

st.set_page_config(
    page_title="RSS2CSV Studio",
    page_icon=LOGO_PATH if LOGO_PATH else "📡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Custom Clean SaaS Styling ---
st.markdown(
    """
    <style>
        .stApp {
            background-color: #F8FAFC;
        }
        .metric-card {
            background: white;
            padding: 18px 22px;
            border-radius: 12px;
            border: 1px solid #E2E8F0;
            box-shadow: 0 1px 3px rgba(0,0,0,0.04);
        }
        .metric-label {
            color: #64748B;
            font-size: 13px;
            font-weight: 500;
            margin-bottom: 4px;
        }
        .metric-value {
            color: #2563EB;
            font-size: 28px;
            font-weight: 700;
        }
        .metric-value-green {
            color: #16A34A;
            font-size: 28px;
            font-weight: 700;
        }
        .live-badge {
            background-color: #DCFCE7;
            color: #15803D;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 12px;
            font-weight: 600;
            margin-left: 10px;
            vertical-align: middle;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

init_db()

# --- Session State Setup ---
if "user" not in st.session_state:
  st.session_state.user = None
if "scraped_df" not in st.session_state:
  st.session_state.scraped_df = None
if "last_stats" not in st.session_state:
  st.session_state.last_stats = None


def run_async(coro):
  loop = asyncio.new_event_loop()
  try:
    return loop.run_until_complete(coro)
  finally:
    loop.close()


# ==========================================
# VIEW 1: LOGIN & SIGNUP SCREEN
# ==========================================
def render_auth_page():
  col_left, col_center, col_right = st.columns((1.2, 1.4, 1.2))

  with col_center:
    st.markdown("<br>", unsafe_allow_html=True)
    if LOGO_PATH:
      c1, c2, c3 = st.columns((1, 1.3, 1))
      with c2:
        st.image(LOGO_PATH, width=160)

    st.markdown(
        "<h2 style='text-align: center; margin-bottom: 0;'>RSS2CSV Studio</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<p style='text-align: center; color: #64748B; margin-bottom: 24px;'>"
        "Fast ML-Ready RSS & Sitemap Article Extractor to CSV</p>",
        unsafe_allow_html=True,
    )

    tab_login, tab_signup = st.tabs(["🔐 Login", "✨ Create Account"])

    with tab_login:
      with st.form("login_form"):
        email = st.text_input("Email Address", placeholder="you@example.com")
        password = st.text_input(
            "Password", type="password", placeholder="••••••••"
        )
        submit_login = st.form_submit_button(
            "Login to Studio", use_container_width=True, type="primary"
        )

        if submit_login:
          success, result = login_user(email, password)
          if success:
            st.session_state.user = result
            st.rerun()
          else:
            st.error(result)

    with tab_signup:
      with st.form("signup_form"):
        full_name = st.text_input("Full Name", placeholder="Asad Ullah")
        new_email = st.text_input(
            "Email Address", placeholder="you@example.com"
        )
        new_password = st.text_input(
            "Create Password", type="password", placeholder="Min 4 characters"
        )
        submit_signup = st.form_submit_button(
            "Create Free Account", use_container_width=True, type="primary"
        )

        if submit_signup:
          success, msg = register_user(full_name, new_email, new_password)
          if success:
            st.success(msg)
          else:
            st.error(msg)
# ==========================================
# VIEW 2: MAIN SCRAPER DASHBOARD
# ==========================================
def render_dashboard():
  user = st.session_state.user

  # --- Left Sidebar ---
  with st.sidebar:
    if LOGO_PATH:
      st.image(LOGO_PATH, width=190)
    else:
      st.markdown("### 📡 RSS2CSV Studio")

    st.markdown("---")
    st.markdown("**RECENT SCRAPES**")
    history = get_user_history(user["email"])
    if history:
      for item in history:
        st.markdown(
            f"📰 **{item['domain']}** — {item['articles_count']} articles  \n"
            "<span style='color:#64748B; font-size:12px;'>"
            f"{item['source_type']} • {item['time_taken']}s •"
            f" {item['scraped_at']}</span>",
            unsafe_allow_html=True,
        )
    else:
      st.caption("No scrapes yet. Paste a website URL to start!")

    st.markdown("---")
    if AVATAR_PATH:
      st.image(AVATAR_PATH, width=55)
    st.markdown(f"**{user['full_name']}**")
    st.caption(user["email"])

    if st.button("🚪 Logout", use_container_width=True):
      st.session_state.user = None
      st.session_state.scraped_df = None
      st.session_state.last_stats = None
      st.rerun()

  # --- Main Header ---
  st.markdown(
      "<h2>RSS2CSV Studio <span class='live-badge'>Live / Ready</span></h2>",
      unsafe_allow_html=True,
  )
  st.caption(
      "Collect up to 5,000+ clean ML-ready articles (no duplicates, no empty"
      " descriptions, no videos)."
  )

  # --- Input Bar, Mode & Target Limit ---
  col_url, col_mode, col_limit, col_btn = st.columns((3.2, 1.4, 1.1, 1.3))
  with col_url:
    target_url = st.text_input(
        "Website URL",
        placeholder="https://www.dawn.com",
        label_visibility="collapsed",
    )
  with col_mode:
    mode = st.selectbox(
        "Mode",
        ("Auto (RSS + Sitemap)", "RSS Feed Only", "Sitemap XML Only"),
        label_visibility="collapsed",
    )
  with col_limit:
    max_limit = st.selectbox(
        label="Target Limit",
        options=(500, 1500, 3000, 5000),
        format_func=lambda x: f"Up to {x:,}",
        label_visibility="collapsed",
    )
  with col_btn:
    fetch_clicked = st.button(
        "⚡ Fetch & Parse", type="primary", use_container_width=True
    )

  # --- Scraping Execution ---
  if fetch_clicked:
    if not target_url.strip():
      st.warning("Please enter a valid website URL first.")
    else:
      clean_url = normalize_url(target_url)
      domain = urlparse(clean_url).netloc or clean_url
      start_time = time.perf_counter()

      with st.spinner(
          f"Collecting {max_limit:,} clean ML articles (no duplicates, no empty"
          f" descriptions, no videos) from {domain}..."
      ):
        articles = list()
        sources_count = 0
        used_method = "RSS + Sitemap"
        seen_article_urls = set()
        seen_titles = set()

        # 1. Pehle RSS feeds se clean articles lein
        if mode in ("Auto (RSS + Sitemap)", "RSS Feed Only"):
          feeds = run_async(discover_rss_feeds(clean_url))
          if feeds:
            sources_count += len(feeds)
            rss_articles = run_async(parse_all_rss_feeds(feeds, clean_url))
            for item in rss_articles:
              if len(articles) >= max_limit:
                break
              url_key = item.get("Article_URL", "")
              if url_key not in seen_article_urls and is_clean_ml_article(
                  item, seen_titles
              ):
                seen_article_urls.add(url_key)
                seen_titles.add(item["Title"].strip().lower())
                articles.append(item)
            used_method = "RSS"

        # 2. Baqi target poora karne ke liye Sitemaps se clean articles jama karein
        if (
            mode in ("Auto (RSS + Sitemap)", "Sitemap XML Only")
            and len(articles) < max_limit
        ):
          remaining = max_limit - len(articles)
          sm_count, sm_articles = run_async(
              extract_clean_from_sitemaps(
                  clean_url,
                  target_clean_count=remaining,
                  existing_urls=seen_article_urls,
                  existing_titles=seen_titles,
              )
          )
          if sm_articles:
            sources_count += sm_count
            articles.extend(sm_articles)
            used_method = (
                "RSS + Sitemap"
                if mode == "Auto (RSS + Sitemap)" and used_method == "RSS"
                else "Sitemap"
            )

        articles = articles[:max_limit]
        elapsed = round(time.perf_counter() - start_time, 2)

        if articles:
          df = pd.DataFrame(articles)
          st.session_state.scraped_df = df
          st.session_state.last_stats = {
              "domain": domain,
              "sources": sources_count,
              "total": len(df),
              "time": elapsed,
              "method": used_method,
          }
          os.makedirs("exports", exist_ok=True)
          safe_name = domain.replace(".", "_")
          timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
          df.to_csv(
              f"exports/{safe_name}_{timestamp}.csv",
              index=False,
              encoding="utf-8-sig",
          )
          save_scrape_history(
              user["email"], domain, used_method, len(df), elapsed
          )
          if len(df) < 500:
            st.info(
                f"Note: {domain} publicly exposes {len(df)} clean articles in"
                " its RSS/Sitemap feeds."
            )
        else:
          st.session_state.scraped_df = None
          st.error(
              f"No clean RSS feeds or Sitemaps found on **{domain}**. Try"
              " pasting a direct `/feed` or `/sitemap.xml` link."
          )

  # --- Results Display ---
  if (
      st.session_state.scraped_df is not None
      and st.session_state.last_stats is not None
  ):
    stats = st.session_state.last_stats
    df = st.session_state.scraped_df

    st.markdown("<br>", unsafe_allow_html=True)
    m1, m2, m3 = st.columns(3)
    with m1:
      st.markdown(
          "<div class='metric-card'><div class='metric-label'>📡"
          f" {stats['method']} Sources Found</div><div"
          f" class='metric-value'>{stats['sources']}</div></div>",
          unsafe_allow_html=True,
      )
    with m2:
      st.markdown(
          "<div class='metric-card'><div class='metric-label'>📄 Clean"
          " Articles Extracted</div><div"
          f" class='metric-value'>{stats['total']:,}</div></div>",
          unsafe_allow_html=True,
      )
    with m3:
      st.markdown(
          "<div class='metric-card'><div class='metric-label'>⏱️ Time"
          " Taken</div><div"
          f" class='metric-value-green'>{stats['time']}s</div></div>",
          unsafe_allow_html=True,
      )

    st.markdown("<br>", unsafe_allow_html=True)
    head_col, dl_col = st.columns((3, 1))
    with head_col:
      preview_count = min(100, len(df))
      total_count = len(df)
      st.subheader(
          f"Clean ML Dataset Preview (Top {preview_count} of {total_count:,})"
      )
    with dl_col:
      csv_bytes = df.to_csv(index=False, encoding="utf-8-sig").encode(
          "utf-8-sig"
      )
      csv_filename = f"{stats['domain'].replace('.', '_')}_ml_articles.csv"
      st.download_button(
          label="⬇️ Download CSV",
          data=csv_bytes,
          file_name=csv_filename,
          mime="text/csv",
          type="primary",
          use_container_width=True,
      )

    st.dataframe(df.head(100), use_container_width=True, hide_index=True)


# --- App Router ---
if st.session_state.user is None:
  render_auth_page()
else:
  render_dashboard()
