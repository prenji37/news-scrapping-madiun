"""Klasifikasi & validasi 17 Kategori Lapangan Usaha (PDRB/KBLI) dan Sub-Kategori berita Madiun."""

from __future__ import annotations

import re
from dataclasses import dataclass

from config import CATEGORY_SUBCATEGORIES, OFFICIAL_CATEGORIES, OFFICIAL_CATEGORIES_SET
from core.normalizer import clean_text, normalize_category_key

# Mapping alias/nama lama kategori non-standar ke 17 kategori resmi (fallback jika konten minim)
LEGACY_CATEGORY_ALIASES: dict[str, str] = {
    "pertanian": "Pertanian, Kehutanan, dan Perikanan",
    "kehutanan": "Pertanian, Kehutanan, dan Perikanan",
    "perikanan": "Pertanian, Kehutanan, dan Perikanan",
    "peternakan": "Pertanian, Kehutanan, dan Perikanan",
    "pertanian kehutanan dan perikanan": "Pertanian, Kehutanan, dan Perikanan",
    "pertambangan": "Pertambangan dan Penggalian",
    "penggalian": "Pertambangan dan Penggalian",
    "tambang": "Pertambangan dan Penggalian",
    "pertambangan dan penggalian": "Pertambangan dan Penggalian",
    "industri": "Industri Pengolahan",
    "manufaktur": "Industri Pengolahan",
    "industri pengolahan": "Industri Pengolahan",
    "listrik": "Pengadaan Listrik dan Gas",
    "gas": "Pengadaan Listrik dan Gas",
    "energi": "Pengadaan Listrik dan Gas",
    "pengadaan listrik dan gas": "Pengadaan Listrik dan Gas",
    "air": "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang",
    "sampah": "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang",
    "lingkungan": "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang",
    "limbah": "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang",
    "pengadaan air pengelolaan sampah limbah dan daur ulang": (
        "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang"
    ),
    "konstruksi": "Konstruksi",
    "infrastruktur": "Konstruksi",
    "pembangunan": "Konstruksi",
    "perdagangan": "Perdagangan Besar dan Eceran",
    "pasar": "Perdagangan Besar dan Eceran",
    "ekonomi": "Perdagangan Besar dan Eceran",
    "umkm": "Perdagangan Besar dan Eceran",
    "perdagangan besar dan eceran": "Perdagangan Besar dan Eceran",
    "transportasi": "Transportasi dan Pergudangan",
    "perhubungan": "Transportasi dan Pergudangan",
    "logistik": "Transportasi dan Pergudangan",
    "transportasi dan pergudangan": "Transportasi dan Pergudangan",
    "akomodasi": "Akomodasi dan Makan Minum",
    "kuliner": "Akomodasi dan Makan Minum",
    "hotel": "Akomodasi dan Makan Minum",
    "akomodasi dan makan minum": "Akomodasi dan Makan Minum",
    "informasi": "Informasi dan Komunikasi",
    "komunikasi": "Informasi dan Komunikasi",
    "teknologi": "Informasi dan Komunikasi",
    "digital": "Informasi dan Komunikasi",
    "it": "Informasi dan Komunikasi",
    "informasi dan komunikasi": "Informasi dan Komunikasi",
    "keuangan": "Jasa Keuangan dan Asuransi",
    "perbankan": "Jasa Keuangan dan Asuransi",
    "asuransi": "Jasa Keuangan dan Asuransi",
    "jasa keuangan dan asuransi": "Jasa Keuangan dan Asuransi",
    "real estate": "Real Estate",
    "realestate": "Real Estate",
    "properti": "Real Estate",
    "perumahan": "Real Estate",
    "jasa perusahaan": "Jasa Perusahaan",
    "bisnis": "Jasa Perusahaan",
    "pemerintahan": "Administrasi Pemerintahan",
    "politik": "Administrasi Pemerintahan",
    "hukum": "Administrasi Pemerintahan",
    "kriminal": "Administrasi Pemerintahan",
    "keamanan": "Administrasi Pemerintahan",
    "administrasi pemerintahan": "Administrasi Pemerintahan",
    "pendidikan": "Jasa Pendidikan",
    "kampus": "Jasa Pendidikan",
    "sekolah": "Jasa Pendidikan",
    "jasa pendidikan": "Jasa Pendidikan",
    "kesehatan": "Jasa Kesehatan dan Kegiatan Sosial",
    "sosial": "Jasa Kesehatan dan Kegiatan Sosial",
    "jasa kesehatan dan kegiatan sosial": "Jasa Kesehatan dan Kegiatan Sosial",
    "jasa lainnya": "Jasa Lainnya",
    "pariwisata": "Jasa Lainnya",
    "wisata": "Jasa Lainnya",
    "olahraga": "Jasa Lainnya",
    "hiburan": "Jasa Lainnya",
    "budaya": "Jasa Lainnya",
    "seni budaya": "Jasa Lainnya",
}

