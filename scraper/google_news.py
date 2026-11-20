"""Scraper berita Madiun berbasis Google News RSS (Bahasa Indonesia / wilayah ID)."""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable, Iterable

from config import DEFAULT_MADIUN_QUERIES, DEFAULT_USER_AGENT
from core.normalizer import clean_google_news_title, clean_text, normalize_date
from scraper.content_fetcher import fetch_article_content

logger = logging.getLogger(__name__)


def _parse_year_month(ym: str) -> tuple[int, int]:
    """Parse string 'YYYY-MM' menjadi (tahun, bulan)."""
    m = re.fullmatch(r"\s*(\d{4})-(\d{1,2})\s*", ym)
    if not m:
        raise ValueError(f"Format bulan tidak valid: '{ym}'. Gunakan format YYYY-MM (contoh: 2024-09).")
    year, month = int(m.group(1)), int(m.group(2))
    if not (1 <= month <= 12):
        raise ValueError(f"Bulan harus antara 01 dan 12, ditemukan: '{ym}'.")
    return year, month


def iter_month_windows(start_month: str, end_month: str) -> list[tuple[str, str, str]]:
    """
    Hasilkan daftar jendela bulanan berkelanjutan (label_bulan, date_from, date_to_eksklusif)
    dari start_month hingga end_month (inklusif), mis. '2024-09' s.d. '2026-12'.
    """
    sy, sm = _parse_year_month(start_month)
    ey, em = _parse_year_month(end_month)
    if (sy, sm) > (ey, em):
        raise ValueError(
            f"start_month ({start_month}) tidak boleh lebih besar dari end_month ({end_month})."
        )

    windows: list[tuple[str, str, str]] = []
    cur_y, cur_m = sy, sm
    while (cur_y, cur_m) <= (ey, em):
        next_y, next_m = (cur_y + 1, 1) if cur_m == 12 else (cur_y, cur_m + 1)
        label = f"{cur_y:04d}-{cur_m:02d}"
        date_from = f"{cur_y:04d}-{cur_m:02d}-01"
        date_to = f"{next_y:04d}-{next_m:02d}-01"
        windows.append((label, date_from, date_to))
        cur_y, cur_m = next_y, next_m
    return windows


def build_google_news_rss_url(
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
    hl: str = "id",
    gl: str = "ID",
    ceid: str = "ID:id",
) -> str:
    """Bangun URL pencarian Google News RSS lengkap dengan filter tanggal opsional."""
    parts = [query.strip()]
    if date_from:
        parts.append(f"after:{date_from.strip()}")
    if date_to:
        parts.append(f"before:{date_to.strip()}")
    full_query = " ".join(p for p in parts if p)
    params = urllib.parse.urlencode(
        {"q": full_query, "hl": hl, "gl": gl, "ceid": ceid}
    )
    return f"https://news.google.com/rss/search?{params}"


def parse_google_news_rss_xml(
    xml_bytes: bytes,
    scraped_at: str | None = None,
    max_items: int | None = None,
    fetch_content: bool = False,
) -> list[dict[str, str]]:
    """Parse XML feed Google News RSS menjadi daftar kamus artikel standar."""
    ts = scraped_at or dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    root = ET.fromstring(xml_bytes)
    items = root.findall(".//item")
    if max_items is not None and max_items > 0:
        items = items[:max_items]

    articles: list[dict[str, str]] = []
    for item in items:
        raw_title = item.findtext("title") or ""
        link = clean_text(item.findtext("link") or "")
        pub_date_raw = item.findtext("pubDate") or ""
        desc_raw = item.findtext("description") or ""
        source_el = item.find("source")
        sumber = clean_text(source_el.text if source_el is not None and source_el.text else "")

        judul = clean_google_news_title(raw_title, source=sumber)
        if not sumber and " - " in raw_title:
            sumber = clean_text(raw_title.rsplit(" - ", 1)[-1])

        tanggal_publikasi = normalize_date(pub_date_raw)

        # Bersihkan ringkasan dari tag HTML deskripsi RSS
        ringkasan = clean_text(desc_raw)
        if sumber and ringkasan.endswith(sumber):
            ringkasan = ringkasan[: -len(sumber)].strip(" -–—|")
        if not ringkasan:
            ringkasan = judul

        isi_berita = ""
        if fetch_content and link:
            fetched_summary, fetched_body = fetch_article_content(link)
            if fetched_summary:
                ringkasan = fetched_summary
            if fetched_body:
                isi_berita = fetched_body

        articles.append(
            {
                "judul": judul,
                "link": link,
                "sumber": sumber,
                "tanggal_publikasi": tanggal_publikasi,
                "ringkasan": ringkasan,
                "isi_berita": isi_berita,
                "tanggal_ambil_data": ts,
            }
        )

    return articles


