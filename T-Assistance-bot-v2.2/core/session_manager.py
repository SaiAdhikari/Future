"""Automatic Zerodha login and daily access-token management."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

from kiteconnect import KiteConnect
from kiteconnect.exceptions import InputException, TokenException

from config import API_KEY, API_SECRET, REDIRECT_URL
from data.kite_client import get_kite, set_access_token
from utils.env_manager import save_access_token


AUTH_TIMEOUT_SECONDS = 180


class _CallbackHandler(BaseHTTPRequestHandler):
    request_token = None
    error = None
    callback_path = "/callback"

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path != self.callback_path:
            self.send_error(404)
            return

        query = parse_qs(parsed.query)

        type(self).request_token = query.get("request_token", [None])[0]
        type(self).error = query.get("message", query.get("status", [None]))[0]

        success = bool(type(self).request_token)

        self.send_response(200 if success else 400)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

        message = (
            "Authentication complete. You can close this tab."
            if success
            else "Authentication failed. Return to terminal."
        )

        self.wfile.write(
            f"<html><body><h2>{message}</h2></body></html>".encode("utf-8")
        )

    def log_message(self, format, *args):
        return


def _validate_credentials():
    if not API_KEY:
        raise RuntimeError("KITE_API_KEY missing in .env")

    if not API_SECRET:
        raise RuntimeError("KITE_API_SECRET missing in .env")


def _receive_request_token(login_url):
    redirect = urlparse(REDIRECT_URL)

    if redirect.scheme != "http" or redirect.hostname not in ("127.0.0.1", "localhost"):
        raise RuntimeError(
            "KITE_REDIRECT_URL must be localhost, example: "
            "http://127.0.0.1:8765/callback"
        )

    port = redirect.port or 80

    _CallbackHandler.request_token = None
    _CallbackHandler.error = None
    _CallbackHandler.callback_path = redirect.path or "/callback"

    server = HTTPServer((redirect.hostname, port), _CallbackHandler)
    server.timeout = 1

    deadline = time.monotonic() + AUTH_TIMEOUT_SECONDS

    try:
        webbrowser.open(login_url)

        while time.monotonic() < deadline and not _CallbackHandler.request_token:
            server.handle_request()

    finally:
        server.server_close()

    if not _CallbackHandler.request_token:
        detail = f": {_CallbackHandler.error}" if _CallbackHandler.error else ""
        raise RuntimeError(f"Zerodha authentication timed out or failed{detail}")

    return _CallbackHandler.request_token


def _authenticate():
    _validate_credentials()

    fresh_kite = KiteConnect(api_key=API_KEY)

    print("Zerodha authentication required")
    print("Opening the Kite login page in your browser...")

    request_token = _receive_request_token(
        fresh_kite.login_url()
    )

    session = fresh_kite.generate_session(
        request_token=request_token,
        api_secret=API_SECRET,
    )

    access_token = session["access_token"]

    save_access_token(access_token)
    set_access_token(access_token)

    return fresh_kite.profile()


def connect():
    kite = get_kite()

    try:
        return kite.profile()

    except (TokenException, InputException):
        return _authenticate()