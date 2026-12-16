import asyncio
from datetime import datetime, timezone
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
import httpx

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}
VIDEO_RE = re.compile(
    r"/(video|videos|watch|podcast|podcasts|gallery|live|av|sounds|iplayer)/",
    re.I,
)
HUB_TITLE_PHRASES = (
    "latest news today, results",
    "scores, results & latest news",
    "latest news, results & schedule",
    "scores, fixtures & news",
)
META_DESC_RE = re.compile(
    r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])'
    r'[^>]+content=["\']([^"\']{20,})["\']',
    re.I,
)
META_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']{5,})["\']',
    re.I,
)


def _strip_ns(tag: str) -> str:
  return tag.split("}", 1)[-1].lower()


def _slug_to_title(url: str) -> str:
  slug = urlparse(url).path.rstrip("/").split("/")[-1]
  slug = re.sub(r"\.(html?|php|aspx)$", "", slug, flags=re.I)
  slug = re.sub(r"[-_]+", " ", slug).strip()
  return slug.title() if len(slug.split()) >= 3 else ""


def _is_clean_pair(title: str, desc: str) -> bool:
  if not title or not desc:
    return False
  t = title.lower()
  d = desc.lower()
  if any(p in t for p in HUB_TITLE_PHRASES):
    return False
  if d.startswith("the home of "):
    return False
  return True


def _parse_xml_entries(xml_bytes: bytes) -> tuple[list[str], list[dict]]:
  child_sitemaps: list[tuple[str, str]] = []
  items: list[dict] = []
  try:
    root = ET.fromstring(xml_bytes)
  except ET.ParseError:
    return [], items

  root_name = _strip_ns(root.tag)
  if root_name == "sitemapindex":
    for sm in root:
      loc = ""
      lastmod = ""
      for child in sm:
        name = _strip_ns(child.tag)
        if name == "loc" and child.text:
          loc = child.text.strip()
        elif name == "lastmod" and child.text:
          lastmod = child.text.strip()
      if loc and not VIDEO_RE.search(loc):
        child_sitemaps.append((lastmod, loc))
    child_sitemaps.sort(key=lambda x: x[0], reverse=True)
    return [loc for _, loc in child_sitemaps], items

  for node in root.iter():
    name = _strip_ns(node.tag)
    if name not in ("url", "item"):
      continue
    entry = {"url": "", "title": "", "description": "", "published": ""}
    for sub in node.iter():
      sname = _strip_ns(sub.tag)
      txt = (sub.text or "").strip()
      if not txt:
        continue
      if sname in ("loc", "link") and not entry["url"] and txt.startswith("http"):
        entry["url"] = txt
      elif sname == "title" and not entry["title"]:
        entry["title"] = txt
      elif sname == "description" and not entry["description"]:
        entry["description"] = re.sub(r"<[^>]+>", " ", txt).strip()
      elif sname in ("lastmod", "pubdate", "publication_date") and not entry["published"]:
        entry["published"] = txt
    if entry["url"] and not VIDEO_RE.search(entry["url"]):
      items.append(entry)
  return [], items

async def _discover_robots_sitemaps(
    client: httpx.AsyncClient, base: str
) -> list[str]:
  found: list[str] = []
  try:
    resp = await client.get(f"{base}/robots.txt")
    if resp.status_code != 200:
      return found
    for line in resp.text.splitlines():
      if line.lower().startswith("sitemap:"):
        sm_url = line.split(":", 1)[1].strip()
        if sm_url.startswith("http") and not VIDEO_RE.search(sm_url):
          found.append(sm_url)
  except Exception:
    pass
  return found


async def _fetch_head_meta(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, item: dict
) -> dict:
  if item["title"] and item["description"]:
    return item
  async with sem:
    try:
      async with client.stream("GET", item["url"]) as resp:
        if resp.status_code != 200:
          return item
        chunks = []
        total = 0
        async for chunk in resp.aiter_bytes():
          chunks.append(chunk)
          total += len(chunk)
          if total >= 32768 or b"</head>" in chunk.lower():
            break
      html = b"".join(chunks).decode("utf-8", errors="ignore")
      if not item["title"]:
        mt = META_TITLE_RE.search(html)
        item["title"] = (
            mt.group(1).strip() if mt else _slug_to_title(item["url"])
        )
      if not item["description"]:
        md = META_DESC_RE.search(html)
        if md:
          item["description"] = md.group(1).strip()
    except Exception:
      pass
  return item


