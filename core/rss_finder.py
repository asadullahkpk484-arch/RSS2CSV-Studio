import asyncio
from urllib.parse import urljoin, urlparse
import aiohttp
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

COMMON_RSS_PATHS = [
    "/feed",
    "/rss",
    "/rss.xml",
    "/feed.xml",
    "/atom.xml",
    "/feeds/posts/default",
    "/news/rss",
    "/rss/news",
    "/rss/pakistan",
    "/rss/world",
    "/feeds/home",
    "/rss/business",
    "/rss/sport",
    "/rss/technology",
    "/feeds/news",
    "/feeds/pakistan",
    "/feeds/business",
    "/feeds/world",
    "/index.xml",
]


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


async def _check_feed_url(
    session: aiohttp.ClientSession, url: str
    ) -> str | None:
    try:
        async with session.get(
            url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=8)
        ) as resp:
            if resp.status != 200:
                print(f"RSS check HTTP {resp.status}: {url}", flush=True)
                return None

            text = await resp.text(errors="ignore")
            if any(tag in text[:1200].lower() for tag in ["<rss", "<feed", "<rdf"]):
                return str(resp.url)

            print(f"RSS response was not recognized as a feed: {url}", flush=True)
    except Exception as exc:
        print(f"RSS check failed for {url}: {type(exc).__name__}: {exc}", flush=True)

    return None

async def discover_rss_feeds(website_url: str) -> list[str]:
    """Homepage, navigation links, aur common paths se tamam RSS feeds parallel mein dhoondta hai."""
    base_url = normalize_url(website_url)
    parsed = urlparse(base_url)
    root_url = f"{parsed.scheme}://{parsed.netloc}"
    domain = parsed.netloc

    candidate_feeds = set()

    if any(
        ext in parsed.path.lower()
        for ext in [".xml", "/feed", "/rss", "atom"]
    ):
        candidate_feeds.add(base_url)

    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(
                base_url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    html = await resp.text(errors="ignore")
                    soup = BeautifulSoup(html, "lxml")

                    # 1. Explicit <link rel="alternate"> RSS tags
                    for link in soup.find_all("link", rel="alternate"):
                        link_type = (link.get("type") or "").lower()
                        href = link.get("href")
                        if href and any(
                            t in link_type for t in ["rss", "atom", "xml"]
                        ):
                            candidate_feeds.add(urljoin(base_url, href))

                    # 2. Page par mojood direct RSS links ya /rss pages check karein
                    for a_tag in soup.find_all("a", href=True):
                        href = a_tag["href"].strip()
                        full_href = urljoin(base_url, href)
                        if urlparse(full_href).netloc == domain:
                            if any(
                                k in href.lower()
                                for k in ["/rss", "/feed", ".xml", "atom"]
                            ):
                                candidate_feeds.add(full_href)
        except Exception as exc:
            print(f"RSS homepage check failed for {base_url}: {type(exc).__name__}: {exc}", flush=True)

        for path in COMMON_RSS_PATHS:
            candidate_feeds.add(urljoin(root_url, path))

        # Parallel verification (max 40 candidates)
        tasks = [
            _check_feed_url(session, url)
            for url in list(candidate_feeds)[:45]
        ]
        results = await asyncio.gather(*tasks)

    return sorted(list({r for r in results if r}))
