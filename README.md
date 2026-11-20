<<<<<<< HEAD
# Web Scraper Berita Madiun — Operasional Berkelanjutan (2024 s.d. 2026+)

Proyek web scraper berita wilayah **Kota dan Kabupaten Madiun** berbasis **Google News RSS** yang dirancang untuk **operasional berkelanjutan mulai September 2024 hingga 2026 (dan bulan-bulan berikutnya)** dengan fitur otomatis:

1. Membandingkan hasil scraping dengan seluruh data yang sudah pernah diupload sebelumnya (bukan hanya September 2024 — mendukung arsip gabungan lintas bulan/tahun 2024–2026+).
2. Melakukan pencocokan multikolom (`URL berita`, `judul berita`, `tanggal publikasi`, `sumber/media`, `kategori`, `sub kategori`).
3. Mengisi **Kolom 6 (`status_upload`)** secara ketat hanya dengan **`TRUE`** (sudah diupload) atau **`FALSE`** (belum diupload).
4. Memvalidasi dan memperbaiki **`kategori`** & **`sub_kategori`** data lama maupun data baru ke **17 kategori resmi Lapangan Usaha (PDRB/KBLI)** berdasarkan isi `judul`, `ringkasan`, dan `isi_berita`.
5. **Non-destruktif & inkremental**: tidak pernah menghapus data lama, serta menjaga baris `FALSE` pada file master berkelanjutan tetap `FALSE` tanpa duplikasi sampai benar-benar diupload.
6. Menyimpan hasil akhir dalam format **CSV (`.csv`)** dan **Excel (`.xlsx`)** lengkap dengan laporan, log perubahan kategori, dan **rekap per bulan (2024–2026+)**.

---

## Struktur Proyek

```text
web scrapping berita Madiun/
├── main.py                               # Entry point CLI utama (mode terbaru & bulanan berkelanjutan)
├── web_app.py                            # Entry point Web Dashboard & REST API (http://127.0.0.1:8000)
├── config.py                             # Skema 9 kolom minimal, 17 kategori resmi & sub-kategori
├── requirements.txt                      # Dependensi wajib (openpyxl) & opsional (gspread/sqlalchemy)
├── web/
│   ├── server.py                         # HTTP server multi-thread + REST API + upload multipart
│   ├── service.py                        # Manajemen dataset aktif, job scraping async & edit inline
│   └── static/                           # Antarmuka Web Dashboard (index.html, styles.css, app.js)
├── scraper/
│   ├── google_news.py                    # Scraper Google News RSS (live terbaru & iterasi bulanan 2024-2026+)
│   └── content_fetcher.py                # Ekstraktor opsional meta description & isi berita (<p>)
├── core/
│   ├── normalizer.py                     # Normalisasi URL, judul, tanggal (ID/EN/ISO/RSS), sumber
│   ├── classifier.py                     # Klasifikasi & perbaikan 17 Lapangan Usaha + sub-kategori
│   ├── matcher.py                        # Pencocokan multikolom, penggabungan non-destruktif & rekap bulanan
│   ├── connectors.py                     # Konektor Excel (1/semua sheet), CSV, Folder, Google Sheets, Database
│   ├── exporter.py                       # Ekspor CSV & Excel terformat (Data Validation Kolom F)
│   └── reporter.py                       # Laporan teks (.txt), JSON (.json), & ringkasan konsol
├── data/
│   ├── sample_generator.py               # Pembuat contoh data berkelanjutan 2024-2026 (.xlsx, .csv, .db)
│   ├── contoh_data_upload_2024_2026.xlsx # Contoh referensi Excel lintas tahun 2024-2026
│   ├── contoh_data_upload_2024_2026.csv  # Contoh referensi CSV lintas tahun 2024-2026
│   └── contoh_data_upload_2024_2026.db   # Contoh referensi SQLite lintas tahun 2024-2026
├── output/                               # Hasil akhir CSV, Excel, laporan & log proses
└── tests/
    └── test_pipeline.py                  # Pengujian unit & integrasi seluruh ketentuan
```

