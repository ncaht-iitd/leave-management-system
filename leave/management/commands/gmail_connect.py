"""
Connect the Gmail account that sends the system's emails. Run once, on your own computer:

    python manage.py gmail_connect --client-id ... --client-secret ...

A browser window opens, you sign in to the Gmail account and allow "send email".
The command then prints GMAIL_REFRESH_TOKEN for you to paste into Render.
See README.md, "Connect Gmail", for creating the client ID first.
"""
import http.server
import secrets
import threading
import urllib.parse
import webbrowser

import requests
from django.core.management.base import BaseCommand, CommandError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/gmail.send"


class Command(BaseCommand):
    help = "Get a Gmail refresh token for sending email through the Gmail API."

    def add_arguments(self, parser):
        parser.add_argument("--client-id", required=True)
        parser.add_argument("--client-secret", required=True)
        parser.add_argument("--port", type=int, default=8765)

    def handle(self, *args, **opts):
        redirect_uri = f"http://localhost:{opts['port']}/"
        state = secrets.token_urlsafe(16)
        received = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                received.update({k: v[0] for k, v in query.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h2>Done. You can close this tab and go back to the terminal.</h2>".encode())

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("localhost", opts["port"]), Handler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()

        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": opts["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
            "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
        })
        self.stdout.write("Opening your browser. If it doesn't open, visit this address:\n\n" + url + "\n")
        webbrowser.open(url)
        thread.join(timeout=300)
        server.server_close()

        if received.get("state") != state or "code" not in received:
            raise CommandError(f"Did not receive a sign-in code ({received.get('error', 'timed out')}).")
        resp = requests.post(TOKEN_URL, data={
            "code": received["code"], "client_id": opts["client_id"], "client_secret": opts["client_secret"],
            "redirect_uri": redirect_uri, "grant_type": "authorization_code",
        }, timeout=30)
        if resp.status_code != 200 or "refresh_token" not in resp.json():
            raise CommandError(f"Google refused the exchange: {resp.text[:400]}")
        self.stdout.write(self.style.SUCCESS("\nConnected. Add these to Render > Environment:\n"))
        self.stdout.write(f"GMAIL_CLIENT_ID={opts['client_id']}")
        self.stdout.write(f"GMAIL_CLIENT_SECRET={opts['client_secret']}")
        self.stdout.write(f"GMAIL_REFRESH_TOKEN={resp.json()['refresh_token']}")
        self.stdout.write("GMAIL_SENDER=<the Gmail address you just signed in with>")
