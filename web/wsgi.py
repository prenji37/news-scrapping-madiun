"""Aplikasi WSGI (PEP 3333) murni Python stdlib untuk deployment Vercel & server WSGI lainnya."""

from __future__ import annotations

import json
import logging
import mimetypes
import re
import threading
from http import HTTPStatus
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs, unquote

from web.server import MAX_UPLOAD_BYTES, STATIC_DIR, _parse_multipart_file
from web.service import ScraperWebService

logger = logging.getLogger(__name__)

StartResponse = Callable[[str, list[tuple[str, str]]], Any]


def _status_line(status: HTTPStatus | int) -> str:
    st = HTTPStatus(status)
    return f"{st.value} {st.phrase}"


def _read_wsgi_body(environ: dict[str, Any]) -> bytes:
    raw_len = environ.get("CONTENT_LENGTH") or "0"
    try:
        length = int(raw_len)
    except ValueError as exc:
        raise ValueError("Header Content-Length tidak valid.") from exc
    if length < 0 or length > MAX_UPLOAD_BYTES:
        raise ValueError(
            f"Ukuran payload melebihi batas {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
        )
    if length == 0:
        return b""
    stream = environ.get("wsgi.input")
    return stream.read(length) if stream is not None else b""


def _read_wsgi_json(environ: dict[str, Any]) -> dict[str, Any]:
    body = _read_wsgi_body(environ)
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Format JSON tidak valid: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Body JSON harus berupa objek key-value.")
    return parsed


def _json_response(
    start_response: StartResponse,
    status: HTTPStatus | int,
    payload: Any,
    head_only: bool = False,
) -> list[bytes]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(raw))),
        ("Cache-Control", "no-store"),
    ]
    start_response(_status_line(status), headers)
    return [b""] if head_only else [raw]


def _bytes_response(
    start_response: StartResponse,
    status: HTTPStatus | int,
    data: bytes,
    content_type: str,
    download_name: str | None = None,
    head_only: bool = False,
) -> list[bytes]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(data))),
    ]
    if download_name:
        safe_dl = re.sub(r"[^A-Za-z0-9._-]+", "_", download_name)
        headers.append(("Content-Disposition", f'attachment; filename="{safe_dl}"'))
    start_response(_status_line(status), headers)
    return [b""] if head_only else [data]


def _serve_static(
    start_response: StartResponse,
    rel_path: str,
    head_only: bool = False,
) -> list[bytes]:
    cleaned = unquote(rel_path).lstrip("/")
    target = (STATIC_DIR / cleaned).resolve()
    if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
        return _json_response(
            start_response,
            HTTPStatus.NOT_FOUND,
            {"error": "Berkas statis tidak ditemukan."},
            head_only=head_only,
        )
    ctype, _ = mimetypes.guess_type(str(target))
    if not ctype:
        ctype = "application/octet-stream"
    if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
        ctype += "; charset=utf-8"
    return _bytes_response(
        start_response,
        HTTPStatus.OK,
        target.read_bytes(),
        ctype,
        head_only=head_only,
    )


