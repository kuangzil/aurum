"""Bounded single-page HTTP fetching and static HTML extraction."""
import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from backend.research_agent.mcp.tools.web_scraping.cleaning import clean_html, clean_text
from backend.research_agent.mcp.tools.web_scraping.schemas import PageLink, ScrapedPage, ScrapeRequest

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 20
USER_AGENT = "AurumWebScraper/0.1"


class ScrapeError(ValueError):
    """An expected, user-readable scraping failure."""


def normalize_url(value: str) -> httpx.URL:
    parsed = urlsplit(value)
    url = httpx.URL(value).copy_with(fragment=None)
    host = url.host.lower().rstrip(".")
    if (len(value) > 2048 or any(ord(char) < 32 for char in value) or "\\" in value
            or parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in {None, 80, 443}
            or not host or "%" in host or host == "localhost" or host.endswith((".localhost", ".local"))):
        raise ScrapeError("Use a public HTTP(S) URL on port 80 or 443, without credentials.")
    return url


async def resolve_addresses(host: str, port: int) -> list[str]:
    records = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(record[4][0] for record in records))


def public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def extract_page(body: bytes, content_type: str, encoding: str, url: str, max_chars: int):
    """Extract content, never execute page scripts or follow the extracted links."""
    if content_type == "text/plain":
        text = body.decode(encoding).strip()
        return "", text[:max_chars], [], len(text) > max_chars

    soup = BeautifulSoup(body, "html.parser", from_encoding=encoding)
    title = " ".join(soup.title.get_text().split())[:500] if soup.title else ""
    base = soup.find("base", href=True)
    base_url = urljoin(url, str(base["href"]).strip()) if base else url
    clean_html(soup)
    root = soup
    links: list[PageLink] = []
    seen: set[str] = set()
    for anchor in root.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith("#"):
            continue
        try:
            target = str(normalize_url(urljoin(base_url, href)))
        except (ScrapeError, ValueError):
            continue
        if target not in seen:
            links.append(PageLink(text=anchor.get_text(" ", strip=True)[:300], url=target))
            seen.add(target)
        if len(links) == 50:
            break
    text = clean_text(root)
    return title, text[:max_chars], links, len(text) > max_chars


class WebScraper:
    def __init__(
        self,
        *,
        timeout: float = TIMEOUT_SECONDS,
        max_bytes: int = MAX_BYTES,
        resolver: Callable[[str, int], Awaitable[list[str]]] = resolve_addresses,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.resolver = resolver
        self.transport = transport

    async def scrape(self, url: str, max_chars: int = 12000) -> ScrapedPage:
        request = ScrapeRequest(url=url, max_chars=max_chars)
        current = normalize_url(request.url)
        async with asyncio.timeout(self.timeout):
            async with httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=False, trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=0),
                transport=self.transport,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html, application/xhtml+xml, text/plain", "Accept-Encoding": "identity"},
            ) as client:
                for hop in range(MAX_REDIRECTS + 1):
                    hostname = current.raw_host.decode("ascii")
                    addresses = await self.resolver(hostname, current.port or (443 if current.scheme == "https" else 80))
                    if not addresses or not all(public_address(address) for address in addresses):
                        raise ScrapeError("The URL resolves to a non-public address; local and private networks are not allowed.")
                    # Connect to the validated IP instead of resolving twice.
                    # Keep the original Host and TLS SNI/certificate hostname.
                    pinned = current.copy_with(host=addresses[0])
                    # Different origins can share an IP. Never reuse their
                    # TLS connection or carry response cookies across hops.
                    client.cookies.clear()
                    async with client.stream(
                        "GET", pinned, headers={"Host": current.netloc.decode("ascii")},
                        extensions={"sni_hostname": hostname},
                    ) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers["location"]
                            if hop == MAX_REDIRECTS:
                                raise ScrapeError("The website exceeded the redirect limit.")
                            current = normalize_url(urljoin(str(current), location))
                            continue
                        response.raise_for_status()
                        content_type = response.headers["content-type"].split(";", 1)[0].strip().lower()
                        if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
                            raise ScrapeError("Unsupported content type. Only HTML and plain text pages are supported.")
                        # Refuse unsolicited compression to bound memory before
                        # decompression (the request explicitly asks for identity).
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise ScrapeError("The website did not provide an uncompressed response as requested.")
                        length = response.headers.get("content-length", "")
                        if length.isdigit() and int(length) > self.max_bytes:
                            raise ScrapeError("The webpage exceeds the response size limit.")
                        body = bytearray()
                        async for chunk in response.aiter_bytes(chunk_size=65536):
                            body.extend(chunk)
                            if len(body) > self.max_bytes:
                                raise ScrapeError("The webpage exceeds the response size limit.")
                        encoding = response.encoding
                        title, text, links, truncated = await asyncio.to_thread(
                            extract_page, bytes(body), content_type, encoding, str(current), request.max_chars,
                        )
                        return ScrapedPage(
                            requested_url=request.url, final_url=str(current), title=title,
                            text=text, links=links, content_type=content_type,
                            status_code=response.status_code, fetched_at=datetime.now(timezone.utc), truncated=truncated,
                        )
