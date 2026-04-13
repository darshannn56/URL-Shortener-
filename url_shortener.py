"""
Mini URL Shortener with Analytics
A fully local URL shortener with click tracking, expiry, QR code generation, and a web dashboard.
"""

import hashlib
import json
import os
import random
import string
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
import http.server
import socketserver
import threading
import webbrowser

try:
    import qrcode
    from PIL import Image
    QR_AVAILABLE = True
except ImportError:
    QR_AVAILABLE = False

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    from rich.text import Text
except ImportError:
    os.system("pip install rich --break-system-packages -q")
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    from rich.text import Text

console = Console()
DATA_FILE = Path("url_shortener_data.json")
BASE_URL = "http://localhost:8080"
PORT = 8080


def load_db() -> dict:
    if DATA_FILE.exists():
        with open(DATA_FILE) as f:
            return json.load(f)
    return {"urls": {}}


def save_db(db: dict):
    with open(DATA_FILE, "w") as f:
        json.dump(db, f, indent=2)


def generate_code(length: int = 6) -> str:
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def shorten_url(long_url: str, custom_code: Optional[str] = None, expires_days: Optional[int] = None, tag: str = "") -> str:
    db = load_db()

    # Validate URL
    parsed = urlparse(long_url)
    if not parsed.scheme:
        long_url = "https://" + long_url

    # Check if already exists
    for code, data in db["urls"].items():
        if data["long_url"] == long_url and not custom_code:
            console.print(f"[yellow]  URL already shortened: {BASE_URL}/{code}[/yellow]")
            return code

    code = custom_code if custom_code else generate_code()

    # Ensure unique
    attempts = 0
    while code in db["urls"] and not custom_code:
        code = generate_code()
        attempts += 1
        if attempts > 100:
            code = generate_code(8)
            break

    if custom_code and custom_code in db["urls"]:
        console.print(f"[red]  Custom code '{custom_code}' already taken![/red]")
        return None

    expiry = None
    if expires_days:
        expiry = (datetime.now() + timedelta(days=expires_days)).isoformat()

    db["urls"][code] = {
        "long_url": long_url,
        "short_code": code,
        "created_at": datetime.now().isoformat(),
        "expires_at": expiry,
        "tag": tag,
        "clicks": 0,
        "click_history": [],
        "referrers": {},
    }

    save_db(db)
    return code


def resolve_url(code: str) -> Optional[str]:
    db = load_db()
    if code not in db["urls"]:
        return None

    data = db["urls"][code]

    # Check expiry
    if data["expires_at"]:
        if datetime.now() > datetime.fromisoformat(data["expires_at"]):
            return None

    # Track click
    data["clicks"] += 1
    data["click_history"].append(datetime.now().isoformat())
    save_db(db)

    return data["long_url"]


def print_analytics(code: Optional[str] = None):
    db = load_db()

    if not db["urls"]:
        console.print("[yellow]No URLs tracked yet.[/yellow]")
        return

    urls_to_show = {code: db["urls"][code]} if code and code in db["urls"] else db["urls"]

    table = Table(
        title="📊 URL Analytics",
        box=box.ROUNDED,
        border_style="cyan",
        show_lines=True
    )
    table.add_column("Short Code", style="bold cyan", width=12)
    table.add_column("Destination", width=35)
    table.add_column("Clicks", justify="right", width=8)
    table.add_column("Created", width=12)
    table.add_column("Expires", width=12)
    table.add_column("Tag", width=12)
    table.add_column("Trend (last 7d)", width=20)

    for code_key, data in urls_to_show.items():
        # Calculate 7-day sparkline
        today = datetime.now().date()
        last7 = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        click_dates = [c[:10] for c in data["click_history"]]

        bars = " ▁▂▃▄▅▆▇█"
        max_day = max((click_dates.count(d) for d in last7), default=0) or 1
        sparkline = ""
        for d in last7:
            count = click_dates.count(d)
            bar_idx = min(int(count / max_day * 8), 8)
            sparkline += bars[bar_idx]

        expires = data["expires_at"][:10] if data["expires_at"] else "∞"
        dest = data["long_url"]
        if len(dest) > 33:
            dest = dest[:30] + "..."

        click_style = "bold green" if data["clicks"] > 10 else "white"

        table.add_row(
            f"{BASE_URL}/{code_key}",
            dest,
            Text(str(data["clicks"]), style=click_style),
            data["created_at"][:10],
            expires,
            data.get("tag", ""),
            sparkline,
        )

    console.print()
    console.print(table)

    # Summary
    total_clicks = sum(d["clicks"] for d in db["urls"].values())
    console.print(f"\n  📈 Total URLs: {len(db['urls'])}  •  Total clicks: {total_clicks}\n")


