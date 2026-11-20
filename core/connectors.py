"""Konektor pembacaan & sinkronisasi non-destruktif untuk data referensi (Excel, CSV, Google Sheets, Database)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import re
import shutil
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from openpyxl import load_workbook

from config import DEFAULT_USER_AGENT, MINIMAL_OUTPUT_COLUMNS
from core.normalizer import (
    canonicalize_column_name,
    clean_text,
    normalize_date,
    normalize_url,
    validate_status_upload,
)

logger = logging.getLogger(__name__)


def detect_source_type(source: str) -> str:
    """Deteksi otomatis tipe sumber data referensi dari path, folder, atau URL."""
    s = source.strip()
    lower = s.lower()
    if "docs.google.com/spreadsheets" in lower:
        return "gsheet"
    if lower.startswith(("sqlite://", "mysql://", "mysql+", "postgresql://", "postgres://")):
        return "database"
    if lower.endswith((".db", ".sqlite", ".sqlite3")):
        return "database"
    if lower.endswith((".xlsx", ".xlsm")):
        return "excel"
    if lower.endswith(".csv"):
        return "csv"
    if Path(s).is_dir():
        return "directory"
    raise ValueError(
        f"Tipe sumber data tidak dapat dideteksi otomatis dari '{source}'. "
        "Gunakan --ref-type (excel | csv | gsheet | database | directory)."
    )


def _normalize_row_dict(raw_headers: list[str], raw_values: list[Any]) -> dict[str, str]:
    """Petakan satu baris mentah ke dictionary dengan nama kolom standar."""
    row: dict[str, str] = {}
    for idx, header in enumerate(raw_headers):
        col = canonicalize_column_name(header)
        if not col:
            continue
        val = raw_values[idx] if idx < len(raw_values) else ""
        if col == "tanggal_publikasi":
            row[col] = normalize_date(val)
        elif col == "tanggal_ambil_data" and isinstance(val, (dt.datetime, dt.date)):
            row[col] = val.strftime("%Y-%m-%d %H:%M:%S") if isinstance(val, dt.datetime) else val.isoformat()
        else:
            row[col] = clean_text(val)
    return row


def _is_empty_row(row: dict[str, str]) -> bool:
    return not any(clean_text(v) for v in row.values())


# Sheet internal laporan hasil ekspor yang tidak berisi baris berita mentah
_IGNORED_AUXILIARY_SHEETS: set[str] = {
    "laporan_ringkasan",
    "log_perubahan_kategori",
}


# ---------------------------------------------------------------------------
# 1. EXCEL LOKAL (.xlsx) — mendukung satu sheet maupun semua sheet bulanan
# ---------------------------------------------------------------------------
def load_from_excel(
    path: str | Path,
    sheet_name: str | None = None,
    all_sheets: bool = False,
) -> list[dict[str, str]]:
    """
    Muat data berita lama dari file Excel (.xlsx) lokal.
    - Jika `all_sheets=True`: baca seluruh sheet data (mis. tab bulanan Sep 2024 s.d. 2026),
      otomatis melewati sheet ringkasan/log internal.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"File Excel referensi tidak ditemukan: {file_path}")

    wb = load_workbook(filename=file_path, data_only=True)
    try:
        if sheet_name:
            if sheet_name not in wb.sheetnames:
                raise ValueError(
                    f"Sheet '{sheet_name}' tidak ditemukan di {file_path.name}. "
                    f"Sheet tersedia: {wb.sheetnames}"
                )
            sheets_to_read = [wb[sheet_name]]
        elif all_sheets:
            sheets_to_read = [
                wb[name]
                for name in wb.sheetnames
                if name.strip().lower() not in _IGNORED_AUXILIARY_SHEETS
            ]
        else:
            sheets_to_read = [wb.active]

        records: list[dict[str, str]] = []
        for ws in sheets_to_read:
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                continue
            headers = [clean_text(h) for h in header_row]
            sheet_count = 0
            for values in rows_iter:
                record = _normalize_row_dict(headers, list(values))
                if not _is_empty_row(record):
                    records.append(record)
                    sheet_count += 1
            logger.info(
                "Berhasil memuat %d baris dari Excel: %s (sheet='%s')",
                sheet_count,
                file_path,
                ws.title,
            )
        return records
    finally:
        wb.close()


