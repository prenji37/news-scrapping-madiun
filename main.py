"""Entry point CLI Web Scraper Berita Madiun — Operasional Berkelanjutan (2024 s.d. 2026+)."""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

from config import DATA_DIR, DEFAULT_MADIUN_QUERIES, MATCHABLE_FIELDS, OUTPUT_DIR
from core.connectors import (
    create_safe_backup,
    detect_source_type,
    load_reference_data,
    sync_to_google_sheets,
    sync_to_sqlite,
)
from core.exporter import export_csv, export_excel
from core.matcher import ReconcileResult, reconcile_articles
from core.reporter import format_report_text, save_reports
from data.sample_generator import generate_sample_files
from scraper.google_news import scrape_google_news, scrape_google_news_monthly
from web.wsgi import create_wsgi_app

# Entrypoint WSGI top-level untuk deployment Vercel (memenuhi syarat export "app" / "application")
app = create_wsgi_app()
application = app


def _configure_logging(log_file: Path | None = None, verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )


def _sync_back_to_source(
    result: ReconcileResult,
    ref_source: str,
    ref_type: str,
    sheet_name: str | None,
    gsheet_credentials: str | None,
    db_table: str,
    include_extra_columns: bool,
) -> None:
    """Sinkronisasi non-destruktif ke sumber data lama (tidak pernah menghapus baris lama)."""
    if "," in ref_source and not Path(ref_source).exists():
        logging.getLogger(__name__).warning(
            "Sinkronisasi --sync-source hanya berlaku untuk sumber tunggal; "
            "gunakan file CSV/Excel di folder output sebagai master gabungan."
        )
        return
    if ref_type == "directory":
        logging.getLogger(__name__).warning(
            "Sumber --ref berupa folder arsip bulanan; file lama di dalam folder tidak diubah. "
            "Hasil gabungan tersimpan aman di folder output."
        )
        return
    if ref_type == "excel":
        create_safe_backup(ref_source)
        export_excel(result, ref_source, include_extra_columns=include_extra_columns)
    elif ref_type == "csv":
        create_safe_backup(ref_source)
        export_csv(result, ref_source, include_extra_columns=include_extra_columns)
    elif ref_type == "database":
        if ref_source.lower().startswith("sqlite://") or ref_source.lower().endswith(
            (".db", ".sqlite", ".sqlite3")
        ):
            sync_to_sqlite(
                db_url=ref_source,
                updated_existing_rows=result.updated_existing_rows,
                new_false_rows=result.new_false_rows,
                table_name=db_table,
            )
        else:
            logging.getLogger(__name__).warning(
                "Sinkronisasi otomatis --sync-source untuk database non-SQLite dilewati; "
                "gunakan file hasil CSV/Excel di folder output untuk import/update yang terkontrol."
            )
    elif ref_type == "gsheet":
        if not gsheet_credentials:
            raise ValueError(
                "Opsi --sync-source untuk Google Sheets memerlukan --gsheet-credentials <service_account.json>."
            )
        sync_to_google_sheets(
            url_or_id=ref_source,
            updated_existing_rows=result.updated_existing_rows,
            new_false_rows=result.new_false_rows,
            credentials_path=gsheet_credentials,
            sheet_name=sheet_name,
        )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Web Scraper Berita Madiun berkelanjutan (2024 s.d. 2026+) berbasis Google News RSS "
            "dengan pencocokan status_upload (TRUE/FALSE di Kolom 6) dan klasifikasi 17 Lapangan Usaha."
        )
    )
    parser.add_argument(
        "--ref",
        default=None,
        help=(
            "Path/URL data referensi yang sudah diupload (mis. arsip mulai September 2024 s.d. 2026): "
            "file .xlsx, .csv, folder berisi file bulanan, multi-sumber dipisahkan koma, "
            "URL/ID Google Sheets, atau URL database (sqlite:///... / mysql / postgresql). "
            "Jika dikosongkan, otomatis memakai data/contoh_data_upload_2024_2026.xlsx."
        ),
    )
    parser.add_argument(
        "--ref-type",
        choices=["excel", "csv", "gsheet", "database", "directory"],
        default=None,
        help="Tipe sumber data pembanding (opsional, dideteksi otomatis jika tidak diisi).",
    )
    parser.add_argument(
        "--sheet-name",
        default=None,
        help="Nama tab/sheet spesifik untuk sumber Excel atau Google Sheets.",
    )
    parser.add_argument(
        "--all-sheets",
        action="store_true",
        help="Baca seluruh sheet bulanan pada file Excel referensi (melewati sheet laporan/log internal).",
    )
    parser.add_argument(
        "--gid",
        default=None,
        help="GID tab untuk Google Sheets publik (default dibaca dari URL atau '0').",
    )
    parser.add_argument(
        "--gsheet-credentials",
        default=None,
        help="Path file JSON Google Service Account (untuk Google Sheets privat atau --sync-source).",
    )
    parser.add_argument(
        "--db-table",
        default="berita_madiun",
        help="Nama tabel database referensi (default: berita_madiun).",
    )
    parser.add_argument(
        "--ref-all-uploaded",
        action="store_true",
        help=(
            "Anggap seluruh baris pada --ref sudah diupload (TRUE). "
            "Tanpa flag ini, baris yang secara eksplisit bertanda FALSE pada master berkelanjutan tetap FALSE."
        ),
    )
    parser.add_argument(
        "--no-ref",
        action="store_true",
        help="Jalankan tanpa data referensi lama (semua hasil scraping ditandai FALSE).",
    )
    parser.add_argument(
        "--queries",
        default=",".join(DEFAULT_MADIUN_QUERIES),
        help=(
            "Daftar kata kunci pencarian Google News RSS dipisahkan koma "
            f"(default: '{','.join(DEFAULT_MADIUN_QUERIES)}')."
        ),
    )
    parser.add_argument(
        "--start-month",
        default=None,
        help=(
            "Aktifkan scraping BERKELANJUTAN bulan demi bulan mulai bulan ini (format YYYY-MM, "
            "mis. 2024-09). Cocok untuk menarik data historis hingga 2026 secara berkesinambungan."
        ),
    )
    parser.add_argument(
        "--end-month",
        default=None,
        help=(
            "Bulan akhir untuk mode --start-month (format YYYY-MM, mis. 2026-12). "
            "Jika dikosongkan, otomatis berjalan hingga bulan berjalan saat ini."
        ),
    )
    parser.add_argument(
        "--date-from",
        default=None,
        help="Filter tanggal mulai publikasi untuk mode tunggal (format YYYY-MM-DD).",
    )
    parser.add_argument(
        "--date-to",
        default=None,
        help="Filter tanggal akhir publikasi eksklusif untuk mode tunggal (format YYYY-MM-DD).",
    )
    parser.add_argument(
        "--max-per-query",
        type=int,
        default=50,
        help="Jumlah maksimal berita per kata kunci (atau per bulan pada mode --start-month; default: 50).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.8,
        help="Jeda antar permintaan RSS dalam detik agar stabil dan ramah server (default: 0.8).",
    )
    parser.add_argument(
        "--scraped-input",
        default=None,
        help=(
            "Opsional: gunakan file CSV/Excel hasil scraping yang sudah ada "
            "(tanpa scraping ulang Google News RSS)."
        ),
    )
    parser.add_argument(
        "--fetch-content",
        action="store_true",
        help="Coba ambil meta description dan isi berita (<p>) untuk URL langsung non-redirect.",
    )
    parser.add_argument(
        "--match-fields",
        default=",".join(MATCHABLE_FIELDS),
        help=(
            "Kolom pencocokan dipisahkan koma dari: "
            "link,judul,tanggal_publikasi,sumber,kategori,sub_kategori "
            "(default: semua 6 kolom aktif)."
        ),
    )
    parser.add_argument(
        "--output-dir",
        default=str(OUTPUT_DIR),
        help="Direktori penyimpanan file hasil CSV, Excel, dan laporan (default: output).",
    )
    parser.add_argument(
        "--output-prefix",
        default=None,
        help="Awalan nama file output (default: berita_madiun_<YYYYMMDD_HHMMSS>).",
    )
    parser.add_argument(
        "--minimal-columns-only",
        action="store_true",
        help="Hanya tulis 9 kolom minimal tanpa kolom ekstra dari file referensi/scraping.",
    )
    parser.add_argument(
        "--sync-source",
        action="store_true",
        help=(
            "Sinkronkan kembali pembaruan status_upload, kategori, sub_kategori, dan data baru "
            "ke sumber referensi secara NON-DESTRUKTIF (dengan backup otomatis untuk file lokal)."
        ),
    )
    parser.add_argument(
        "--generate-sample",
        action="store_true",
        help="Buat/perbarui contoh data berkelanjutan 2024-2026 (Excel, CSV, SQLite) di folder data/ lalu keluar.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Tampilkan log debug lebih rinci.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Pastikan output konsol Windows mendukung karakter UTF-8 dengan baik
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.generate_sample:
        x, c, d = generate_sample_files(DATA_DIR)
        print("Contoh data pembanding berkelanjutan 2024-2026 berhasil dibuat:")
        print(f"  - Excel  : {x}")
        print(f"  - CSV    : {c}")
        print(f"  - SQLite : {d}")
        return 0

    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = args.output_prefix or f"berita_madiun_{timestamp}"
    out_dir = Path(args.output_dir)
    log_path = out_dir / f"{prefix}_proses.log"
    _configure_logging(log_file=log_path, verbose=args.verbose)
    logger = logging.getLogger("main")

    # 1. Muat data referensi berkelanjutan (mis. arsip 2024 s.d. 2026)
    existing_rows: list[dict[str, str]] = []
    ref_source_used = ""
    resolved_ref_type = ""

    if not args.no_ref:
        ref_candidate = args.ref
        if ref_candidate is None:
            default_sample = DATA_DIR / "contoh_data_upload_2024_2026.xlsx"
            if not default_sample.exists():
                generate_sample_files(DATA_DIR)
            ref_candidate = str(default_sample)
            logger.info("Tidak ada --ref diberikan; menggunakan contoh berkelanjutan default: %s", ref_candidate)

        ref_source_used = ref_candidate
        if "," in ref_candidate and not Path(ref_candidate).exists():
            resolved_ref_type = args.ref_type or "multi"
        else:
            resolved_ref_type = (args.ref_type or detect_source_type(ref_candidate)).lower()

        existing_rows = load_reference_data(
            source=ref_candidate,
            source_type=args.ref_type,
            sheet_name=args.sheet_name,
            all_sheets=args.all_sheets,
            gid=args.gid,
            gsheet_credentials=args.gsheet_credentials,
            db_table=args.db_table,
        )
    else:
        logger.info("Mode --no-ref aktif: berjalan tanpa data pembanding lama.")

    # 2. Ambil data hasil scraping (file lokal / mode bulanan berkelanjutan 2024-2026+ / berita terbaru)
    if args.scraped_input:
        logger.info("Membaca data hasil scraping dari file lokal: %s", args.scraped_input)
        scraped_rows = load_reference_data(source=args.scraped_input)
    else:
        query_list = [q.strip() for q in args.queries.split(",") if q.strip()]
        if args.start_month:
            scraped_rows = scrape_google_news_monthly(
                queries=query_list,
                start_month=args.start_month,
                end_month=args.end_month,
                max_per_query=args.max_per_query,
                delay_seconds=args.delay,
                fetch_content=args.fetch_content,
            )
        else:
            scraped_rows = scrape_google_news(
                queries=query_list,
                date_from=args.date_from,
                date_to=args.date_to,
                max_per_query=args.max_per_query,
                delay_seconds=args.delay,
                fetch_content=args.fetch_content,
            )

    # 3. Pencocokan, penandaan status_upload (Kolom 6: TRUE/FALSE), dan pembaruan 17 kategori
    match_fields = [f.strip() for f in args.match_fields.split(",") if f.strip()]
    result = reconcile_articles(
        scraped_rows=scraped_rows,
        existing_rows=existing_rows,
        match_fields=match_fields,
        preserve_old_data=True,  # Ketentuan #9: jangan menghapus data lama
        repair_unmatched_old_categories=True,  # Ketentuan #7 & #8: perbaiki kategori data lama
        assume_reference_uploaded=args.ref_all_uploaded,
    )

    # 4. Ekspor hasil akhir ke CSV dan Excel (Ketentuan #10)
    include_extra = not args.minimal_columns_only
    csv_path = export_csv(
        result=result,
        output_path=out_dir / f"{prefix}.csv",
        include_extra_columns=include_extra,
    )
    excel_path = export_excel(
        result=result,
        output_path=out_dir / f"{prefix}.xlsx",
        include_extra_columns=include_extra,
    )

    # 5. Opsional: sinkronisasi non-destruktif kembali ke sumber referensi
    if args.sync_source and ref_source_used:
        _sync_back_to_source(
            result=result,
            ref_source=ref_source_used,
            ref_type=resolved_ref_type,
            sheet_name=args.sheet_name,
            gsheet_credentials=args.gsheet_credentials,
            db_table=args.db_table,
            include_extra_columns=include_extra,
        )

    # 6. Simpan dan tampilkan laporan jumlah data (Ketentuan #11)
    save_reports(
        result=result,
        output_dir=out_dir,
        prefix=prefix,
        csv_path=csv_path,
        excel_path=excel_path,
        ref_source=ref_source_used,
    )
    report_str = format_report_text(
        result=result,
        csv_path=csv_path,
        excel_path=excel_path,
        ref_source=ref_source_used,
    )
    print("\n" + report_str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