# Kamus kata kunci berbobot per (Kategori Resmi -> Sub-Kategori -> list[(kata/frasa, bobot)])
# Semua pola akan dicocokkan menggunakan word boundary (\b...\b) agar tidak salah cocok sebagian kata.
TAXONOMY_KEYWORDS: dict[str, dict[str, list[tuple[str, float]]]] = {
    "Pertanian, Kehutanan, dan Perikanan": {
        "Tanaman Pangan": [
            ("panen raya", 6.0),
            ("panen padi", 6.0),
            ("tanam padi", 5.5),
            ("luas tanam", 5.0),
            ("produktivitas padi", 5.5),
            ("pupuk subsidi", 5.5),
            ("pupuk bersubsidi", 5.5),
            ("gabah kering", 5.5),
            ("ketahanan pangan", 4.5),
            ("lumbung pangan", 5.0),
            ("sawah", 4.0),
            ("padi", 4.0),
            ("gabah", 4.5),
            ("jagung", 3.5),
            ("kedelai", 3.5),
            ("palawija", 4.5),
            ("petani", 4.5),
            ("pertanian", 4.5),
            ("irigasi pertanian", 4.5),
            ("hama wereng", 5.0),
            ("gagal panen", 5.0),
            ("puso", 4.5),
        ],
        "Tanaman Hortikultura": [
            ("budidaya cabai", 6.5),
            ("petani cabai", 6.0),
            ("panen cabai", 6.0),
            ("bawang merah", 4.5),
            ("hortikultura", 6.0),
            ("sayuran", 3.5),
            ("kebun buah", 4.5),
            ("budidaya mangga", 5.5),
            ("panen durian", 5.5),
            ("durian madiun", 5.0),
            ("urban farming", 5.0),
            ("hidroponik", 5.0),
            ("tanaman pangan", 4.5),
            ("kebutuhan pangan", 3.0),
            ("cabai", 3.0),
        ],
        "Tanaman Perkebunan": [
            ("perkebunan", 5.5),
            ("petani tebu", 6.0),
            ("panen tebu", 6.0),
            ("tanaman tebu", 5.5),
            ("lahan tebu", 5.5),
            ("tembakau", 4.5),
            ("petani tembakau", 6.0),
            ("kopi kare", 5.5),
            ("perkebunan kopi", 6.0),
            ("kakao", 4.5),
            ("cengkeh", 4.5),
            ("tebu", 4.0),
        ],
        "Peternakan": [
            ("peternakan", 6.0),
            ("peternak", 5.5),
            ("ternak sapi", 6.0),
            ("sapi potong", 5.5),
            ("sapi perah", 5.5),
            ("kambing", 3.5),
            ("domba", 3.5),
            ("ayam petelur", 5.5),
            ("ayam pedaging", 5.5),
            ("unggas", 4.5),
            ("penyakit mulut dan kuku", 5.5),
            ("vaksinasi ternak", 5.5),
            ("hewan kurban", 4.5),
            ("pakan ternak", 5.5),
            ("rph", 4.0),
        ],
        "Jasa Pertanian dan Perburuan": [
            ("alsintan", 6.0),
            ("alat mesin pertanian", 6.0),
            ("penyuluh pertanian", 6.0),
            ("kelompok tani", 5.5),
            ("gapoktan", 6.0),
            ("combine harvester", 5.5),
            ("traktor pertanian", 5.5),
            ("dinas pertanian", 4.5),
        ],
        "Kehutanan dan Penebangan Kayu": [
            ("perhutani", 6.5),
            ("kehutanan", 6.0),
            ("produksi kayu", 6.0),
            ("penebangan kayu", 6.0),
            ("kayu jati", 5.5),
            ("hutan lindung", 5.5),
            ("hutan produksi", 5.5),
            ("lmdh", 6.0),
            ("reboisasi", 5.5),
            ("penghijauan hutan", 5.5),
            ("kph madiun", 6.5),
            ("kph saradan", 6.5),
            ("kph lawu", 6.0),
            ("kebakaran hutan", 5.0),
            ("karhutla", 5.0),
            ("hutan", 3.5),
        ],
        "Perikanan": [
            ("perikanan", 6.0),
            ("budidaya ikan", 6.5),
            ("ikan lele", 5.5),
            ("ikan nila", 5.5),
            ("ikan patin", 5.5),
            ("kolam ikan", 5.5),
            ("benih ikan", 5.5),
            ("tebar benih ikan", 6.0),
            ("pembudidaya ikan", 6.0),
            ("tambak", 5.0),
            ("nelayan", 5.0),
            ("ikan", 2.5),
        ],
    },
    "Pertambangan dan Penggalian": {
        "Pertambangan Minyak, Gas, dan Panas Bumi": [
            ("minyak bumi", 6.0),
            ("sumur minyak", 6.0),
            ("eksplorasi migas", 6.5),
            ("migas", 5.5),
            ("panas bumi", 6.0),
            ("geothermal", 6.0),
            ("gas alam", 5.0),
        ],
        "Pertambangan Batubara dan Lignit": [
            ("batubara", 6.5),
            ("batu bara", 6.5),
            ("tambang batubara", 7.0),
            ("lignit", 6.0),
        ],
        "Pertambangan Bijih Logam": [
            ("tambang emas", 6.5),
            ("tambang nikel", 6.5),
            ("bijih logam", 6.0),
            ("bauksit", 6.0),
            ("tembaga", 4.5),
            ("bijih besi", 6.0),
            ("timah", 5.0),
        ],
        "Pertambangan dan Penggalian Lainnya": [
            ("galian c", 7.0),
            ("tambang pasir", 6.5),
            ("penambangan pasir", 6.5),
            ("tambang ilegal", 6.5),
            ("penambangan ilegal", 6.5),
            ("penambangan liar", 6.5),
            ("tambang batu", 6.0),
            ("penggalian", 5.5),
            ("pertambangan", 6.0),
            ("sirtu", 6.0),
            ("batu kapur", 5.5),
            ("tanah urug", 5.5),
            ("kuari", 5.5),
            ("tambang", 5.0),
        ],
    },
    "Industri Pengolahan": {
        "Industri Makanan dan Minuman": [
            ("pabrik gula", 7.0),
            ("pg rejo agung", 7.0),
            ("pg pagotan", 7.0),
            ("pg kanigoro", 7.0),
            ("giling tebu", 6.0),
            ("produksi gula", 6.0),
            ("industri makanan", 6.0),
            ("industri minuman", 6.0),
            ("pabrik makanan", 6.0),
            ("pabrik minuman", 6.0),
            ("produksi brem", 6.0),
            ("sentra brem", 6.0),
            ("sambel pecel kemasan", 6.0),
            ("olahan pangan", 5.0),
            ("pabrik roti", 5.5),
            ("pabrik kerupuk", 5.5),
            ("industri pangan", 5.5),
            ("pabrik beras", 5.0),
        ],
        "Industri Alat Angkutan": [
            ("pt inka", 7.5),
            ("inka madiun", 7.5),
            ("industri kereta api", 7.5),
            ("produksi kereta", 6.5),
            ("pembuatan kereta", 6.5),
            ("gerbong kereta", 6.0),
            ("lokomotif produksi", 6.0),
            ("ekspor kereta", 7.0),
            ("trainset", 6.5),
            ("bus listrik inka", 7.0),
            ("perakitan kendaraan", 6.0),
            ("industri otomotif", 6.0),
            ("pabrik mobil", 6.0),
            ("pabrik motor", 6.0),
        ],
        "Industri Tekstil dan Pakaian Jadi": [
            ("pabrik garmen", 6.5),
            ("industri tekstil", 6.5),
            ("konveksi", 5.5),
            ("pakaian jadi", 5.5),
            ("perajin batik", 6.0),
            ("produksi batik", 6.0),
            ("batik madiun", 5.5),
            ("sentra batik", 6.0),
            ("tenun", 4.5),
            ("pabrik sepatu", 6.0),
        ],
        "Industri Kayu, Furnitur, dan Kerajinan": [
            ("industri furnitur", 6.0),
            ("industri mebel", 6.0),
            ("perajin kayu", 5.5),
            ("kerajinan kayu", 5.5),
            ("kerajinan bambu", 5.5),
            ("pengolahan kayu", 5.5),
            ("mebel", 4.5),
            ("furnitur", 4.5),
        ],
        "Industri Pengolahan Tembakau": [
            ("pabrik rokok", 7.0),
            ("industri hasil tembakau", 7.0),
            ("iht", 5.5),
            ("sigaret kretek", 6.5),
            ("cukai rokok", 5.5),
            ("rokok ilegal", 5.0),
            ("buruh pabrik rokok", 6.5),
        ],
        "Industri Kimia, Farmasi, dan Karet": [
            ("pabrik obat", 6.5),
            ("industri farmasi", 6.5),
            ("industri kimia", 6.5),
            ("pabrik pupuk", 6.5),
            ("pabrik plastik", 6.0),
            ("pabrik karet", 6.0),
            ("industri kosmetik", 6.0),
        ],
        "Industri Logam, Mesin, dan Elektronik": [
            ("industri logam", 6.0),
            ("pabrik baja", 6.0),
            ("cor logam", 6.0),
            ("industri mesin", 6.0),
            ("industri elektronika", 6.0),
            ("pabrik komponen", 6.0),
        ],
        "Industri Pengolahan Lainnya": [
            ("industri pengolahan", 6.0),
            ("manufaktur", 5.5),
            ("kawasan industri", 6.0),
            ("industri kecil menengah", 5.5),
            ("ikm", 5.0),
            ("hilirisasi industri", 6.0),
            ("pabrik", 4.5),
            ("sentra industri", 5.5),
            ("produksi pabrik", 5.5),
        ],
    },
    "Pengadaan Listrik dan Gas": {
        "Ketenagalistrikan": [
            ("pln", 7.0),
            ("up3 madiun", 7.5),
            ("pemadaman listrik", 7.0),
            ("padam listrik", 6.5),
            ("tarif listrik", 6.5),
            ("listrik padam", 6.5),
            ("gardu induk", 6.5),
            ("jaringan listrik", 6.5),
            ("ketenagalistrikan", 6.5),
            ("plts", 6.0),
            ("pembangkit listrik", 6.5),
            ("energi surya", 5.5),
            ("spklu", 6.5),
            ("daya listrik", 6.0),
            ("token listrik", 6.0),
            ("listrik", 4.5),
        ],
        "Pengadaan Gas dan Produksi Es": [
            ("lpg 3 kg", 7.0),
            ("elpiji 3 kg", 7.0),
            ("tabung lpg", 6.5),
            ("gas melon", 6.5),
            ("kelangkaan lpg", 6.5),
            ("elpiji", 6.0),
            ("lpg", 5.5),
            ("jaringan gas", 6.5),
            ("jargas", 6.5),
            ("pgn", 6.0),
            ("gas bumi", 6.0),
            ("spbe", 6.0),
            ("pabrik es", 5.5),
            ("pengadaan gas", 6.0),
        ],
    },
    "Pengadaan Air, Pengelolaan Sampah, Limbah, dan Daur Ulang": {
        "Pengadaan Air": [
            ("pdam", 7.5),
            ("perumdam", 7.5),
            ("perumda", 6.5),
            ("tirta taman sari", 7.5),
            ("tirta dharma purabaya", 7.5),
            ("air bersih", 6.5),
            ("krisis air bersih", 7.0),
            ("pipa air", 6.0),
            ("saluran pdam", 7.0),
            ("tarif air", 6.0),
            ("spam", 5.5),
            ("pengadaan air", 6.5),
            ("pasokan air bersih", 6.5),
            ("distribusi air bersih", 6.5),
            ("waduk dawuhan", 5.0),
            ("bendungan dawuhan", 5.0),
        ],
        "Pengelolaan Sampah, Limbah, dan Daur Ulang": [
            ("bank sampah", 8.0),
            ("tpa winongo", 8.0),
            ("tpa kaliabu", 8.0),
            ("pengelolaan sampah", 7.0),
            ("daur ulang", 6.5),
            ("tps3r", 7.0),
            ("sampah plastik", 6.0),
            ("tumpukan sampah", 6.0),
            ("limbah b3", 7.0),
            ("pengolahan limbah", 7.0),
            ("limbah cair", 6.5),
            ("pencemaran limbah", 6.5),
            ("ipal", 6.5),
            ("kebersihan sampah", 6.0),
            ("truk sampah", 6.0),
            ("sampah", 5.0),
            ("limbah", 5.0),
        ],
    },
    "Konstruksi": {
        "Konstruksi Jalan, Jembatan, dan Infrastruktur": [
            ("perbaikan jalan", 6.5),
            ("pembangunan jalan", 6.5),
            ("pengaspalan", 6.5),
            ("jalan berlubang", 5.5),
            ("cor beton", 6.0),
            ("pembangunan jembatan", 6.5),
            ("perbaikan jembatan", 6.5),
            ("fabrikasi jembatan", 7.0),
            ("jembatan ambrol", 5.5),
            ("jembatan", 4.5),
            ("progres pembangunan", 6.0),
            ("pembangunan trotoar", 6.5),
            ("rehabilitasi jalan", 6.5),
            ("pembangunan drainase", 6.5),
            ("saluran drainase", 6.0),
            ("pembangunan talud", 6.0),
            ("proyek jalan", 6.0),
            ("proyek jembatan", 6.0),
            ("proyek infrastruktur", 6.0),
            ("pembangunan bendungan", 6.0),
            ("dinas pupr", 5.5),
            ("pupr", 5.0),
            ("jalan tol", 4.5),
            ("flyover", 5.5),
            ("underpass", 5.5),
        ],
        "Konstruksi Gedung": [
            ("pembangunan gedung", 6.5),
            ("renovasi gedung", 6.5),
            ("revitalisasi pasar", 6.0),
            ("pembangunan stadion", 6.0),
            ("pembangunan rumah sakit", 6.0),
            ("pembangunan sekolah", 6.0),
            ("pembangunan masjid", 5.5),
            ("konstruksi gedung", 6.5),
            ("pembangunan kantor", 6.0),
        ],
        "Konstruksi Khusus dan Perumahan": [
            ("konstruksi", 6.0),
            ("kontraktor", 5.5),
            ("tender proyek", 5.5),
            ("proyek fisik", 6.0),
            ("pekerja bangunan", 5.5),
            ("infrastruktur", 4.0),
        ],
    },
    "Perdagangan Besar dan Eceran": {
        "Perdagangan Mobil, Sepeda Motor, dan Reparasinya": [
            ("dealer mobil", 6.5),
            ("dealer motor", 6.5),
            ("showroom mobil", 6.5),
            ("penjualan mobil", 6.0),
            ("penjualan motor", 6.0),
            ("penjualan kendaraan", 6.0),
            ("bengkel resmi", 6.0),
            ("bengkel motor", 6.0),
            ("bengkel mobil", 6.0),
            ("reparasi mobil", 6.5),
            ("reparasi motor", 6.5),
            ("suku cadang", 5.5),
            ("sparepart", 5.5),
            ("pameran otomotif", 5.5),
        ],
        "Perdagangan Besar dan Eceran (Bukan Mobil dan Motor)": [
            ("pasar besar madiun", 7.0),
            ("pasar sleko", 7.0),
            ("pasar tradisional", 6.0),
            ("operasi pasar", 6.5),
            ("pasar murah", 6.5),
            ("harga beras", 6.0),
            ("harga sembako", 6.5),
            ("bahan pokok", 6.0),
            ("bapokting", 6.5),
            ("harga cabai", 6.0),
            ("harga bawang", 5.5),
            ("harga minyak goreng", 6.0),
            ("harga daging", 5.5),
            ("harga telur", 5.5),
            ("inflasi", 5.5),
            ("deflasi", 5.5),
            ("pedagang pasar", 6.5),
            ("perdagangan", 6.0),
            ("ekspor", 4.5),
            ("impor", 4.5),
            ("minimarket", 5.5),
            ("supermarket", 5.5),
            ("pusat perbelanjaan", 6.0),
            ("mal madiun", 5.5),
            ("sun city mall", 5.5),
            ("plaza madiun", 5.5),
            ("bazar umkm", 5.5),
            ("pasar umkm", 5.5),
            ("ritel", 5.5),
            ("grosir", 5.5),
            ("eceran", 5.5),
            ("niaga", 4.5),
            ("sembako", 5.0),
            ("pedagang", 4.5),
        ],
    },
    "Transportasi dan Pergudangan": {
        "Angkutan Rel": [
            ("kai daop 7", 7.5),
            ("daop 7 madiun", 7.5),
            ("pt kai", 7.0),
            ("stasiun madiun", 7.5),
            ("stasiun caruban", 7.0),
            ("tiket kereta", 7.0),
            ("penumpang kereta", 7.0),
            ("jadwal kereta", 6.5),
            ("kereta api", 6.0),
            ("perlintasan sebidang", 6.5),
            ("jalur rel", 6.0),
            ("rel kereta", 6.5),
            ("angkutan lebaran kai", 7.0),
            ("ka bandara", 6.5),
            ("ka brantas", 6.5),
            ("ka singasari", 6.5),
            ("ka bima", 6.5),
        ],
        "Angkutan Darat": [
            ("terminal purboyo", 7.5),
            ("terminal bus", 6.5),
            ("bus akap", 6.5),
            ("bus akdp", 6.5),
            ("trans jatim", 6.5),
            ("angkutan umum", 6.5),
            ("angkutan kota", 6.5),
            ("angkot", 6.0),
            ("ojek online", 6.0),
            ("ojol", 5.5),
            ("arus mudik", 6.0),
            ("arus balik", 6.0),
            ("kemacetan lalu lintas", 5.5),
            ("rekayasa lalu lintas", 5.5),
            ("dishub", 5.5),
            ("dinas perhubungan", 6.0),
            ("angkutan barang", 6.0),
            ("truk logistik", 6.0),
            ("transportasi darat", 6.5),
            ("transportasi", 5.5),
            ("penumpang bus", 6.5),
            ("bus sekolah", 5.5),
        ],
        "Angkutan Udara": [
            ("penerbangan sipil", 6.5),
            ("bandara", 6.0),
            ("maskapai", 6.0),
            ("tiket pesawat", 6.5),
            ("penumpang pesawat", 6.5),
            ("angkutan udara", 6.5),
        ],
        "Angkutan Sungai, Danau, dan Laut": [
            ("pelabuhan", 5.5),
            ("kapal feri", 6.0),
            ("kapal laut", 6.0),
            ("penyeberangan laut", 6.0),
            ("angkutan laut", 6.5),
        ],
        "Pergudangan dan Jasa Penunjang Angkutan": [
            ("pergudangan", 6.5),
            ("gudang bulog", 6.5),
            ("logistik", 5.5),
            ("ekspedisi", 6.0),
            ("jasa kurir", 6.5),
            ("pengiriman paket", 6.5),
            ("pos indonesia", 6.0),
            ("jne", 5.5),
            ("jnt", 5.5),
            ("parkir elektronik", 5.5),
            ("retribusi parkir", 5.0),
            ("kargo", 6.0),
        ],
    },
    "Akomodasi dan Makan Minum": {
        "Penyediaan Akomodasi": [
            ("okupansi hotel", 7.5),
            ("tingkat hunian hotel", 7.5),
            ("hotel aston", 7.0),
            ("hotel merdeka", 7.0),
            ("hotel fave", 7.0),
            ("hotel amaris", 7.0),
            ("perhotelan", 7.0),
            ("hotel", 5.5),
            ("homestay", 6.5),
            ("penginapan", 6.5),
            ("guest house", 6.5),
            ("resort", 6.0),
            ("akomodasi", 6.0),
        ],
        "Penyediaan Makan Minum": [
            ("nasi pecel", 7.0),
            ("pecel madiun", 7.0),
            ("kuliner madiun", 7.0),
            ("wisata kuliner", 6.5),
            ("festival kuliner", 6.5),
            ("restoran", 6.0),
            ("rumah makan", 6.0),
            ("warung makan", 6.0),
            ("kafe", 5.5),
            ("kedai kopi", 6.0),
            ("coffee shop", 6.0),
            ("katering", 6.0),
            ("makan minum", 6.0),
            ("kuliner", 5.5),
            ("kue manco", 5.5),
            ("makanan khas", 5.5),
            ("jajanan", 4.5),
            ("angkringan", 5.5),
            ("depot", 5.0),
        ],
    },
    "Informasi dan Komunikasi": {
        "Telekomunikasi dan Internet": [
            ("wifi gratis", 7.0),
            ("jaringan internet", 6.5),
            ("fiber optik", 6.5),
            ("jaringan 5g", 6.5),
            ("jaringan 4g", 6.0),
            ("blank spot", 6.5),
            ("telekomunikasi", 6.5),
            ("telkom", 6.0),
            ("telkomsel", 6.0),
            ("indosat", 6.0),
            ("xl axiata", 6.0),
            ("provider internet", 6.5),
            ("menara bts", 6.5),
            ("internet", 4.5),
        ],
        "Teknologi Informasi dan Digitalisasi": [
            ("diskominfo", 6.5),
            ("smart city", 6.5),
            ("spbe", 6.5),
            ("transformasi digital", 6.5),
            ("digitalisasi", 5.5),
            ("aplikasi digital", 6.0),
            ("keamanan siber", 6.5),
            ("serangan siber", 6.5),
            ("kecerdasan buatan", 6.5),
            ("artificial intelligence", 6.5),
            ("sistem informasi", 5.5),
            ("startup", 6.0),
            ("e-government", 6.0),
            ("website resmi", 5.5),
            ("media sosial", 4.5),
            ("teknologi informasi", 6.5),
            ("informatika", 5.5),
        ],
        "Penyiaran, Penerbitan, dan Media": [
            ("hari pers", 6.0),
            ("jurnalis", 5.5),
            ("wartawan", 5.5),
            ("media massa", 6.0),
            ("penyiaran", 6.0),
            ("rri madiun", 6.5),
            ("radio", 4.5),
            ("televisi", 5.0),
            ("penerbitan", 5.5),
            ("pers", 4.5),
        ],
    },
    "Jasa Keuangan dan Asuransi": {
        "Jasa Perantara Keuangan (Perbankan)": [
            ("bank jatim", 7.0),
            ("bank indonesia", 7.0),
            ("bank bri", 7.0),
            ("bank bni", 7.0),
            ("bank mandiri", 7.0),
            ("bank bca", 7.0),
            ("bank bsi", 7.0),
            ("bpr", 6.5),
            ("perbankan", 7.0),
            ("kredit usaha rakyat", 7.0),
            ("kur", 5.5),
            ("qris", 6.5),
            ("penukaran uang", 6.5),
            ("kas keliling", 6.5),
            ("suku bunga", 6.0),
            ("kredit macet", 6.5),
            ("transaksi nontunai", 6.0),
            ("nasabah bank", 6.5),
            ("atm", 5.0),
            ("bank", 4.0),
        ],
        "Asuransi dan Dana Pensiun": [
            ("bpjs ketenagakerjaan", 7.0),
            ("bpjs kesehatan", 6.5),
            ("jasa raharja", 7.0),
            ("asuransi", 6.5),
            ("klaim asuransi", 7.0),
            ("premi asuransi", 7.0),
            ("dana pensiun", 6.5),
            ("taspen", 6.5),
            ("jaminan hari tua", 6.5),
        ],
        "Jasa Keuangan Lainnya": [
            ("ojk", 7.0),
            ("otoritas jasa keuangan", 7.5),
            ("koperasi", 6.0),
            ("pegadaian", 6.5),
            ("fintech", 6.5),
            ("pinjaman online", 6.5),
            ("pinjol", 6.5),
            ("investasi bodong", 6.0),
            ("pasar modal", 6.5),
            ("literasi keuangan", 6.5),
            ("inklusi keuangan", 6.5),
            ("lembaga keuangan", 6.5),
            ("jasa keuangan", 6.5),
            ("leasing", 6.0),
        ],
    },
    "Real Estate": {
        "Pengembangan dan Jual Beli Properti": [
            ("real estate", 7.5),
            ("properti", 6.5),
            ("kpr", 6.5),
            ("rumah subsidi", 7.0),
            ("developer perumahan", 7.0),
            ("pengembang perumahan", 7.0),
            ("jual beli tanah", 6.5),
            ("harga tanah", 6.0),
            ("kavling", 6.0),
            ("perumahan", 5.5),
            ("cluster perumahan", 6.5),
            ("apartemen", 6.0),
            ("ruko", 5.5),
            ("pameran properti", 7.0),
            ("rei", 5.5),
        ],
        "Persewaan dan Pengelolaan Properti": [
            ("sewa rumah", 6.5),
            ("sewa gedung", 6.5),
            ("sewa ruko", 6.5),
            ("sewa kios", 6.0),
            ("kontrakan", 5.5),
            ("kos-kosan", 5.5),
            ("indekos", 6.0),
            ("aset properti", 6.5),
        ],
    },
    "Jasa Perusahaan": {
        "Jasa Profesional, Ilmiah, dan Teknis": [
            ("konsultan", 6.0),
            ("jasa konsultansi", 6.5),
            ("notaris", 6.5),
            ("ppat", 6.0),
            ("advokat", 6.0),
            ("kantor hukum", 6.0),
            ("pengacara", 5.5),
            ("akuntan publik", 6.5),
            ("arsitek", 5.5),
            ("jasa periklanan", 6.5),
            ("event organizer", 6.5),
            ("jasa perusahaan", 6.5),
            ("lembaga survei", 6.0),
            ("audit keuangan swasta", 6.0),
        ],
        "Jasa Persewaan dan Penunjang Usaha": [
            ("outsourcing", 6.5),
            ("alih daya", 6.0),
            ("biro perjalanan", 6.5),
            ("tour and travel", 6.5),
            ("agen travel", 6.5),
            ("jasa keamanan swasta", 6.5),
            ("cleaning service", 6.0),
            ("rental mobil", 6.0),
            ("sewa alat berat", 6.5),
            ("penyalur tenaga kerja", 6.5),
        ],
    },
    "Administrasi Pemerintahan": {
        "Pemerintahan Umum dan Kebijakan Publik": [
            ("pemkot madiun", 5.0),
            ("pemkab madiun", 5.0),
            ("wali kota madiun", 5.0),
            ("bupati madiun", 5.0),
            ("dprd", 6.0),
            ("apbd", 6.5),
            ("perda", 6.0),
            ("kpu", 6.5),
            ("pilkada", 6.5),
            ("pilbup", 6.5),
            ("pilwalkot", 6.5),
            ("paslon", 6.0),
            ("pemilu", 6.5),
            ("bawaslu", 6.5),
            ("dpt pilkada", 7.0),
            ("mutasi asn", 6.5),
            ("pns", 5.0),
            ("pppk", 5.5),
            ("cpns", 5.5),
            ("dukcapil", 6.5),
            ("e-ktp", 6.0),
            ("pelayanan publik", 5.5),
            ("administrasi pemerintahan", 6.5),
            ("pajak daerah", 6.0),
            ("pendapatan asli daerah", 6.0),
            ("djkn", 6.0),
            ("bea cukai", 5.5),
            ("imigrasi", 6.0),
            ("wna", 5.5),
            ("musrenbang", 6.0),
            ("pemerintahan", 4.5),
        ],
        "Pertahanan, Keamanan, dan Ketertiban": [
            ("tersangka korupsi", 8.0),
            ("korupsi", 7.0),
            ("kejaksaan", 6.5),
            ("kejari", 6.5),
            ("pengadilan negeri", 6.5),
            ("kpk", 6.5),
            ("polres madiun", 6.0),
            ("polresta madiun", 6.0),
            ("satpol pp", 6.0),
            ("kodim", 6.0),
            ("lanud iswahjudi", 6.5),
            ("tni au", 6.5),
            ("tni ad", 6.5),
            ("kriminal", 6.0),
            ("pencurian", 5.5),
            ("narkoba", 6.0),
            ("penangkapan", 5.0),
            ("tersangka", 6.0),
            ("vonis", 6.0),
            ("lapas madiun", 6.5),
            ("razia", 5.5),
            ("bpbd", 5.5),
            ("damkar", 5.5),
            ("pemadam kebakaran", 5.5),
            ("kebakaran", 4.5),
            ("bencana banjir", 5.0),
        ],
        "Jaminan Sosial Wajib": [
            ("bansos", 6.5),
            ("bantuan sosial", 6.5),
            ("pkh", 6.5),
            ("bpnt", 6.5),
            ("blt", 6.5),
            ("dinas sosial", 5.5),
            ("dtks", 6.5),
        ],
    },
    "Jasa Pendidikan": {
        "Pendidikan Dasar dan Menengah": [
            ("ppdb", 7.0),
            ("spmb", 7.0),
            ("dinas pendidikan", 6.5),
            ("sdn", 6.5),
            ("smpn", 6.5),
            ("sman", 6.5),
            ("smkn", 6.5),
            ("sekolah dasar", 6.5),
            ("sekolah menengah", 6.5),
            ("madrasah", 6.0),
            ("paud", 6.0),
            ("kurikulum merdeka", 6.5),
            ("ujian sekolah", 6.5),
            ("guru honorer", 6.5),
            ("beasiswa sekolah", 6.5),
            ("siswa", 5.0),
            ("sekolah", 5.0),
            ("guru", 4.5),
            ("pendidikan", 5.0),
        ],
        "Pendidikan Tinggi": [
            ("unipma", 7.5),
            ("universitas pgri madiun", 7.5),
            ("politeknik negeri madiun", 7.5),
            ("ppi madiun", 7.5),
            ("poltekkes", 7.0),
            ("universitas", 6.0),
            ("perguruan tinggi", 6.5),
            ("mahasiswa", 6.0),
            ("wisuda", 6.0),
            ("dosen", 6.0),
            ("rektor", 6.0),
            ("kampus", 5.5),
            ("kuliah", 5.5),
            ("beasiswa kuliah", 6.5),
            ("beasiswa", 5.0),
        ],
        "Pendidikan Nonformal dan Pelatihan": [
            ("blk", 6.5),
            ("balai latihan kerja", 7.0),
            ("pelatihan kerja", 6.5),
            ("pendidikan vokasi", 6.5),
            ("kursus", 5.5),
            ("bimbingan belajar", 6.0),
            ("pesantren", 5.5),
            ("santri", 5.0),
            ("literasi", 4.5),
            ("perpustakaan", 5.0),
        ],
    },
    "Jasa Kesehatan dan Kegiatan Sosial": {
        "Jasa Kesehatan": [
            ("rsud dr soedono", 8.0),
            ("rsud soedono", 8.0),
            ("rsud sogaten", 8.0),
            ("rsud kota madiun", 8.0),
            ("rsud caruban", 8.0),
            ("rsud dolopo", 8.0),
            ("rsu darmayu", 8.0),
            ("rsp manguharjo", 8.0),
            ("rumah sakit", 7.0),
            ("puskesmas", 7.0),
            ("posyandu", 6.5),
            ("dinas kesehatan", 6.5),
            ("stunting", 7.0),
            ("demam berdarah", 7.0),
            ("dbd", 6.5),
            ("imunisasi", 6.5),
            ("vaksinasi", 6.0),
            ("layanan kesehatan", 7.0),
            ("pelayanan kesehatan", 7.0),
            ("tenaga kesehatan", 7.0),
            ("dokter", 5.5),
            ("perawat", 5.5),
            ("pasien", 5.5),
            ("cek kesehatan", 6.5),
            ("kesehatan", 5.0),
            ("klinik", 5.5),
            ("apotek", 5.5),
            ("tbc", 6.0),
            ("penyakit menular", 6.5),
        ],
        "Kegiatan Sosial": [
            ("donor darah", 7.0),
            ("pmi madiun", 7.0),
            ("palang merah", 6.5),
            ("panti asuhan", 7.0),
            ("panti jompo", 7.0),
            ("bakti sosial", 6.5),
            ("baksos", 6.5),
            ("baznas", 6.5),
            ("zakat", 6.0),
            ("relawan kemanusiaan", 6.5),
            ("kegiatan sosial", 6.5),
            ("santunan anak yatim", 6.5),
            ("disabilitas", 5.5),
        ],
    },
    "Jasa Lainnya": {
        "Kesenian, Hiburan, dan Rekreasi": [
            ("pahlawan street center", 6.5),
            ("madiun umbul square", 7.0),
            ("umbul square", 6.5),
            ("pariwisata", 6.5),
            ("destinasi wisata", 6.5),
            ("objek wisata", 6.5),
            ("wisatawan", 6.0),
            ("wisata", 5.0),
            ("festival budaya", 6.5),
            ("perayaan budaya", 6.5),
            ("seni budaya", 6.5),
            ("festival", 5.0),
            ("konser musik", 6.5),
            ("wayang kulit", 6.5),
            ("pencak silat", 6.5),
            ("kampung pesilat", 6.5),
            ("psht", 6.0),
            ("psm madiun", 6.5),
            ("sepak bola", 6.0),
            ("turnamen olahraga", 6.5),
            ("porprov", 6.5),
            ("koni", 6.0),
            ("atlet", 5.5),
            ("olahraga", 5.5),
            ("museum", 6.0),
            ("taman hiburan", 6.5),
            ("bioskop", 6.0),
            ("hiburan", 5.0),
            ("budaya", 4.5),
        ],
        "Jasa Reparasi dan Perorangan Lainnya": [
            ("salon kecantikan", 6.5),
            ("barbershop", 6.5),
            ("pangkas rambut", 6.5),
            ("laundry", 6.5),
            ("penatu", 6.5),
            ("servis elektronik", 6.5),
            ("servis hp", 6.5),
            ("reparasi komputer", 6.5),
            ("tukang jahit", 6.0),
        ],
        "Kegiatan Organisasi dan Keagamaan": [
            ("pengajian akbar", 6.5),
            ("kegiatan keagamaan", 6.5),
            ("nahdlatul ulama", 6.0),
            ("muhammadiyah", 6.0),
            ("mui madiun", 6.0),
            ("organisasi masyarakat", 6.0),
            ("ormas", 5.5),
            ("karang taruna", 5.5),
            ("komunitas", 4.5),
            ("hari jadi madiun", 5.5),
            ("hari jadi kota madiun", 5.5),
            ("hari jadi kabupaten madiun", 5.5),
        ],
    },
}

