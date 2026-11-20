"""Generator contoh data pembanding berkelanjutan (September 2024 s.d. 2026) dalam Excel, CSV, dan SQLite."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from config import DATA_DIR, MINIMAL_OUTPUT_COLUMNS

# Contoh data berita Madiun berkelanjutan mulai September 2024 hingga 2026.
# Sebagian baris sengaja memiliki kategori lama / belum sesuai agar fitur validasi & perbaikan
# otomatis ke 17 klasifikasi resmi Lapangan Usaha dapat langsung diverifikasi lintas tahun.
SAMPLE_UPLOADED_2024_2026_ROWS: list[dict[str, str]] = [
    # --- Tahun 2024 (mulai September 2024 dan bulan-bulan berikutnya) ---
    {
        "judul": "Perhutani Serahkan Dana Sharing Produksi Kayu kepada Sejumlah LMDH di Madiun",
        "link": "https://www.perhutani.co.id/perhutani-serahkan-dana-sharing-produksi-kayu-lmdh-madiun-2024",
        "sumber": "Perhutani",
        "tanggal_publikasi": "2024-09-12",
        "ringkasan": "Perhutani KPH Madiun menyerahkan dana sharing produksi kayu jati kepada Lembaga Masyarakat Desa Hutan (LMDH).",
        "status_upload": "TRUE",
        "kategori": "Kehutanan",  # Non-standar -> diperbaiki ke Pertanian, Kehutanan, dan Perikanan
        "sub_kategori": "Hutan",  # Non-baku -> diperbaiki ke Kehutanan dan Penebangan Kayu
        "tanggal_ambil_data": "2024-09-12 10:15:00",
    },
    {
        "judul": "KPU Kota Madiun tetapkan 154.712 pemilih masuk DPT Pilkada 2024",
        "link": "https://madiunkota.go.id/kpu-kota-madiun-tetapkan-154712-pemilih-dpt-pilkada-2024",
        "sumber": "Pemerintah Kota Madiun",
        "tanggal_publikasi": "2024-09-20",
        "ringkasan": "KPU Kota Madiun resmi menetapkan Daftar Pemilih Tetap (DPT) Pilkada 2024 sebanyak 154.712 pemilih.",
        "status_upload": "TRUE",
        "kategori": "Pemerintahan",  # Nama lama -> Administrasi Pemerintahan
        "sub_kategori": "",  # Kosong -> Pemerintahan Umum dan Kebijakan Publik
        "tanggal_ambil_data": "2024-09-20 14:20:00",
    },
    {
        "judul": "5 Orang Jadi Tersangka Korupsi Proyek Talud Rp 121 Juta di Madiun",
        "link": "https://www.detik.com/jatim/hukum-dan-kriminal/d-7550123/5-orang-jadi-tersangka-korupsi-proyek-talud-madiun",
        "sumber": "detikcom",
        "tanggal_publikasi": "2024-09-20",
        "ringkasan": "Kejaksaan Negeri Kabupaten Madiun menetapkan 5 tersangka kasus korupsi proyek talud senilai Rp 121 juta.",
        "status_upload": "TRUE",
        "kategori": "Konstruksi",  # Nama resmi, tetapi salah semantik -> Administrasi Pemerintahan
        "sub_kategori": "Konstruksi Jalan, Jembatan, dan Infrastruktur",
        "tanggal_ambil_data": "2024-09-20 16:00:00",
    },
    {
        "judul": "Festival Manco Madiun 2024 Sukses Digelar, Perayaan Budaya dan Peluncuran Pasar UMKM Kreatif",
        "link": "https://madiunkab.go.id/festival-manco-madiun-2024-sukses-digelar",
        "sumber": "madiunkab.go.id",
        "tanggal_publikasi": "2024-09-09",
        "ringkasan": "Pemerintah Kabupaten Madiun menggelar Festival Manco 2024 sebagai perayaan seni budaya dan promosi wisata daerah.",
        "status_upload": "TRUE",
        "kategori": "Pariwisata",  # Nama non-standar -> Jasa Lainnya
        "sub_kategori": "Budaya",
        "tanggal_ambil_data": "2024-09-09 11:30:00",
    },
    {
        "judul": "PT INKA Madiun Kirim Rangkaian Kereta Produksi Baru untuk Peremajaan Armada Nasional",
        "link": "https://radarmadiun.jawapos.com/ekonomi/2024/11/14/pt-inka-madiun-kirim-rangkaian-kereta-baru",
        "sumber": "Radar Madiun",
        "tanggal_publikasi": "2024-11-14",
        "ringkasan": "Pabrik manufaktur PT INKA di Kota Madiun merampungkan produksi gerbong kereta dan trainset generasi baru.",
        "status_upload": "TRUE",
        "kategori": "Pertanian, Kehutanan, dan Perikanan",  # Salah konten -> Industri Pengolahan / Industri Alat Angkutan
        "sub_kategori": "Tanaman Pangan",
        "tanggal_ambil_data": "2024-11-14 09:45:00",
    },
    # --- Tahun 2025 ---
    {
        "judul": "KAI Daop 7 Madiun Catat Lonjakan Penumpang Kereta Api Saat Libur Lebaran 2025",
        "link": "https://jatim.antaranews.com/berita/2025/04/05/kai-daop-7-madiun-lonjakan-penumpang-kereta-2025",
        "sumber": "Antara Jatim",
        "tanggal_publikasi": "2025-04-05",
        "ringkasan": "PT KAI Daop 7 Madiun melayani puluhan ribu penumpang kereta api di Stasiun Madiun selama masa angkutan Lebaran 2025.",
        "status_upload": "TRUE",
        "kategori": "Transportasi dan Pergudangan",  # Sudah benar & baku
        "sub_kategori": "Angkutan Rel",
        "tanggal_ambil_data": "2025-04-05 15:10:00",
    },
    {
        "judul": "RSUD dr Soedono Madiun Luncurkan Layanan Kesehatan Terpadu Penanganan Stunting",
        "link": "https://madiuntoday.id/2025/06/11/rsud-dr-soedono-layanan-kesehatan-stunting",
        "sumber": "MadiunToday",
        "tanggal_publikasi": "2025-06-11",
        "ringkasan": "RSUD dr Soedono bersama Dinas Kesehatan dan Puskesmas memperkuat layanan kesehatan ibu dan anak untuk menekan stunting.",
        "status_upload": "TRUE",
        "kategori": "Jasa Kesehatan dan Kegiatan Sosial",  # Sub-kategori kosong -> dilengkapi ke Jasa Kesehatan
        "sub_kategori": "",
        "tanggal_ambil_data": "2025-06-11 08:30:00",
    },
    {
        "judul": "Operasi Pasar Murah di Pasar Besar Madiun Jaga Stabilitas Harga Beras dan Sembako",
        "link": "https://radarmadiun.jawapos.com/ekonomi/2025/08/18/operasi-pasar-murah-pasar-besar-madiun",
        "sumber": "Radar Madiun",
        "tanggal_publikasi": "2025-08-18",
        "ringkasan": "Pemkot Madiun menggelar operasi pasar murah bahan pokok untuk menekan inflasi harga beras, cabai, dan minyak goreng.",
        "status_upload": "TRUE",
        "kategori": "Perdagangan Besar dan Eceran",  # Sudah benar & baku
        "sub_kategori": "Perdagangan Besar dan Eceran (Bukan Mobil dan Motor)",
        "tanggal_ambil_data": "2025-08-18 12:00:00",
    },
    # --- Tahun 2026 ---
    {
        "judul": "PDAM Tirta Taman Sari Madiun Tingkatkan Distribusi Air Bersih dan Pengelolaan Bank Sampah",
        "link": "https://madiuntoday.id/2026/03/22/pdam-tirta-taman-sari-air-bersih-bank-sampah",
        "sumber": "MadiunToday",
        "tanggal_publikasi": "2026-03-22",
        "ringkasan": "Perumdam Tirta Taman Sari memperluas jaringan pipa air bersih dan pengelolaan bank sampah warga Kota Madiun.",
        "status_upload": "TRUE",
        "kategori": "Jasa Keuangan dan Asuransi",  # Salah terkecoh kata 'bank' -> Pengadaan Air, Pengelolaan Sampah...
        "sub_kategori": "Jasa Perantara Keuangan (Perbankan)",
        "tanggal_ambil_data": "2026-03-22 10:00:00",
    },
    {
        "judul": "PLN UP3 Madiun Pastikan Keandalan Pasokan Listrik dan Perluas Layanan SPKLU 2026",
        "link": "https://surabaya.kompas.com/read/2026/07/25/pln-up3-madiun-keandalan-listrik-spklu",
        "sumber": "Kompas",
        "tanggal_publikasi": "2026-07-25",
        "ringkasan": "PLN UP3 Madiun melakukan pemeliharaan gardu induk untuk menjaga pasokan listrik dan menambah titik SPKLU.",
        "status_upload": "TRUE",
        "kategori": "Pengadaan Listrik dan Gas",  # Sudah benar & baku
        "sub_kategori": "Ketenagalistrikan",
        "tanggal_ambil_data": "2026-07-25 13:40:00",
    },
    {
        "judul": "Ajak Warga Kembangkan Budidaya Cabai untuk Mendukung Kebutuhan Pangan",
        "link": "https://tribratanews.madiun.jatim.polri.go.id/budidaya-cabai-kebutuhan-pangan-2026",
        "sumber": "Tribratanews Polres Madiun",
        "tanggal_publikasi": "2026-11-20",
        "ringkasan": "Bhabinkamtibmas mengajak warga Madiun mengembangkan budidaya cabai hortikultura untuk mendukung kebutuhan pangan.",
        "status_upload": "TRUE",
        "kategori": "Pertanian",  # Nama lama -> Pertanian, Kehutanan, dan Perikanan / Tanaman Hortikultura
        "sub_kategori": "Hortikultura",
        "tanggal_ambil_data": "2026-11-20 08:00:00",
    },
    {
        "judul": "974 WNA Tinggal di Madiun Raya, WN Malaysia Terbanyak",
        "link": "https://kumparan.com/berita-terkini/974-wna-tinggal-di-madiun-raya-wn-malaysia-terbanyak",
        "sumber": "kumparan",
        "tanggal_publikasi": "2026-11-19",
        "ringkasan": "Kantor Imigrasi Madiun mencatat 974 WNA tinggal di wilayah Madiun Raya dengan jumlah terbanyak dari Malaysia.",
        "status_upload": "TRUE",
        "kategori": "Administrasi Pemerintahan",  # Sudah benar & baku
        "sub_kategori": "Pemerintahan Umum dan Kebijakan Publik",
        "tanggal_ambil_data": "2026-11-19 16:00:00",
    },
]

# Alias kompatibilitas untuk pengujian
SAMPLE_SEPTEMBER_2024_ROWS = SAMPLE_UPLOADED_2024_2026_ROWS


def generate_sample_files(target_dir: str | Path = DATA_DIR) -> tuple[Path, Path, Path]:
    """Buat contoh file data pembanding berkelanjutan 2024-2026 (Excel, CSV, dan SQLite)."""
    out_dir = Path(target_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    xlsx_path = out_dir / "contoh_data_upload_2024_2026.xlsx"
    csv_path = out_dir / "contoh_data_upload_2024_2026.csv"
    db_path = out_dir / "contoh_data_upload_2024_2026.db"

    # 1. Excel (.xlsx)
    wb = Workbook()
    ws = wb.active
    ws.title = "Data_Upload_2024_2026"
    ws.append(MINIMAL_OUTPUT_COLUMNS)

    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    for c in range(1, len(MINIMAL_OUTPUT_COLUMNS) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in SAMPLE_UPLOADED_2024_2026_ROWS:
        ws.append([row.get(col, "") for col in MINIMAL_OUTPUT_COLUMNS])

    ws.freeze_panes = "A2"
    wb.save(xlsx_path)

    # 2. CSV (.csv)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(MINIMAL_OUTPUT_COLUMNS)
        for row in SAMPLE_UPLOADED_2024_2026_ROWS:
            writer.writerow([row.get(col, "") for col in MINIMAL_OUTPUT_COLUMNS])

    # 3. SQLite (.db)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cols_sql = ", ".join(f'"{c}" TEXT' for c in MINIMAL_OUTPUT_COLUMNS)
        cur.execute(f"CREATE TABLE berita_madiun ({cols_sql})")
        placeholders = ", ".join("?" for _ in MINIMAL_OUTPUT_COLUMNS)
        for row in SAMPLE_UPLOADED_2024_2026_ROWS:
            cur.execute(
                f"INSERT INTO berita_madiun VALUES ({placeholders})",
                [row.get(col, "") for col in MINIMAL_OUTPUT_COLUMNS],
            )
        conn.commit()
    finally:
        conn.close()

    return xlsx_path, csv_path, db_path


if __name__ == "__main__":
    x, c, d = generate_sample_files()
    print(f"Contoh data berkelanjutan 2024-2026 berhasil dibuat:\n- {x}\n- {c}\n- {d}")
