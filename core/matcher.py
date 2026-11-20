"""Mesin pencocokan multikolom dan penggabungan non-destruktif untuk data berita Madiun."""

from __future__ import annotations

import copy
import datetime as dt
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Iterable

from config import MATCHABLE_FIELDS, MINIMAL_OUTPUT_COLUMNS, OFFICIAL_CATEGORIES_SET
from core.classifier import (
    classify_article,
    resolve_official_category_name,
    validate_and_repair_category,
)
from core.normalizer import (
    clean_text,
    normalize_category_key,
    normalize_date,
    normalize_source,
    normalize_title,
    normalize_url,
    parse_date_obj,
    validate_status_upload,
)


@dataclass
class CategoryUpdateEntry:
    """Catatan perubahan kategori/sub-kategori pada data lama yang sudah diupload."""

    judul: str
    link: str
    kategori_lama: str
    sub_kategori_lama: str
    kategori_baru: str
    sub_kategori_baru: str
    alasan: str
    ditemukan_saat_scraping: bool


@dataclass
class MatchDetail:
    """Catatan pencocokan antara data hasil scraping dan data lama."""

    judul_scraping: str
    link_scraping: str
    judul_lama: str
    link_lama: str
    metode_cocok: str
    skor_judul: float


@dataclass
class ReconcileStats:
    """Statistik lengkap untuk pelaporan (Ketentuan #11)."""

    total_data_ditemukan: int  # Total data unik hasil scraping yang ditemukan
    total_scraping_mentah: int  # Total sebelum deduplikasi lintas kata kunci
    jumlah_data_lama_awal: int  # Total baris data referensi (September 2024)
    jumlah_cocok_scraping_true: int  # Dari hasil scraping, berapa yang sudah diupload (TRUE)
    jumlah_lama_dipertahankan_true: int  # Data lama yang tidak muncul di scraping terbaru namun tetap dipertahankan (TRUE)
    jumlah_data_true: int  # Total baris TRUE pada output akhir
    jumlah_data_false: int  # Total baris FALSE pada output akhir (data baru belum diupload)
    jumlah_kategori_diperbarui: int  # Jumlah baris data lama yang kategori/sub_kategori-nya diperbarui
    total_baris_output: int  # Total baris pada file akhir (TRUE + FALSE)
    distribusi_kategori: dict[str, int] = field(default_factory=dict)
    distribusi_per_bulan: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass
class ReconcileResult:
    """Hasil lengkap proses pencocokan, pembaruan kategori, dan penggabungan."""

    rows: list[dict[str, str]]
    updated_existing_rows: list[dict[str, str]]
    new_false_rows: list[dict[str, str]]
    category_updates: list[CategoryUpdateEntry]
    match_details: list[MatchDetail]
    stats: ReconcileStats
    extra_columns: list[str] = field(default_factory=list)


@dataclass
class _NormalizedRecord:
    index: int
    raw: dict[str, str]
    norm_url: str
    norm_title: str
    norm_source: str
    date_obj: dt.date | None
    norm_date: str
    norm_cat: str
    norm_sub: str


def _title_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _dates_match(d1: dt.date | None, s1: str, d2: dt.date | None, s2: str, tolerance_days: int = 1) -> bool:
    if d1 is not None and d2 is not None:
        return abs((d1 - d2).days) <= tolerance_days
    if s1 and s2:
        return s1 == s2
    return False


def _sources_match(s1: str, s2: str) -> bool:
    if not s1 or not s2:
        return False
    if s1 == s2:
        return True
    # Cocok parsial aman untuk kasus "radar madiun" vs "radarmadiun jawapos"
    compact1 = s1.replace(" ", "")
    compact2 = s2.replace(" ", "")
    if len(compact1) >= 4 and len(compact2) >= 4:
        return compact1 in compact2 or compact2 in compact1
    return False


def _categories_match(c1: str, c2: str) -> bool:
    if not c1 or not c2:
        return False
    if c1 == c2:
        return True
    r1 = resolve_official_category_name(c1)
    r2 = resolve_official_category_name(c2)
    return bool(r1 and r2 and r1 == r2)


def _build_normalized(index: int, row: dict[str, str]) -> _NormalizedRecord:
    source_raw = clean_text(row.get("sumber", ""))
    date_raw = row.get("tanggal_publikasi", "")
    return _NormalizedRecord(
        index=index,
        raw=row,
        norm_url=normalize_url(row.get("link", "")),
        norm_title=normalize_title(row.get("judul", ""), source=source_raw),
        norm_source=normalize_source(source_raw),
        date_obj=parse_date_obj(date_raw),
        norm_date=normalize_date(date_raw),
        norm_cat=normalize_category_key(row.get("kategori", "")),
        norm_sub=normalize_category_key(row.get("sub_kategori", "")),
    )