async def fast_collect(
    base_url: str, target: int = 1500, on_progress=None
) -> list[dict]:
  base = base_url.rstrip("/")
  domain = urlparse(base).netloc.replace("www.", "")
  seeds = [
      f"{base}/rss",
      f"{base}/feed",
      f"{base}/feeds/home",
      f"{base}/sitemap_index.xml",
      f"{base}/sitemap.xml",
      f"{base}/news-sitemap.xml",
  ]

  limits = httpx.Limits(max_connections=60, max_keepalive_connections=30)
  timeout = httpx.Timeout(connect=4.0, read=6.0, write=4.0, pool=4.0)
  seen_sitemaps: set[str] = set(seeds)
  seen_urls: set[str] = set()
  seen_titles: set[str] = set()
  pending_items: list[dict] = []
  child_queue: list[str] = []
  clean_rows: list[dict] = []
  scraped_at = datetime.now(timezone.utc).isoformat()
  sem = asyncio.Semaphore(40)

  async with httpx.AsyncClient(
      headers=HEADERS,
      limits=limits,
      timeout=timeout,
      follow_redirects=True,
      http2=True,
  ) as client:
    robots_sms, seed_res = await asyncio.gather(
        _discover_robots_sitemaps(client, base),
        asyncio.gather(*[client.get(u) for u in seeds], return_exceptions=True),
    )
    for sm in robots_sms:
      if sm not in seen_sitemaps:
        seen_sitemaps.add(sm)
        child_queue.append(sm)

    for res in seed_res:
      if isinstance(res, httpx.Response) and res.status_code == 200:
        children, items = _parse_xml_entries(res.content)
        for ch in children:
          if ch not in seen_sitemaps:
            seen_sitemaps.add(ch)
            child_queue.append(ch)
        pending_items.extend(items)

    sitemaps_fetched = 0
    max_sitemaps = max(40, target // 20)

    while len(clean_rows) < target:
      while (
          len(pending_items) < max(200, (target - len(clean_rows)) * 2)
          and child_queue
          and sitemaps_fetched < max_sitemaps
      ):
        batch = child_queue[:20]
        del child_queue[:20]
        sitemaps_fetched += len(batch)
        sub_res = await asyncio.gather(
            *[client.get(u) for u in batch], return_exceptions=True
        )
        for res in sub_res:
          if isinstance(res, httpx.Response) and res.status_code == 200:
            nested, items = _parse_xml_entries(res.content)
            for ch in nested:
              if ch not in seen_sitemaps:
                seen_sitemaps.add(ch)
                child_queue.append(ch)
            pending_items.extend(items)

      batch_items: list[dict] = []
      needed = target - len(clean_rows)
      batch_cap = min(max(needed * 2, 100), 400)
      while pending_items and len(batch_items) < batch_cap:
        cand = pending_items.pop(0)
        u = cand["url"]
        if u not in seen_urls:
          seen_urls.add(u)
          batch_items.append(cand)

      if not batch_items:
        break

      enriched = await asyncio.gather(
          *[_fetch_head_meta(client, sem, it) for it in batch_items]
      )
      for it in enriched:
        title = re.sub(
            r"\s+", " ", it["title"] or _slug_to_title(it["url"])
        ).strip()
        desc = re.sub(r"\s+", " ", it["description"]).strip()
        tkey = title.lower()
        if not _is_clean_pair(title, desc) or tkey in seen_titles:
          continue
        seen_titles.add(tkey)
        clean_rows.append(
            {
                "Source": domain,
                "Title": title,
                "Description": desc,
                "URL": it["url"],
                "Published": it["published"],
                "Scraped_At": scraped_at,
                "Title_Words": len(title.split()),
                "Desc_Words": len(desc.split()),
            }
        )
        if on_progress and len(clean_rows) % 25 == 0:
          on_progress(len(clean_rows), target)
        if len(clean_rows) >= target:
          break

  if on_progress:
    on_progress(len(clean_rows), target)
  return clean_rows