def scrape_google_news(
    queries: Iterable[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    max_per_query: int = 50,
    delay_seconds: float = 0.8,
    timeout: int = 20,
    fetch_content: bool = False,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, str]]:
    """
    Scrape berita Madiun dari Google News RSS untuk satu atau beberapa kata kunci.
    Mengembalikan daftar artikel siap dicocokkan dengan data referensi.
    """
    query_list = [q.strip() for q in (queries or DEFAULT_MADIUN_QUERIES) if q.strip()]
    if not query_list:
        query_list = list(DEFAULT_MADIUN_QUERIES)

    scraped_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    all_articles: list[dict[str, str]] = []

    for idx, query in enumerate(query_list):
        rss_url = build_google_news_rss_url(
            query=query,
            date_from=date_from,
            date_to=date_to,
        )
        logger.info("Mengambil Google News RSS [%d/%d]: q='%s'", idx + 1, len(query_list), query)
        if progress_callback:
            progress_callback(
                {
                    "phase": "scraping",
                    "step": idx + 1,
                    "total": len(query_list),
                    "label": f"Kata kunci '{query}' ({idx + 1}/{len(query_list)})",
                    "found": len(all_articles),
                }
            )
        req = urllib.request.Request(rss_url, headers={"User-Agent": DEFAULT_USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                xml_bytes = resp.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("Gagal mengambil RSS untuk kata kunci '%s': %s", query, exc)
            continue

        try:
            batch = parse_google_news_rss_xml(
                xml_bytes=xml_bytes,
                scraped_at=scraped_at,
                max_items=max_per_query,
                fetch_content=fetch_content,
            )
            logger.info("  -> Ditemukan %d berita untuk kata kunci '%s'", len(batch), query)
            all_articles.extend(batch)
        except ET.ParseError as exc:
            logger.warning("XML RSS tidak valid untuk kata kunci '%s': %s", query, exc)

        if idx < len(query_list) - 1 and delay_seconds > 0:
            time.sleep(delay_seconds)

    return all_articles


def scrape_google_news_monthly(
    queries: Iterable[str] | None = None,
    start_month: str = "2024-09",
    end_month: str | None = None,
    max_per_query: int = 50,
    delay_seconds: float = 0.8,
    timeout: int = 20,
    fetch_content: bool = False,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, str]]:
    """
    Scrape berita Madiun secara BERKELANJUTAN bulan demi bulan (mis. 2024-09 hingga 2026-12
    atau otomatis hingga bulan berjalan saat ini bila end_month dikosongkan).
    """
    resolved_end = end_month or dt.date.today().strftime("%Y-%m")
    windows = iter_month_windows(start_month=start_month, end_month=resolved_end)
    query_list = [q.strip() for q in (queries or DEFAULT_MADIUN_QUERIES) if q.strip()]
    if not query_list:
        query_list = list(DEFAULT_MADIUN_QUERIES)

    logger.info(
        "Memulai scraping berkelanjutan bulanan: %s s.d. %s (%d bulan, %d kata kunci)",
        windows[0][0],
        windows[-1][0],
        len(windows),
        len(query_list),
    )

    all_articles: list[dict[str, str]] = []
    for m_idx, (month_label, d_from, d_to) in enumerate(windows, start=1):
        logger.info("=== Periode [%d/%d]: %s (%s s.d. < %s) ===", m_idx, len(windows), month_label, d_from, d_to)
        if progress_callback:
            progress_callback(
                {
                    "phase": "scraping_monthly",
                    "step": m_idx,
                    "total": len(windows),
                    "label": f"Periode {month_label} ({m_idx}/{len(windows)})",
                    "found": len(all_articles),
                }
            )
        batch = scrape_google_news(
            queries=query_list,
            date_from=d_from,
            date_to=d_to,
            max_per_query=max_per_query,
            delay_seconds=delay_seconds,
            timeout=timeout,
            fetch_content=fetch_content,
        )
        all_articles.extend(batch)
        if progress_callback:
            progress_callback(
                {
                    "phase": "scraping_monthly",
                    "step": m_idx,
                    "total": len(windows),
                    "label": f"Selesai periode {month_label} (+{len(batch)} berita)",
                    "found": len(all_articles),
                }
            )
        if m_idx < len(windows) and delay_seconds > 0:
            time.sleep(delay_seconds)

    logger.info(
        "Scraping berkelanjutan selesai (%s s.d. %s): total %d berita mentah ditemukan.",
        windows[0][0],
        windows[-1][0],
        len(all_articles),
    )
    return all_articles

