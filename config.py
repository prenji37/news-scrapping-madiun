"""Konfigurasi utama Web Scraper Berita Madiun & Klasifikasi 17 Lapangan Usaha (PDRB/KBLI)."""

from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"

# Urutan kolom minimal WAJIB — Kolom 6 (index 5) HARUS bernama 'status_upload'
MINIMAL_OUTPUT_COLUMNS: list[str] = [
    "judul",
    "link",
    "sumber",
    "tanggal_publikasi",
    "ringkasan",
    "status_upload",  # Kolom 6 (1-indexed) / Kolom F di Excel — HANYA TRUE atau FALSE
    "kategori",
    "sub_kategori",
    "tanggal_ambil_data",
]

STATUS_UPLOAD_COLUMN_INDEX: int = 5  # 0-indexed (Kolom 6)
ALLOWED_STATUS_VALUES: tuple[str, str] = ("TRUE", "FALSE")

# Daftar resmi 17 kategori Lapangan Usaha sesuai ketentuan (exact string match)
OFFICIAL_CATEGORIES: list[str] = [
    "Pertanian, Kehutanan, dan Perikanan",
    "Pertambangan dan Penggalian",
    "Industri Pengolahan",
    "Pengadaan Listrik dan Gas",
    "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang",
    "Konstruksi",
    "Perdagangan Besar dan Eceran",
    "Transportasi dan Pergudangan",
    "Akomodasi dan Makan Minum",
    "Informasi dan Komunikasi",
    "Jasa Keuangan dan Asuransi",
    "Real Estate",
    "Jasa Perusahaan",
    "Administrasi Pemerintahan",
    "Jasa Pendidikan",
    "Jasa Kesehatan dan Kegiatan Sosial",
    "Jasa Lainnya",
]

OFFICIAL_CATEGORIES_SET: set[str] = set(OFFICIAL_CATEGORIES)

# Daftar sub-kategori baku untuk masing-masing 17 kategori (mengacu klasifikasi PDRB BPS)
CATEGORY_SUBCATEGORIES: dict[str, list[str]] = {
    "Pertanian, Kehutanan, dan Perikanan": [
        "Tanaman Pangan",
        "Tanaman Hortikultura",
        "Tanaman Perkebunan",
        "Peternakan",
        "Jasa Pertanian dan Perburuan",
        "Kehutanan dan Penebangan Kayu",
        "Perikanan",
    ],
    "Pertambangan dan Penggalian": [
        "Pertambangan Minyak, Gas, dan Panas Bumi",
        "Pertambangan Batubara dan Lignit",
        "Pertambangan Bijih Logam",
        "Pertambangan dan Penggalian Lainnya",
    ],
    "Industri Pengolahan": [
        "Industri Makanan dan Minuman",
        "Industri Alat Angkutan",
        "Industri Tekstil dan Pakaian Jadi",
        "Industri Kayu, Furnitur, dan Kerajinan",
        "Industri Pengolahan Tembakau",
        "Industri Kimia, Farmasi, dan Karet",
        "Industri Logam, Mesin, dan Elektronik",
        "Industri Pengolahan Lainnya",
    ],
    "Pengadaan Listrik dan Gas": [
        "Ketenagalistrikan",
        "Pengadaan Gas dan Produksi Es",
    ],
    "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang": [
        "Pengadaan Air",
        "Pengelolaan Sampah, Limbah, dan Daur Ulang",
    ],
    "Konstruksi": [
        "Konstruksi Gedung",
        "Konstruksi Jalan, Jembatan, dan Infrastruktur",
        "Konstruksi Khusus dan Perumahan",
    ],
    "Perdagangan Besar dan Eceran": [
        "Perdagangan Mobil, Sepeda Motor, dan Reparasinya",
        "Perdagangan Besar dan Eceran (Bukan Mobil dan Motor)",
    ],
    "Transportasi dan Pergudangan": [
        "Angkutan Rel",
        "Angkutan Darat",
        "Angkutan Udara",
        "Angkutan Sungai, Danau, dan Laut",
        "Pergudangan dan Jasa Penunjang Angkutan",
    ],
    "Akomodasi dan Makan Minum": [
        "Penyediaan Akomodasi",
        "Penyediaan Makan Minum",
    ],
    "Informasi dan Komunikasi": [
        "Telekomunikasi dan Internet",
        "Teknologi Informasi dan Digitalisasi",
        "Penyiaran, Penerbitan, dan Media",
    ],
    "Jasa Keuangan dan Asuransi": [
        "Jasa Perantara Keuangan (Perbankan)",
        "Asuransi dan Dana Pensiun",
        "Jasa Keuangan Lainnya",
    ],
    "Real Estate": [
        "Pengembangan dan Jual Beli Properti",
        "Persewaan dan Pengelolaan Properti",
    ],
    "Jasa Perusahaan": [
        "Jasa Profesional, Ilmiah, dan Teknis",
        "Jasa Persewaan dan Penunjang Usaha",
    ],
    "Administrasi Pemerintahan": [
        "Pemerintahan Umum dan Kebijakan Publik",
        "Pertahanan, Keamanan, dan Ketertiban",
        "Jaminan Sosial Wajib",
    ],
    "Jasa Pendidikan": [
        "Pendidikan Dasar dan Menengah",
        "Pendidikan Tinggi",
        "Pendidikan Nonformal dan Pelatihan",
    ],
    "Jasa Kesehatan dan Kegiatan Sosial": [
        "Jasa Kesehatan",
        "Kegiatan Sosial",
    ],
    "Jasa Lainnya": [
        "Kesenian, Hiburan, dan Rekreasi",
        "Jasa Reparasi dan Perorangan Lainnya",
        "Kegiatan Organisasi dan Keagamaan",
    ],
}