def deduplicate_scraped_rows(scraped_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Hilangkan duplikasi internal hasil scraping (mis. dari beberapa kata kunci berbeda)."""
    seen_urls: dict[str, int] = {}
    seen_title_src: dict[tuple[str, str], int] = {}
    unique_rows: list[dict[str, str]] = []

    for row in scraped_rows:
        item = dict(row)
        norm_u = normalize_url(item.get("link", ""))
        norm_t = normalize_title(item.get("judul", ""), source=item.get("sumber", ""))
        norm_s = normalize_source(item.get("sumber", ""))

        dup_idx: int | None = None
        if norm_u and norm_u in seen_urls:
            dup_idx = seen_urls[norm_u]
        elif norm_t and (norm_t, norm_s) in seen_title_src:
            dup_idx = seen_title_src[(norm_t, norm_s)]

        if dup_idx is not None:
            # Pertahankan versi yang memiliki ringkasan/isi berita lebih lengkap
            existing = unique_rows[dup_idx]
            if len(clean_text(item.get("ringkasan", ""))) > len(clean_text(existing.get("ringkasan", ""))):
                existing["ringkasan"] = item.get("ringkasan", "")
            if len(clean_text(item.get("isi_berita", ""))) > len(clean_text(existing.get("isi_berita", ""))):
                existing["isi_berita"] = item.get("isi_berita", "")
            continue

        new_idx = len(unique_rows)
        unique_rows.append(item)
        if norm_u:
            seen_urls[norm_u] = new_idx
        if norm_t:
            seen_title_src[(norm_t, norm_s)] = new_idx

    return unique_rows


def _match_against_existing(
    candidate: _NormalizedRecord,
    existing_records: list[_NormalizedRecord],
    url_index: dict[str, list[int]],
    title_index: dict[str, list[int]],
    active_fields: set[str],
    use_default_tiered: bool,
) -> tuple[int | None, str, float]:
    """Cari baris data lama yang cocok berdasarkan salah satu atau kombinasi 6 kolom."""
    # Jalur cepat: URL exact match bila kolom 'link' aktif
    if "link" in active_fields and candidate.norm_url:
        hit_indices = url_index.get(candidate.norm_url)
        if hit_indices:
            idx = hit_indices[0]
            sim = _title_similarity(candidate.norm_title, existing_records[idx].norm_title)
            return idx, "url_sama", round(sim, 3)

    if use_default_tiered:
        # Jalur cepat: judul exact match
        if candidate.norm_title and candidate.norm_title in title_index:
            for idx in title_index[candidate.norm_title]:
                ref = existing_records[idx]
                src_ok = _sources_match(candidate.norm_source, ref.norm_source)
                date_ok = _dates_match(candidate.date_obj, candidate.norm_date, ref.date_obj, ref.norm_date)
                if src_ok and date_ok:
                    return idx, "judul+sumber+tanggal", 1.0
                if src_ok:
                    return idx, "judul+sumber", 1.0
                if date_ok:
                    return idx, "judul+tanggal", 1.0
                if len(candidate.norm_title) >= 20:
                    return idx, "judul_sama", 1.0

        # Pemindaian kemiripan judul + kombinasi kolom (tanggal_publikasi, sumber, kategori, sub_kategori)
        best_match: tuple[int, int, float, str] | None = None  # (priority, idx, sim, method)
        for ref in existing_records:
            sim = _title_similarity(candidate.norm_title, ref.norm_title)
            if sim < 0.78:
                continue

            src_ok = _sources_match(candidate.norm_source, ref.norm_source)
            date_ok = _dates_match(candidate.date_obj, candidate.norm_date, ref.date_obj, ref.norm_date)
            cat_ok = _categories_match(candidate.norm_cat, ref.norm_cat)
            sub_ok = bool(candidate.norm_sub and ref.norm_sub and candidate.norm_sub == ref.norm_sub)

            matched_combo: list[str] = []
            if date_ok:
                matched_combo.append("tanggal_publikasi")
            if src_ok:
                matched_combo.append("sumber")
            if cat_ok:
                matched_combo.append("kategori")
            if sub_ok:
                matched_combo.append("sub_kategori")

            priority: int | None = None
            method = ""

            if sim >= 0.88 and src_ok and date_ok:
                priority, method = 1, "judul+sumber+tanggal"
            elif sim >= 0.90 and src_ok:
                priority, method = 2, "judul+sumber"
            elif sim >= 0.90 and date_ok:
                priority, method = 3, "judul+tanggal"
            elif (src_ok or date_ok) and len(matched_combo) >= 2:
                priority, method = 4, f"kombinasi_multikolom(judul+{'+'.join(matched_combo)})"
            elif sim >= 0.85 and cat_ok and sub_ok:
                priority, method = 5, "kombinasi_multikolom(judul+kategori+sub_kategori)"

            if priority is not None:
                if best_match is None or (priority < best_match[0]) or (
                    priority == best_match[0] and sim > best_match[2]
                ):
                    best_match = (priority, ref.index, sim, method)

        if best_match is not None:
            return best_match[1], best_match[3], round(best_match[2], 3)
        return None, "", 0.0

    # Mode kustom (pengguna memilih subset kolom tertentu lewat --match-fields)
    non_link_fields = [f for f in MATCHABLE_FIELDS if f in active_fields and f != "link"]
    if not non_link_fields:
        return None, "", 0.0

    for ref in existing_records:
        all_ok = True
        sim = _title_similarity(candidate.norm_title, ref.norm_title)
        for field_name in non_link_fields:
            if field_name == "judul":
                threshold = 0.90 if len(non_link_fields) > 1 else 0.95
                if sim < threshold:
                    all_ok = False
                    break
            elif field_name == "tanggal_publikasi":
                if not _dates_match(candidate.date_obj, candidate.norm_date, ref.date_obj, ref.norm_date):
                    all_ok = False
                    break
            elif field_name == "sumber":
                if not _sources_match(candidate.norm_source, ref.norm_source):
                    all_ok = False
                    break
            elif field_name == "kategori":
                if not _categories_match(candidate.norm_cat, ref.norm_cat):
                    all_ok = False
                    break
            elif field_name == "sub_kategori":
                if not (candidate.norm_sub and ref.norm_sub and candidate.norm_sub == ref.norm_sub):
                    all_ok = False
                    break
        if all_ok:
            return ref.index, f"kustom({'+'.join(non_link_fields)})", round(sim, 3)

    return None, "", 0.0


def _resolve_existing_status(raw_status: object, assume_uploaded: bool) -> str:
    """
    Tentukan status_upload baris yang sudah ada pada file referensi/master berkelanjutan:
    - Jika assume_uploaded=True: semua baris referensi dianggap sudah diupload ('TRUE').
    - Jika kolom status_upload kosong (mis. arsip upload lama yang belum punya kolom 6): 'TRUE'.
    - Jika secara eksplisit tertulis 'FALSE' pada master berkelanjutan: pertahankan 'FALSE'
      agar berita yang belum diupload tidak keliru berubah menjadi TRUE saat scraping ulang.
    """
    if assume_uploaded:
        return "TRUE"
    cleaned = clean_text(raw_status).upper()
    if cleaned == "FALSE":
        return "FALSE"
    return "TRUE"


def reconcile_articles(
    scraped_rows: list[dict[str, str]],
    existing_rows: list[dict[str, str]],
    match_fields: Iterable[str] = MATCHABLE_FIELDS,
    preserve_old_data: bool = True,
    repair_unmatched_old_categories: bool = True,
    assume_reference_uploaded: bool = False,
) -> ReconcileResult:
    """
    Bandingkan hasil scraping dengan data referensi/master berkelanjutan (mulai September 2024
    hingga 2026+), tandai status_upload (TRUE/FALSE pada kolom 6), validasi/perbaiki kategori
    17 Lapangan Usaha, tanpa menghapus data lama.
    """
    active_fields = {f.strip() for f in match_fields if f.strip() in MATCHABLE_FIELDS}
    if not active_fields:
        active_fields = set(MATCHABLE_FIELDS)
    use_default_tiered = active_fields == set(MATCHABLE_FIELDS)

    total_scraped_raw = len(scraped_rows)
    unique_scraped = deduplicate_scraped_rows(scraped_rows)
    total_scraped_unique = len(unique_scraped)

    # Kumpulkan kolom tambahan (di luar 9 kolom minimal) agar tidak ada data lama yang terhapus.
    # Untuk hasil scraping baru, sertakan kolom ekstra hanya bila berisi nilai (mis. isi_berita dari --fetch-content).
    minimal_set = set(MINIMAL_OUTPUT_COLUMNS)
    extra_cols_order: list[str] = []
    for r in existing_rows:
        for col in r.keys():
            if col and col not in minimal_set and col not in extra_cols_order:
                extra_cols_order.append(col)
    for r in unique_scraped:
        for col, val in r.items():
            if col and col not in minimal_set and col not in extra_cols_order and clean_text(val):
                extra_cols_order.append(col)

    # Salin data lama secara non-destruktif (mendukung file upload murni maupun master berkelanjutan)
    working_existing: list[dict[str, str]] = []
    for raw_row in existing_rows:
        row_copy = {k: clean_text(v) for k, v in copy.deepcopy(raw_row).items()}
        for col in MINIMAL_OUTPUT_COLUMNS:
            row_copy.setdefault(col, "")
        if row_copy["tanggal_publikasi"]:
            row_copy["tanggal_publikasi"] = normalize_date(row_copy["tanggal_publikasi"])
        resolved_status = _resolve_existing_status(
            row_copy.get("status_upload", ""),
            assume_uploaded=assume_reference_uploaded,
        )
        row_copy["status_upload"] = validate_status_upload(resolved_status)
        working_existing.append(row_copy)

    # Bangun indeks pencarian cepat dari data lama
    existing_records: list[_NormalizedRecord] = []
    url_index: dict[str, list[int]] = {}
    title_index: dict[str, list[int]] = {}
    for idx, row in enumerate(working_existing):
        rec = _build_normalized(idx, row)
        existing_records.append(rec)
        if rec.norm_url:
            url_index.setdefault(rec.norm_url, []).append(idx)
        if rec.norm_title:
            title_index.setdefault(rec.norm_title, []).append(idx)

    matched_existing_indices: set[int] = set()
    matched_uploaded_indices: set[int] = set()
    match_details: list[MatchDetail] = []
    new_false_rows: list[dict[str, str]] = []
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for scraped in unique_scraped:
        item = {k: clean_text(v) for k, v in scraped.items()}
        for col in MINIMAL_OUTPUT_COLUMNS:
            item.setdefault(col, "")
        if item["tanggal_publikasi"]:
            item["tanggal_publikasi"] = normalize_date(item["tanggal_publikasi"])
        if not item["tanggal_ambil_data"]:
            item["tanggal_ambil_data"] = now_str

        # Klasifikasikan kandidat hasil scraping ke 17 kategori resmi bila belum terisi valid
        cls_result = classify_article(
            judul=item.get("judul", ""),
            ringkasan=item.get("ringkasan", ""),
            isi_berita=item.get("isi_berita", ""),
        )
        if item.get("kategori", "") not in OFFICIAL_CATEGORIES_SET:
            item["kategori"] = cls_result.kategori
            item["sub_kategori"] = cls_result.sub_kategori
        elif not item.get("sub_kategori", ""):
            item["sub_kategori"] = cls_result.sub_kategori

        candidate_rec = _build_normalized(-1, item)
        matched_idx, method, title_sim = _match_against_existing(
            candidate=candidate_rec,
            existing_records=existing_records,
            url_index=url_index,
            title_index=title_index,
            active_fields=active_fields,
            use_default_tiered=use_default_tiered,
        )

        if matched_idx is not None:
            matched_existing_indices.add(matched_idx)
            old_row = working_existing[matched_idx]

            # Jangan menghapus/menimpa data lama yang sudah ada; lengkapi hanya field kosong yang membantu klasifikasi
            if not old_row.get("ringkasan") and item.get("ringkasan"):
                old_row["ringkasan"] = item["ringkasan"]
            if not old_row.get("isi_berita") and item.get("isi_berita"):
                old_row["isi_berita"] = item["isi_berita"]
            if not old_row.get("sumber") and item.get("sumber"):
                old_row["sumber"] = item["sumber"]
            if not old_row.get("tanggal_publikasi") and item.get("tanggal_publikasi"):
                old_row["tanggal_publikasi"] = item["tanggal_publikasi"]
            if not old_row.get("tanggal_ambil_data"):
                old_row["tanggal_ambil_data"] = item["tanggal_ambil_data"]

            old_row["status_upload"] = validate_status_upload(old_row["status_upload"])
            if old_row["status_upload"] == "TRUE":
                matched_uploaded_indices.add(matched_idx)

            match_details.append(
                MatchDetail(
                    judul_scraping=item.get("judul", ""),
                    link_scraping=item.get("link", ""),
                    judul_lama=old_row.get("judul", ""),
                    link_lama=old_row.get("link", ""),
                    metode_cocok=method,
                    skor_judul=title_sim,
                )
            )
        else:
            # Data baru yang belum pernah diupload -> status_upload = FALSE
            item["status_upload"] = validate_status_upload("FALSE")
            new_false_rows.append(item)

    # Validasi dan perbaikan kategori & sub-kategori pada data lama (Ketentuan #7 & #8)
    category_updates: list[CategoryUpdateEntry] = []
    for idx, old_row in enumerate(working_existing):
        was_matched = idx in matched_existing_indices
        if not was_matched and not repair_unmatched_old_categories:
            continue

        val_res = validate_and_repair_category(
            old_kategori=old_row.get("kategori", ""),
            old_sub_kategori=old_row.get("sub_kategori", ""),
            judul=old_row.get("judul", ""),
            ringkasan=old_row.get("ringkasan", ""),
            isi_berita=old_row.get("isi_berita", ""),
        )
        old_row["kategori"] = val_res.kategori
        old_row["sub_kategori"] = val_res.sub_kategori
        old_row["status_upload"] = validate_status_upload(old_row["status_upload"])

        if val_res.diperbarui:
            category_updates.append(
                CategoryUpdateEntry(
                    judul=old_row.get("judul", ""),
                    link=old_row.get("link", ""),
                    kategori_lama=val_res.kategori_lama,
                    sub_kategori_lama=val_res.sub_kategori_lama,
                    kategori_baru=val_res.kategori,
                    sub_kategori_baru=val_res.sub_kategori,
                    alasan=val_res.alasan,
                    ditemukan_saat_scraping=was_matched,
                )
            )

    # Susun output akhir — Ketentuan #9: JANGAN menghapus data lama!
    if preserve_old_data:
        final_rows = working_existing + new_false_rows
    else:
        matched_rows_only = [
            working_existing[i] for i in sorted(matched_existing_indices)
        ]
        final_rows = matched_rows_only + new_false_rows

    # Pastikan urutan & integritas akhir setiap baris + hitung distribusi kategori & per bulan (2024-2026+)
    distribusi_kategori: dict[str, int] = {}
    distribusi_per_bulan_raw: dict[str, dict[str, int]] = {}
    for row in final_rows:
        status = validate_status_upload(row["status_upload"])
        row["status_upload"] = status
        if row["kategori"] not in OFFICIAL_CATEGORIES_SET:
            fixed = classify_article(
                judul=row.get("judul", ""),
                ringkasan=row.get("ringkasan", ""),
                isi_berita=row.get("isi_berita", ""),
            )
            row["kategori"] = fixed.kategori
            row["sub_kategori"] = fixed.sub_kategori
        distribusi_kategori[row["kategori"]] = distribusi_kategori.get(row["kategori"], 0) + 1

        d_obj = parse_date_obj(row.get("tanggal_publikasi", ""))
        ym_key = d_obj.strftime("%Y-%m") if d_obj is not None else "Tanpa Tanggal"
        bucket = distribusi_per_bulan_raw.setdefault(ym_key, {"total": 0, "TRUE": 0, "FALSE": 0})
        bucket["total"] += 1
        bucket[status] += 1

    distribusi_per_bulan = dict(sorted(distribusi_per_bulan_raw.items()))

    jumlah_true_output = sum(1 for r in final_rows if r["status_upload"] == "TRUE")
    jumlah_false_output = sum(1 for r in final_rows if r["status_upload"] == "FALSE")
    jumlah_cocok_scraping = len(matched_uploaded_indices)
    jumlah_lama_dipertahankan = max(0, jumlah_true_output - jumlah_cocok_scraping)

    stats = ReconcileStats(
        total_data_ditemukan=total_scraped_unique,
        total_scraping_mentah=total_scraped_raw,
        jumlah_data_lama_awal=len(existing_rows),
        jumlah_cocok_scraping_true=jumlah_cocok_scraping,
        jumlah_lama_dipertahankan_true=jumlah_lama_dipertahankan,
        jumlah_data_true=jumlah_true_output,
        jumlah_data_false=jumlah_false_output,
        jumlah_kategori_diperbarui=len(category_updates),
        total_baris_output=len(final_rows),
        distribusi_kategori=distribusi_kategori,
        distribusi_per_bulan=distribusi_per_bulan,
    )

    return ReconcileResult(
        rows=final_rows,
        updated_existing_rows=working_existing,
        new_false_rows=new_false_rows,
        category_updates=category_updates,
        match_details=match_details,
        stats=stats,
        extra_columns=extra_cols_order,
    )