def create_wsgi_app(
    service: ScraperWebService | None = None,
) -> Callable[[dict[str, Any], StartResponse], Iterable[bytes]]:
    """
    Buat WSGI callable `app(environ, start_response)` yang kompatibel dengan Vercel Python Runtime.
    Inisialisasi ScraperWebService dilakukan lazy pada permintaan pertama agar import modul cepat.
    """
    state: dict[str, ScraperWebService | None] = {"service": service}
    init_lock = threading.Lock()

    def get_service() -> ScraperWebService:
        svc = state["service"]
        if svc is None:
            with init_lock:
                svc = state["service"]
                if svc is None:
                    svc = ScraperWebService()
                    state["service"] = svc
        return svc

    def wsgi_app(environ: dict[str, Any], start_response: StartResponse) -> Iterable[bytes]:
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path = environ.get("PATH_INFO") or "/"
        qs = parse_qs(environ.get("QUERY_STRING", ""))
        head_only = method == "HEAD"

        try:
            # --- GET & HEAD ---
            if method in {"GET", "HEAD"}:
                if path in {"/", "/index.html"}:
                    return _serve_static(start_response, "index.html", head_only=head_only)
                if path.startswith("/static/"):
                    return _serve_static(start_response, path[len("/static/") :], head_only=head_only)
                if path == "/api/health":
                    return _json_response(
                        start_response, HTTPStatus.OK, {"status": "ok"}, head_only=head_only
                    )

                svc = get_service()

                if path == "/api/bootstrap":
                    return _json_response(
                        start_response, HTTPStatus.OK, svc.get_bootstrap_payload(), head_only=head_only
                    )
                if path == "/api/rows":
                    data = svc.query_rows(
                        q=qs.get("q", [""])[0],
                        status=qs.get("status", ["ALL"])[0],
                        kategori=qs.get("kategori", [""])[0],
                        month=qs.get("month", [""])[0],
                        page=int(qs.get("page", ["1"])[0] or "1"),
                        page_size=int(qs.get("page_size", ["25"])[0] or "25"),
                    )
                    return _json_response(start_response, HTTPStatus.OK, data, head_only=head_only)
                if path == "/api/audit":
                    return _json_response(
                        start_response, HTTPStatus.OK, svc.get_audit_payload(), head_only=head_only
                    )
                if path.startswith("/api/jobs/"):
                    job_id = path[len("/api/jobs/") :].strip("/")
                    job = svc.get_job(job_id)
                    if not job:
                        return _json_response(
                            start_response,
                            HTTPStatus.NOT_FOUND,
                            {"error": f"Job '{job_id}' tidak ditemukan."},
                            head_only=head_only,
                        )
                    return _json_response(start_response, HTTPStatus.OK, job, head_only=head_only)
                if path in {"/api/export/csv", "/api/export/excel", "/api/export/report"}:
                    req_prefix = qs.get("prefix", [""])[0].strip() or svc.active_prefix
                    if not req_prefix or not re.fullmatch(r"[A-Za-z0-9._-]+", req_prefix):
                        return _json_response(
                            start_response,
                            HTTPStatus.NOT_FOUND,
                            {"error": "Belum ada file output untuk diunduh."},
                            head_only=head_only,
                        )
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
                        return _json_response(
                            start_response,
                            HTTPStatus.NOT_FOUND,
                            {"error": f"File tidak ditemukan: {f_path.name}"},
                            head_only=head_only,
                        )
                    return _bytes_response(
                        start_response,
                        HTTPStatus.OK,
                        f_path.read_bytes(),
                        ctype,
                        download_name=f_path.name,
                        head_only=head_only,
                    )

                return _json_response(
                    start_response,
                    HTTPStatus.NOT_FOUND,
                    {"error": f"Endpoint tidak ditemukan: {path}"},
                    head_only=head_only,
                )

            # --- POST ---
            if method == "POST":
                svc = get_service()
                if path == "/api/upload-ref":
                    ctype = environ.get("CONTENT_TYPE", "")
                    if "multipart/form-data" not in ctype.lower():
                        return _json_response(
                            start_response,
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Gunakan multipart/form-data untuk mengunggah file."},
                        )
                    body = _read_wsgi_body(environ)
                    filename, file_bytes = _parse_multipart_file(ctype, body)
                    uploaded = svc.upload_reference_file(filename, file_bytes)
                    return _json_response(start_response, HTTPStatus.OK, uploaded)

                if path == "/api/scrape":
                    payload = _read_wsgi_json(environ)
                    job = svc.start_scrape_job(payload)
                    return _json_response(start_response, HTTPStatus.ACCEPTED, job)

                if path == "/api/classify-preview":
                    payload = _read_wsgi_json(environ)
                    res = svc.classify_preview(
                        judul=str(payload.get("judul", "")),
                        ringkasan=str(payload.get("ringkasan", "")),
                        isi_berita=str(payload.get("isi_berita", "")),
                        old_kategori=str(payload.get("old_kategori", "")),
                        old_sub_kategori=str(payload.get("old_sub_kategori", "")),
                    )
                    return _json_response(start_response, HTTPStatus.OK, res)

                m_load = re.fullmatch(r"/api/runs/([^/]+)/load", path)
                if m_load:
                    prefix = unquote(m_load.group(1))
                    boot = svc.load_saved_run(prefix)
                    return _json_response(start_response, HTTPStatus.OK, boot)

                m_row = re.fullmatch(r"/api/rows/(\d+)", path)
                if m_row:
                    row_idx = int(m_row.group(1))
                    payload = _read_wsgi_json(environ)
                    updated = svc.update_row(
                        row_index=row_idx,
                        status_upload=payload.get("status_upload"),
                        kategori=payload.get("kategori"),
                        sub_kategori=payload.get("sub_kategori"),
                    )
                    return _json_response(start_response, HTTPStatus.OK, updated)

                return _json_response(
                    start_response,
                    HTTPStatus.NOT_FOUND,
                    {"error": f"Endpoint POST tidak ditemukan: {path}"},
                )

            # --- PATCH ---
            if method == "PATCH":
                svc = get_service()
                m_row = re.fullmatch(r"/api/rows/(\d+)", path)
                if m_row:
                    row_idx = int(m_row.group(1))
                    payload = _read_wsgi_json(environ)
                    updated = svc.update_row(
                        row_index=row_idx,
                        status_upload=payload.get("status_upload"),
                        kategori=payload.get("kategori"),
                        sub_kategori=payload.get("sub_kategori"),
                    )
                    return _json_response(start_response, HTTPStatus.OK, updated)
                return _json_response(
                    start_response,
                    HTTPStatus.NOT_FOUND,
                    {"error": f"Endpoint PATCH tidak ditemukan: {path}"},
                )

            return _json_response(
                start_response,
                HTTPStatus.METHOD_NOT_ALLOWED,
                {"error": f"Metode HTTP '{method}' tidak didukung."},
            )
        except (ValueError, FileNotFoundError, IndexError) as exc:
            return _json_response(start_response, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            logger.exception("Kesalahan WSGI %s %s: %s", method, path, exc)
            return _json_response(
                start_response, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)}
            )

    return wsgi_app
