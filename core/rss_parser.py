import asyncio
import re
from urllib.parse import urlparse
import aiohttp
from bs4 import BeautifulSoup
import feedparser

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

def _clean_html(raw_html: str) -> str:
  if not raw_html:
    return ""
  text = BeautifulSoup(raw_html, "lxml").get_text(" ", strip=True)
  return re.sub(r"\s+", " ", text).strip()

def _extract_category(entry, link: str, feed_title: str) -> str:
  # 1. RSS <category> ya tags check karein
  tags = entry.get("tags")
  if tags and isinstance(tags, list):
    term = tags[0].get("term") or tags[0].get("label")
    if term and len(term.strip()) < 40:
      return _clean_html(term).title()

  if entry.get("category"):
    return _clean_html(str(entry.get("category"))).title()

  # 2. URL path se section/category nikalne ki koshish karein (e.g. /business/...)
  path_parts = [p for p in urlparse(link).path.split("/") if p]
  ignored = {"news", "article", "articles", "story", "stories", "post", "posts", "2024", "2025", "2026"}
  for part in path_parts[:-1]:
    if not part.isdigit() and part.lower() not in ignored and len(part) > 2:
      return part.replace("-", " ").title()

  # 3. Feed title agar category feed ho (e.g. "Dawn - Business")
  if "-" in feed_title:
    possible_cat = feed_title.split("-")[-1].strip()
    if 2 < len(possible_cat) < 30:
      return possible_cat.title()

  return "General"

async def _fetch_and_parse_single_feed(
    session: aiohttp.ClientSession, feed_url: str, website_link: str
) -> list[dict]:
  articles = []
  parsed_site = urlparse(website_link)
  default_site_name = parsed_site.netloc.replace("www.", "")

  try:
    async with session.get(
        feed_url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=10)
    ) as resp:
      if resp.status != 200:
        return []
      xml_text = await resp.text(errors="ignore")

    parsed = feedparser.parse(xml_text)
    feed_title = _clean_html(parsed.feed.get("title", "")) or default_site_name

    for entry in parsed.entries:
      title = _clean_html(entry.get("title", ""))
      link = entry.get("link", "").strip()
      published = entry.get("published") or entry.get("updated") or "N/A"
      author = (
          entry.get("author")
          or (
              entry.get("authors")[0].get("name")
              if entry.get("authors")
              else None
          )
          or "N/A"
      )
      description = _clean_html(
          entry.get("summary") or entry.get("description") or ""
      )
      category = _extract_category(entry, link, feed_title)

      if title and link:
        articles.append({
            "Website_Name": feed_title,
            "Website_Link": website_link,
            "Category": category,
            "Title": title,
            "Description": description,
            "Author": _clean_html(str(author)) or "N/A",
            "Article_URL": link,
            "Published_Date": published,
        })
  except Exception:
    pass
  return articles

async def parse_all_rss_feeds(
    feed_urls: list[str], website_link: str = ""
) -> list[dict]:
  if not feed_urls:
    return []

  if not website_link:
    p = urlparse(feed_urls[0])
    website_link = f"{p.scheme}://{p.netloc}"

  async with aiohttp.ClientSession() as session:
    tasks = [
        _fetch_and_parse_single_feed(session, url, website_link)
        for url in feed_urls
    ]
    results = await asyncio.gather(*tasks)

  seen_urls = set()
  unique_articles = []
  for feed_articles in results:
    for item in feed_articles:
      if item["Article_URL"] not in seen_urls:
        seen_urls.add(item["Article_URL"])
        unique_articles.append(item)

  return unique_articles