def load_from_directory(
    dir_path: str | Path,
    all_sheets: bool = False,
) -> list[dict[str, str]]:
    """Muat seluruh file Excel (.xlsx) dan CSV (.csv) bulanan dari satu folder arsip."""
    folder = Path(dir_path)
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Folder arsip referensi tidak ditemukan: {folder}")

    files = sorted(
        p
        for p in folder.iterdir()
        if p.is_file()
        and p.suffix.lower() in {".xlsx", ".xlsm", ".csv"}
        and not p.name.startswith("~$")
        and "_backup_" not in p.stem.lower()
    )
    records: list[dict[str, str]] = []
    for f in files:
        if f.suffix.lower() == ".csv":
            records.extend(load_from_csv(f))
        else:
            records.extend(load_from_excel(f, all_sheets=all_sheets))
    logger.info("Total %d baris dimuat dari %d file dalam folder '%s'", len(records), len(files), folder)
    return records


# ---------------------------------------------------------------------------
# 2. CSV LOKAL (.csv)
# ---------------------------------------------------------------------------
def _parse_csv_text(text: str) -> list[dict[str, str]]:
    """Parse string CSV dengan deteksi otomatis delimiter (koma / titik koma / tab)."""
    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample.splitlines() else ""
        if first_line.count(";") > first_line.count(","):
            delimiter = ";"

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    headers = next(reader, None)
    if not headers:
        return []
    cleaned_headers = [clean_text(h) for h in headers]

    records: list[dict[str, str]] = []
    for values in reader:
        record = _normalize_row_dict(cleaned_headers, values)
        if not _is_empty_row(record):
            records.append(record)
    return records