def generate_qr(code: str, output_path: str = None):
    if not QR_AVAILABLE:
        console.print("[yellow]  Install qrcode for QR generation: pip install qrcode[images][/yellow]")
        return

    short_url = f"{BASE_URL}/{code}"
    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(short_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    if not output_path:
        output_path = f"qr_{code}.png"

    img.save(output_path)
    console.print(f"[green]  📱 QR code saved: {output_path}[/green]")


def generate_html_dashboard(db: dict) -> str:
    rows = ""
    for code, data in db["urls"].items():
        rows += f"""
        <tr>
            <td><a href="{BASE_URL}/{code}" target="_blank">/{code}</a></td>
            <td><a href="{data['long_url']}" target="_blank">{data['long_url'][:50]}...</a></td>
            <td>{data['clicks']}</td>
            <td>{data['created_at'][:10]}</td>
            <td>{data.get('tag', '-')}</td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>URL Shortener Dashboard</title>
<style>
  body {{ font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 2rem; }}
  h1 {{ color: #38bdf8; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 1rem; }}
  th {{ background: #1e293b; color: #38bdf8; padding: 0.75rem; text-align: left; }}
  td {{ padding: 0.75rem; border-bottom: 1px solid #1e293b; }}
  tr:hover td {{ background: #1e293b; }}
  a {{ color: #38bdf8; text-decoration: none; }}
  .stats {{ display: flex; gap: 2rem; margin: 1rem 0; }}
  .stat {{ background: #1e293b; padding: 1rem 2rem; border-radius: 8px; border-left: 4px solid #38bdf8; }}
  .stat h2 {{ margin: 0; color: #38bdf8; font-size: 2rem; }}
  .stat p {{ margin: 0; color: #94a3b8; }}
</style>
</head>
<body>
<h1>🔗 URL Shortener Dashboard</h1>
<div class="stats">
  <div class="stat"><h2>{len(db['urls'])}</h2><p>Total URLs</p></div>
  <div class="stat"><h2>{sum(d['clicks'] for d in db['urls'].values())}</h2><p>Total Clicks</p></div>
</div>
<table>
  <thead><tr><th>Short URL</th><th>Destination</th><th>Clicks</th><th>Created</th><th>Tag</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
</body>
</html>"""


class RedirectHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        code = self.path.lstrip("/")

        if code == "":
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            db = load_db()
            self.wfile.write(generate_html_dashboard(db).encode())
            return

        long_url = resolve_url(code)
        if long_url:
            self.send_response(302)
            self.send_header("Location", long_url)
            self.end_headers()
        else:
            self.send_response(404)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>404 - Short URL not found or expired</h1>")

    def log_message(self, format, *args):
        pass  # Suppress server logs


def start_server():
    with socketserver.TCPServer(("", PORT), RedirectHandler) as httpd:
        console.print(f"\n[bold green]🚀 Server running at {BASE_URL}[/bold green]")
        console.print(f"[dim]   Dashboard: {BASE_URL}/[/dim]")
        console.print(f"[dim]   Press Ctrl+C to stop[/dim]\n")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            console.print("\n[yellow]Server stopped.[/yellow]\n")


def interactive_menu():
    while True:
        console.print("\n[bold cyan]🔗 URL Shortener[/bold cyan]")
        console.print("  [1] Shorten URL")
        console.print("  [2] View analytics")
        console.print("  [3] Start redirect server")
        console.print("  [4] Generate QR code")
        console.print("  [5] Exit\n")

        choice = input("  Choice: ").strip()

        if choice == "1":
            long_url = input("  Long URL: ").strip()
            custom = input("  Custom code (optional): ").strip() or None
            expires = input("  Expires in days (optional): ").strip()
            expires = int(expires) if expires.isdigit() else None
            tag = input("  Tag (optional): ").strip()

            code = shorten_url(long_url, custom, expires, tag)
            if code:
                console.print(f"\n  [bold green]✅ Short URL: {BASE_URL}/{code}[/bold green]\n")

        elif choice == "2":
            code_filter = input("  Filter by code (optional, Enter for all): ").strip() or None
            print_analytics(code_filter)

        elif choice == "3":
            start_server()

        elif choice == "4":
            code = input("  Enter short code: ").strip()
            generate_qr(code)

        elif choice == "5":
            break


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        # Quick shorten from CLI: python url_shortener.py https://example.com
        url = sys.argv[1]
        code = shorten_url(url)
        if code:
            print(f"{BASE_URL}/{code}")
    else:
        interactive_menu()
