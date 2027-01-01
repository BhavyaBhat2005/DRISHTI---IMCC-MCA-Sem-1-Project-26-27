from urllib.parse import urlparse
import re

import requests
from bs4 import BeautifulSoup

from app.pdf_extractor import (
    DEFAULT_MAX_CHUNK_CHARS,
    DEFAULT_OVERLAP_CHARS,
    DocumentExtractionError,
    chunk_pages,
    clean_text,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Upgrade-Insecure-Requests": "1",
}

REQUEST_TIMEOUT_SECONDS = 20
MIN_USEFUL_TEXT_CHARS = 180


def validate_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise DocumentExtractionError("Website URL is required.", status_code=400)
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DocumentExtractionError("Please enter a valid http(s) website URL.", status_code=400)

    # Basic SSRF protection: reject obvious localhost / loopback targets
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.startswith("169.254."):
        raise DocumentExtractionError(
            "Local or private network URLs cannot be crawled.", status_code=400
        )

    return url


def _html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.string.strip() if soup.title and soup.title.string else ""

    for tag in soup(["script", "style", "noscript", "svg", "iframe", "header", "footer", "nav", "aside"]):
        tag.decompose()

    main = soup.find("main") or soup.find("article") or soup.body or soup
    blocks = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "td"]):
        text = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
        if text and len(text) >= 2:
            blocks.append(text)

    combined = "\n".join(blocks)
    if len(combined) < MIN_USEFUL_TEXT_CHARS:
        fallback = main.get_text("\n", strip=True)
        if len(fallback) > len(combined):
            combined = fallback
    if len(combined) < MIN_USEFUL_TEXT_CHARS and soup.body is not None:
        body_text = soup.body.get_text("\n", strip=True)
        if len(body_text) > len(combined):
            combined = body_text

    return clean_text(combined), title


def _fetch_with_requests(url: str) -> str:
    try:
        resp = requests.get(
            url,
            headers=REQUEST_HEADERS,
            timeout=REQUEST_TIMEOUT_SECONDS,
            allow_redirects=True,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise DocumentExtractionError(
            f"Unable to fetch URL ({exc}). You can also save the policy as PDF/TXT and upload it.",
            status_code=502,
        ) from exc

    content_type = (resp.headers.get("content-type") or "").lower()
    if "application/pdf" in content_type:
        raise DocumentExtractionError(
            "This URL points directly to a PDF file. Please download and upload it using the Upload tab.",
            status_code=400,
        )

    return resp.text


def _fetch_with_selenium(url: str) -> str | None:
    """Optional Selenium headless Chrome fallback for JS-rendered privacy policy pages."""
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
    except ImportError:
        return None

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument(f"user-agent={USER_AGENT}")

    driver = None
    try:
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(REQUEST_TIMEOUT_SECONDS)
        driver.get(url)
        return driver.page_source
    except Exception:
        return None
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass


def extract_policy_from_url(
    raw_url: str,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> dict:
    """
    Crawl a public privacy policy URL using requests + BeautifulSoup,
    falling back to headless Selenium when installed and needed for JS pages.
    """
    url = validate_url(raw_url)
    fetcher_used = "beautifulsoup4"
    fetch_error = None

    html = None
    try:
        html = _fetch_with_requests(url)
    except DocumentExtractionError as exc:
        # 4xx-style rejections (e.g. direct PDF link) should surface immediately;
        # network/5xx failures get a Selenium retry before giving up.
        if exc.status_code != 502:
            raise
        fetch_error = exc

    text, title = "", ""
    if html is not None:
        text, title = _html_to_text(html)

    if html is None or len(text) < MIN_USEFUL_TEXT_CHARS:
        rendered = _fetch_with_selenium(url)
        if rendered:
            rendered_text, rendered_title = _html_to_text(rendered)
            if html is None or len(rendered_text) > len(text):
                text = rendered_text
                title = rendered_title or title
                html = rendered
                fetcher_used = "selenium+beautifulsoup4"

    if html is None:
        raise fetch_error or DocumentExtractionError(
            "Unable to fetch URL. You can also save the policy as PDF/TXT and upload it.",
            status_code=502,
        )

    if len(text) < 40:
        raise DocumentExtractionError(
            "Could not extract readable policy text from this URL (the page may require login or JavaScript rendering).",
            status_code=422,
        )

    pages = [{"page": 1, "text": text}]
    chunks = chunk_pages(pages, max_chars=max_chars, overlap_chars=overlap_chars)
    parsed = urlparse(url)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", f"{parsed.netloc}{parsed.path}").strip("_") or "website_policy"

    return {
        "filename": f"{safe_name[:80]}.html",
        "file_type": "url",
        "source_url": url,
        "page_title": title or parsed.netloc,
        "fetcher_used": fetcher_used,
        "size_bytes": len(text.encode("utf-8")),
        "page_count": 1,
        "word_count": len(text.split()),
        "char_count": len(text),
        "chunk_count": len(chunks),
        "preview": text[:1000],
        "chunks": chunks,
    }