# Frasa penalti disambiguasi: jika frasa muncul, kurangi skor kategori yang sering salah terkecoh
DISAMBIGUATION_PENALTIES: list[tuple[str, str, float]] = [
    # "bank sampah" bukan Jasa Keuangan dan Asuransi
    ("bank sampah", "Jasa Keuangan dan Asuransi", 10.0),
    # "pabrik gula" / "pg rejo agung" bukan sekadar Pertanian
    ("pabrik gula", "Pertanian, Kehutanan, dan Perikanan", 4.0),
    # "tersangka korupsi" lebih dominan Administrasi Pemerintahan (hukum) dibanding Konstruksi
    ("tersangka korupsi", "Konstruksi", 6.0),
    # "pt inka" produksi kereta adalah Industri Pengolahan, bukan Transportasi operasional
    ("pt inka", "Transportasi dan Pergudangan", 5.0),
    ("inka madiun", "Transportasi dan Pergudangan", 5.0),
    # "harga beras" / "operasi pasar" adalah Perdagangan, bukan budidaya Pertanian
    ("operasi pasar", "Pertanian, Kehutanan, dan Perikanan", 4.0),
    ("pasar murah", "Pertanian, Kehutanan, dan Perikanan", 4.0),
]


def _compile_pattern(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase.lower())
    return re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)


