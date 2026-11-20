"""Fungsi normalisasi URL, judul, tanggal publikasi, sumber/media, teks, dan header kolom."""

from __future__ import annotations

import datetime as dt
import email.utils
import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from config import ALLOWED_STATUS_VALUES, COLUMN_ALIASES

# Parameter pelacakan URL yang diabaikan saat normalisasi
TRACKING_QUERY_PARAMS: set[str] = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "ref_url",
    "source",
    "oc",
    "hl",
    "gl",
    "ceid",
    "amp",
    "page",
}

MONTH_MAP: dict[str, int] = {
    # Bahasa Indonesia
    "januari": 1,
    "jan": 1,
    "februari": 2,
    "pebruari": 2,
    "feb": 2,
    "maret": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "mei": 5,
    "juni": 6,
    "jun": 6,
    "juli": 7,
    "jul": 7,
    "agustus": 8,
    "agu": 8,
    "agt": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "oktober": 10,
    "okt": 10,
    "november": 11,
    "nopember": 11,
    "nov": 11,
    "nop": 11,
    "desember": 12,
    "des": 12,
    # Bahasa Inggris
    "january": 1,
    "february": 2,
    "march": 3,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "aug": 8,
    "october": 10,
    "oct": 10,
    "december": 12,
    "dec": 12,
}

WIB_TZ = dt.timezone(dt.timedelta(hours=7))

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")


