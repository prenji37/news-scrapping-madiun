"""Pengujian menyeluruh seluruh 12 ketentuan & operasional berkelanjutan 2024-2026+."""

from __future__ import annotations

import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from config import MINIMAL_OUTPUT_COLUMNS, OFFICIAL_CATEGORIES, STATUS_UPLOAD_COLUMN_INDEX
from core.classifier import classify_article, validate_and_repair_category
from core.connectors import (
    detect_source_type,
    load_from_csv,
    load_from_database,
    load_from_directory,
    load_from_excel,
    load_reference_data,
    parse_google_sheet_url,
    sync_to_sqlite,
)
from core.exporter import export_csv, export_excel
from core.matcher import reconcile_articles
from core.normalizer import (
    normalize_date,
    normalize_title,
    normalize_url,
    validate_status_upload,
)
from data.sample_generator import SAMPLE_UPLOADED_2024_2026_ROWS, generate_sample_files
from scraper.google_news import iter_month_windows, parse_google_news_rss_xml


class TestWebScraperMadiun(unittest.TestCase):
    def test_column_6_is_status_upload_and_strict_values(self) -> None:
        self.assertEqual(MINIMAL_OUTPUT_COLUMNS[STATUS_UPLOAD_COLUMN_INDEX], "status_upload")
        self.assertEqual(STATUS_UPLOAD_COLUMN_INDEX, 5)  # Kolom 6 (1-indexed)
        self.assertEqual(validate_status_upload("true"), "TRUE")
        self.assertEqual(validate_status_upload(False), "FALSE")
        for bad in ("YA", "TIDAK", "1", "", "PENDING"):
            with self.assertRaises(ValueError):
                validate_status_upload(bad)

    def test_exact_17_official_categories_coverage(self) -> None:
        self.assertEqual(len(OFFICIAL_CATEGORIES), 17)
        samples = [
            ("Petani Madiun Panen Raya Padi dan Terima Pupuk Subsidi", "Pertanian, Kehutanan, dan Perikanan"),
            ("Polisi Tertibkan Tambang Pasir Galian C Ilegal di Kabupaten Madiun", "Pertambangan dan Penggalian"),
            ("PT INKA Madiun Produksi Gerbong Kereta Ekspor dan Trainset Baru", "Industri Pengolahan"),
            ("PLN UP3 Madiun Pastikan Pasokan Listrik dan Layanan SPKLU Aman", "Pengadaan Listrik dan Gas"),
            ("PDAM Tirta Taman Sari Perluas Air Bersih dan Bank Sampah TPA Winongo", "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang"),
            ("Dinas PUPR Lakukan Perbaikan Jalan dan Pembangunan Jembatan di Madiun", "Konstruksi"),
            ("Operasi Pasar Murah di Pasar Besar Madiun Tekan Harga Beras dan Sembako", "Perdagangan Besar dan Eceran"),
            ("KAI Daop 7 Madiun Tambah Jadwal Kereta Api di Stasiun Madiun", "Transportasi dan Pergudangan"),
            ("Okupansi Hotel Meningkat Pesat Saat Festival Kuliner Nasi Pecel Madiun", "Akomodasi dan Makan Minum"),
            ("Diskominfo Madiun Perluas Wifi Gratis dan Transformasi Digital Smart City", "Informasi dan Komunikasi"),
            ("Bank Jatim dan OJK Dorong Penyaluran KUR serta Transaksi QRIS di Madiun", "Jasa Keuangan dan Asuransi"),
            ("Developer Perumahan Gelar Pameran Properti dan KPR Rumah Subsidi di Madiun", "Real Estate"),
            ("Kantor Konsultan dan Event Organizer Madiun Gelar Pelatihan Jasa Perusahaan", "Jasa Perusahaan"),
            ("KPU Kota Madiun Tetapkan DPT Pilkada dan DPRD Bahas APBD 2025", "Administrasi Pemerintahan"),
            ("UNIPMA dan Politeknik Negeri Madiun Buka Beasiswa Kuliah Mahasiswa Baru", "Jasa Pendidikan"),
            ("RSUD dr Soedono dan Puskesmas Madiun Perkuat Layanan Kesehatan Stunting", "Jasa Kesehatan dan Kegiatan Sosial"),
            ("Pariwisata Pahlawan Street Center dan Festival Seni Budaya Pencak Silat Madiun", "Jasa Lainnya"),
        ]
        for title, expected_cat in samples:
            res = classify_article(judul=title)
            self.assertEqual(
                res.kategori,
                expected_cat,
                f"Judul '{title}' seharusnya '{expected_cat}', tetapi dapat '{res.kategori}'",
            )

    def test_normalizer_url_date_title(self) -> None:
        u1 = normalize_url("http://www.radarmadiun.jawapos.com/berita/123/?utm_source=fb&oc=5")
        u2 = normalize_url("https://radarmadiun.jawapos.com/berita/123")
        self.assertEqual(u1, u2)

        self.assertEqual(normalize_date("15 September 2024"), "2024-09-15")
        self.assertEqual(normalize_date("15/09/2024"), "2024-09-15")
        self.assertEqual(normalize_date("Sun, 15 Sep 2024 07:00:00 GMT"), "2024-09-15")

        t1 = normalize_title("KPU Kota Madiun Tetapkan DPT - Pemerintah Kota Madiun", source="Pemerintah Kota Madiun")
        t2 = normalize_title("KPU Kota Madiun Tetapkan DPT")
        self.assertEqual(t1, t2)

    def test_continuous_monthly_windows_2024_to_2026(self) -> None:
        windows = iter_month_windows("2024-09", "2026-12")
        self.assertEqual(len(windows), 28)  # 4 bulan 2024 + 12 bulan 2025 + 12 bulan 2026
        self.assertEqual(windows[0], ("2024-09", "2024-09-01", "2024-10-01"))
        self.assertEqual(windows[3], ("2024-12", "2024-12-01", "2025-01-01"))
        self.assertEqual(windows[4], ("2025-01", "2025-01-01", "2025-02-01"))
        self.assertEqual(windows[-1], ("2026-12", "2026-12-01", "2027-01-01"))

    def test_category_repair_semantic_and_legacy(self) -> None:
        # 1) Nama kategori lama non-standar
        r1 = validate_and_repair_category(
            old_kategori="Kehutanan",
            old_sub_kategori="Hutan",
            judul="Perhutani Serahkan Dana Sharing Produksi Kayu kepada LMDH di Madiun",
        )
        self.assertTrue(r1.diperbarui)
        self.assertEqual(r1.kategori, "Pertanian, Kehutanan, dan Perikanan")
        self.assertEqual(r1.sub_kategori, "Kehutanan dan Penebangan Kayu")

        # 2) Kategori lama valid secara nama, tetapi SALAH secara konten (PT INKA dilabeli Pertanian)
        r2 = validate_and_repair_category(
            old_kategori="Pertanian, Kehutanan, dan Perikanan",
            old_sub_kategori="Tanaman Pangan",
            judul="PT INKA Madiun Kirim Rangkaian Kereta Produksi Baru",
            ringkasan="Pabrik manufaktur PT INKA merampungkan produksi gerbong kereta.",
        )
        self.assertTrue(r2.diperbarui)
        self.assertEqual(r2.kategori, "Industri Pengolahan")
        self.assertEqual(r2.sub_kategori, "Industri Alat Angkutan")

        # 3) Disambiguasi 'bank sampah' (tidak boleh terkecoh menjadi Jasa Keuangan)
        r3 = validate_and_repair_category(
            old_kategori="Jasa Keuangan dan Asuransi",
            old_sub_kategori="Jasa Perantara Keuangan (Perbankan)",
            judul="PDAM Tirta Taman Sari Madiun Tingkatkan Air Bersih dan Pengelolaan Bank Sampah",
        )
        self.assertTrue(r3.diperbarui)
        self.assertEqual(r3.kategori, "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang")

        # 4) Sudah benar & baku -> tidak diperbarui
        r4 = validate_and_repair_category(
            old_kategori="Pengadaan Listrik dan Gas",
            old_sub_kategori="Ketenagalistrikan",
            judul="PLN UP3 Madiun Pastikan Keandalan Pasokan Listrik dan SPKLU",
        )
        self.assertFalse(r4.diperbarui)

    def test_reconcile_continuous_2024_2026_and_incremental_false_preservation(self) -> None:
        existing = [dict(r) for r in SAMPLE_UPLOADED_2024_2026_ROWS]
        # Tambahkan kolom ekstra kustom pada data lama untuk uji Ketentuan #9 (tidak terhapus)
        existing[0]["catatan_lama"] = "Data Arsip Sep 2024"
        # Simulasikan 1 baris master berkelanjutan dari scraping kemarin yang masih FALSE (belum diupload)
        existing.append(
            {
                "judul": "Pemkot Madiun Bangun Jalur Drainase dan Perbaikan Jalan Baru 2026",
                "link": "https://example.com/drainase-madiun-2026",
                "sumber": "MadiunToday",
                "tanggal_publikasi": "2026-11-18",
                "ringkasan": "Dinas PUPR melaksanakan proyek pembangunan drainase dan perbaikan jalan.",
                "status_upload": "FALSE",
                "kategori": "Konstruksi",
                "sub_kategori": "Konstruksi Jalan, Jembatan, dan Infrastruktur",
                "tanggal_ambil_data": "2026-11-18 10:00:00",
            }
        )

        scraped = [
            # 1. Cocok data 2024 lewat URL (UTM berbeda)
            {
                "judul": "PT INKA Madiun Kirim Rangkaian Kereta Produksi Baru - Radar Madiun",
                "link": "http://www.radarmadiun.jawapos.com/ekonomi/2024/11/14/pt-inka-madiun-kirim-rangkaian-kereta-baru/?utm_source=google",
                "sumber": "Radar Madiun",
                "tanggal_publikasi": "14 November 2024",
                "ringkasan": "Pabrik manufaktur PT INKA Madiun kirim trainset baru.",
                "tanggal_ambil_data": "2026-11-20 09:00:00",
            },
            # 2. Cocok data 2026 yang sudah TRUE lewat judul + sumber + tanggal (link Google News)
            {
                "judul": "Ajak Warga Kembangkan Budidaya Cabai untuk Mendukung Kebutuhan Pangan",
                "link": "https://news.google.com/rss/articles/FAKE_TOKEN_2026_A",
                "sumber": "Tribratanews Polres Madiun",
                "tanggal_publikasi": "2026-11-20",
                "ringkasan": "Budidaya cabai hortikultura di Madiun.",
                "tanggal_ambil_data": "2026-11-20 09:00:00",
            },
            # 3. Cocok dengan baris master kemarin yang masih FALSE -> harus TETAP FALSE & tidak duplikat!
            {
                "judul": "Pemkot Madiun Bangun Jalur Drainase dan Perbaikan Jalan Baru 2026",
                "link": "https://example.com/drainase-madiun-2026?utm_campaign=rss",
                "sumber": "MadiunToday",
                "tanggal_publikasi": "2026-11-18",
                "ringkasan": "Pembangunan drainase dan perbaikan jalan oleh PUPR.",
                "tanggal_ambil_data": "2026-11-20 09:00:00",
            },
            # 4. Berita BARU 2026 yang belum ada di arsip -> FALSE
            {
                "judul": "Bank Jatim Cabang Madiun Salurkan KUR UMKM Tahun 2026",
                "link": "https://example.com/kur-bank-jatim-madiun-2026",
                "sumber": "Radar Madiun",
                "tanggal_publikasi": "2026-11-20",
                "ringkasan": "Bank Jatim memperluas pembiayaan Kredit Usaha Rakyat bagi pelaku usaha di Madiun.",
                "tanggal_ambil_data": "2026-11-20 09:00:00",
            },
            # 5. Duplikat internal berita BARU #4 -> harus dideduplikasi!
            {
                "judul": "Bank Jatim Cabang Madiun Salurkan KUR UMKM Tahun 2026",
                "link": "https://example.com/kur-bank-jatim-madiun-2026?oc=5",
                "sumber": "Radar Madiun",
                "tanggal_publikasi": "2026-11-20",
                "ringkasan": "Bank Jatim memperluas pembiayaan Kredit Usaha Rakyat bagi pelaku usaha di Kota Madiun.",
                "tanggal_ambil_data": "2026-11-20 09:00:00",
            },
        ]

        result = reconcile_articles(scraped_rows=scraped, existing_rows=existing)

        # Total scraping unik = 4 (dari 5 mentah)
        self.assertEqual(result.stats.total_scraping_mentah, 5)
        self.assertEqual(result.stats.total_data_ditemukan, 4)
        # 2 cocok data sudah diupload (TRUE)
        self.assertEqual(result.stats.jumlah_cocok_scraping_true, 2)
        # 12 baris awal TRUE + 1 baris awal FALSE (tetap FALSE, tidak duplikat) + 1 baris baru FALSE = 14 total!
        self.assertEqual(result.stats.jumlah_data_true, 12)
        self.assertEqual(result.stats.jumlah_data_false, 2)
        self.assertEqual(result.stats.total_baris_output, 14)
        # 8 baris dari 12 contoh 2024-2026 memiliki kategori/sub-kategori lama/keliru -> diperbaiki semua!
        self.assertEqual(result.stats.jumlah_kategori_diperbarui, 8)
        # Distribusi per bulan mencakup rentang 2024-09, 2025, hingga 2026-11
        self.assertIn("2024-09", result.stats.distribusi_per_bulan)
        self.assertIn("2025-04", result.stats.distribusi_per_bulan)
        self.assertIn("2026-11", result.stats.distribusi_per_bulan)
        self.assertEqual(result.rows[0].get("catatan_lama"), "Data Arsip Sep 2024")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            csv_file = export_csv(result, tmp_dir / "hasil.csv")
            xlsx_file = export_excel(result, tmp_dir / "hasil.xlsx")

            with csv_file.open("r", encoding="utf-8-sig", newline="") as f:
                rows_csv = list(csv.reader(f))
            self.assertEqual(rows_csv[0][5], "status_upload")
            self.assertEqual(len(rows_csv) - 1, 14)
            for r in rows_csv[1:]:
                self.assertIn(r[5], ("TRUE", "FALSE"))
                self.assertIn(r[6], OFFICIAL_CATEGORIES)

            wb = load_workbook(xlsx_file)
            self.assertEqual(wb.sheetnames, ["Data_Berita", "Laporan_Ringkasan", "Log_Perubahan_Kategori"])
            ws = wb["Data_Berita"]
            self.assertEqual(ws.cell(1, 6).value, "status_upload")
            self.assertEqual(ws.max_row - 1, 14)
            for r_idx in range(2, ws.max_row + 1):
                self.assertIn(ws.cell(r_idx, 6).value, ("TRUE", "FALSE"))
                self.assertIn(ws.cell(r_idx, 7).value, OFFICIAL_CATEGORIES)
            wb.close()

    def test_connectors_excel_multisheet_directory_csv_sqlite_and_gsheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            xlsx_p, csv_p, db_p = generate_sample_files(tmp_dir)

            self.assertEqual(detect_source_type(str(xlsx_p)), "excel")
            self.assertEqual(detect_source_type(str(csv_p)), "csv")
            self.assertEqual(detect_source_type(str(tmp_dir)), "directory")
            self.assertEqual(detect_source_type(f"sqlite:///{db_p}"), "database")
            self.assertEqual(
                detect_source_type("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit#gid=12345"),
                "gsheet",
            )

            sid, gid = parse_google_sheet_url(
                "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit#gid=98765"
            )
            self.assertEqual(sid, "1AbCdEfGhIjKlMnOpQrStUvWxYz")
            self.assertEqual(gid, "98765")

            rows_x = load_from_excel(xlsx_p)
            rows_c = load_from_csv(csv_p)
            rows_db = load_from_database(f"sqlite:///{db_p}", table_name="berita_madiun")
            self.assertEqual(len(rows_x), 12)
            self.assertEqual(len(rows_c), 12)
            self.assertEqual(len(rows_db), 12)

            # Uji multi-sheet Excel (tab bulanan 2024 & 2026 + sheet laporan yang harus dilewati)
            multi_xlsx = tmp_dir / "arsip_2024_2026.xlsx"
            wb = Workbook()
            ws1 = wb.active
            ws1.title = "Sep_2024"
            ws1.append(["Judul Berita", "URL berita", "Sumber/Media", "Tanggal Publikasi", "Ringkasan", "Status Upload", "Kategori", "Sub Kategori"])
            ws1.append(["Berita Sep 2024", "https://example.com/2024-09", "Radar Madiun", "10 September 2024", "Ringkasan 2024", "TRUE", "Pertanian", "Padi"])
            ws2 = wb.create_sheet("Nov_2026")
            ws2.append(["judul", "link", "sumber", "tanggal_publikasi", "ringkasan", "status_upload", "kategori", "sub_kategori"])
            ws2.append(["Berita Nov 2026", "https://example.com/2026-11", "MadiunToday", "2026-11-20", "Ringkasan 2026", "TRUE", "Konstruksi", "Konstruksi Gedung"])
            ws_skip = wb.create_sheet("Laporan_Ringkasan")
            ws_skip.append(["Metrik Laporan", "Jumlah"])
            ws_skip.append(["Total", 2])
            wb.save(multi_xlsx)

            loaded_multi = load_from_excel(multi_xlsx, all_sheets=True)
            self.assertEqual(len(loaded_multi), 2)
            self.assertEqual(loaded_multi[0]["tanggal_publikasi"], "2024-09-10")
            self.assertEqual(loaded_multi[1]["tanggal_publikasi"], "2026-11-20")

            # Uji folder arsip bulanan (load_from_directory / load_reference_data pada direktori)
            archive_dir = tmp_dir / "arsip_bulanan"
            archive_dir.mkdir()
            wb.save(archive_dir / "2024_2026.xlsx")
            (archive_dir / "2025_05.csv").write_text(
                "judul;link;sumber;tanggal_publikasi;ringkasan;status_upload;kategori;sub_kategori\n"
                "Berita Mei 2025;https://example.com/2025-05;Kompas;2025-05-15;Ringkasan 2025;TRUE;Pendidikan;Sekolah\n",
                encoding="utf-8",
            )
            loaded_dir = load_reference_data(str(archive_dir), all_sheets=True)
            self.assertEqual(len(loaded_dir), 3)

            # Uji sinkronisasi non-destruktif SQLite (UPDATE baris lama + INSERT 1 baris baru, ZERO delete)
            rec = reconcile_articles(
                scraped_rows=[
                    {
                        "judul": "Berita Baru Uji SQLite Madiun 2026 tentang RSUD Sogaten",
                        "link": "https://example.com/rsud-sogaten-baru-2026",
                        "sumber": "MadiunToday",
                        "tanggal_publikasi": "2026-11-20",
                        "ringkasan": "RSUD Sogaten membuka poli layanan kesehatan baru.",
                        "tanggal_ambil_data": "2026-11-20 09:30:00",
                    }
                ],
                existing_rows=rows_db,
            )
            sync_to_sqlite(f"sqlite:///{db_p}", rec.updated_existing_rows, rec.new_false_rows)

            conn = sqlite3.connect(str(db_p))
            try:
                cur = conn.cursor()
                total_after = cur.execute("SELECT COUNT(*) FROM berita_madiun").fetchone()[0]
                true_after = cur.execute("SELECT COUNT(*) FROM berita_madiun WHERE status_upload = 'TRUE'").fetchone()[0]
                false_after = cur.execute("SELECT COUNT(*) FROM berita_madiun WHERE status_upload = 'FALSE'").fetchone()[0]
                self.assertEqual(total_after, 13)
                self.assertEqual(true_after, 12)
                self.assertEqual(false_after, 1)
            finally:
                conn.close()

    def test_parse_google_news_rss_xml(self) -> None:
        sample_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><item>
            <title>Panen Raya Padi di Kabupaten Madiun Meningkat - Radar Madiun</title>
            <link>https://news.google.com/rss/articles/ABC123?oc=5</link>
            <pubDate>Thu, 12 Sep 2024 07:00:00 GMT</pubDate>
            <description>&lt;a href="https://news.google.com/rss/articles/ABC123"&gt;Panen Raya Padi di Kabupaten Madiun Meningkat&lt;/a&gt;&amp;nbsp;&lt;font&gt;Radar Madiun&lt;/font&gt;</description>
            <source url="https://radarmadiun.jawapos.com">Radar Madiun</source>
        </item></channel></rss>"""
        parsed = parse_google_news_rss_xml(sample_xml, scraped_at="2026-11-20 09:00:00")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["judul"], "Panen Raya Padi di Kabupaten Madiun Meningkat")
        self.assertEqual(parsed[0]["sumber"], "Radar Madiun")
        self.assertEqual(parsed[0]["tanggal_publikasi"], "2024-09-12")


if __name__ == "__main__":
    unittest.main(verbosity=2)
