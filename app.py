"""Entry point for Liveon Pharmaceutical GST Invoice & Billing App (Windows Desktop & Web)."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import threading
import urllib.request
import webbrowser

from server import create_server

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge() -> str | None:
    for path in EDGE_PATHS:
        if os.path.isfile(path):
            return path
    return None


def is_server_alive(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def launch_desktop_window(url: str) -> subprocess.Popen | None:
    edge = find_edge()
    if not edge:
        webbrowser.open(url)
        return None
    profile_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "edge_app_profile")
    os.makedirs(profile_dir, exist_ok=True)
    return subprocess.Popen(
        [
            edge,
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1320,860",
            "--no-first-run",
        ]
    )


def get_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return None


def main() -> None:
    default_port = int(os.environ.get("PORT", "8765"))
    parser = argparse.ArgumentParser(description="Liveon Pharmaceutical GST Billing Application")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1; use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=default_port, help="Port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Run web server without opening a browser")
    parser.add_argument("--desktop", action="store_true", help="Open as standalone Windows desktop window")
    args = parser.parse_args()

    browser_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    base_url = f"http://{browser_host}:{args.port}"
    if is_server_alive(base_url):
        if args.desktop:
            launch_desktop_window(base_url)
        elif not args.no_browser:
            webbrowser.open(base_url)
        return

    srv, actual_port = create_server(host=args.host, port=args.port)
    actual_url = f"http://{browser_host}:{actual_port}"
    print(f"Liveon Pharmaceutical Billing running at {actual_url}")
    if args.host == "0.0.0.0":
        lan_ip = get_lan_ip()
        if lan_ip:
            print(f"Network / Wi-Fi URL (for other devices): http://{lan_ip}:{actual_port}")

    if args.desktop:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        proc = launch_desktop_window(actual_url)
        if proc is not None:
            proc.wait()
            srv.shutdown()
            srv.server_close()
            return
        try:
            thread.join()
        except KeyboardInterrupt:
            srv.shutdown()
            srv.server_close()
        return

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(actual_url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        srv.shutdown()
        srv.server_close()


if __name__ == "__main__":
    main()
