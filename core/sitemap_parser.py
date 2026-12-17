import asyncio
import html
import re
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET
import httpx
from langdetect import DetectorFactory, LangDetectException, detect_langs

DetectorFactory.seed = 0

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/xml,text/xml,text/html;q=0.9,*/*;q=0.8",
}

SKIP_URL_RE = re.compile(
    r"/(video|videos|watch|podcast|podcasts|gallery|galleries|live|av|sounds|iplayer|tag|tags|author|authors|category|page)/"
    r"|\.(jpg|jpeg|png|gif|webp|svg|pdf|mp4|mp3|zip)$",
    re.I,
)
HUB_TITLE_PHRASES = (
    "latest news today, results",
    "scores, results & latest news",
    "latest news, results & schedule",
    "scores, fixtures & news",
)
META_DESC_RE = re.compile(
    r'<meta[^>]+(?:name=["\']description["\']|property=["\'](?:og|twitter):description["\'])'
    r'[^>]+content=["\']([^"\']{15,})["\']'
    r'|<meta[^>]+content=["\']([^"\']{15,})["\'][^>]+(?:name=["\']description["\']|property=["\'](?:og|twitter):description["\'])',
    re.I,
)
META_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']{5,})["\']'
    r"|<title[^>]*>([^<]{5,})</title>",
    re.I,
)
META_AUTHOR_RE = re.compile(
    r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']{2,80})["\']',
    re.I,
)
META_DATE_RE = re.compile(
    r'<meta[^>]+(?:property=["\']article:published_time["\']|name=["\'](?:pubdate|publishdate|date)["\'])'
    r'[^>]+content=["\']([^"\']{6,40})["\']',
    re.I,
)


def _strip_ns(tag: str) -> str:
  return tag.split("}", 1)[-1].lower()


def _clean_text(text: str) -> str:
  if not text:
    return ""
  text = html.unescape(re.sub(r"<[^>]+>", " ", text))
  return re.sub(r"\s+", " ", text).strip()


def _guess_category(url: str) -> str:
  parts = [p for p in urlparse(url).path.split("/") if p and not p.isdigit()]
  if len(parts) >= 2:
    cat = re.sub(r"[-_]+", " ", parts[0]).strip().title()
    if 2 <= len(cat) <= 28:
      return cat
  return "General"


def _slug_to_title(url: str) -> str:
  slug = urlparse(url).path.rstrip("/").split("/")[-1]
  slug = re.sub(r"\.(html?|php|aspx)$", "", slug, flags=re.I)
  slug = re.sub(r"[-_]+", " ", slug).strip()
  return slug.title() if len(slug.split()) >= 3 else ""


def is_clean_ml_article(item: dict, seen_titles: set[str]) -> bool:
  title = _clean_text(item.get("Title", ""))
  desc = _clean_text(item.get("Description", ""))
  url = (item.get("Article_URL") or "").strip()
  if not url or SKIP_URL_RE.search(url):
    return False
  if len(title) < 8 or len(desc) < 15:
    return False
  tkey = title.lower()
  if tkey in seen_titles:
    return False
  if any(p in tkey for p in HUB_TITLE_PHRASES) or desc.lower().startswith(
      "the home of "
  ):
    return False

  language_text = f"{title}. {desc[:1000]}"
  if len(language_text) < 40:
    return False
  try:
    detected_languages = detect_langs(language_text)
  except LangDetectException:
    return False
  if (
      not detected_languages
      or detected_languages[0].lang != "en"
      or detected_languages[0].prob < 0.80
  ):
    return False

  item["Title"] = title
  item["Description"] = desc
  return True


def _parse_sitemap_xml(xml_bytes: bytes) -> tuple[list[str], list[dict]]:
  children: list[tuple[str, str]] = []
  entries: list[dict] = []
  try:
    root = ET.fromstring(xml_bytes)
  except ET.ParseError:
    return [], []

  if _strip_ns(root.tag) == "sitemapindex":
    for node in root:
      if _strip_ns(node.tag) != "sitemap":
        continue
      loc, lastmod = "", ""
      for sub in node:
        name = _strip_ns(sub.tag)
        txt = (sub.text or "").strip()
        if name == "loc" and txt:
          loc = txt
        elif name == "lastmod" and txt:
          lastmod = txt
      if loc and not SKIP_URL_RE.search(loc):
        children.append((lastmod, loc))
    children.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [loc for _, loc in children], []

  for node in root:
    if _strip_ns(node.tag) not in ("url", "item"):
      continue
    entry = {
        "Article_URL": "",
        "Title": "",
        "Description": "",
        "Published_Date": "",
        "Author": "",
        "Category": "",
    }
    for sub in node.iter():
      name = _strip_ns(sub.tag)
      txt = (sub.text or "").strip()
      if not txt:
        continue
      if (
          name in ("loc", "link")
          and not entry["Article_URL"]
          and txt.startswith("http")
      ):
        entry["Article_URL"] = txt
      elif name == "title" and not entry["Title"]:
        entry["Title"] = _clean_text(txt)
      elif name == "description" and not entry["Description"]:
        entry["Description"] = _clean_text(txt)
      elif (
          name in ("publication_date", "lastmod", "pubdate")
          and not entry["Published_Date"]
      ):
        entry["Published_Date"] = txt
      elif (
          name in ("name", "creator", "author")
          and not entry["Author"]
          and len(txt) <= 60
      ):
        entry["Author"] = _clean_text(txt)
      elif name in ("keywords", "category") and not entry["Category"]:
        entry["Category"] = _clean_text(txt.split(",")[0])
    if entry["Article_URL"] and not SKIP_URL_RE.search(entry["Article_URL"]):
      entries.append(entry)
  return [], entries


async def _fetch_xml(client: httpx.AsyncClient, url: str) -> bytes | None:
  try:
    resp = await client.get(url)
    if resp.status_code == 200 and b"<" in resp.content[:200]:
      return resp.content
  except Exception:
    pass
  return None
async def _discover_sitemap_roots(
    client: httpx.AsyncClient, base_url: str
) -> list[str]:
  base = base_url.rstrip("/")
  found = [
      f"{base}/sitemap_index.xml",
      f"{base}/sitemap.xml",
      f"{base}/news-sitemap.xml",
      f"{base}/sitemap-news.xml",
      f"{base}/post-sitemap.xml",
  ]
  try:
    resp = await client.get(f"{base}/robots.txt")
    if resp.status_code == 200:
      for line in resp.text.splitlines():
        if line.lower().startswith("sitemap:"):
          sm_url = line.split(":", 1)[1].strip()
          if sm_url:
            found.insert(0, urljoin(base + "/", sm_url))
  except Exception:
    pass
  deduped: list[str] = []
  seen: set[str] = set()
  for u in found:
    if u not in seen and not SKIP_URL_RE.search(u):
      seen.add(u)
      deduped.append(u)
  return deduped


async def _enrich_head(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    entry: dict,
    stop_event: asyncio.Event | None,
) -> dict:
  if stop_event and stop_event.is_set():
    return entry
  if entry["Title"] and entry["Description"]:
    return entry
  async with sem:
    if stop_event and stop_event.is_set():
      return entry
    try:
      async with client.stream("GET", entry["Article_URL"]) as resp:
        if resp.status_code != 200:
          return entry
        chunks = []
        total = 0
        async for chunk in resp.aiter_bytes():
          chunks.append(chunk)
          total += len(chunk)
          if total >= 16384 or b"</head>" in chunk.lower():
            break

      head = b"".join(chunks).decode("utf-8", errors="ignore")
      if not entry["Title"]:
        mt = META_TITLE_RE.search(head)
        entry["Title"] = (
            _clean_text(mt.group(1) or mt.group(2))
            if mt
            else _slug_to_title(entry["Article_URL"])
        )
      if not entry["Description"]:
        md = META_DESC_RE.search(head)
        if md:
          entry["Description"] = _clean_text(md.group(1) or md.group(2))
      if not entry["Author"]:
        ma = META_AUTHOR_RE.search(head)
        if ma:
          entry["Author"] = _clean_text(ma.group(1))
      if not entry["Published_Date"]:
        mp = META_DATE_RE.search(head)
        if mp:
          entry["Published_Date"] = mp.group(1).strip()
    except Exception:
      pass
  return entry


async def extract_clean_from_sitemaps(
    base_url: str,
    target_clean_count: int = 1500,
    existing_urls: set[str] | None = None,
    existing_titles: set[str] | None = None,
    stop_event: asyncio.Event | None = None,
    on_article_collected=None,
) -> tuple[int, list[dict]]:
  seen_urls = existing_urls if existing_urls is not None else set()
  seen_titles = existing_titles if existing_titles is not None else set()
  parsed_base = urlparse(base_url)
  domain = parsed_base.netloc.replace("www.", "")
  website_name = domain.split(".")[0].capitalize()
  website_link = f"{parsed_base.scheme or 'https'}://{parsed_base.netloc}"

  limits = httpx.Limits(max_connections=60, max_keepalive_connections=30)
  timeout = httpx.Timeout(connect=3.5, read=5.0, write=3.5, pool=3.5)
  collected: list[dict] = []
  sitemaps_scanned = 0
  seen_sitemaps: set[str] = set()
  local_seen_urls: set[str] = set(seen_urls)
  child_queue: list[str] = []
  pending_candidates: list[dict] = []
  sem = asyncio.Semaphore(60)

  async with httpx.AsyncClient(
      headers=HEADERS, limits=limits, timeout=timeout, follow_redirects=True
  ) as client:
    roots = await _discover_sitemap_roots(client, website_link)
    for r in roots:
      seen_sitemaps.add(r)
    root_bodies = await asyncio.gather(*[_fetch_xml(client, u) for u in roots])

    for body in root_bodies:
      if not body:
        continue
      sitemaps_scanned += 1
      children, items = _parse_sitemap_xml(body)
      for ch in children:
        if ch not in seen_sitemaps:
          seen_sitemaps.add(ch)
          child_queue.append(ch)
      for entry in items:
        u = entry["Article_URL"]
        if u not in local_seen_urls:
          local_seen_urls.add(u)
          pending_candidates.append(entry)

    while len(collected) < target_clean_count and not (
        stop_event and stop_event.is_set()
    ):
      needed = target_clean_count - len(collected)
      while (
          len(pending_candidates) < max(300, needed * 2)
          and child_queue
          and not (stop_event and stop_event.is_set())
      ):
        batch_urls = child_queue[:15]
        del child_queue[:15]
        bodies = await asyncio.gather(
            *[_fetch_xml(client, u) for u in batch_urls]
        )
        for body in bodies:
          if not body:
            continue
          sitemaps_scanned += 1
          nested, items = _parse_sitemap_xml(body)
          for ch in nested:
            if ch not in seen_sitemaps:
              seen_sitemaps.add(ch)
              child_queue.append(ch)
          for entry in items:
            u = entry["Article_URL"]
            if u not in local_seen_urls:
              local_seen_urls.add(u)
              pending_candidates.append(entry)

      if not pending_candidates:
        break

      wave = pending_candidates[:150]
      del pending_candidates[:150]
      enriched = await asyncio.gather(
          *[_enrich_head(client, sem, entry, stop_event) for entry in wave]
      )
      for entry in enriched:
        if len(collected) >= target_clean_count or (
            stop_event and stop_event.is_set()
        ):
          break
        row = {
            "Website_Name": website_name,
            "Website_Link": website_link,
            "Category": entry["Category"]
            or _guess_category(entry["Article_URL"]),
            "Title": entry["Title"],
            "Description": entry["Description"],
            "Author": entry["Author"] or website_name,
            "Article_URL": entry["Article_URL"],
            "Published_Date": entry["Published_Date"],
        }
        if is_clean_ml_article(row, seen_titles):
          seen_urls.add(row["Article_URL"])
          seen_titles.add(row["Title"].lower())
          collected.append(row)
          if on_article_collected:
            on_article_collected(row)

  return sitemaps_scanned, collected