---

## Persyaratan & Instalasi

Proyek ini ringan menggunakan **Python 3.10+** (stdlib) dan hanya memerlukan `openpyxl`:

```powershell
pip install -r requirements.txt
```

> Paket opsional (hanya jika diperlukan):
> - Google Sheets privat / tulis balik: `pip install gspread google-auth`
> - MySQL / PostgreSQL: `pip install sqlalchemy pymysql psycopg2-binary`
> *(SQLite, Excel, CSV, Folder arsip, dan Google Sheets link publik langsung berjalan tanpa install tambahan!)*

---

## Struktur Kolom Output (CSV & Excel)

Kolom 1 s.d. 9 selalu mengikuti urutan baku agar **Kolom 6 (Kolom F di Excel)** tepat bernama **`status_upload`**:

| Urutan | Nama Kolom | Keterangan |
| :---: | :--- | :--- |
| 1 | `judul` | Judul berita bersih (tanpa akhiran nama media dari RSS) |
| 2 | `link` | URL berita |
| 3 | `sumber` | Nama sumber / media publikasi |
| 4 | `tanggal_publikasi` | Format baku `YYYY-MM-DD` |
| 5 | `ringkasan` | Ringkasan / deskripsi berita |
| **6** | **`status_upload`** | **Hanya `TRUE` (sudah pernah diupload) atau `FALSE` (belum diupload)** |
| 7 | `kategori` | Salah satu dari **17 kategori resmi Lapangan Usaha** |
| 8 | `sub_kategori` | Sub-kategori baku sesuai kategori induknya |
| 9 | `tanggal_ambil_data` | Stempel waktu pengambilan data (`YYYY-MM-DD HH:MM:SS`) |

> Kolom tambahan dari data lama (jika ada) dipertahankan **setelah kolom 9** agar tidak ada data lama yang hilang.
>
> File Excel (`.xlsx`) memiliki **3 worksheet**:
> 1. `Data_Berita` — Tabel utama dengan *Data Validation* pada Kolom F (`TRUE`/`FALSE`), *auto-filter*, *hyperlink*, dan warna indikator.
> 2. `Laporan_Ringkasan` — Ringkasan metrik jumlah data, distribusi 17 kategori, serta **Rekap Berkelanjutan per Bulan (`YYYY-MM`)**.
> 3. `Log_Perubahan_Kategori` — Jejak audit seluruh baris data lama yang kategori/sub-kategorinya diperbarui (`lama` -> `baru`).

---

## 17 Kategori Resmi Lapangan Usaha

1. `Pertanian, Kehutanan, dan Perikanan`
2. `Pertambangan dan Penggalian`
3. `Industri Pengolahan`
4. `Pengadaan Listrik dan Gas`
5. `Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang`
6. `Konstruksi`
7. `Perdagangan Besar dan Eceran`
8. `Transportasi dan Pergudangan`
9. `Akomodasi dan Makan Minum`
10. `Informasi dan Komunikasi`
11. `Jasa Keuangan dan Asuransi`
12. `Real Estate`
13. `Jasa Perusahaan`
14. `Administrasi Pemerintahan`
15. `Jasa Pendidikan`
16. `Jasa Kesehatan dan Kegiatan Sosial`
17. `Jasa Lainnya`

---

## Menjalankan Web Dashboard (Integrasi Web)

Jalankan server web lokal tanpa instalasi tambahan (cukup Python 3 + `openpyxl`):

```powershell
# Akses lokal di PC ini saja (http://127.0.0.1:8000)
python web_app.py

# Akses dari HP & PC pada Wi-Fi/LAN yang sama (otomatis menampilkan IP Wi-Fi)
python web_app.py --lan
```

