"""Pengujian integrasi REST API & Dashboard Web (web/server.py + web/service.py)."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from openpyxl import load_workbook

from data.sample_generator import generate_sample_files
from web.server import create_server
from web.service import ScraperWebService


def _http_request(
    url: str,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


class TestWebDashboardAPI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.data_dir = self.tmp_dir / "data"
        self.out_dir = self.tmp_dir / "output"
        generate_sample_files(self.data_dir)

        self.service = ScraperWebService(
            data_dir=self.data_dir,
            output_dir=self.out_dir,
            auto_load_latest=False,
        )
        self.server = create_server(host="127.0.0.1", port=0, service=self.service)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def test_static_assets_and_health(self) -> None:
        st, _, body = _http_request(f"{self.base_url}/")
        self.assertEqual(st, 200)
        self.assertIn(b"Dashboard Monitoring Berita Madiun", body)

        st_css, _, _ = _http_request(f"{self.base_url}/static/styles.css")
        st_js, _, _ = _http_request(f"{self.base_url}/static/app.js")
        st_h, _, h_body = _http_request(f"{self.base_url}/api/health")
        self.assertEqual(st_css, 200)
        self.assertEqual(st_js, 200)
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(h_body)["status"], "ok")

    def test_upload_scrape_filter_patch_and_exports(self) -> None:
        # 1. Uji unggah file CSV melalui multipart/form-data
        boundary = "----TestBoundaryMadiun2026"
        csv_content = (
            "judul,link,sumber,tanggal_publikasi,ringkasan\n"
            "PT INKA Madiun Kirim Rangkaian Kereta Produksi Baru untuk Peremajaan Armada Nasional,"
            "https://radarmadiun.jawapos.com/ekonomi/2024/11/14/pt-inka-madiun-kirim-rangkaian-kereta-baru,"
            "Radar Madiun,2024-11-14,Pabrik PT INKA kirim kereta baru.\n"
            "Diskominfo Kota Madiun Tambah 50 Titik Wifi Gratis Smart City 2026,"
            "https://example.com/wifi-gratis-madiun-2026,"
            "MadiunToday,2026-11-20,Program internet dan wifi gratis Kota Madiun.\n"
        ).encode("utf-8")

        multipart_body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="hasil_scraping_uji.csv"\r\n'
            f"Content-Type: text/csv\r\n\r\n"
        ).encode("utf-8") + csv_content + f"\r\n--{boundary}--\r\n".encode("utf-8")

        st, _, resp_bytes = _http_request(
            f"{self.base_url}/api/upload-ref",
            method="POST",
            data=multipart_body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self.assertEqual(st, 200)
        uploaded = json.loads(resp_bytes)
        self.assertEqual(uploaded["row_count"], 2)

        # 2. Jalankan job scraping (mode file lokal) dibandingkan contoh_data_upload_2024_2026.xlsx
        scrape_payload = json.dumps(
            {
                "ref_mode": "local",
                "ref_source": str(self.data_dir / "contoh_data_upload_2024_2026.xlsx"),
                "scrape_mode": "file",
                "scraped_input": uploaded["abs_path"],
                "output_prefix": "uji_web_2024_2026",
            }
        ).encode("utf-8")

        st_job, _, job_bytes = _http_request(
            f"{self.base_url}/api/scrape",
            method="POST",
            data=scrape_payload,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_job, 202)
        job_id = json.loads(job_bytes)["job_id"]

        # Tunggu job selesai (cepat karena mode file lokal)
        final_job = None
        for _ in range(40):
            _, _, j_raw = _http_request(f"{self.base_url}/api/jobs/{job_id}")
            final_job = json.loads(j_raw)
            if final_job["status"] in {"completed", "error"}:
                break
            time.sleep(0.1)
        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["status"], "completed", msg=str(final_job))
        self.assertEqual(final_job["stats"]["jumlah_data_true"], 12)
        self.assertEqual(final_job["stats"]["jumlah_data_false"], 1)
        self.assertEqual(final_job["stats"]["jumlah_kategori_diperbarui"], 8)

        # 3. Filter baris FALSE lewat /api/rows
        st_rows, _, rows_bytes = _http_request(f"{self.base_url}/api/rows?status=FALSE")
        self.assertEqual(st_rows, 200)
        rows_data = json.loads(rows_bytes)
        self.assertEqual(rows_data["total_filtered"], 1)
        false_row = rows_data["items"][0]
        self.assertEqual(false_row["kategori"], "Informasi dan Komunikasi")
        self.assertEqual(false_row["status_upload"], "FALSE")

        # 4. Uji PATCH ubah status_upload baris FALSE -> TRUE & validasi tolak nilai ilegal
        row_idx = false_row["_row_index"]
        st_bad, _, _ = _http_request(
            f"{self.base_url}/api/rows/{row_idx}",
            method="PATCH",
            data=json.dumps({"status_upload": "SUDAH"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_bad, 400)

        st_ok, _, patch_bytes = _http_request(
            f"{self.base_url}/api/rows/{row_idx}",
            method="PATCH",
            data=json.dumps({"status_upload": "TRUE"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_ok, 200)
        patched = json.loads(patch_bytes)
        self.assertEqual(patched["row"]["status_upload"], "TRUE")
        self.assertEqual(patched["stats"]["jumlah_data_true"], 13)
        self.assertEqual(patched["stats"]["jumlah_data_false"], 0)

        # 5. Unduh CSV & Excel dan verifikasi Kolom 6 = status_upload (hanya TRUE/FALSE)
        st_csv, _, csv_raw = _http_request(f"{self.base_url}/api/export/csv")
        self.assertEqual(st_csv, 200)
        csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0][5], "status_upload")
        self.assertEqual(len(csv_rows) - 1, 13)
        for r in csv_rows[1:]:
            self.assertIn(r[5], ("TRUE", "FALSE"))

        st_xlsx, _, xlsx_raw = _http_request(f"{self.base_url}/api/export/excel")
        self.assertEqual(st_xlsx, 200)
        wb = load_workbook(io.BytesIO(xlsx_raw))
        self.assertEqual(wb["Data_Berita"].cell(1, 6).value, "status_upload")
        wb.close()

    def test_classify_preview_endpoint(self) -> None:
        payload = json.dumps(
            {
                "judul": "PT INKA Madiun Kirim Kereta Baru ke Luar Negeri",
                "ringkasan": "Produksi gerbong kereta oleh manufaktur PT INKA di Madiun.",
                "old_kategori": "Pertanian",
                "old_sub_kategori": "Padi",
            }
        ).encode("utf-8")
        st, _, raw = _http_request(
            f"{self.base_url}/api/classify-preview",
            method="POST",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st, 200)
        data = json.loads(raw)
        self.assertEqual(data["kategori"], "Industri Pengolahan")
        self.assertEqual(data["sub_kategori"], "Industri Alat Angkutan")
        self.assertTrue(data["repair"]["diperbarui"])


class TestVercelWSGIEntrypoint(unittest.TestCase):
    """Pengujian entrypoint WSGI Vercel (main.app / main.application) & mode serverless."""

    def _call_wsgi(
        self,
        wsgi_app,
        method: str,
        path: str,
        query: str = "",
        body: bytes = b"",
        content_type: str = "",
    ) -> tuple[int, dict[str, str], bytes]:
        captured: dict[str, object] = {}

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            captured["status"] = int(status.split(" ", 1)[0])
            captured["headers"] = dict(headers)

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": content_type,
            "wsgi.input": io.BytesIO(body),
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "https",
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": True,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }
        chunks = wsgi_app(environ, start_response)
        raw = b"".join(chunks)
        return int(captured["status"]), dict(captured["headers"]), raw  # type: ignore[arg-type]

    def test_main_exports_vercel_entrypoint(self) -> None:
        import main as root_main

        self.assertTrue(hasattr(root_main, "app"))
        self.assertTrue(hasattr(root_main, "application"))
        self.assertTrue(callable(root_main.app))
        self.assertIs(root_main.app, root_main.application)

    def test_wsgi_routes_and_serverless_sync_job(self) -> None:
        from web.wsgi import create_wsgi_app

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            data_dir = tmp_dir / "data"
            out_dir = tmp_dir / "output"
            generate_sample_files(data_dir)

            svc = ScraperWebService(
                data_dir=data_dir,
                output_dir=out_dir,
                auto_load_latest=False,
                sync_jobs=True,  # Simulasi mode serverless Vercel
            )
            wsgi_app = create_wsgi_app(service=svc)

            st_idx, _, html_body = self._call_wsgi(wsgi_app, "GET", "/")
            self.assertEqual(st_idx, 200)
            self.assertIn(b"Dashboard Monitoring Berita Madiun", html_body)

            st_css, _, _ = self._call_wsgi(wsgi_app, "GET", "/static/styles.css")
            self.assertEqual(st_css, 200)

            st_health, _, health_raw = self._call_wsgi(wsgi_app, "GET", "/api/health")
            self.assertEqual(st_health, 200)
            self.assertEqual(json.loads(health_raw)["status"], "ok")

            # Upload file CSV via WSGI multipart
            boundary = "----VercelWsgiBoundary"
            csv_bytes = (
                "judul,link,sumber,tanggal_publikasi,ringkasan\n"
                "PLN UP3 Madiun Tambah Gardu Listrik Baru 2026,"
                "https://example.com/pln-gardu-2026,MadiunToday,2026-11-20,"
                "Peningkatan keandalan jaringan listrik PLN di Kota Madiun.\n"
            ).encode("utf-8")
            mp_body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="vercel_uji.csv"\r\n'
                f"Content-Type: text/csv\r\n\r\n"
            ).encode("utf-8") + csv_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

            st_up, _, up_raw = self._call_wsgi(
                wsgi_app,
                "POST",
                "/api/upload-ref",
                body=mp_body,
                content_type=f"multipart/form-data; boundary={boundary}",
            )
            self.assertEqual(st_up, 200)
            uploaded = json.loads(up_raw)

            # Jalankan scrape job sinkron (serverless mode -> langsung completed)
            scrape_body = json.dumps(
                {
                    "ref_mode": "local",
                    "ref_source": str(data_dir / "contoh_data_upload_2024_2026.xlsx"),
                    "scrape_mode": "file",
                    "scraped_input": uploaded["abs_path"],
                    "output_prefix": "uji_vercel_wsgi",
                }
            ).encode("utf-8")
            st_sc, _, sc_raw = self._call_wsgi(
                wsgi_app,
                "POST",
                "/api/scrape",
                body=scrape_body,
                content_type="application/json",
            )
            self.assertEqual(st_sc, 202)
            job = json.loads(sc_raw)
            self.assertEqual(job["status"], "completed")

            # Cek polling GET /api/jobs/<id> (termasuk baca dari file JSON tersimpan)
            st_job, _, job_raw = self._call_wsgi(wsgi_app, "GET", f"/api/jobs/{job['job_id']}")
            self.assertEqual(st_job, 200)
            self.assertEqual(json.loads(job_raw)["status"], "completed")

            # Cek ekspor CSV & Excel via WSGI
            st_csv, _, csv_out = self._call_wsgi(wsgi_app, "GET", "/api/export/csv")
            self.assertEqual(st_csv, 200)
            rows = list(csv.reader(io.StringIO(csv_out.decode("utf-8-sig"))))
            self.assertEqual(rows[0][5], "status_upload")

            st_xlsx, _, xlsx_out = self._call_wsgi(wsgi_app, "GET", "/api/export/excel")
            self.assertEqual(st_xlsx, 200)
            wb = load_workbook(io.BytesIO(xlsx_out))
            self.assertEqual(wb["Data_Berita"].cell(1, 6).value, "status_upload")
            wb.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
