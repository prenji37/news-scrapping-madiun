"""Server HTTP multi-thread (Python stdlib) untuk Dashboard Web & REST API Scraper Berita Madiun."""

from __future__ import annotations

import json
import logging
import mimetypes
import re
from email.parser import BytesParser
from email.policy import default as default_email_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from web.service import ScraperWebService

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_BYTES = 35 * 1024 * 1024  # 35 MB


def _parse_multipart_file(content_type: str, body: bytes) -> tuple[str, bytes]:
    """Ekstrak (filename, file_bytes) dari payload multipart/form-data memakai stdlib email parser."""
    header_prefix = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    )
    msg = BytesParser(policy=default_email_policy).parsebytes(header_prefix + body)
    if not msg.is_multipart():
        raise ValueError("Payload unggahan bukan multipart/form-data yang valid.")
    for part in msg.iter_parts():
        filename = part.get_filename()
        if filename:
            data = part.get_payload(decode=True)
            if data is None:
                data = b""
            return filename, data
    raise ValueError("Tidak ada file ditemukan dalam permintaan unggahan.")


class ScraperRequestHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler untuk SPA Dashboard & JSON/File REST API."""

    server: "ScraperHTTPServer"  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.debug("%s - %s", self.address_string(), format % args)

    # --- Helpers respons ---
    def _send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str,
        download_name: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            safe_dl = re.sub(r"[^A-Za-z0-9._-]+", "_", download_name)
            self.send_header("Content-Disposition", f'attachment; filename="{safe_dl}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        length_str = self.headers.get("Content-Length", "0")
        try:
            length = int(length_str)
        except ValueError as exc:
            raise ValueError("Header Content-Length tidak valid.") from exc
        if length < 0 or length > MAX_UPLOAD_BYTES:
            raise ValueError(f"Ukuran payload melebihi batas {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
        return self.rfile.read(length) if length > 0 else b""

    def _read_json_body(self) -> dict[str, Any]:
        body = self._read_body()
        if not body:
            return {}
        try:
            parsed = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Format JSON tidak valid: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Body JSON harus berupa objek key-value.")
        return parsed

    def _serve_static_file(self, rel_path: str) -> None:
        cleaned = unquote(rel_path).lstrip("/")
        target = (STATIC_DIR / cleaned).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Berkas statis tidak ditemukan."})
            return
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
            ctype += "; charset=utf-8"
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype)

    # --- Routing GET ---
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        svc = self.server.service

        try:
            if path in {"/", "/index.html"}:
                self._serve_static_file("index.html")
                return
            if path.startswith("/static/"):
                self._serve_static_file(path[len("/static/") :])
                return
            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return
            if path == "/api/bootstrap":
                self._send_json(HTTPStatus.OK, svc.get_bootstrap_payload())
                return
            if path == "/api/rows":
                data = svc.query_rows(
                    q=qs.get("q", [""])[0],
                    status=qs.get("status", ["ALL"])[0],
                    kategori=qs.get("kategori", [""])[0],
                    month=qs.get("month", [""])[0],
                    page=int(qs.get("page", ["1"])[0] or "1"),
                    page_size=int(qs.get("page_size", ["25"])[0] or "25"),
                )
                self._send_json(HTTPStatus.OK, data)
                return
            if path == "/api/audit":
                self._send_json(HTTPStatus.OK, svc.get_audit_payload())
                return
            if path.startswith("/api/jobs/"):
                job_id = path[len("/api/jobs/") :].strip("/")
                job = svc.get_job(job_id)
                if not job:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Job '{job_id}' tidak ditemukan."})
                    return
                self._send_json(HTTPStatus.OK, job)
                return
            if path in {"/api/export/csv", "/api/export/excel", "/api/export/report"}:
                req_prefix = qs.get("prefix", [""])[0].strip() or svc.active_prefix
                if not req_prefix or not re.fullmatch(r"[A-Za-z0-9._-]+", req_prefix):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Belum ada file output untuk diunduh."})
                    return
                if path == "/api/export/csv":
                    f_path = svc.output_dir / f"{req_prefix}.csv"
                    ctype = "text/csv; charset=utf-8"
                elif path == "/api/export/excel":
                    f_path = svc.output_dir / f"{req_prefix}.xlsx"
                    ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                else:
                    f_path = svc.output_dir / f"{req_prefix}_laporan.txt"
                    ctype = "text/plain; charset=utf-8"

                if not f_path.exists():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"File tidak ditemukan: {f_path.name}"})
                    return
                self._send_bytes(HTTPStatus.OK, f_path.read_bytes(), ctype, download_name=f_path.name)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint tidak ditemukan: {path}"})
        except Exception as exc:
            logger.exception("Kesalahan GET %s: %s", path, exc)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    # --- Routing POST ---
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        svc = self.server.service

        try:
            if path == "/api/upload-ref":
                ctype = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in ctype.lower():
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Gunakan multipart/form-data untuk mengunggah file."},
                    )
                    return
                body = self._read_body()
                filename, file_bytes = _parse_multipart_file(ctype, body)
                uploaded = svc.upload_reference_file(filename, file_bytes)
                self._send_json(HTTPStatus.OK, uploaded)
                return

            if path == "/api/scrape":
                payload = self._read_json_body()
                job = svc.start_scrape_job(payload)
                self._send_json(HTTPStatus.ACCEPTED, job)
                return

            if path == "/api/classify-preview":
                payload = self._read_json_body()
                res = svc.classify_preview(
                    judul=str(payload.get("judul", "")),
                    ringkasan=str(payload.get("ringkasan", "")),
                    isi_berita=str(payload.get("isi_berita", "")),
                    old_kategori=str(payload.get("old_kategori", "")),
                    old_sub_kategori=str(payload.get("old_sub_kategori", "")),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            m_load = re.fullmatch(r"/api/runs/([^/]+)/load", path)
            if m_load:
                prefix = unquote(m_load.group(1))
                boot = svc.load_saved_run(prefix)
                self._send_json(HTTPStatus.OK, boot)
                return

            m_row = re.fullmatch(r"/api/rows/(\d+)", path)
            if m_row:
                row_idx = int(m_row.group(1))
                payload = self._read_json_body()
                updated = svc.update_row(
                    row_index=row_idx,
                    status_upload=payload.get("status_upload"),
                    kategori=payload.get("kategori"),
                    sub_kategori=payload.get("sub_kategori"),
                )
                self._send_json(HTTPStatus.OK, updated)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint POST tidak ditemukan: {path}"})
        except (ValueError, FileNotFoundError, IndexError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            logger.exception("Kesalahan POST %s: %s", path, exc)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    # --- Routing PATCH ---
    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        svc = self.server.service

        try:
            m_row = re.fullmatch(r"/api/rows/(\d+)", path)
            if m_row:
                row_idx = int(m_row.group(1))
                payload = self._read_json_body()
                updated = svc.update_row(
                    row_index=row_idx,
                    status_upload=payload.get("status_upload"),
                    kategori=payload.get("kategori"),
                    sub_kategori=payload.get("sub_kategori"),
                )
                self._send_json(HTTPStatus.OK, updated)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint PATCH tidak ditemukan: {path}"})
        except (ValueError, IndexError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            logger.exception("Kesalahan PATCH %s: %s", path, exc)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


class ScraperHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer dengan referensi ScraperWebService terpasang."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        service: ScraperWebService | None = None,
    ) -> None:
        self.service = service or ScraperWebService()
        super().__init__(server_address, ScraperRequestHandler)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    service: ScraperWebService | None = None,
) -> ScraperHTTPServer:
    """Bangun instance ScraperHTTPServer siap dijalankan atau diuji."""
    return ScraperHTTPServer((host, port), service=service)