# Pre-kompilasi seluruh regex untuk performa cepat
_COMPILED_TAXONOMY: dict[str, dict[str, list[tuple[re.Pattern[str], float]]]] = {
    cat: {
        sub: [(_compile_pattern(phrase), weight) for phrase, weight in pairs]
        for sub, pairs in sub_map.items()
    }
    for cat, sub_map in TAXONOMY_KEYWORDS.items()
}

_COMPILED_PENALTIES: list[tuple[re.Pattern[str], str, float]] = [
    (_compile_pattern(phrase), cat, penalty)
    for phrase, cat, penalty in DISAMBIGUATION_PENALTIES
]

# Lookup cepat validasi sub-kategori (case-insensitive -> bentuk baku)
_VALID_SUBCATEGORY_LOOKUP: dict[str, dict[str, str]] = {
    cat: {normalize_category_key(sub): sub for sub in subs}
    for cat, subs in CATEGORY_SUBCATEGORIES.items()
}

_OFFICIAL_CATEGORY_LOOKUP: dict[str, str] = {
    normalize_category_key(cat): cat for cat in OFFICIAL_CATEGORIES
}


@dataclass(frozen=True)
class ClassificationResult:
    """Hasil klasifikasi satu berita ke 17 Lapangan Usaha + sub-kategori."""

    kategori: str
    sub_kategori: str
    score: float
    second_score: float
    category_scores: dict[str, float]


