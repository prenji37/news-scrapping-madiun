"""Layanan backend & manajemen job async untuk antarmuka web Web Scraper Berita Madiun."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from config import (
    CATEGORY_SUBCATEGORIES,
    DATA_DIR,
    DEFAULT_MADIUN_QUERIES,
    MATCHABLE_FIELDS,
    MINIMAL_OUTPUT_COLUMNS,
    OFFICIAL_CATEGORIES,
    OFFICIAL_CATEGORIES_SET,
    OUTPUT_DIR,
)
from core.classifier import (
    classify_article,
    is_valid_subcategory,
    validate_and_repair_category,
)
from core.connectors import (
    create_safe_backup,
    detect_source_type,
    load_from_csv,
    load_reference_data,
    sync_to_google_sheets,
    sync_to_sqlite,
)
from core.exporter import export_csv, export_excel
from core.matcher import (
    CategoryUpdateEntry,
    MatchDetail,
    ReconcileResult,
    ReconcileStats,
    reconcile_articles,
)
from core.normalizer import clean_text, parse_date_obj, validate_status_upload
from core.reporter import save_reports
from data.sample_generator import generate_sample_files
from scraper.google_news import scrape_google_news, scrape_google_news_monthly

logger = logging.getLogger(__name__)

_SAFE_PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ALLOWED_UPLOAD_EXTS = {".xlsx", ".xlsm", ".csv", ".db", ".sqlite", ".sqlite3", ".json"}


def _sanitize_filename(filename: str) -> str:
    base = Path(filename).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned or "upload.xlsx"


def _compute_stats_from_rows(
    rows: list[dict[str, str]],
    base_stats: ReconcileStats | None,
    category_updates_count: int,
) -> ReconcileStats:
    dist_cat: dict[str, int] = {}
    dist_month_raw: dict[str, dict[str, int]] = {}
    true_cnt = 0
    false_cnt = 0

    for row in rows:
        st = validate_status_upload(row.get("status_upload", "FALSE"))
        row["status_upload"] = st
        if st == "TRUE":
            true_cnt += 1
        else:
            false_cnt += 1
        cat = clean_text(row.get("kategori", ""))
        if cat:
            dist_cat[cat] = dist_cat.get(cat, 0) + 1
        d_obj = parse_date_obj(row.get("tanggal_publikasi", ""))
        ym = d_obj.strftime("%Y-%m") if d_obj is not None else "Tanpa Tanggal"
        bucket = dist_month_raw.setdefault(ym, {"total": 0, "TRUE": 0, "FALSE": 0})
        bucket["total"] += 1
        bucket[st] += 1

    dist_month = dict(sorted(dist_month_raw.items()))
    return ReconcileStats(
        total_data_ditemukan=base_stats.total_data_ditemukan if base_stats else len(rows),
        total_scraping_mentah=base_stats.total_scraping_mentah if base_stats else len(rows),
        jumlah_data_lama_awal=base_stats.jumlah_data_lama_awal if base_stats else true_cnt,
        jumlah_cocok_scraping_true=base_stats.jumlah_cocok_scraping_true if base_stats else 0,
        jumlah_lama_dipertahankan_true=max(
            0, true_cnt - (base_stats.jumlah_cocok_scraping_true if base_stats else 0)
        ),
        jumlah_data_true=true_cnt,
        jumlah_data_false=false_cnt,
        jumlah_kategori_diperbarui=category_updates_count,
        total_baris_output=len(rows),
        distribusi_kategori=dist_cat,
        distribusi_per_bulan=dist_month,
    )


def _is_serverless_env() -> bool:
    """Deteksi apakah aplikasi berjalan di lingkungan serverless (Vercel / AWS Lambda)."""
    return bool(
        os.environ.get("VERCEL")
        or os.environ.get("VERCEL_ENV")
        or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    )


def _seed_runtime_dir(src_dir: Path, dst_dir: Path) -> None:
    """Salin berkas awal dari bundle read-only ke direktori runtime tulis (/tmp) bila belum ada."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    if not src_dir.exists() or not src_dir.is_dir():
        return
    for item in src_dir.iterdir():
        if not item.is_file():
            continue
        if item.name.startswith("~$") or "_backup_" in item.stem.lower():
            continue
        if item.suffix.lower() not in {".xlsx", ".xlsm", ".csv", ".db", ".sqlite", ".sqlite3", ".json", ".txt"}:
            continue
        target = dst_dir / item.name
        if not target.exists():
            try:
                shutil.copy2(item, target)
            except OSError as exc:
                logger.debug("Lewati penyalinan seed %s: %s", item.name, exc)


