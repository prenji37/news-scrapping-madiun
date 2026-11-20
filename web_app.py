"""Launcher Web Dashboard & REST API untuk Web Scraper Berita Madiun (HP & PC, 2024–2026+)."""

from __future__ import annotations

import argparse
import logging
import socket
import sys

from web.server import create_server


def _detect_lan_ip() -> str | None:
    """Deteksi alamat IP lokal (Wi-Fi/LAN) agar mudah diakses dari HP pada jaringan yang sama."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return None


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(
        description="Jalankan antarmuka web Dashboard & API Web Scraper Berita Madiun (kompatibel HP & PC)."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host bind server (default: 127.0.0.1; gunakan 0.0.0.0 atau flag --lan untuk akses dari HP).",
    )
    parser.add_argument("--port", type=int, default=8000, help="Port server web (default: 8000)")
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Aktifkan akses jaringan lokal (bind 0.0.0.0) agar web dapat dibuka dari browser HP di Wi-Fi yang sama.",
    )
    parser.add_argument("--verbose", action="store_true", help="Aktifkan log debug")
    args = parser.parse_args(argv)

    bind_host = "0.0.0.0" if args.lan else args.host

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    server = create_server(host=bind_host, port=args.port)
    print("=" * 72)
    print("WEB DASHBOARD SCRAPER BERITA MADIUN (KOMPATIBEL HP & PC | 2024–2026+)")
    print("=" * 72)
    print(f"Akses di PC ini  : http://127.0.0.1:{args.port}")
    if bind_host == "0.0.0.0":
        lan_ip = _detect_lan_ip()
        if lan_ip:
            print(f"Akses di HP (Wi-Fi sama) : http://{lan_ip}:{args.port}")
        else:
            print(f"Akses di HP (Wi-Fi sama) : http://<IP-LAN-PC-ANDA>:{args.port}")
    else:
        print("Tip akses dari HP: jalankan `python web_app.py --lan` agar bisa dibuka di HP (Wi-Fi sama).")
    print("Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 72)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMenghentikan server web...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