@dataclass(frozen=True)
class CategoryValidationResult:
    """Hasil validasi dan (jika perlu) perbaikan kategori/sub-kategori data lama."""

    kategori: str
    sub_kategori: str
    diperbarui: bool
    alasan: str
    kategori_lama: str
    sub_kategori_lama: str


def resolve_official_category_name(raw_category: object) -> str | None:
    """Petakan string kategori ke salah satu 17 nama resmi (eksak atau alias)."""
    text = clean_text(raw_category)
    if not text:
        return None
    if text in OFFICIAL_CATEGORIES_SET:
        return text
    key = normalize_category_key(text)
    if key in _OFFICIAL_CATEGORY_LOOKUP:
        return _OFFICIAL_CATEGORY_LOOKUP[key]
    return LEGACY_CATEGORY_ALIASES.get(key)


def is_valid_official_category(category: object) -> bool:
    """Cek apakah nama kategori persis sama dengan salah satu dari 17 kategori resmi."""
    return clean_text(category) in OFFICIAL_CATEGORIES_SET


def is_valid_subcategory(category: str, sub_category: object) -> str | None:
    """Kembalikan nama baku sub-kategori jika valid untuk kategori terkait, atau None."""
    if category not in _VALID_SUBCATEGORY_LOOKUP:
        return None
    key = normalize_category_key(sub_category)
    return _VALID_SUBCATEGORY_LOOKUP[category].get(key)