Lalu buka browser di **`http://127.0.0.1:8000`** pada PC atau alamat **`http://<IP-WiFi-PC>:8000`** pada browser HP (ubah port bila perlu dengan `--port 8080`).

Fitur pada Web Dashboard:
- **Dashboard & Data Berita**: 4 kartu KPI (Total Ditemukan, TRUE, FALSE, Kategori Diperbarui), grafik **Tren Bulanan 2024–2026+** dan **Distribusi 17 Kategori** yang bisa diklik sebagai filter, tabel data berita lengkap dengan **toggle cepat `TRUE`/`FALSE`** dan **edit kategori/sub-kategori** yang langsung tersimpan ke CSV & Excel.
- **Scraping & Hubungkan Referensi**: Drag-and-drop upload Excel/CSV, pilih file/folder lokal (termasuk `--all-sheets`), hubungkan Google Sheets atau Database, pilih mode berkelanjutan (`2024-09` s.d. `2026-12`) maupun harian, checklist 6 kolom pencocokan, serta progress bar + log real-time.
- **Audit Kategori & Simulator**: Lihat seluruh log perubahan kategori data lama (`lama` -> `baru`), log pencocokan `TRUE`, dan uji klasifikasi judul/ringkasan berita secara instan.
- **Riwayat & Unduh**: Muat ulang arsip hasil sebelumnya di `output/` dan unduh langsung **CSV**, **Excel (.xlsx)**, serta **Laporan (.txt)**.

---

## Mode Operasional Berkelanjutan (September 2024 s.d. 2026+)

### A. Menarik Data Historis Berkelanjutan Bulan demi Bulan (`--start-month` s.d. `--end-month`)
Untuk mengambil berita secara berkesinambungan mulai **September 2024 hingga 2026** (otomatis dipecah per bulan agar tidak terpotong batas feed RSS):

```powershell
# Otomatis dari September 2024 sampai bulan berjalan saat ini (2026)
python main.py `
  --ref "data/contoh_data_upload_2024_2026.xlsx" `
  --start-month 2024-09

# Atau tentukan batas bulan akhir secara eksplisit (mis. sampai Desember 2026)
python main.py `
  --ref "data/contoh_data_upload_2024_2026.xlsx" `
  --start-month 2024-09 `
  --end-month 2026-12 `
  --max-per-query 50
```

### B. Operasional Rutin Harian / Mingguan di 2026+ (Inkremental)
Tanpa `--start-month`, scraper mengambil berita Madiun terbaru dan mencocokkannya dengan arsip kumulatif yang sudah ada:

```powershell
python main.py --ref "data/contoh_data_upload_2024_2026.xlsx" --sync-source
```

> Cara kerja inkremental berkelanjutan:
> - Baris lama yang sudah diupload (`TRUE` atau kolom status kosong dari arsip upload) -> tetap `TRUE` & kategori diperbaiki bila belum sesuai 17 klasifikasi.
> - Baris dari scraping sebelumnya yang belum diupload (`FALSE`) -> tetap `FALSE` (tidak terduplikasi dan tidak berubah menjadi `TRUE` sebelum Anda ubah/upload).
> - Berita baru yang baru muncul -> ditambahkan sebagai `FALSE` dengan kategori 17 Lapangan Usaha otomatis.
> - Backup otomatis (`*_backup_YYYYMMDD_HHMMSS.*`) selalu dibuat sebelum `--sync-source` menulis ke file lokal.

---

## Cara Menghubungkan Data Referensi (Arsip September 2024 s.d. 2026)

Sistem mengenali berbagai variasi nama header (`URL berita`/`link`, `Judul Berita`/`judul`, `Sumber/Media`/`sumber`, `Tanggal Publikasi`/`tanggal`, `Sub Kategori`/`sub_kategori`, `Status Upload`/`status_upload`).

### 1. Melalui File Excel Lokal (`.xlsx`)
- **Satu sheet**:
  ```powershell
  python main.py --ref "data/arsip_berita_madiun.xlsx"
  ```