# Pemetaan alias nama kolom agar file lama (September 2024) dengan variasi header tetap terbaca
COLUMN_ALIASES: dict[str, list[str]] = {
    "judul": ["judul", "judul berita", "judul_berita", "title", "headline"],
    "link": ["link", "url", "url berita", "url_berita", "tautan", "link_berita", "link berita"],
    "sumber": ["sumber", "media", "sumber/media", "sumber_media", "sumber berita", "publisher", "source"],
    "tanggal_publikasi": [
        "tanggal_publikasi",
        "tanggal publikasi",
        "tgl_publikasi",
        "tgl publikasi",
        "tanggal",
        "tanggal berita",
        "pub_date",
        "published_at",
        "date",
    ],
    "ringkasan": ["ringkasan", "summary", "deskripsi", "description", "snippet", "kutipan"],
    "status_upload": [
        "status_upload",
        "status upload",
        "status",
        "sudah_upload",
        "uploaded",
        "is_uploaded",
    ],
    "kategori": ["kategori", "category", "lapangan_usaha", "lapangan usaha", "sektor"],
    "sub_kategori": [
        "sub_kategori",
        "sub kategori",
        "subkategori",
        "sub_category",
        "sub category",
        "subsektor",
    ],
    "tanggal_ambil_data": [
        "tanggal_ambil_data",
        "tanggal ambil data",
        "tgl_ambil_data",
        "scraped_at",
        "tanggal_scraping",
        "tanggal scraping",
    ],
    "isi_berita": ["isi_berita", "isi berita", "isi", "konten", "content", "body", "teks_berita"],
}

# Kolom yang didukung untuk pencocokan (Ketentuan #2)
MATCHABLE_FIELDS: tuple[str, ...] = (
    "link",
    "judul",
    "tanggal_publikasi",
    "sumber",
    "kategori",
    "sub_kategori",
)

# Default kata kunci Google News RSS untuk berita Madiun
DEFAULT_MADIUN_QUERIES: list[str] = [
    "Madiun",
    "Kota Madiun",
    "Kabupaten Madiun",
]

DEFAULT_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