def classify_article(
    judul: str = "",
    ringkasan: str = "",
    isi_berita: str = "",
) -> ClassificationResult:
    """Klasifikasikan berita berdasarkan judul, ringkasan, dan isi berita ke 17 kategori resmi."""
    fields: list[tuple[str, float]] = [
        (clean_text(judul), 3.0),
        (clean_text(ringkasan), 1.5),
        (clean_text(isi_berita), 1.0),
    ]
    combined_text = " ".join(text for text, _ in fields if text)

    cat_scores: dict[str, float] = {cat: 0.0 for cat in OFFICIAL_CATEGORIES}
    sub_scores: dict[str, dict[str, float]] = {
        cat: {sub: 0.0 for sub in subs}
        for cat, subs in CATEGORY_SUBCATEGORIES.items()
    }

    if combined_text:
        for cat, sub_map in _COMPILED_TAXONOMY.items():
            for sub, patterns in sub_map.items():
                sub_total = 0.0
                for pattern, weight in patterns:
                    for text, field_weight in fields:
                        if not text:
                            continue
                        hits = len(pattern.findall(text))
                        if hits:
                            # Batasi saturasi kemunculan kata yang sama hingga 3 kali per field
                            sub_total += weight * field_weight * min(hits, 3)
                if sub_total > 0:
                    sub_scores[cat][sub] = sub_total
                    cat_scores[cat] += sub_total

        # Terapkan penalti disambiguasi
        for penalty_pattern, target_cat, penalty_val in _COMPILED_PENALTIES:
            for text, field_weight in fields:
                if text and penalty_pattern.search(text):
                    cat_scores[target_cat] = max(
                        0.0, cat_scores[target_cat] - penalty_val * field_weight
                    )

    ranked = sorted(cat_scores.items(), key=lambda item: item[1], reverse=True)
    best_cat, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    # Jika tidak ada satu pun kata kunci yang cocok, gunakan fallback netral yang valid
    if best_score <= 0.0:
        best_cat = "Administrasi Pemerintahan"
        best_sub = CATEGORY_SUBCATEGORIES[best_cat][0]
    else:
        best_sub_ranked = sorted(
            sub_scores[best_cat].items(), key=lambda item: item[1], reverse=True
        )
        best_sub = (
            best_sub_ranked[0][0]
            if best_sub_ranked and best_sub_ranked[0][1] > 0
            else CATEGORY_SUBCATEGORIES[best_cat][0]
        )

    return ClassificationResult(
        kategori=best_cat,
        sub_kategori=best_sub,
        score=round(best_score, 2),
        second_score=round(second_score, 2),
        category_scores=cat_scores,
    )


