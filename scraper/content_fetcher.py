"""Ekstraktor opsional ringkasan (meta description) dan isi berita (<p>) memakai Python stdlib."""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlparse

from config import DEFAULT_USER_AGENT
from core.normalizer import clean_text

logger = logging.getLogger(__name__)


class _ArticleHTMLParser(HTMLParser):
    """Parser HTML ringan untuk mengekstrak meta description dan paragraf utama artikel."""

    def __init__(self) -> None:
        super().__init__()
        self.meta_description: str = ""
        self.og_description: str = ""
        self._in_p: bool = False
        self._skip_depth: int = 0
        self._current_p: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t in {"script", "style", "noscript", "nav", "footer", "header", "aside"}:
            self._skip_depth += 1
            return

        if t == "meta":
            name = attr_map.get("name", "").lower()
            prop = attr_map.get("property", "").lower()
            content = clean_text(attr_map.get("content", ""))
            if content:
                if name == "description" and not self.meta_description:
                    self.meta_description = content
                elif prop == "og:description" and not self.og_description:
                    self.og_description = content
        elif t == "p" and self._skip_depth == 0:
            self._in_p = True
            self._current_p = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "nav", "footer", "header", "aside"}:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if t == "p" and self._in_p:
            self._in_p = False
            text = clean_text(" ".join(self._current_p))
            if len(text) >= 40:
                self.paragraphs.append(text)
            self._current_p = []

    def handle_data(self, data: str) -> None:
        if self._in_p and self._skip_depth == 0:
            self._current_p.append(data)


def fetch_article_content(url: str, timeout: int = 10, max_chars: int = 3000) -> tuple[str, str]:
    """
    Ambil (ringkasan, isi_berita) dari URL artikel langsung.
    Aman dari error jaringan: jika gagal atau domain redirect Google News, kembalikan ('', '').
    """
    raw_url = clean_text(url)
    if not raw_url.lower().startswith(("http://", "https://")):
        return "", ""

    host = urlparse(raw_url).netloc.lower()
    if "news.google.com" in host:
        # Link Google News RSS modern memakai token redirect JS sehingga tidak berisi paragraf HTML langsung
        return "", ""

    req = urllib.request.Request(
        raw_url,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "").lower()
            if "html" not in ctype:
                return "", ""
            raw_bytes = resp.read(512_000)  # Batasi 500 KB per halaman agar tetap cepat
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.debug("Gagal mengambil konten %s: %s", raw_url, exc)
        return "", ""

    html_text = raw_bytes.decode("utf-8", errors="ignore")
    parser = _ArticleHTMLParser()
    try:
        parser.feed(html_text)
    except Exception:  # pragma: no cover
        return "", ""

    summary = parser.og_description or parser.meta_description
    body = " ".join(parser.paragraphs)[:max_chars].strip()
    if not summary and parser.paragraphs:
        summary = parser.paragraphs[0][:300].strip()
    return summary, body
