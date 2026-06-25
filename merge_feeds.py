#!/usr/bin/env python3
"""
merge_feeds.py — Sloučí Google Atom feedy dencop.cz pro CZ/EN/DE/SK do jednoho XML.

Každá <entry> dostane nový prvek <country>XX</country> (v Atom namespace).
Výstup je atomicky zapsán jen tehdy, když všechny 4 feedy proběhly bez chyby.
"""

import os
import sys
import time
import urllib.request
import urllib.error
from io import BytesIO
from lxml import etree

# ---------------------------------------------------------------------------
# Konfigurace
# ---------------------------------------------------------------------------
FEEDS = {
    "CZ": "https://eshop.dencop.cz/kalkulator_cz.xml",
    "SK": "https://eshop.dencop.cz/kalkulator_sk.xml",
    "EN": "https://eshop.dencop.cz/kalkulator_en.xml",
    "DE": "https://eshop.dencop.cz/kalkulator_de.xml",
}

OUTPUT = os.path.join("public", "kalkulator_all.xml")

ATOM = "http://www.w3.org/2005/Atom"
G    = "http://base.google.com/ns/1.0"

TIMEOUT_SECONDS = 30
MAX_RETRIES     = 3
RETRY_BACKOFF   = [2, 5, 10]   # sekundy čekání před 2., 3. a 4. pokusem


# ---------------------------------------------------------------------------
# Pomocné funkce
# ---------------------------------------------------------------------------

def fetch_url(url: str) -> bytes:
    """Stáhne URL s retries a timeoutem, vrátí raw bytes."""
    last_exc = None
    for attempt in range(MAX_RETRIES):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "dencop-feed-merger/1.0"},
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                return resp.read()
        except (urllib.error.URLError, OSError) as exc:
            last_exc = exc
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_BACKOFF[attempt]
                print(f"  [!] Pokus {attempt + 1}/{MAX_RETRIES} selhal ({exc}), čekám {wait}s …")
                time.sleep(wait)
    raise RuntimeError(f"Nepodařilo se stáhnout {url} po {MAX_RETRIES} pokusech: {last_exc}")


def parse_entries(raw: bytes, country_code: str) -> list:
    """
    Parsuje raw XML bajty, vrátí seznam <entry> elementů s přidaným <country>.
    Používá iterparse – nespotřebuje paměť celého stromu.
    """
    entries = []
    # iterparse potřebuje file-like objekt
    context = etree.iterparse(BytesIO(raw), events=("end",), tag=f"{{{ATOM}}}entry")

    for _event, elem in context:
        # Přidej <country> na konec entry
        country_el = etree.SubElement(elem, f"{{{ATOM}}}country")
        country_el.text = country_code
        # Odpoj element od původního stromu, abychom ušetřili paměť
        elem.getparent().remove(elem)
        entries.append(elem)

    return entries


def build_header(raw: bytes):
    """
    Z prvního feedu vytáhne hlavičkové elementy (<title>, <link>, <author>)
    a vrátí je jako seznam elementů pro zkopírování do výstupního <feed>.
    """
    tree = etree.parse(BytesIO(raw))
    root = tree.getroot()
    header = []
    for child in root:
        tag_local = etree.QName(child.tag).localname
        if tag_local in ("title", "link", "author"):
            # Hluboká kopie — element odpojíme od původního stromu
            header.append(child.__copy__())
    return header


# ---------------------------------------------------------------------------
# Hlavní logika
# ---------------------------------------------------------------------------

def main() -> int:
    os.makedirs("public", exist_ok=True)

    # Vytvoř výstupní <feed> kořen
    nsmap = {None: ATOM, "g": G}
    out_root = etree.Element(f"{{{ATOM}}}feed", nsmap=nsmap)

    counts: dict[str, int] = {}
    first_raw: bytes | None = None

    print("Stahuji a parsuju feedy …")
    for country, url in FEEDS.items():
        print(f"  [{country}] {url}")
        try:
            raw = fetch_url(url)
        except RuntimeError as exc:
            print(f"  [CHYBA] {exc}", file=sys.stderr)
            return 1

        # Hlavičku přidáme z prvního feedu
        if first_raw is None:
            first_raw = raw
            for hdr_el in build_header(raw):
                out_root.append(hdr_el)
            # Přidej title s označením, že jde o sloučený feed
            title_el = out_root.find(f"{{{ATOM}}}title")
            if title_el is not None:
                title_el.text = "dencop — all markets (CZ/SK/EN/DE)"

        try:
            entries = parse_entries(raw, country)
        except etree.XMLSyntaxError as exc:
            print(f"  [CHYBA] Neplatné XML pro {country}: {exc}", file=sys.stderr)
            return 1

        if not entries:
            print(f"  [CHYBA] Feed {country} neobsahuje žádné <entry> elementy.", file=sys.stderr)
            return 1

        for entry in entries:
            out_root.append(entry)

        counts[country] = len(entries)
        print(f"         OK: {len(entries)} polozek")

    # Souhrn
    total = sum(counts.values())
    summary = ", ".join(f"{c}: {n}" for c, n in counts.items())
    print(f"\nSouhrn: {summary}, celkem: {total}")

    # Atomický zápis (tmp → rename)
    tmp_path = OUTPUT + ".tmp"
    tree_out = etree.ElementTree(out_root)
    tree_out.write(
        tmp_path,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    )
    os.replace(tmp_path, OUTPUT)
    print(f"Výstup zapsán: {OUTPUT}  ({os.path.getsize(OUTPUT):,} bytů)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
