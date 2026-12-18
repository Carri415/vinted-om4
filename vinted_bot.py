#!/usr/bin/env python3
"""Bot que vigila Vinted y avisa por Telegram de anuncios nuevos de Olympus OM-4.

Variables de entorno necesarias:
  TELEGRAM_TOKEN    token del bot (BotFather)
  TELEGRAM_CHAT_ID  tu chat id

Opcionales:
  VINTED_DOMAIN     por defecto www.vinted.es
  MAX_PRICE         precio máximo en euros (vacío = sin límite)
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

DOMAIN = os.environ.get("VINTED_DOMAIN", "www.vinted.es")
BASE = f"https://{DOMAIN}"
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
MAX_PRICE = os.environ.get("MAX_PRICE", "").strip()
SEEN_FILE = Path(__file__).with_name("seen.json")

# Vinted no distingue mayúsculas, así que basta con variar separadores.
QUERIES = [
    "olympus om4",
    "olympus om-4",
    "olympus om 4",
    "om4",
    "om-4",
    "olympus om4ti",
    "olympus om-4ti",
    "olympus om4 ti",
]

# Filtro local sobre título/descripción para descartar ruido (OM-40, OM-D...).
# Acepta: om4, om-4, om 4, om4ti, om-4ti ...
PATTERN = re.compile(r"\bom[\s\-]?4(?!\d)", re.IGNORECASE)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-ES,es;q=0.9",
}


def load_seen():
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text()))
    return None  # None = primera ejecución


def save_seen(seen):
    SEEN_FILE.write_text(json.dumps(sorted(seen)))


def new_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    r = s.get(BASE, timeout=20)  # obtiene cookies de sesión
    if r.status_code != 200:
        raise RuntimeError(f"No se pudo abrir {BASE}: HTTP {r.status_code}")
    return s


def search(session, query):
    params = {
        "search_text": query,
        "order": "newest_first",
        "per_page": 30,
        "page": 1,
    }
    if MAX_PRICE:
        params["price_to"] = MAX_PRICE
    r = session.get(f"{BASE}/api/v2/catalog/items", params=params, timeout=20)
    if r.status_code in (401, 403):
        # Cookie caducada o bloqueo: reintenta una vez con sesión nueva
        raise PermissionError(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.json().get("items", [])


def price_text(item):
    p = item.get("price")
    if isinstance(p, dict):
        return f"{p.get('amount')} {p.get('currency_code', '€')}"
    return f"{p} {item.get('currency', '€')}"


def send_telegram(item):
    title = item.get("title", "(sin título)")
    url = item.get("url") or f"{BASE}/items/{item['id']}"
    caption = (
        f"📷 {title}\n"
        f"💶 {price_text(item)}\n"
        f"🏷 {item.get('brand_title', '')} · {item.get('status', '')}\n"
        f"{url}"
    )
    photo = (item.get("photo") or {}).get("url")
    api = f"https://api.telegram.org/bot{TOKEN}"
    if photo:
        r = requests.post(
            f"{api}/sendPhoto",
            data={"chat_id": CHAT_ID, "photo": photo, "caption": caption},
            timeout=20,
        )
        if r.ok:
            return
    requests.post(
        f"{api}/sendMessage",
        data={"chat_id": CHAT_ID, "text": caption},
        timeout=20,
    ).raise_for_status()


def main():
    if not TOKEN or not CHAT_ID:
        sys.exit("Faltan TELEGRAM_TOKEN y/o TELEGRAM_CHAT_ID")

    seen = load_seen()
    first_run = seen is None
    seen = seen or set()

    session = new_session()
    found = {}
    errors = 0
    for q in QUERIES:
        try:
            try:
                items = search(session, q)
            except PermissionError:
                session = new_session()
                items = search(session, q)
        except Exception as e:  # noqa: BLE001
            errors += 1
            print(f"[aviso] '{q}': {e}")
            continue
        for it in items:
            text = f"{it.get('title', '')} {it.get('description', '')}"
            if PATTERN.search(text):
                found[it["id"]] = it
        time.sleep(2)  # pausa entre consultas

    if errors == len(QUERIES):
        sys.exit("Todas las consultas fallaron (posible bloqueo de Vinted).")

    new_items = [it for i, it in found.items() if i not in seen]
    print(f"Coincidencias: {len(found)} | nuevas: {len(new_items)}")

    for it in new_items:
        send_telegram(it)
        seen.add(it["id"])
        time.sleep(1)

    if first_run and not new_items:
        print("Primera ejecución: sin coincidencias todavía.")

    save_seen(seen)


if __name__ == "__main__":
    main()