def clean_text(value: object) -> str:
    """Bersihkan tag HTML, entitas HTML, dan spasi berlebih."""
    if value is None:
        return ""
    text = str(value)
    if text.strip().lower() in {"nan", "none", "null"}:
        return ""
    text = html.unescape(text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = unicodedata.normalize("NFKC", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def clean_google_news_title(title: str, source: str = "") -> str:
    """Hapus akhiran nama media yang biasanya ditempelkan Google News RSS pada judul."""
    cleaned = clean_text(title)
    src = clean_text(source)
    if not cleaned:
        return ""
    if src:
        # Hapus akhiran " - <sumber>" atau " | <sumber>" (case-insensitive)
        pattern = re.compile(rf"\s*[-–—|]\s*{re.escape(src)}\s*$", re.IGNORECASE)
        cleaned = pattern.sub("", cleaned).strip()
        # Kadang Google News menempelkan domain sebelum nama media, mis. " - kumparan.com"
        cleaned = re.sub(
            r"\s*[-–—|]\s*[a-z0-9.-]+\.(?:com|co\.id|id|net|org|go\.id)\s*$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
    return cleaned


def normalize_url(url: object) -> str:
    """Normalisasi URL berita untuk pencocokan akurat lintas format."""
    raw = clean_text(url)
    if not raw:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw.lstrip("/")
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw.lower().rstrip("/")

    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    if netloc.startswith("m.") and len(netloc) > 6:
        netloc = netloc[2:]
    if netloc.endswith(":80") or netloc.endswith(":443"):
        netloc = netloc.rsplit(":", 1)[0]

    path = re.sub(r"/{2,}", "/", parts.path).rstrip("/")

    # Saring parameter pelacakan (utm_*, fbclid, oc, dll.)
    filtered_qs = []
    for k, v in parse_qsl(parts.query, keep_blank_values=False):
        kl = k.lower()
        if kl.startswith("utm_") or kl in TRACKING_QUERY_PARAMS:
            continue
        filtered_qs.append((k, v))
    filtered_qs.sort()
    query = urlencode(filtered_qs)

    # Gunakan skema seragam https agar http vs https tetap dianggap sama
    return urlunsplit(("https", netloc, path, query, ""))


def normalize_title(title: object, source: object = "") -> str:
    """Normalisasi judul berita untuk pencocokan eksak maupun kemiripan."""
    cleaned = clean_google_news_title(clean_text(title), clean_text(source))
    # Jika tidak ada source, tetap hapus suffix domain yang sangat jelas di akhir
    if not source and " - " in cleaned:
        left, right = cleaned.rsplit(" - ", 1)
        if len(left) >= 20 and len(right.split()) <= 5:
            cleaned = left
    lowered = cleaned.lower()
    lowered = _NON_ALNUM_RE.sub(" ", lowered)
    return _WHITESPACE_RE.sub(" ", lowered).strip()


def normalize_source(source: object) -> str:
    """Normalisasi nama sumber/media berita."""
    s = clean_text(source).lower()
    if not s:
        return ""
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = s.split("/", 1)[0]
    s = re.sub(r"\.(co\.id|or\.id|ac\.id|go\.id|web\.id|com|id|net|org)$", "", s)
    s = _NON_ALNUM_RE.sub(" ", s)
    return _WHITESPACE_RE.sub(" ", s).strip()


def normalize_category_key(text: object) -> str:
    """Normalisasi string kategori/sub-kategori untuk pencocokan."""
    s = clean_text(text).lower()
    s = _NON_ALNUM_RE.sub(" ", s)
    return _WHITESPACE_RE.sub(" ", s).strip()


def parse_date_obj(value: object) -> dt.date | None:
    """Parse beragam format tanggal menjadi objek datetime.date (atau None)."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    # Nomor seri tanggal Excel (mis. 45550 -> 2024-09-15)
    if isinstance(value, (int, float)) and 20000 <= value <= 80000:
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(value))

    raw = clean_text(value)
    if not raw:
        return None

    # 1. Coba ISO 8601 (YYYY-MM-DD...)
    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:\b|T|\s)", raw)
    if m_iso:
        try:
            return dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass

    # 2. Coba RFC 2822 (format pubDate RSS: "Fri, 20 Sep 2024 07:00:00 GMT")
    try:
        parsed_dt = email.utils.parsedate_to_datetime(raw)
        if parsed_dt is not None:
            if parsed_dt.tzinfo is not None:
                parsed_dt = parsed_dt.astimezone(WIB_TZ)
            return parsed_dt.date()
    except (TypeError, ValueError):
        pass

    # 3. Coba DD/MM/YYYY atau DD-MM-YYYY (konvensi Indonesia)
    m_dmy = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:\b|\s|$)", raw)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            try:
                return dt.date(y, m, d)
            except ValueError:
                pass
        elif 1 <= d <= 12 and 1 <= m <= 31:
            try:
                return dt.date(y, d, m)
            except ValueError:
                pass

    # 4. Coba format nama bulan Indonesia / Inggris: "15 September 2024" atau "Sep 15, 2024"
    lowered = raw.lower().replace(",", " ")
    # Hapus nama hari jika ada (mis. "Senin, 15 September 2024")
    m_text_dmy = re.search(r"(\d{1,2})\s+([a-z]+)\s+(\d{4})", lowered)
    if m_text_dmy:
        d = int(m_text_dmy.group(1))
        mon = MONTH_MAP.get(m_text_dmy.group(2))
        y = int(m_text_dmy.group(3))
        if mon:
            try:
                return dt.date(y, mon, d)
            except ValueError:
                pass

    m_text_mdy = re.search(r"([a-z]+)\s+(\d{1,2})\s+(\d{4})", lowered)
    if m_text_mdy:
        mon = MONTH_MAP.get(m_text_mdy.group(1))
        d = int(m_text_mdy.group(2))
        y = int(m_text_mdy.group(3))
        if mon:
            try:
                return dt.date(y, mon, d)
            except ValueError:
                pass

    return None


def normalize_date(value: object) -> str:
    """Konversi tanggal publikasi ke format baku YYYY-MM-DD (jika valid)."""
    parsed = parse_date_obj(value)
    if parsed is not None:
        return parsed.isoformat()
    return clean_text(value)


def validate_status_upload(value: object) -> str:
    """Validasi ketat nilai kolom 6 (status_upload) agar HANYA 'TRUE' atau 'FALSE'."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    text = clean_text(value).upper()
    if text in ALLOWED_STATUS_VALUES:
        return text
    raise ValueError(
        f"Nilai kolom 'status_upload' tidak valid: {value!r}. "
        f"Hanya diperbolehkan: {ALLOWED_STATUS_VALUES}."
    )


def canonicalize_column_name(header: object) -> str:
    """Petakan variasi nama header kolom ke nama kolom standar proyek."""
    raw = clean_text(header)
    if not raw:
        return ""
    key = raw.lower().strip()
    key_underscore = re.sub(r"[\s/-]+", "_", key)
    for canonical, aliases in COLUMN_ALIASES.items():
        if key == canonical or key_underscore == canonical or key in aliases or key_underscore in aliases:
            return canonical
    return raw