- **Sheet tertentu**:
  ```powershell
  python main.py --ref "data/arsip_berita_madiun.xlsx" --sheet-name "September 2024"
  ```
- **Semua sheet bulanan sekaligus** (mis. 1 file Excel berisi tab `Sep 2024`, `Okt 2024`, ..., `Nov 2026`):
  ```powershell
  python main.py --ref "data/arsip_berita_madiun_2024_2026.xlsx" --all-sheets
  ```

### 2. Melalui File CSV Lokal atau Folder Arsip Bulanan
- **Satu file CSV** (auto-deteksi koma `,` maupun titik koma `;`):
  ```powershell
  python main.py --ref "data/arsip_berita_madiun.csv"
  ```
- **Satu folder berisi banyak file bulanan** (`september_2024.xlsx`, `oktober_2024.csv`, ..., `2026.xlsx`):
  ```powershell
  python main.py --ref "data/arsip_bulanan/" --all-sheets
  ```
- **Beberapa sumber sekaligus (dipisahkan koma)**:
  ```powershell
  python main.py --ref "data/2024.xlsx,data/2025.xlsx,data/2026.csv"
  ```

### 3. Melalui Google Sheets

#### Cara A — Link Publik / *Anyone with the link (Viewer)* (Tanpa API Key)
1. Buka Google Sheets arsip data Anda -> klik **Bagikan (Share)**.
2. Ubah akses umum menjadi **"Siapa saja yang memiliki link — Pengakses lihat saja (Viewer)"**.
3. Jalankan dengan URL Google Sheets tersebut:
   ```powershell
   python main.py --ref "https://docs.google.com/spreadsheets/d/SPREADSHEET_ID_ANDA/edit#gid=0"
   ```

#### Cara B — Google Sheets Privat & Sinkronisasi Tulis Balik (`gspread`)
1. Aktifkan **Google Sheets API** dan **Google Drive API** di Google Cloud Console.
2. Buat **Service Account** -> unduh kunci JSON (mis. `credentials/service_account.json`).
3. Pasang paket: `pip install gspread google-auth`.
4. Bagikan (*Share*) Google Sheets ke alamat `client_email` di dalam file JSON sebagai **Editor**.
5. Jalankan:
   ```powershell
   python main.py `
     --ref "https://docs.google.com/spreadsheets/d/SPREADSHEET_ID_ANDA/edit#gid=0" `
     --sheet-name "Master 2024-2026" `
     --gsheet-credentials "credentials/service_account.json" `
     --sync-source
   ```

### 4. Melalui Database (SQLite, MySQL, atau PostgreSQL)
- **SQLite** (bawaan Python, tanpa install tambahan):
  ```powershell
  python main.py --ref "sqlite:///data/contoh_data_upload_2024_2026.db" --db-table "berita_madiun"
  ```
- **MySQL / MariaDB** (`pip install sqlalchemy pymysql`):
  ```powershell
  python main.py `
    --ref "mysql+pymysql://USER:PASSWORD@localhost:3306/nama_database" `
    --db-table "berita_madiun"
  ```
- **PostgreSQL** (`pip install sqlalchemy psycopg2-binary`):
  ```powershell
  python main.py `
    --ref "postgresql+psycopg2://USER:PASSWORD@localhost:5432/nama_database" `
    --db-table "berita_madiun"
  ```

---

## Opsi Tambahan Berguna

- **Atur kolom pencocokan tertentu**: `--match-fields "link,judul,sumber,tanggal_publikasi"`
- **Integrasikan hasil scraping dari file/scraper lain**: `--scraped-input "data/hasil_scraper_lain.csv"`
- **Anggap semua baris di `--ref` pasti `TRUE`**: `--ref-all-uploaded`
- **Jalankan pengujian otomatis**: `python -m unittest discover -s tests -v`
=======
# news-scrapping-madiun
>>>>>>> d21939d379df6bb759d63e07c195eb9fc53309e7
