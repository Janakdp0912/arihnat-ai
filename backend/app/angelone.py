"""Read-only Indian equity prices and candles from Angel One SmartAPI.

Needs all four ANGELONE_* settings. This module logs in
and reads quotes; it has no order code. Any failure returns no quote, and the
caller shows no price (unless PRICE_SOURCE=any). Credentials and tokens are never logged.

For the account holder's own use: do not show these prices to other people
without permission from Angel One / the exchange.

Endpoints follow the official SDK (github.com/angel-one/smartapi-python).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import struct
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from .config import settings

log = logging.getLogger(__name__)

ROOT = "https://apiconnect.angelone.in"
LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
QUOTE_PATH = "/rest/secure/angelbroking/market/v1/quote"
CANDLE_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
IST = timezone(timedelta(hours=5, minutes=30))
MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"

SOURCE = "Angel One"
BATCH = 50  # tokens per quote request
MIN_GAP = 1.1  # seconds between quote requests
LOGIN_COOLDOWN = 300  # after a failed login, so a wrong PIN cannot lock the account
MASTER_TTL = 12 * 3600
MASTER_RETRY = 300

_lock = threading.Lock()  # session + request pacing
_master_lock = threading.Lock()
_jwt = ""
_login_failed_at = 0.0
_last_call = 0.0
_master: dict[tuple[str, str], str] = {}  # (exchange, symbol) -> token
_master_at = 0.0
_master_tried_at = 0.0
_master_loading = False


def configured() -> bool:
    return all((
        settings.angelone_api_key, settings.angelone_client_code,
        settings.angelone_pin, settings.angelone_totp_secret,
    ))


def totp(secret: str, at: float | None = None) -> str:
    """Six-digit time-based one-time code (RFC 6238)."""
    clean = secret.replace(" ", "").upper()
    key = base64.b32decode(clean + "=" * (-len(clean) % 8))
    counter = struct.pack(">Q", int((time.time() if at is None else at) // 30))
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def _headers(jwt: str = "") -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-UserType": "USER",
        "X-SourceID": "WEB",
        "X-ClientLocalIP": "127.0.0.1",
        "X-ClientPublicIP": "127.0.0.1",
        "X-MACAddress": "00:00:00:00:00:00",
        "X-PrivateKey": settings.angelone_api_key,
    }
    if jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    return headers


def _post(path: str, body: dict, jwt: str = "") -> tuple[int, dict]:
    response = httpx.post(ROOT + path, json=body, headers=_headers(jwt), timeout=8)
    try:
        data = response.json()
    except ValueError:
        data = {}
    return response.status_code, data if isinstance(data, dict) else {}


def _login() -> str:
    """Caller holds _lock."""
    global _jwt, _login_failed_at
    if _jwt:
        return _jwt
    if time.time() - _login_failed_at < LOGIN_COOLDOWN:
        return ""
    try:
        status, data = _post(LOGIN_PATH, {
            "clientcode": settings.angelone_client_code,
            "password": settings.angelone_pin,
            "totp": totp(settings.angelone_totp_secret),
        })
        _jwt = str((data.get("data") or {}).get("jwtToken") or "").removeprefix("Bearer ")
        if not _jwt:
            log.warning("Angel One login refused (HTTP %s): %s %s", status,
                        data.get("errorcode", ""), str(data.get("message", ""))[:160])
    except Exception as exc:  # noqa: BLE001 - fall back to Yahoo
        log.warning("Angel One login failed: %s", type(exc).__name__)
    if not _jwt:
        _login_failed_at = time.time()
    return _jwt


def _load_master() -> None:
    """Download the instrument list and keep only NSE/BSE symbols."""
    global _master, _master_at, _master_loading
    try:
        response = httpx.get(MASTER_URL, timeout=90)
        response.raise_for_status()
        table = {
            (row["exch_seg"], str(row["symbol"]).upper()): str(row["token"])
            for row in response.json()
            if row.get("exch_seg") in ("NSE", "BSE")
        }
        if table:
            _master, _master_at = table, time.time()
            log.info("Angel One instrument list loaded: %s symbols", len(table))
    except Exception as exc:  # noqa: BLE001
        log.warning("Angel One instrument list failed: %s", type(exc).__name__)
    finally:
        _master_loading = False


def _ensure_master() -> None:
    """Load in the background; the file is large and quotes must not wait for it."""
    global _master_loading, _master_tried_at
    now = time.time()
    with _master_lock:
        if _master_loading or now - _master_at < MASTER_TTL or now - _master_tried_at < MASTER_RETRY:
            return
        _master_loading, _master_tried_at = True, now
    threading.Thread(target=_load_master, name="angelone-instruments", daemon=True).start()


#: Index symbols the app uses -> Angel One (exchange, token).
INDICES = {"^NSEI": ("NSE", "99926000"), "^NSEBANK": ("NSE", "99926009"), "^BSESN": ("BSE", "99919000")}


#: Symbols stored by older seed data that the exchange does not use.
RENAMED = {"INFOSYS": "INFY"}


def covers(symbol: str) -> bool:
    """NSE/BSE stocks and the main Indian indices."""
    return symbol.upper().endswith((".NS", ".BO")) or symbol.upper() in INDICES


def warm_up() -> None:
    if configured():
        _ensure_master()


def _wait_for_master() -> None:
    """The list loads in the background; only the first use after a restart waits."""
    _ensure_master()
    if not _master:
        for _ in range(100):
            if _master or not _master_loading:
                break
            time.sleep(0.2)


def instrument(symbol: str) -> tuple[str, str] | None:
    """(exchange, token) for a Yahoo symbol such as RELIANCE.NS or 500325.BO."""
    if symbol.upper() in INDICES:
        return INDICES[symbol.upper()]
    name, _, suffix = symbol.upper().rpartition(".")
    if not name:
        return None
    name = RENAMED.get(name, name)
    if suffix == "NS":
        # "" first matters for symbols stored with their series (ABC-SM).
        for series in ("", "-EQ", "-BE", "-SM", "-BZ", "-ST"):
            token = _master.get(("NSE", name + series))
            if token:
                return "NSE", token
    elif suffix == "BO":
        if name.isdigit():
            return "BSE", name  # the BSE scrip code is the token
        token = _master.get(("BSE", name))
        if token:
            return "BSE", token
    return None


def _quote(row: dict) -> dict | None:
    def number(key):
        try:
            return float(row[key])
        except (KeyError, TypeError, ValueError):
            return None

    def traded_at():
        """When the exchange last traded it (UTC). Indices carry no trade time."""
        try:
            local = datetime.strptime(str(row.get("exchTradeTime")), "%d-%b-%Y %H:%M:%S")
        except ValueError:
            return None
        return local - timedelta(hours=5, minutes=30) if local.year > 2000 else None

    last, previous = number("ltp"), number("close")
    if not last or last <= 0:
        return None
    change = last - previous if previous else None
    return {
        "price": last,
        "previous_close": previous,
        "change": change,
        "change_percent": change / previous * 100 if change is not None else None,
        "day_high": number("high"),
        "day_low": number("low"),
        "volume": number("tradeVolume"),
        "currency": "INR",
        "as_of": traded_at(),
        "week52_high": number("52WeekHigh") or None,
        "week52_low": number("52WeekLow") or None,
        "source": SOURCE,
    }


def _call(path: str, body: dict):
    """One data request, logging in again once if the session expired."""
    global _jwt, _last_call
    with _lock:
        for _ in range(2):
            jwt = _login()
            if not jwt:
                return None
            time.sleep(max(0.0, _last_call + MIN_GAP - time.time()))
            _last_call = time.time()
            status, data = _post(path, body, jwt)
            if data.get("status"):
                return data.get("data")
            code = str(data.get("errorcode") or data.get("errorCode") or "")
            message = str(data.get("message", ""))
            log.warning("Angel One request refused (HTTP %s): %s %s", status, code, message[:160])
            # Sessions end at midnight; that reply can be HTTP 200 with only a message.
            expired = (status == 401 or code in ("AG8001", "AG8002", "AG8003")
                       or message.strip().lower() in ("invalid token", "token expired"))
            if not expired:
                return None
            _jwt = ""  # expired session: log in again
    return None


def candles(symbol: str, interval: str, days: int, until_days_ago: int = 0) -> list[tuple] | None:
    """(time in IST, open, high, low, close, volume) for an NSE/BSE Yahoo symbol.

    ``None`` when Angel One cannot serve it, so the caller can use Yahoo.
    """
    if not configured() or not covers(symbol):
        return None
    try:
        _wait_for_master()
        found = instrument(symbol)
        if not found:
            return None
        now = datetime.now(IST) - timedelta(days=until_days_ago)
        rows = _call(CANDLE_PATH, {
            "exchange": found[0], "symboltoken": found[1], "interval": interval,
            "fromdate": (now - timedelta(days=days)).strftime("%Y-%m-%d 09:15"),
            "todate": now.strftime("%Y-%m-%d %H:%M"),
        })
        return [
            (datetime.fromisoformat(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), int(r[5]))
            for r in rows or []
        ] or None
    except Exception as exc:  # noqa: BLE001 - fall back to Yahoo
        log.warning("Angel One price history failed: %s", type(exc).__name__)
        return None


#: Angel One returns at most 2000 daily candles per request.
CHUNK_DAYS = 1900


#: Blocks older than the newest hardly change, so they are asked for once a day.
OLD_TTL = 24 * 3600
_older: dict[str, tuple[float, list]] = {}


def _older_candles(symbol: str) -> list[tuple]:
    hit = _older.get(symbol)
    if hit and time.time() - hit[0] < OLD_TTL:
        return hit[1]
    rows: list[tuple] = []
    for block in range(1, 8):  # about 40 years in all
        older = candles(symbol, "ONE_DAY", CHUNK_DAYS, until_days_ago=block * CHUNK_DAYS)
        if not older:
            break
        first = rows[0][0] if rows else None
        rows = [r for r in older if first is None or r[0] < first] + rows
    if rows:
        _older[symbol] = (time.time(), rows)
    return rows


def all_daily_candles(symbol: str) -> list[tuple] | None:
    """Every daily candle Angel One has, oldest first, fetched in blocks."""
    latest = candles(symbol, "ONE_DAY", CHUNK_DAYS)
    if not latest:
        return None
    return [r for r in _older_candles(symbol) if r[0] < latest[0][0]] + latest


def quotes(symbols: list[str]) -> dict[str, dict]:
    """Quotes for the symbols Angel One can serve; others are simply absent."""
    if not configured():
        return {}
    indian = [s for s in symbols if covers(s)]
    if not indian:
        return {}
    _wait_for_master()
    wanted = {found: symbol for symbol in indian if (found := instrument(symbol))}
    keys = list(wanted)
    out: dict[str, dict] = {}
    try:
        for start in range(0, len(keys), BATCH):
            tokens: dict[str, list[str]] = {}
            for exchange, token in keys[start:start + BATCH]:
                tokens.setdefault(exchange, []).append(token)
            for row in (_call(QUOTE_PATH, {"mode": "FULL", "exchangeTokens": tokens}) or {}).get("fetched") or []:
                symbol = wanted.get((str(row.get("exchange")), str(row.get("symbolToken"))))
                value = _quote(row) if symbol else None
                if value:
                    out[symbol] = value
    except Exception as exc:  # noqa: BLE001 - fall back to Yahoo
        log.warning("Angel One quotes failed: %s", type(exc).__name__)
    return out
