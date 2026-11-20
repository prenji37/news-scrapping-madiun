"""Ekspor hasil akhir ke file CSV dan Excel (.xlsx) dengan validasi ketat Kolom 6 = status_upload."""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from config import MINIMAL_OUTPUT_COLUMNS, OFFICIAL_CATEGORIES, STATUS_UPLOAD_COLUMN_INDEX
from core.matcher import ReconcileResult
from core.normalizer import clean_text, validate_status_upload

logger = logging.getLogger(__name__)


def build_output_columns(extra_columns: list[str] | None = None, include_extra: bool = True) -> list[str]:
    """Susun daftar kolom output dengan jaminan Kolom 6 (index 5) adalah 'status_upload'."""
    columns = list(MINIMAL_OUTPUT_COLUMNS)
    if include_extra and extra_columns:
        for col in extra_columns:
            if col and col not in columns:
                columns.append(col)
    if columns[STATUS_UPLOAD_COLUMN_INDEX] != "status_upload":
        raise AssertionError(
            f"Kolom ke-6 HARUS 'status_upload', tetapi ditemukan '{columns[STATUS_UPLOAD_COLUMN_INDEX]}'."
        )
    return columns


def export_csv(
    result: ReconcileResult,
    output_path: str | Path,
    include_extra_columns: bool = True,
) -> Path:
    """Simpan hasil akhir ke file CSV (UTF-8-SIG agar ramah Excel & karakter Indonesia)."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    columns = build_output_columns(result.extra_columns, include_extra=include_extra_columns)

    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in result.rows:
            status_val = validate_status_upload(row.get("status_upload", ""))
            out_row = [
                status_val if col == "status_upload" else clean_text(row.get(col, ""))
                for col in columns
            ]
            writer.writerow(out_row)

    logger.info("File CSV berhasil disimpan: %s (%d baris)", path, len(result.rows))
    return path


def export_excel(
    result: ReconcileResult,
    output_path: str | Path,
    include_extra_columns: bool = True,
) -> Path:
    """Simpan hasil akhir ke file Excel (.xlsx) lengkap dengan sheet Data_Berita, Laporan_Ringkasan, dan Log_Perubahan_Kategori."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    columns = build_output_columns(result.extra_columns, include_extra=include_extra_columns)
    wb = Workbook()

    # Gaya tampilan konsisten
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    sub_header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    sub_header_font = Font(name="Calibri", size=11, bold=True, color="1E293B")
    body_font = Font(name="Calibri", size=10, color="111827")
    link_font = Font(name="Calibri", size=10, color="1D4ED8", underline="single")

    true_fill = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")
    true_font = Font(name="Calibri", size=10, bold=True, color="065F46")
    false_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    false_font = Font(name="Calibri", size=10, bold=True, color="92400E")

    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # ------------------------------------------------------------------
    # SHEET 1: Data_Berita (Kolom 6 = status_upload, HANYA TRUE / FALSE)
    # ------------------------------------------------------------------
    ws = wb.active
    ws.title = "Data_Berita"

    ws.append(columns)
    for col_idx in range(1, len(columns) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border
    ws.row_dimensions[1].height = 26

    for row_idx, row in enumerate(result.rows, start=2):
        status_val = validate_status_upload(row.get("status_upload", ""))
        for col_idx, col_name in enumerate(columns, start=1):
            val = status_val if col_name == "status_upload" else clean_text(row.get(col_name, ""))
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.border = cell_border

            if col_name == "status_upload":
                cell.alignment = Alignment(horizontal="center", vertical="center")
                if val == "TRUE":
                    cell.fill = true_fill
                    cell.font = true_font
                else:
                    cell.fill = false_fill
                    cell.font = false_font
            elif col_name == "link" and val.lower().startswith(("http://", "https://")):
                cell.hyperlink = val
                cell.font = link_font
                cell.alignment = Alignment(vertical="top", wrap_text=False)
            elif col_name in {"tanggal_publikasi", "tanggal_ambil_data"}:
                cell.font = body_font
                cell.alignment = Alignment(horizontal="center", vertical="top")
            else:
                cell.font = body_font
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    # Validasi Data Excel ketat pada Kolom 6 (Kolom F): hanya TRUE atau FALSE
    dv = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=False)
    dv.error = "Nilai kolom status_upload hanya boleh TRUE atau FALSE."
    dv.errorTitle = "Nilai Tidak Valid"
    dv.prompt = "Pilih TRUE (sudah diupload) atau FALSE (belum diupload)."
    dv.promptTitle = "Status Upload"
    ws.add_data_validation(dv)
    status_col_letter = get_column_letter(STATUS_UPLOAD_COLUMN_INDEX + 1)  # 'F'
    dv.add(f"{status_col_letter}2:{status_col_letter}{max(len(result.rows) + 500, 1000)}")

    # Lebar kolom yang rapi & auto-filter
    preferred_widths: dict[str, int] = {
        "judul": 44,
        "link": 38,
        "sumber": 22,
        "tanggal_publikasi": 18,
        "ringkasan": 48,
        "status_upload": 16,
        "kategori": 34,
        "sub_kategori": 30,
        "tanggal_ambil_data": 20,
        "isi_berita": 50,
    }
    for col_idx, col_name in enumerate(columns, start=1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = preferred_widths.get(col_name, 22)

    ws.freeze_panes = "A2"
    last_col_letter = get_column_letter(len(columns))
    ws.auto_filter.ref = f"A1:{last_col_letter}{max(len(result.rows) + 1, 2)}"

    # ------------------------------------------------------------------
    # SHEET 2: Laporan_Ringkasan (Ketentuan #11)
    # ------------------------------------------------------------------
    ws_rep = wb.create_sheet(title="Laporan_Ringkasan")
    stats = result.stats

    ws_rep.append(["Metrik Laporan", "Jumlah", "Keterangan"])
    for c in range(1, 4):
        cell = ws_rep.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    summary_rows = [
        (
            "Total data ditemukan (hasil scraping)",
            stats.total_data_ditemukan,
            f"Berita unik ditemukan saat scraping (mentah sebelum deduplikasi: {stats.total_scraping_mentah})",
        ),
        (
            "Jumlah data TRUE (total di output)",
            stats.jumlah_data_true,
            (
                f"Sudah pernah diupload — terdiri dari {stats.jumlah_cocok_scraping_true} cocok hasil scraping "
                f"+ {stats.jumlah_lama_dipertahankan_true} data lama referensi yang dipertahankan"
            ),
        ),
        (
            "Jumlah data FALSE (data baru belum diupload)",
            stats.jumlah_data_false,
            "Data hasil scraping baru yang belum ada di data referensi",
        ),
        (
            "Jumlah data yang kategorinya diperbarui",
            stats.jumlah_kategori_diperbarui,
            "Baris data lama yang kategori atau sub-kategorinya diperbaiki ke 17 klasifikasi resmi",
        ),
        (
            "Jumlah data lama awal (referensi)",
            stats.jumlah_data_lama_awal,
            "Total baris data referensi (tidak ada data lama yang dihapus)",
        ),
        (
            "Total baris pada file output akhir",
            stats.total_baris_output,
            "Gabungan seluruh data lama (TRUE) + data baru (FALSE)",
        ),
    ]

    for idx, (label, val, note) in enumerate(summary_rows, start=2):
        ws_rep.append([label, val, note])
        for c in range(1, 4):
            cell = ws_rep.cell(row=idx, column=c)
            cell.font = body_font
            cell.border = cell_border
            cell.alignment = Alignment(
                horizontal="right" if c == 2 else "left",
                vertical="center",
                wrap_text=True,
            )

    # Distribusi 17 Kategori Resmi
    start_dist = len(summary_rows) + 4
    ws_rep.cell(row=start_dist, column=1, value="Distribusi 17 Kategori Lapangan Usaha").font = sub_header_font
    ws_rep.cell(row=start_dist, column=1).fill = sub_header_fill
    ws_rep.cell(row=start_dist, column=2, value="Jumlah Berita").font = sub_header_font
    ws_rep.cell(row=start_dist, column=2).fill = sub_header_fill
    ws_rep.cell(row=start_dist, column=3, value="Persentase").font = sub_header_font
    ws_rep.cell(row=start_dist, column=3).fill = sub_header_fill
    for c in range(1, 4):
        ws_rep.cell(row=start_dist, column=c).border = cell_border

    total_out = max(stats.total_baris_output, 1)
    for offset, cat in enumerate(OFFICIAL_CATEGORIES, start=1):
        r = start_dist + offset
        cnt = stats.distribusi_kategori.get(cat, 0)
        pct = f"{(cnt / total_out) * 100:.1f}%"
        ws_rep.cell(row=r, column=1, value=cat).font = body_font
        ws_rep.cell(row=r, column=2, value=cnt).font = body_font
        ws_rep.cell(row=r, column=3, value=pct).font = body_font
        for c in range(1, 4):
            cell = ws_rep.cell(row=r, column=c)
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="right" if c in (2, 3) else "left")

    ws_rep.column_dimensions["A"].width = 52
    ws_rep.column_dimensions["B"].width = 16
    ws_rep.column_dimensions["C"].width = 66

    # Rekap Berkelanjutan per Bulan (mis. 2024-09 s.d. 2026-12)
    if stats.distribusi_per_bulan:
        start_month_row = start_dist + len(OFFICIAL_CATEGORIES) + 3
        month_headers = ["Periode Bulan (YYYY-MM)", "Total Berita", "Rincian Status Upload (TRUE / FALSE)"]
        for c, title in enumerate(month_headers, start=1):
            cell = ws_rep.cell(row=start_month_row, column=c, value=title)
            cell.font = sub_header_font
            cell.fill = sub_header_fill
            cell.border = cell_border

        for offset, (ym, counts) in enumerate(stats.distribusi_per_bulan.items(), start=1):
            r = start_month_row + offset
            ws_rep.cell(row=r, column=1, value=ym).font = body_font
            ws_rep.cell(row=r, column=2, value=counts["total"]).font = body_font
            ws_rep.cell(
                row=r,
                column=3,
                value=f"TRUE: {counts['TRUE']}  |  FALSE: {counts['FALSE']}",
            ).font = body_font
            for c in range(1, 4):
                cell = ws_rep.cell(row=r, column=c)
                cell.border = cell_border
                cell.alignment = Alignment(horizontal="right" if c == 2 else "left")

    # ------------------------------------------------------------------
    # SHEET 3: Log_Perubahan_Kategori (Audit pembaruan Ketentuan #7 & #8)
    # ------------------------------------------------------------------
    ws_log = wb.create_sheet(title="Log_Perubahan_Kategori")
    log_headers = [
        "judul",
        "link",
        "kategori_lama",
        "sub_kategori_lama",
        "kategori_baru",
        "sub_kategori_baru",
        "ditemukan_saat_scraping",
        "alasan_perubahan",
    ]
    ws_log.append(log_headers)
    for c in range(1, len(log_headers) + 1):
        cell = ws_log.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    for r_idx, upd in enumerate(result.category_updates, start=2):
        row_vals = [
            upd.judul,
            upd.link,
            upd.kategori_lama,
            upd.sub_kategori_lama,
            upd.kategori_baru,
            upd.sub_kategori_baru,
            "TRUE" if upd.ditemukan_saat_scraping else "FALSE",
            upd.alasan,
        ]
        ws_log.append(row_vals)
        for c in range(1, len(log_headers) + 1):
            cell = ws_log.cell(row=r_idx, column=c)
            cell.font = body_font
            cell.border = cell_border
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    log_widths = [40, 34, 28, 24, 34, 28, 22, 52]
    for idx, w in enumerate(log_widths, start=1):
        ws_log.column_dimensions[get_column_letter(idx)].width = w
    ws_log.freeze_panes = "A2"

    wb.save(path)
    logger.info("File Excel berhasil disimpan: %s (%d baris)", path, len(result.rows))
    return path
