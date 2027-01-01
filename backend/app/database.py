import os
import time

import psycopg
import requests
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict

load_dotenv()


# Some networks/VPNs DNS-filter or fail to resolve cloud DB hosts (e.g. *.neon.tech).
# Resolve via DNS-over-HTTPS instead so connections work regardless of system DNS.
_doh_cache = {}
_DOH_TTL_SECONDS = 300
_DOH_ENDPOINTS = (
    ("https://1.1.1.1/dns-query", {"accept": "application/dns-json"}),
    ("https://dns.google/resolve", {}),
)


def _resolve_host_doh(hostname: str):
    now = time.time()
    cached = _doh_cache.get(hostname)
    if cached and cached[1] > now:
        return cached[0]

    ip = None
    for url, headers in _DOH_ENDPOINTS:
        try:
            resp = requests.get(
                url,
                params={"name": hostname, "type": "A"},
                headers=headers,
                timeout=5,
            )
            if not resp.ok:
                continue
            for answer in resp.json().get("Answer", []):
                if answer.get("type") == 1:
                    ip = answer["data"]
                    break
            if ip:
                break
        except Exception:
            continue

    if ip:
        _doh_cache[hostname] = (ip, now + _DOH_TTL_SECONDS)
    return ip


# Database connection (PostgreSQL via psycopg v3)
def get_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        try:
            params = conninfo_to_dict(database_url)
            host = params.get("host") or ""
            if host and host not in ("localhost", "127.0.0.1") and not params.get("hostaddr"):
                ip = _resolve_host_doh(host)
                if ip:
                    params["hostaddr"] = ip
            return psycopg.connect(**params)
        except Exception:
            if host in _doh_cache:
                _doh_cache.pop(host, None)
            return psycopg.connect(database_url)

    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        dbname=os.getenv("DB_NAME"),
    )