def load_from_csv(path: str | Path) -> list[dict[str, str]]:
    """Muat data berita lama dari file CSV lokal (mendukung UTF-8, UTF-8-BOM, dan Latin-1)."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"File CSV referensi tidak ditemukan: {file_path}")

    raw_bytes = file_path.read_bytes()
    text: str | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise UnicodeDecodeError("utf-8", raw_bytes, 0, 1, f"Gagal membaca encoding CSV: {file_path}")

    records = _parse_csv_text(text)
    logger.info("Berhasil memuat %d baris dari CSV: %s", len(records), file_path)
    return records


# ---------------------------------------------------------------------------
# 3. GOOGLE SHEETS (Link Publik CSV Export ATAU Private via gspread)
# ---------------------------------------------------------------------------
def parse_google_sheet_url(url_or_id: str, gid: str | None = None) -> tuple[str, str]:
    """Ekstrak (spreadsheet_id, gid) dari URL Google Sheets atau ID mentah."""
    raw = url_or_id.strip()
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", raw)
    if m:
        spreadsheet_id = m.group(1)
        parsed = urlparse(raw)
        detected_gid = gid
        if not detected_gid:
            qs = parse_qs(parsed.query)
            if "gid" in qs and qs["gid"]:
                detected_gid = qs["gid"][0]
        if not detected_gid and parsed.fragment:
            frag_m = re.search(r"gid=(\d+)", parsed.fragment)
            if frag_m:
                detected_gid = frag_m.group(1)
        return spreadsheet_id, detected_gid or "0"

    # Jika pengguna langsung memberikan Spreadsheet ID tanpa URL penuh
    if re.fullmatch(r"[a-zA-Z0-9-_]{20,}", raw):
        return raw, gid or "0"

    raise ValueError(
        f"URL atau ID Google Sheets tidak valid: '{url_or_id}'. "
        "Contoh format: https://docs.google.com/spreadsheets/d/SPREADSHEET_ID/edit#gid=0"
    )


def load_from_google_sheets(
    url_or_id: str,
    sheet_name: str | None = None,
    gid: str | None = None,
    credentials_path: str | Path | None = None,
    timeout: int = 20,
) -> list[dict[str, str]]:
    """
    Muat data berita lama dari Google Sheets.
    - Jika `credentials_path` diberikan: memakai gspread (mendukung sheet privat).
    - Jika tidak diberikan: mengunduh ekspor CSV publik via URL Google Sheets (tanpa API key).
    """
    spreadsheet_id, resolved_gid = parse_google_sheet_url(url_or_id, gid=gid)

    if credentials_path:
        try:
            import gspread  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "Paket 'gspread' dan 'google-auth' belum terpasang. "
                "Pasang dengan: pip install gspread google-auth"
            ) from exc

        cred_file = Path(credentials_path)
        if not cred_file.exists():
            raise FileNotFoundError(f"File kredensial Google Service Account tidak ditemukan: {cred_file}")

        gc = gspread.service_account(filename=str(cred_file))
        sh = gc.open_by_key(spreadsheet_id)
        ws = sh.worksheet(sheet_name) if sheet_name else sh.sheet1
        all_values = ws.get_all_values()
        if not all_values:
            return []
        headers = [clean_text(h) for h in all_values[0]]
        records = [
            _normalize_row_dict(headers, row_vals)
            for row_vals in all_values[1:]
        ]
        records = [r for r in records if not _is_empty_row(r)]
        logger.info("Berhasil memuat %d baris dari Google Sheets (gspread): %s", len(records), sh.title)
        return records

    # Mode publik / anyone-with-link (tanpa dependensi eksternal!)
    export_url = (
        f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export"
        f"?format=csv&gid={resolved_gid}"
    )
    req = urllib.request.Request(export_url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = resp.headers.get("Content-Type", "").lower()
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        raise PermissionError(
            f"Gagal mengakses Google Sheets (HTTP {exc.code}). "
            "Pastikan izin berbagi Google Sheets disetel ke 'Siapa saja yang memiliki link dapat melihat', "
            "atau gunakan --gsheet-credentials <service_account.json> untuk sheet privat."
        ) from exc

    text = raw_bytes.decode("utf-8-sig", errors="replace")
    if "text/html" in content_type or text.lstrip().lower().startswith("<!doctype html"):
        raise PermissionError(
            "Google Sheets mengembalikan halaman login HTML (akses privat). "
            "Ubah akses menjadi 'Anyone with the link (Viewer)' atau gunakan --gsheet-credentials."
        )

    records = _parse_csv_text(text)
    logger.info(
        "Berhasil memuat %d baris dari Google Sheets publik (id=%s, gid=%s)",
        len(records),
        spreadsheet_id,
        resolved_gid,
    )
    return records


def sync_to_google_sheets(
    url_or_id: str,
    updated_existing_rows: list[dict[str, str]],
    new_false_rows: list[dict[str, str]],
    credentials_path: str | Path,
    sheet_name: str | None = None,
) -> None:
    """
    Sinkronisasi NON-DESTRUKTIF ke Google Sheets privat (via gspread):
    - Tidak pernah menghapus baris lama.
    - Memperbarui kolom status_upload, kategori, sub_kategori pada baris lama.
    - Menambahkan (append) baris baru FALSE di bagian bawah.
    """
    try:
        import gspread  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError(
            "Sinkronisasi tulis Google Sheets memerlukan 'gspread' dan 'google-auth'. "
            "Pasang dengan: pip install gspread google-auth"
        ) from exc

    spreadsheet_id, _ = parse_google_sheet_url(url_or_id)
    gc = gspread.service_account(filename=str(credentials_path))
    sh = gc.open_by_key(spreadsheet_id)
    ws = sh.worksheet(sheet_name) if sheet_name else sh.sheet1

    all_values = ws.get_all_values()
    if not all_values:
        ws.append_row(MINIMAL_OUTPUT_COLUMNS)
        all_values = [MINIMAL_OUTPUT_COLUMNS]

    headers = [canonicalize_column_name(h) for h in all_values[0]]
    # Pastikan kolom status_upload berada di kolom 6 atau sudah ada pada header
    for req_col in ("status_upload", "kategori", "sub_kategori"):
        if req_col not in headers:
            headers.append(req_col)
            ws.update_cell(1, len(headers), req_col)

    col_idx = {name: i + 1 for i, name in enumerate(headers)}
    # Indeks baris lama yang diperbarui berdasarkan link ter-normalisasi atau nomor urut
    by_url = {normalize_url(r.get("link", "")): r for r in updated_existing_rows if r.get("link")}

    batch_updates: list[dict[str, Any]] = []
    for row_num, sheet_row in enumerate(all_values[1:], start=2):
        link_pos = col_idx.get("link", 2) - 1
        link_val = sheet_row[link_pos] if link_pos < len(sheet_row) else ""
        matched = by_url.get(normalize_url(link_val))
        if not matched and (row_num - 2) < len(updated_existing_rows):
            matched = updated_existing_rows[row_num - 2]
        if matched:
            for field_name in ("status_upload", "kategori", "sub_kategori"):
                c = col_idx[field_name]
                val = validate_status_upload(matched[field_name]) if field_name == "status_upload" else matched.get(field_name, "")
                batch_updates.append({"range": gspread.utils.rowcol_to_a1(row_num, c), "values": [[val]]})

    if batch_updates:
        ws.batch_update(batch_updates)

    if new_false_rows:
        rows_to_append = [
            [
                validate_status_upload(r.get(h, "FALSE")) if h == "status_upload" else r.get(h, "")
                for h in headers
            ]
            for r in new_false_rows
        ]
        ws.append_rows(rows_to_append, value_input_option="USER_ENTERED")
    logger.info(
        "Sinkronisasi non-destruktif Google Sheets selesai: %d sel diperbarui, %d baris baru ditambahkan.",
        len(batch_updates),
        len(new_false_rows),
    )


# ---------------------------------------------------------------------------
# 4. DATABASE (SQLite bawaan + MySQL/PostgreSQL via SQLAlchemy)
# ---------------------------------------------------------------------------
def _extract_sqlite_path(db_url: str) -> Path:
    if db_url.lower().startswith("sqlite:///"):
        return Path(db_url[len("sqlite:///") :])
    return Path(db_url)


def _is_sqlite_url(db_url: str) -> bool:
    lower = db_url.strip().lower()
    return lower.startswith("sqlite://") or lower.endswith((".db", ".sqlite", ".sqlite3"))


def load_from_database(db_url: str, table_name: str = "berita_madiun") -> list[dict[str, str]]:
    """Muat data berita lama dari database SQLite (bawaan) atau MySQL/PostgreSQL (SQLAlchemy)."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table_name):
        raise ValueError(f"Nama tabel SQL tidak valid: '{table_name}'")

    if _is_sqlite_url(db_url):
        db_path = _extract_sqlite_path(db_url)
        if not db_path.exists():
            raise FileNotFoundError(f"File database SQLite tidak ditemukan: {db_path}")
        conn = sqlite3.connect(str(db_path))
        try:
            cur = conn.cursor()
            cur.execute(f'SELECT * FROM "{table_name}"')
            headers = [desc[0] for desc in cur.description or []]
            records = [
                _normalize_row_dict(headers, list(row_vals))
                for row_vals in cur.fetchall()
            ]
            records = [r for r in records if not _is_empty_row(r)]
            logger.info("Berhasil memuat %d baris dari SQLite (%s.%s)", len(records), db_path.name, table_name)
            return records
        finally:
            conn.close()

    # MySQL / PostgreSQL via SQLAlchemy
    try:
        from sqlalchemy import create_engine, text  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError(
            "Koneksi MySQL/PostgreSQL memerlukan paket 'sqlalchemy' (serta driver pymysql / psycopg2-binary). "
            "Pasang dengan: pip install sqlalchemy pymysql psycopg2-binary"
        ) from exc

    engine = create_engine(db_url)
    with engine.connect() as conn:
        result = conn.execute(text(f"SELECT * FROM {table_name}"))
        headers = list(result.keys())
        records = [
            _normalize_row_dict(headers, list(row_vals))
            for row_vals in result.fetchall()
        ]
        records = [r for r in records if not _is_empty_row(r)]
    logger.info("Berhasil memuat %d baris dari database SQL (tabel='%s')", len(records), table_name)
    return records