class ScraperWebService:
    """Mengelola state dataset aktif, job scraping, upload file, dan ekspor (lokal maupun Vercel)."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        output_dir: str | Path | None = None,
        auto_load_latest: bool = True,
        sync_jobs: bool | None = None,
    ) -> None:
        serverless = _is_serverless_env()
        self.sync_jobs = serverless if sync_jobs is None else sync_jobs

        if data_dir is None and output_dir is None and serverless:
            runtime_root = Path(tempfile.gettempdir()) / "berita_madiun_runtime"
            self.data_dir = runtime_root / "data"
            self.output_dir = runtime_root / "output"
            _seed_runtime_dir(DATA_DIR, self.data_dir)
            _seed_runtime_dir(OUTPUT_DIR, self.output_dir)
        else:
            self.data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
            self.output_dir = Path(output_dir) if output_dir is not None else OUTPUT_DIR

        self.uploads_dir = self.data_dir / "uploads"
        self.jobs_dir = self.output_dir / "_jobs"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self.active_prefix: str = ""
        self.active_ref_source: str = ""
        self.active_result: ReconcileResult | None = None
        self.active_csv_path: Path | None = None
        self.active_excel_path: Path | None = None
        self.active_report_txt_path: Path | None = None
        self.active_report_json_path: Path | None = None
        self.jobs: dict[str, dict[str, Any]] = {}

        # Pastikan file contoh berkelanjutan 2024-2026 selalu tersedia
        default_sample = self.data_dir / "contoh_data_upload_2024_2026.xlsx"
        if not default_sample.exists():
            generate_sample_files(self.data_dir)

        if auto_load_latest:
            self._auto_load_latest_run()

    def _auto_load_latest_run(self) -> None:
        runs = self.list_saved_runs()
        if runs:
            try:
                self.load_saved_run(runs[0]["prefix"])
                logger.info("Dashboard memuat hasil terakhir otomatis: %s", runs[0]["prefix"])
            except Exception as exc:
                logger.warning("Gagal memuat hasil terakhir otomatis: %s", exc)

    def list_available_references(self) -> list[dict[str, Any]]:
        """Daftar file referensi lokal yang tersedia di data/ dan data/uploads/."""
        items: list[dict[str, Any]] = []
        search_dirs = [
            (self.data_dir, "data"),
            (self.uploads_dir, "data/uploads"),
        ]
        for folder, label_prefix in search_dirs:
            if not folder.exists():
                continue
            for p in sorted(folder.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if not p.is_file():
                    continue
                if p.suffix.lower() not in {".xlsx", ".xlsm", ".csv", ".db", ".sqlite", ".sqlite3"}:
                    continue
                if p.name.startswith("~$") or "_backup_" in p.stem.lower():
                    continue
                rel = f"{label_prefix}/{p.name}"
                items.append(
                    {
                        "name": p.name,
                        "path": rel,
                        "abs_path": str(p.resolve()),
                        "type": detect_source_type(str(p)),
                        "size_kb": round(p.stat().st_size / 1024, 1),
                        "modified": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                    }
                )
        return items

    def list_saved_runs(self) -> list[dict[str, Any]]:
        """Daftar riwayat hasil scraping yang tersimpan pada folder output/."""
        runs: list[dict[str, Any]] = []
        if not self.output_dir.exists():
            return runs

        csv_files = sorted(
            self.output_dir.glob("*.csv"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for csv_p in csv_files:
            prefix = csv_p.stem
            xlsx_p = self.output_dir / f"{prefix}.xlsx"
            json_p = self.output_dir / f"{prefix}_laporan.json"
            summary: dict[str, Any] = {}
            generated_at = dt.datetime.fromtimestamp(csv_p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            ref_src = ""
            if json_p.exists():
                try:
                    meta = json.loads(json_p.read_text(encoding="utf-8"))
                    summary = meta.get("ringkasan", {})
                    generated_at = meta.get("generated_at", generated_at)
                    ref_src = meta.get("reference_source", "")
                except Exception:
                    pass
            runs.append(
                {
                    "prefix": prefix,
                    "generated_at": generated_at,
                    "reference_source": ref_src,
                    "has_csv": csv_p.exists(),
                    "has_excel": xlsx_p.exists(),
                    "has_report": json_p.exists(),
                    "ringkasan": summary,
                    "is_active": prefix == self.active_prefix,
                }
            )
        return runs

    def load_saved_run(self, prefix: str) -> dict[str, Any]:
        """Muat salah satu hasil scraping dari folder output/ ke dashboard aktif."""
        if not _SAFE_PREFIX_RE.fullmatch(prefix):
            raise ValueError(f"Nama prefix output tidak valid: '{prefix}'")
        csv_p = self.output_dir / f"{prefix}.csv"
        if not csv_p.exists():
            raise FileNotFoundError(f"File output CSV tidak ditemukan untuk prefix '{prefix}'.")

        rows = load_from_csv(csv_p)
        minimal_set = set(MINIMAL_OUTPUT_COLUMNS)
        extra_cols: list[str] = []
        for r in rows:
            for col in MINIMAL_OUTPUT_COLUMNS:
                r.setdefault(col, "")
            r["status_upload"] = validate_status_upload(r.get("status_upload", "FALSE"))
            for col in r.keys():
                if col not in minimal_set and col not in extra_cols:
                    extra_cols.append(col)

        json_p = self.output_dir / f"{prefix}_laporan.json"
        txt_p = self.output_dir / f"{prefix}_laporan.txt"
        xlsx_p = self.output_dir / f"{prefix}.xlsx"

        cat_updates: list[CategoryUpdateEntry] = []
        match_details: list[MatchDetail] = []
        base_stats: ReconcileStats | None = None
        ref_source = ""

        if json_p.exists():
            try:
                meta = json.loads(json_p.read_text(encoding="utf-8"))
                ref_source = meta.get("reference_source", "")
                for item in meta.get("perubahan_kategori", []):
                    cat_updates.append(
                        CategoryUpdateEntry(
                            judul=item.get("judul", ""),
                            link=item.get("link", ""),
                            kategori_lama=item.get("kategori_lama", ""),
                            sub_kategori_lama=item.get("sub_kategori_lama", ""),
                            kategori_baru=item.get("kategori_baru", ""),
                            sub_kategori_baru=item.get("sub_kategori_baru", ""),
                            alasan=item.get("alasan", ""),
                            ditemukan_saat_scraping=bool(item.get("ditemukan_saat_scraping", False)),
                        )
                    )
                for item in meta.get("detail_pencocokan", []):
                    match_details.append(
                        MatchDetail(
                            judul_scraping=item.get("judul_scraping", ""),
                            link_scraping=item.get("link_scraping", ""),
                            judul_lama=item.get("judul_lama", ""),
                            link_lama=item.get("link_lama", ""),
                            metode_cocok=item.get("metode_cocok", ""),
                            skor_judul=float(item.get("skor_judul", 0.0)),
                        )
                    )
                sd = meta.get("statistik_detail")
                if isinstance(sd, dict):
                    base_stats = ReconcileStats(
                        total_data_ditemukan=int(sd.get("total_data_ditemukan", len(rows))),
                        total_scraping_mentah=int(sd.get("total_scraping_mentah", len(rows))),
                        jumlah_data_lama_awal=int(sd.get("jumlah_data_lama_awal", 0)),
                        jumlah_cocok_scraping_true=int(sd.get("jumlah_cocok_scraping_true", 0)),
                        jumlah_lama_dipertahankan_true=int(sd.get("jumlah_lama_dipertahankan_true", 0)),
                        jumlah_data_true=int(sd.get("jumlah_data_true", 0)),
                        jumlah_data_false=int(sd.get("jumlah_data_false", 0)),
                        jumlah_kategori_diperbarui=int(sd.get("jumlah_kategori_diperbarui", len(cat_updates))),
                        total_baris_output=len(rows),
                    )
            except Exception as exc:
                logger.warning("Gagal membaca metadata laporan %s: %s", json_p, exc)

        stats = _compute_stats_from_rows(rows, base_stats, len(cat_updates))
        result = ReconcileResult(
            rows=rows,
            updated_existing_rows=[r for r in rows if r["status_upload"] == "TRUE"],
            new_false_rows=[r for r in rows if r["status_upload"] == "FALSE"],
            category_updates=cat_updates,
            match_details=match_details,
            stats=stats,
            extra_columns=extra_cols,
        )

        with self._lock:
            self.active_prefix = prefix
            self.active_ref_source = ref_source
            self.active_result = result
            self.active_csv_path = csv_p
            self.active_excel_path = xlsx_p if xlsx_p.exists() else None
            self.active_report_txt_path = txt_p if txt_p.exists() else None
            self.active_report_json_path = json_p if json_p.exists() else None

        return self.get_bootstrap_payload()

    def get_bootstrap_payload(self) -> dict[str, Any]:
        """Kirim seluruh data inisialisasi dashboard web."""
        with self._lock:
            stats_dict = asdict(self.active_result.stats) if self.active_result else None
            return {
                "today": dt.date.today().isoformat(),
                "current_month": dt.date.today().strftime("%Y-%m"),
                "minimal_columns": MINIMAL_OUTPUT_COLUMNS,
                "official_categories": OFFICIAL_CATEGORIES,
                "category_subcategories": CATEGORY_SUBCATEGORIES,
                "matchable_fields": list(MATCHABLE_FIELDS),
                "default_queries": DEFAULT_MADIUN_QUERIES,
                "active_run": {
                    "prefix": self.active_prefix,
                    "reference_source": self.active_ref_source,
                    "has_csv": bool(self.active_csv_path and self.active_csv_path.exists()),
                    "has_excel": bool(self.active_excel_path and self.active_excel_path.exists()),
                    "has_report": bool(self.active_report_txt_path and self.active_report_txt_path.exists()),
                    "stats": stats_dict,
                },
                "available_references": self.list_available_references(),
                "saved_runs": self.list_saved_runs(),
            }

    def query_rows(
        self,
        q: str = "",
        status: str = "ALL",
        kategori: str = "",
        month: str = "",
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        """Filter, cari, dan paginasi baris berita pada dataset aktif."""
        with self._lock:
            if not self.active_result:
                return {
                    "total_filtered": 0,
                    "page": 1,
                    "page_size": page_size,
                    "total_pages": 1,
                    "items": [],
                }

            q_low = clean_text(q).lower()
            status_up = clean_text(status).upper()
            kat_clean = clean_text(kategori)
            month_clean = clean_text(month)
            page = max(1, int(page))
            page_size = max(1, min(200, int(page_size)))

            matched_items: list[dict[str, Any]] = []
            for idx, row in enumerate(self.active_result.rows):
                if status_up in {"TRUE", "FALSE"} and row.get("status_upload") != status_up:
                    continue
                if kat_clean and row.get("kategori") != kat_clean:
                    continue
                if month_clean:
                    d_obj = parse_date_obj(row.get("tanggal_publikasi", ""))
                    ym = d_obj.strftime("%Y-%m") if d_obj else "Tanpa Tanggal"
                    if ym != month_clean:
                        continue
                if q_low:
                    haystack = " ".join(
                        [
                            row.get("judul", ""),
                            row.get("sumber", ""),
                            row.get("ringkasan", ""),
                            row.get("link", ""),
                            row.get("kategori", ""),
                            row.get("sub_kategori", ""),
                        ]
                    ).lower()
                    if q_low not in haystack:
                        continue
                item = dict(row)
                item["_row_index"] = idx
                matched_items.append(item)

            total = len(matched_items)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            start = (page - 1) * page_size
            end = start + page_size

            return {
                "total_filtered": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "items": matched_items[start:end],
            }

    def get_audit_payload(self) -> dict[str, Any]:
        """Ambil daftar perubahan kategori dan detail pencocokan TRUE."""
        with self._lock:
            if not self.active_result:
                return {"category_updates": [], "match_details": []}
            return {
                "category_updates": [asdict(u) for u in self.active_result.category_updates],
                "match_details": [asdict(m) for m in self.active_result.match_details],
            }

    def update_row(
        self,
        row_index: int,
        status_upload: str | None = None,
        kategori: str | None = None,
        sub_kategori: str | None = None,
    ) -> dict[str, Any]:
        """Perbarui status_upload (TRUE/FALSE) dan/atau kategori/sub_kategori satu baris secara aman."""
        with self._lock:
            if not self.active_result:
                raise ValueError("Belum ada dataset aktif untuk diperbarui.")
            if not (0 <= row_index < len(self.active_result.rows)):
                raise IndexError(f"Indeks baris {row_index} di luar jangkauan.")

            row = self.active_result.rows[row_index]
            old_cat = row.get("kategori", "")
            old_sub = row.get("sub_kategori", "")

            if status_upload is not None:
                row["status_upload"] = validate_status_upload(status_upload)

            if kategori is not None:
                kat_clean = clean_text(kategori)
                if kat_clean not in OFFICIAL_CATEGORIES_SET:
                    raise ValueError(
                        f"Kategori '{kat_clean}' tidak termasuk 17 kategori resmi Lapangan Usaha."
                    )
                row["kategori"] = kat_clean
                # Jika sub_kategori tidak diberikan atau tidak cocok kategori baru, pilihkan default valid
                if sub_kategori is None:
                    if is_valid_subcategory(kat_clean, row.get("sub_kategori", "")) is None:
                        row["sub_kategori"] = CATEGORY_SUBCATEGORIES[kat_clean][0]

            if sub_kategori is not None:
                cur_cat = row["kategori"]
                canonical_sub = is_valid_subcategory(cur_cat, sub_kategori)
                if canonical_sub is None:
                    raise ValueError(
                        f"Sub-kategori '{sub_kategori}' tidak valid untuk kategori '{cur_cat}'. "
                        f"Pilihan sah: {CATEGORY_SUBCATEGORIES[cur_cat]}"
                    )
                row["sub_kategori"] = canonical_sub

            if row["kategori"] != old_cat or row["sub_kategori"] != old_sub:
                self.active_result.category_updates.append(
                    CategoryUpdateEntry(
                        judul=row.get("judul", ""),
                        link=row.get("link", ""),
                        kategori_lama=old_cat,
                        sub_kategori_lama=old_sub,
                        kategori_baru=row["kategori"],
                        sub_kategori_baru=row["sub_kategori"],
                        alasan="Diperbarui manual melalui dashboard web.",
                        ditemukan_saat_scraping=False,
                    )
                )

            # Hitung ulang statistik & tulis ulang file output aktif secara non-destruktif
            self.active_result.updated_existing_rows = [
                r for r in self.active_result.rows if r["status_upload"] == "TRUE"
            ]
            self.active_result.new_false_rows = [
                r for r in self.active_result.rows if r["status_upload"] == "FALSE"
            ]
            self.active_result.stats = _compute_stats_from_rows(
                self.active_result.rows,
                self.active_result.stats,
                len(self.active_result.category_updates),
            )

            prefix = self.active_prefix or f"berita_madiun_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
            self.active_prefix = prefix
            self.active_csv_path = export_csv(self.active_result, self.output_dir / f"{prefix}.csv")
            self.active_excel_path = export_excel(self.active_result, self.output_dir / f"{prefix}.xlsx")
            self.active_report_txt_path, self.active_report_json_path = save_reports(
                result=self.active_result,
                output_dir=self.output_dir,
                prefix=prefix,
                csv_path=self.active_csv_path,
                excel_path=self.active_excel_path,
                ref_source=self.active_ref_source,
            )

            updated_item = dict(row)
            updated_item["_row_index"] = row_index
            return {
                "row": updated_item,
                "stats": asdict(self.active_result.stats),
            }

    def upload_reference_file(self, filename: str, content: bytes) -> dict[str, Any]:
        """Simpan file Excel/CSV/SQLite/JSON yang diunggah pengguna tanpa menimpa file lama."""
        safe_name = _sanitize_filename(filename)
        ext = Path(safe_name).suffix.lower()
        if ext not in _ALLOWED_UPLOAD_EXTS:
            raise ValueError(
                f"Ekstensi file '{ext}' tidak didukung. Gunakan: {', '.join(sorted(_ALLOWED_UPLOAD_EXTS))}."
            )

        target = self.uploads_dir / safe_name
        if target.exists():
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            target = self.uploads_dir / f"{target.stem}_{stamp}{ext}"

        target.write_bytes(content)

        preview_count = 0
        if ext in {".xlsx", ".xlsm", ".csv"}:
            preview_rows = load_reference_data(str(target))
            preview_count = len(preview_rows)

        rel_path = f"data/uploads/{target.name}"
        return {
            "filename": target.name,
            "path": rel_path,
            "abs_path": str(target.resolve()),
            "size_kb": round(len(content) / 1024, 1),
            "row_count": preview_count,
        }

    def classify_preview(
        self,
        judul: str,
        ringkasan: str = "",
        isi_berita: str = "",
        old_kategori: str = "",
        old_sub_kategori: str = "",
    ) -> dict[str, Any]:
        """Uji klasifikasi 17 kategori & perbaikan kategori lama secara instan."""
        cls = classify_article(judul=judul, ringkasan=ringkasan, isi_berita=isi_berita)
        top_scores = sorted(cls.category_scores.items(), key=lambda x: x[1], reverse=True)[:5]
        response: dict[str, Any] = {
            "kategori": cls.kategori,
            "sub_kategori": cls.sub_kategori,
            "score": cls.score,
            "top_scores": [{"kategori": k, "score": round(v, 2)} for k, v in top_scores if v > 0],
        }
        if clean_text(old_kategori) or clean_text(old_sub_kategori):
            rep = validate_and_repair_category(
                old_kategori=old_kategori,
                old_sub_kategori=old_sub_kategori,
                judul=judul,
                ringkasan=ringkasan,
                isi_berita=isi_berita,
            )
            response["repair"] = asdict(rep)
        return response

    def _persist_job_unlocked(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        try:
            job_file = self.jobs_dir / f"{job_id}.json"
            job_file.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def start_scrape_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Mulai job scraping & pencocokan (async di PC lokal, sinkron pada serverless Vercel)."""
        job_id = uuid.uuid4().hex[:12]
        job: dict[str, Any] = {
            "job_id": job_id,
            "status": "running",
            "phase": "initializing",
            "step": 0,
            "total": 1,
            "label": "Menyiapkan proses scraping & pembacaan data referensi...",
            "found": 0,
            "started_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
            "error": None,
            "prefix": None,
            "stats": None,
            "logs": [],
        }
        with self._lock:
            self.jobs[job_id] = job
            self._persist_job_unlocked(job_id)

        if self.sync_jobs:
            # Di lingkungan serverless (Vercel), jalankan langsung dalam invocation aktif
            # agar proses tidak dihentikan saat HTTP response selesai.
            self._run_scrape_job(job_id, payload)
            return self.get_job(job_id) or dict(job)

        thread = threading.Thread(
            target=self._run_scrape_job,
            args=(job_id, payload),
            daemon=True,
        )
        thread.start()
        return dict(job)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self.jobs.get(job_id)
            if job:
                return dict(job)
        if _SAFE_PREFIX_RE.fullmatch(job_id):
            job_file = self.jobs_dir / f"{job_id}.json"
            if job_file.exists():
                try:
                    return json.loads(job_file.read_text(encoding="utf-8"))
                except Exception:
                    return None
        return None

    def _append_job_log(self, job_id: str, message: str) -> None:
        ts = dt.datetime.now().strftime("%H:%M:%S")
        with self._lock:
            if job_id in self.jobs:
                self.jobs[job_id]["logs"].append(f"[{ts}] {message}")
                if len(self.jobs[job_id]["logs"]) > 200:
                    self.jobs[job_id]["logs"] = self.jobs[job_id]["logs"][-200:]
                self._persist_job_unlocked(job_id)

    def _update_job(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(kwargs)
                self._persist_job_unlocked(job_id)

    def _run_scrape_job(self, job_id: str, payload: dict[str, Any]) -> None:
        try:
            ref_mode = clean_text(payload.get("ref_mode", "local")).lower()
            ref_source = clean_text(payload.get("ref_source", ""))
            ref_type = clean_text(payload.get("ref_type", "")).lower() or None
            sheet_name = clean_text(payload.get("sheet_name", "")) or None
            all_sheets = bool(payload.get("all_sheets", False))
            gid = clean_text(payload.get("gid", "")) or None
            gsheet_credentials = clean_text(payload.get("gsheet_credentials", "")) or None
            db_table = clean_text(payload.get("db_table", "")) or "berita_madiun"
            ref_all_uploaded = bool(payload.get("ref_all_uploaded", False))

            scrape_mode = clean_text(payload.get("scrape_mode", "monthly")).lower()
            raw_queries = payload.get("queries", DEFAULT_MADIUN_QUERIES)
            if isinstance(raw_queries, str):
                queries = [q.strip() for q in raw_queries.split(",") if q.strip()]
            else:
                queries = [clean_text(q) for q in raw_queries if clean_text(q)]
            if not queries:
                queries = list(DEFAULT_MADIUN_QUERIES)

            start_month = clean_text(payload.get("start_month", "2024-09")) or "2024-09"
            end_month = clean_text(payload.get("end_month", "")) or dt.date.today().strftime("%Y-%m")
            date_from = clean_text(payload.get("date_from", "")) or None
            date_to = clean_text(payload.get("date_to", "")) or None
            max_per_query = max(1, min(100, int(payload.get("max_per_query", 25))))
            delay_seconds = max(0.0, min(5.0, float(payload.get("delay", 0.3))))
            fetch_content = bool(payload.get("fetch_content", False))
            sync_source = bool(payload.get("sync_source", False))

            raw_fields = payload.get("match_fields", list(MATCHABLE_FIELDS))
            if isinstance(raw_fields, str):
                match_fields = [f.strip() for f in raw_fields.split(",") if f.strip()]
            else:
                match_fields = [clean_text(f) for f in raw_fields if clean_text(f)]
            if not match_fields:
                match_fields = list(MATCHABLE_FIELDS)

            raw_prefix = clean_text(payload.get("output_prefix", ""))
            if raw_prefix and _SAFE_PREFIX_RE.fullmatch(raw_prefix):
                prefix = raw_prefix
            else:
                prefix = f"berita_madiun_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"

            # 1. Muat data referensi (kecuali mode tanpa referensi)
            existing_rows: list[dict[str, str]] = []
            resolved_ref_type = ""
            if ref_mode != "none" and ref_source:
                # Resolve relative path terhadap folder runtime/proyek (termasuk sqlite:///data/...)
                resolved_source = ref_source
                if ref_source.lower().startswith("sqlite:///"):
                    rel_db = ref_source[len("sqlite:///") :]
                    if not Path(rel_db).is_absolute():
                        cand_db = (self.data_dir.parent / rel_db).resolve()
                        if cand_db.exists():
                            resolved_source = f"sqlite:///{cand_db}"
                elif not ref_source.lower().startswith(
                    ("http://", "https://", "sqlite://", "mysql", "postgres")
                ) and "," not in ref_source:
                    p_check = Path(ref_source)
                    if not p_check.is_absolute():
                        candidate_local = (self.data_dir.parent / ref_source).resolve()
                        if candidate_local.exists():
                            resolved_source = str(candidate_local)

                self._append_job_log(job_id, f"Memuat data referensi dari: {ref_source}")
                if "," in resolved_source and not Path(resolved_source).exists():
                    resolved_ref_type = ref_type or "multi"
                else:
                    resolved_ref_type = (ref_type or detect_source_type(resolved_source)).lower()

                existing_rows = load_reference_data(
                    source=resolved_source,
                    source_type=ref_type,
                    sheet_name=sheet_name,
                    all_sheets=all_sheets,
                    gid=gid,
                    gsheet_credentials=gsheet_credentials,
                    db_table=db_table,
                )
                self._append_job_log(job_id, f"Berhasil memuat {len(existing_rows)} baris data referensi.")
            else:
                self._append_job_log(job_id, "Berjalan tanpa data referensi lama (semua berita baru akan bertanda FALSE).")

            # 2. Jalankan scraping Google News RSS atau baca file scraped_input
            def on_progress(info: dict[str, Any]) -> None:
                self._update_job(
                    job_id,
                    phase=info.get("phase", "scraping"),
                    step=info.get("step", 0),
                    total=info.get("total", 1),
                    label=info.get("label", "Mengambil berita..."),
                    found=info.get("found", 0),
                )
                self._append_job_log(job_id, info.get("label", ""))

            scraped_input = clean_text(payload.get("scraped_input", ""))
            if scrape_mode == "file" and scraped_input:
                self._append_job_log(job_id, f"Membaca file hasil scraping lokal: {scraped_input}")
                scraped_rows = load_reference_data(source=scraped_input)
            elif scrape_mode == "monthly":
                self._append_job_log(
                    job_id,
                    f"Memulai scraping berkelanjutan bulanan {start_month} s.d. {end_month} "
                    f"(kata kunci: {', '.join(queries)})...",
                )
                scraped_rows = scrape_google_news_monthly(
                    queries=queries,
                    start_month=start_month,
                    end_month=end_month,
                    max_per_query=max_per_query,
                    delay_seconds=delay_seconds,
                    fetch_content=fetch_content,
                    progress_callback=on_progress,
                )
            elif scrape_mode == "date_range":
                self._append_job_log(
                    job_id,
                    f"Memulai scraping rentang {date_from or '-'} s.d. {date_to or '-'}...",
                )
                scraped_rows = scrape_google_news(
                    queries=queries,
                    date_from=date_from,
                    date_to=date_to,
                    max_per_query=max_per_query,
                    delay_seconds=delay_seconds,
                    fetch_content=fetch_content,
                    progress_callback=on_progress,
                )
            else:
                self._append_job_log(
                    job_id,
                    f"Memulai scraping berita terbaru Madiun (kata kunci: {', '.join(queries)})...",
                )
                scraped_rows = scrape_google_news(
                    queries=queries,
                    max_per_query=max_per_query,
                    delay_seconds=delay_seconds,
                    fetch_content=fetch_content,
                    progress_callback=on_progress,
                )

            # 3. Pencocokan & validasi/perbaikan 17 kategori Lapangan Usaha
            self._update_job(
                job_id,
                phase="reconciling",
                label="Mencocokkan status_upload (TRUE/FALSE) & memvalidasi 17 kategori Lapangan Usaha...",
                found=len(scraped_rows),
            )
            self._append_job_log(
                job_id,
                f"Mencocokkan {len(scraped_rows)} berita hasil scraping dengan {len(existing_rows)} data referensi...",
            )
            result = reconcile_articles(
                scraped_rows=scraped_rows,
                existing_rows=existing_rows,
                match_fields=match_fields,
                preserve_old_data=True,
                repair_unmatched_old_categories=True,
                assume_reference_uploaded=ref_all_uploaded,
            )

            # 4. Ekspor CSV, Excel, dan laporan
            self._update_job(job_id, phase="exporting", label="Menyimpan file CSV, Excel (.xlsx), dan laporan...")
            csv_path = export_csv(result, self.output_dir / f"{prefix}.csv")
            excel_path = export_excel(result, self.output_dir / f"{prefix}.xlsx")
            txt_path, json_path = save_reports(
                result=result,
                output_dir=self.output_dir,
                prefix=prefix,
                csv_path=csv_path,
                excel_path=excel_path,
                ref_source=ref_source if ref_mode != "none" else "",
            )

            # 5. Opsional: sinkronisasi non-destruktif kembali ke sumber referensi
            if sync_source and ref_mode != "none" and ref_source:
                self._append_job_log(job_id, "Menjalankan sinkronisasi non-destruktif ke sumber referensi...")
                if resolved_ref_type == "excel":
                    create_safe_backup(resolved_source)
                    export_excel(result, resolved_source)
                elif resolved_ref_type == "csv":
                    create_safe_backup(resolved_source)
                    export_csv(result, resolved_source)
                elif resolved_ref_type == "database" and (
                    resolved_source.lower().startswith("sqlite://")
                    or resolved_source.lower().endswith((".db", ".sqlite", ".sqlite3"))
                ):
                    sync_to_sqlite(
                        resolved_source,
                        result.updated_existing_rows,
                        result.new_false_rows,
                        table_name=db_table,
                    )
                elif resolved_ref_type == "gsheet" and gsheet_credentials:
                    sync_to_google_sheets(
                        resolved_source,
                        result.updated_existing_rows,
                        result.new_false_rows,
                        credentials_path=gsheet_credentials,
                        sheet_name=sheet_name,
                    )

            with self._lock:
                self.active_prefix = prefix
                self.active_ref_source = ref_source if ref_mode != "none" else ""
                self.active_result = result
                self.active_csv_path = csv_path
                self.active_excel_path = excel_path
                self.active_report_txt_path = txt_path
                self.active_report_json_path = json_path

            self._append_job_log(
                job_id,
                (
                    f"Selesai! Ditemukan: {result.stats.total_data_ditemukan} | "
                    f"TRUE: {result.stats.jumlah_data_true} | "
                    f"FALSE: {result.stats.jumlah_data_false} | "
                    f"Kategori Diperbarui: {result.stats.jumlah_kategori_diperbarui}"
                ),
            )
            self._update_job(
                job_id,
                status="completed",
                phase="completed",
                step=1,
                total=1,
                label="Selesai! File CSV, Excel, dan laporan siap diunduh.",
                finished_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                prefix=prefix,
                stats=asdict(result.stats),
            )
        except Exception as exc:
            logger.exception("Job scraping %s gagal: %s", job_id, exc)
            self._append_job_log(job_id, f"ERROR: {exc}")
            self._update_job(
                job_id,
                status="error",
                phase="error",
                label=f"Gagal: {exc}",
                error=str(exc),
                finished_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
