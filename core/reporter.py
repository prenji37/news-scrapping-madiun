"""Pelaporan dan pencatatan log statistik hasil scraping & pencocokan (Ketentuan #11)."""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import asdict
from pathlib import Path

from core.matcher import ReconcileResult

logger = logging.getLogger(__name__)


def format_report_text(
    result: ReconcileResult,
    csv_path: Path | None = None,
    excel_path: Path | None = None,
    ref_source: str = "",
) -> str:
    """Bangun laporan ringkas yang jelas untuk terminal dan file log."""
    s = result.stats
    lines = [
        "=" * 74,
        "LAPORAN HASIL WEB SCRAPING & PENGECEKAN STATUS UPLOAD BERITA MADIUN",
        "=" * 74,
        f"Waktu proses                         : {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Sumber data pembanding (referensi)   : {ref_source or '(tidak ada / mode baru)'}",
        "-" * 74,
        f"Total data ditemukan (scraping)      : {s.total_data_ditemukan} (mentah: {s.total_scraping_mentah})",
        f"Jumlah data TRUE                     : {s.jumlah_data_true} "
        f"(cocok scraping: {s.jumlah_cocok_scraping_true}, data lama dipertahankan: {s.jumlah_lama_dipertahankan_true})",
        f"Jumlah data FALSE                    : {s.jumlah_data_false} (data baru belum diupload)",
        f"Jumlah data yang kategorinya diperbarui : {s.jumlah_kategori_diperbarui}",
        "-" * 74,
        f"Data lama awal (tidak dihapus)       : {s.jumlah_data_lama_awal}",
        f"Total baris pada file output akhir   : {s.total_baris_output}",
    ]

    if csv_path:
        lines.append(f"File output CSV                      : {csv_path}")
    if excel_path:
        lines.append(f"File output Excel                    : {excel_path}")

    if s.distribusi_per_bulan:
        lines.append("-" * 74)
        lines.append("REKAP BERKELANJUTAN PER BULAN (YYYY-MM):")
        for ym, counts in s.distribusi_per_bulan.items():
            lines.append(
                f"  - {ym:<14} : total {counts['total']:>4}  (TRUE: {counts['TRUE']:>4}, FALSE: {counts['FALSE']:>4})"
            )

    if result.category_updates:
        lines.append("-" * 74)
        lines.append("RINCIAN DATA YANG KATEGORINYA DIPERBARUI:")
        for idx, upd in enumerate(result.category_updates, start=1):
            lines.append(
                f"  {idx}. {upd.judul}\n"
                f"     Lama : [{upd.kategori_lama or '(kosong)'}] / [{upd.sub_kategori_lama or '(kosong)'}]\n"
                f"     Baru : [{upd.kategori_baru}] / [{upd.sub_kategori_baru}]\n"
                f"     Ket. : {upd.alasan}"
            )

    if result.match_details:
        lines.append("-" * 74)
        lines.append(f"CONTOH PENCOCOKAN DATA TRUE DARI SCRAPING ({len(result.match_details)} cocok):")
        for idx, m in enumerate(result.match_details[:15], start=1):
            lines.append(
                f"  {idx}. [{m.metode_cocok}] {m.judul_scraping}"
            )
        if len(result.match_details) > 15:
            lines.append(f"  ... dan {len(result.match_details) - 15} data cocok lainnya.")

    lines.append("=" * 74)
    return "\n".join(lines)


def save_reports(
    result: ReconcileResult,
    output_dir: str | Path,
    prefix: str,
    csv_path: Path | None = None,
    excel_path: Path | None = None,
    ref_source: str = "",
) -> tuple[Path, Path]:
    """Simpan laporan teks (.txt) dan laporan terstruktur (.json) ke folder output."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    report_text = format_report_text(
        result=result,
        csv_path=csv_path,
        excel_path=excel_path,
        ref_source=ref_source,
    )
    txt_path = out_dir / f"{prefix}_laporan.txt"
    txt_path.write_text(report_text, encoding="utf-8")

    payload = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "reference_source": ref_source,
        "output_files": {
            "csv": str(csv_path) if csv_path else None,
            "excel": str(excel_path) if excel_path else None,
            "report_txt": str(txt_path),
        },
        "ringkasan": {
            "total_data_ditemukan": result.stats.total_data_ditemukan,
            "jumlah_data_TRUE": result.stats.jumlah_data_true,
            "jumlah_data_FALSE": result.stats.jumlah_data_false,
            "jumlah_data_yang_kategorinya_diperbarui": result.stats.jumlah_kategori_diperbarui,
        },
        "statistik_detail": asdict(result.stats),
        "perubahan_kategori": [asdict(u) for u in result.category_updates],
        "detail_pencocokan": [asdict(m) for m in result.match_details],
    }
    json_path = out_dir / f"{prefix}_laporan.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info("Laporan tersimpan: %s & %s", txt_path, json_path)
    return txt_path, json_path