def sync_to_sqlite(
    db_url: str,
    updated_existing_rows: list[dict[str, str]],
    new_false_rows: list[dict[str, str]],
    table_name: str = "berita_madiun",
) -> None:
    """
    Sinkronisasi NON-DESTRUKTIF ke database SQLite:
    - Tidak pernah menjalankan DELETE/DROP pada data lama.
    - Hanya UPDATE kolom status_upload, kategori, sub_kategori pada baris lama
      dan INSERT baris baru FALSE.
    """
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table_name):
        raise ValueError(f"Nama tabel SQL tidak valid: '{table_name}'")

    db_path = _extract_sqlite_path(db_url)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cols_def = ", ".join(f'"{c}" TEXT' for c in MINIMAL_OUTPUT_COLUMNS)
        cur.execute(f'CREATE TABLE IF NOT EXISTS "{table_name}" ({cols_def})')

        cur.execute(f'PRAGMA table_info("{table_name}")')
        existing_cols = {row[1] for row in cur.fetchall()}
        for col in MINIMAL_OUTPUT_COLUMNS:
            if col not in existing_cols:
                cur.execute(f'ALTER TABLE "{table_name}" ADD COLUMN "{col}" TEXT')

        # Update baris lama berdasarkan link (atau judul) secara non-destruktif
        for row in updated_existing_rows:
            status = validate_status_upload(row["status_upload"])
            if row.get("link"):
                cur.execute(
                    f'UPDATE "{table_name}" SET status_upload = ?, kategori = ?, sub_kategori = ? WHERE link = ?',
                    (status, row.get("kategori", ""), row.get("sub_kategori", ""), row["link"]),
                )
            elif row.get("judul"):
                cur.execute(
                    f'UPDATE "{table_name}" SET status_upload = ?, kategori = ?, sub_kategori = ? WHERE judul = ?',
                    (status, row.get("kategori", ""), row.get("sub_kategori", ""), row["judul"]),
                )

        # Insert baris baru FALSE
        placeholders = ", ".join("?" for _ in MINIMAL_OUTPUT_COLUMNS)
        col_names_sql = ", ".join(f'"{c}"' for c in MINIMAL_OUTPUT_COLUMNS)
        for row in new_false_rows:
            values = [
                validate_status_upload(row["status_upload"]) if c == "status_upload" else row.get(c, "")
                for c in MINIMAL_OUTPUT_COLUMNS
            ]
            cur.execute(f'INSERT INTO "{table_name}" ({col_names_sql}) VALUES ({placeholders})', values)

        conn.commit()
        logger.info(
            "Sinkronisasi non-destruktif SQLite selesai (%s.%s): %d diperbarui, %d ditambahkan.",
            db_path.name,
            table_name,
            len(updated_existing_rows),
            len(new_false_rows),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# UNIFIED LOADER & BACKUP HELPER
# ---------------------------------------------------------------------------
def _load_single_reference_source(
    source: str,
    source_type: str | None = None,
    sheet_name: str | None = None,
    all_sheets: bool = False,
    gid: str | None = None,
    gsheet_credentials: str | Path | None = None,
    db_table: str = "berita_madiun",
) -> list[dict[str, str]]:
    resolved_type = (source_type or detect_source_type(source)).strip().lower()
    if resolved_type == "excel":
        return load_from_excel(source, sheet_name=sheet_name, all_sheets=all_sheets)
    if resolved_type == "csv":
        return load_from_csv(source)
    if resolved_type == "directory":
        return load_from_directory(source, all_sheets=all_sheets)
    if resolved_type == "gsheet":
        return load_from_google_sheets(
            url_or_id=source,
            sheet_name=sheet_name,
            gid=gid,
            credentials_path=gsheet_credentials,
        )
    if resolved_type == "database":
        return load_from_database(db_url=source, table_name=db_table)
    raise ValueError(f"Tipe sumber referensi tidak dikenal: '{resolved_type}'")


def load_reference_data(
    source: str,
    source_type: str | None = None,
    sheet_name: str | None = None,
    all_sheets: bool = False,
    gid: str | None = None,
    gsheet_credentials: str | Path | None = None,
    db_table: str = "berita_madiun",
) -> list[dict[str, str]]:
    """
    Muat data referensi berkelanjutan (mulai September 2024 hingga 2026+) dari:
    - File Excel (.xlsx) satu sheet atau semua sheet bulanan (`all_sheets=True`)
    - File CSV (.csv)
    - Satu folder berisi banyak file bulanan (`.xlsx` / `.csv`)
    - Banyak sumber sekaligus dipisahkan tanda koma (`,`)
    - Google Sheets (publik maupun privat via Service Account)
    - Database (SQLite / MySQL / PostgreSQL)
    """
    # Jika source adalah multi-sumber dipisahkan koma (dan bukan path lokal tunggal yang valid)
    if "," in source and not Path(source.strip()).exists():
        parts = [p.strip() for p in source.split(",") if p.strip()]
        combined: list[dict[str, str]] = []
        for part in parts:
            combined.extend(
                _load_single_reference_source(
                    source=part,
                    source_type=source_type,
                    sheet_name=sheet_name,
                    all_sheets=all_sheets,
                    gid=gid,
                    gsheet_credentials=gsheet_credentials,
                    db_table=db_table,
                )
            )
        return combined

    return _load_single_reference_source(
        source=source.strip(),
        source_type=source_type,
        sheet_name=sheet_name,
        all_sheets=all_sheets,
        gid=gid,
        gsheet_credentials=gsheet_credentials,
        db_table=db_table,
    )


def create_safe_backup(file_path: str | Path) -> Path:
    """Buat salinan cadangan (backup) berstempel waktu sebelum pembaruan file lokal."""
    src = Path(file_path)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = src.with_name(f"{src.stem}_backup_{stamp}{src.suffix}")
    shutil.copy2(src, backup)
    logger.info("Backup aman dibuat sebelum sinkronisasi: %s", backup)
    return backup