def validate_and_repair_category(
    old_kategori: object,
    old_sub_kategori: object,
    judul: str = "",
    ringkasan: str = "",
    isi_berita: str = "",
) -> CategoryValidationResult:
    """
    Validasi dan perbaiki kategori & sub-kategori data lama sesuai Ketentuan #7 dan #8:
    - Harus masuk tepat ke 17 kategori resmi dan sub-kategori yang valid.
    - Jika kategori/sub-kategori lama belum sesuai format ATAU bertentangan kuat dengan
      konten (judul, ringkasan, isi berita), lakukan perbaikan otomatis.
    """
    raw_cat = clean_text(old_kategori)
    raw_sub = clean_text(old_sub_kategori)

    prediction = classify_article(judul=judul, ringkasan=ringkasan, isi_berita=isi_berita)

    exact_cat_valid = is_valid_official_category(raw_cat)
    mapped_alias_cat = resolve_official_category_name(raw_cat)

    # Kasus 1: Kategori lama kosong atau bukan nama resmi dari 17 kategori
    if not exact_cat_valid:
        if prediction.score > 0:
            new_cat = prediction.kategori
            new_sub = prediction.sub_kategori
            reason = (
                f"Kategori lama '{raw_cat or '(kosong)'}' tidak termasuk 17 klasifikasi resmi; "
                f"diperbaiki berdasarkan isi berita (skor={prediction.score})."
            )
        elif mapped_alias_cat is not None:
            new_cat = mapped_alias_cat
            valid_sub = is_valid_subcategory(new_cat, raw_sub)
            new_sub = valid_sub or CATEGORY_SUBCATEGORIES[new_cat][0]
            reason = (
                f"Kategori lama '{raw_cat}' distandardisasi ke '{new_cat}' "
                f"sesuai 17 klasifikasi resmi."
            )
        else:
            new_cat = prediction.kategori
            new_sub = prediction.sub_kategori
            reason = (
                f"Kategori lama '{raw_cat or '(kosong)'}' tidak dikenali; "
                f"ditetapkan ke klasifikasi baku '{new_cat}'."
            )

        changed = (new_cat != raw_cat) or (new_sub != raw_sub)
        return CategoryValidationResult(
            kategori=new_cat,
            sub_kategori=new_sub,
            diperbarui=changed,
            alasan=reason if changed else "Sesuai",
            kategori_lama=raw_cat,
            sub_kategori_lama=raw_sub,
        )

    # Kasus 2: Nama kategori lama sudah masuk 17 klasifikasi resmi,
    # periksa kesesuaian semantik dengan judul, ringkasan, dan isi berita!
    old_cat_score = prediction.category_scores.get(raw_cat, 0.0)
    semantic_mismatch = (
        prediction.score >= 10.0
        and prediction.kategori != raw_cat
        and prediction.score >= max(old_cat_score * 1.6, old_cat_score + 8.0)
    )

    if semantic_mismatch:
        new_cat = prediction.kategori
        new_sub = prediction.sub_kategori
        reason = (
            f"Kategori lama '{raw_cat}' (skor={old_cat_score:.1f}) tidak sesuai konten berita; "
            f"diperbaiki ke '{new_cat}' / '{new_sub}' (skor={prediction.score:.1f})."
        )
        return CategoryValidationResult(
            kategori=new_cat,
            sub_kategori=new_sub,
            diperbarui=True,
            alasan=reason,
            kategori_lama=raw_cat,
            sub_kategori_lama=raw_sub,
        )

    # Kasus 3: Kategori lama sudah sesuai, cek validitas & kesesuaian sub-kategori
    canonical_old_sub = is_valid_subcategory(raw_cat, raw_sub)
    if canonical_old_sub is None:
        # Sub-kategori lama kosong atau tidak termasuk daftar sub-kategori resmi kategori tersebut
        if prediction.kategori == raw_cat and prediction.score > 0:
            new_sub = prediction.sub_kategori
        else:
            # Cari sub-kategori terbaik DI DALAM raw_cat berdasarkan konten
            new_sub = _best_subcategory_within_category(raw_cat, judul, ringkasan, isi_berita)
        reason = (
            f"Sub-kategori lama '{raw_sub or '(kosong)'}' tidak sesuai untuk '{raw_cat}'; "
            f"diperbaiki menjadi '{new_sub}'."
        )
        return CategoryValidationResult(
            kategori=raw_cat,
            sub_kategori=new_sub,
            diperbarui=True,
            alasan=reason,
            kategori_lama=raw_cat,
            sub_kategori_lama=raw_sub,
        )

    # Cek jika penulisan huruf besar/kecil sub-kategori perlu diseragamkan
    if canonical_old_sub != raw_sub:
        return CategoryValidationResult(
            kategori=raw_cat,
            sub_kategori=canonical_old_sub,
            diperbarui=True,
            alasan=f"Penulisan sub-kategori diseragamkan dari '{raw_sub}' menjadi '{canonical_old_sub}'.",
            kategori_lama=raw_cat,
            sub_kategori_lama=raw_sub,
        )

    # Cek jika sub-kategori di dalam kategori yang sama bertentangan jelas dengan konten
    best_sub_in_cat, best_sub_score, old_sub_score = _score_subcategories_within_category(
        raw_cat, canonical_old_sub, judul, ringkasan, isi_berita
    )
    if (
        best_sub_in_cat != canonical_old_sub
        and best_sub_score >= 10.0
        and best_sub_score >= max(old_sub_score * 1.8, old_sub_score + 8.0)
    ):
        return CategoryValidationResult(
            kategori=raw_cat,
            sub_kategori=best_sub_in_cat,
            diperbarui=True,
            alasan=(
                f"Sub-kategori lama '{canonical_old_sub}' kurang sesuai konten; "
                f"diperbaiki menjadi '{best_sub_in_cat}'."
            ),
            kategori_lama=raw_cat,
            sub_kategori_lama=raw_sub,
        )

    return CategoryValidationResult(
        kategori=raw_cat,
        sub_kategori=canonical_old_sub,
        diperbarui=False,
        alasan="Sesuai",
        kategori_lama=raw_cat,
        sub_kategori_lama=raw_sub,
    )


def _score_subcategories_within_category(
    category: str,
    current_sub: str,
    judul: str,
    ringkasan: str,
    isi_berita: str,
) -> tuple[str, float, float]:
    fields = [
        (clean_text(judul), 3.0),
        (clean_text(ringkasan), 1.5),
        (clean_text(isi_berita), 1.0),
    ]
    sub_map = _COMPILED_TAXONOMY.get(category, {})
    scores: dict[str, float] = {}
    for sub, patterns in sub_map.items():
        total = 0.0
        for pattern, weight in patterns:
            for text, f_weight in fields:
                if not text:
                    continue
                hits = len(pattern.findall(text))
                if hits:
                    total += weight * f_weight * min(hits, 3)
        scores[sub] = total

    if not scores:
        default_sub = CATEGORY_SUBCATEGORIES[category][0]
        return default_sub, 0.0, 0.0

    best_sub, best_score = max(scores.items(), key=lambda item: item[1])
    old_score = scores.get(current_sub, 0.0)
    return best_sub, best_score, old_score


def _best_subcategory_within_category(
    category: str,
    judul: str,
    ringkasan: str,
    isi_berita: str,
) -> str:
    best_sub, best_score, _ = _score_subcategories_within_category(
        category, "", judul, ringkasan, isi_berita
    )
    if best_score > 0:
        return best_sub
    return CATEGORY_SUBCATEGORIES[category][0]
