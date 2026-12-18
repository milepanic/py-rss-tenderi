"""py-tenderi: RSS feed of open BiH public tenders (e-Nabavke) filtered by CPV code.

Data source: the public OData API of the BiH Public Procurement Agency, https://open.ejn.gov.ba
(no auth). Standard library only.

Usage:
    python tenderi.py                 # serve RSS on http://0.0.0.0:8080/rss.xml
    python tenderi.py --once out.xml  # write the feed to a file and exit
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

API = os.environ.get("EJN_API", "https://open.ejn.gov.ba/")
# Comma-separated CPV code prefixes (digits only). Default: 720 the generic IT services code
# 72000000 (often used for development contracts), 722 software programming and consulting
# (incl. 7226 software development and maintenance), 725 computer-related services, 726 computer
# support and consultancy, 728 computer audit and testing, 72413 website design. Software
# packages (48) are left out on purpose: they are mostly licence purchases, not development work.
CPV_PREFIXES = [p.strip() for p in os.environ.get("CPV_PREFIXES", "720,722,725,726,728,72413").split(",") if p.strip()]
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "45"))
REFRESH_MINUTES = int(os.environ.get("REFRESH_MINUTES", "60"))
# The portals have no public deep link to a single tender (the old portal opens notices in a modal,
# the new one needs a login), so by default the item links to the old portal's notice search.
LINK_TEMPLATE = os.environ.get("LINK_TEMPLATE", "https://www.ejn.gov.ba/Announcement/Search")
FEED_TITLE = os.environ.get("FEED_TITLE", "e-Nabavke BiH – IT tenderi")
PORT = int(os.environ.get("PORT", "8080"))
IN_CHUNK = 80  # ids per "in (...)" filter, keeps URLs short

log = logging.getLogger("tenderi")


def odata(entity: str, **params: str) -> list[dict]:
    """GET an OData entity set, following @odata.nextLink (the server caps pages at 50 rows)."""
    query = urllib.parse.urlencode({f"${k}": v for k, v in params.items()}, quote_via=urllib.parse.quote)
    url, rows = f"{API}{entity}?{query}", []
    while url:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "py-tenderi"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    page = json.load(resp)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        rows += page["value"]
        url = page.get("@odata.nextLink")
    return rows


def odata_in(entity: str, field: str, ids, extra: str = "", **params: str) -> list[dict]:
    ids, rows = sorted(set(ids)), []
    for i in range(0, len(ids), IN_CHUNK):
        flt = f"{field} in ({','.join(map(str, ids[i:i + IN_CHUNK]))})"
        rows += odata(entity, filter=flt + (f" and {extra}" if extra else ""), **params)
    return rows


def cpv_codes(prefixes: list[str]) -> dict[int, dict]:
    flt = " or ".join(f"startswith(Code,'{p}')" for p in prefixes)
    return {c["Id"]: c for c in odata("CpvCodes", filter=flt, select="Id,Code,Description")}


def open_tenders() -> list[dict]:
    """Open lots whose CPV codes match CPV_PREFIXES, newest first."""
    cpv = cpv_codes(CPV_PREFIXES)
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    links = odata_in("LotCpvCodeLinks", "CpvCodeId", cpv, f"LastUpdated ge {since}", select="LotId,CpvCodeId,IsMain")
    lot_cpv: dict[int, list[dict]] = {}
    for link in links:
        lot_cpv.setdefault(link["LotId"], []).append({**cpv[link["CpvCodeId"]], "IsMain": link["IsMain"]})
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lots = odata_in(
        "Lots", "Id", lot_cpv, f"Status eq 'Announced' and ApplicationDeadlineDateTime ge {now}",
        select="Id,ProcedureId,ProcedureName,ProcedureNumber,ProcedureType,ContractType,ShortDescription,"
               "ContractingAuthorityName,ContractingAuthorityCityName,ContractingAuthorityAdministrativeUnitName,"
               "EstimatedValue,ApplicationDeadlineDateTime,BidOpeningDateTime,DocumentationTakeOverDeadlineDate,"
               "ContractDuration,Location,Quantity,AwardCriterion,IsAuctionOnline,LastUpdated",
    )
    notices = {n["ProcedureId"]: n for n in odata_in(
        "ProcurementNotices", "ProcedureId", [l["ProcedureId"] for l in lots],
        select="ProcedureId,Announced,ParticipationRestrictions,EconomicAbility,TechnicalAbility,"
               "AdditionalInformationContactPersonName,AdditionalInformationEmailAddress,"
               "AdditionalInformationPhoneNumber,AdditionalInformationWebSite,OfferGuaranteeRequired",
    )}
    for lot in lots:
        lot["cpv"] = sorted(lot_cpv[lot["Id"]], key=lambda c: not c["IsMain"])
        lot["notice"] = notices.get(lot["ProcedureId"], {})
    log.info("CPV codes: %d, CPV links: %d, open lots: %d", len(cpv), len(links), len(lots))
    return sorted(lots, key=lambda l: l["Id"], reverse=True)


def parse_ts(value: str | None) -> dt.datetime | None:
    """API timestamps are UTC, e.g. 2026-12-18T20:08:02.0622052Z (7 fraction digits)."""
    if not value:
        return None
    return dt.datetime.fromisoformat(value.rstrip("Z").split(".")[0]).replace(tzinfo=dt.timezone.utc)


def fmt_km(value) -> str:
    return "n/a" if value is None else f"{value:,.2f} KM".replace(",", " ")


PROCEDURE_TYPES = {
    "OpenProcedure": "Otvoreni postupak", "RestrictedProcedure": "Ograničeni postupak",
    "CompetitiveRequest": "Konkurentski zahtjev", "DirectAgreement": "Direktni sporazum",
    "NegotiatedProcedureWithoutProcurementNotice": "Pregovarački bez objave",
    "NegotiatedProcedureWithProcurementNotice": "Pregovarački s objavom",
    "CompetitiveDialogue": "Konkurentski dijalog",
}
CONTRACT_TYPES = {"Goods": "Robe", "Services": "Usluge", "Works": "Radovi"}
AWARD_CRITERIA = {"LowestPrice": "Najniža cijena", "MostEconomicallyAdvantageousTender": "Ekonomski najpovoljnija ponuda"}


def fmt_dt(value: str | None) -> str:
    ts = parse_ts(value)
    return ts.astimezone().strftime("%d.%m.%Y %H:%M") if ts else ""


PLACEHOLDERS = ("tendersk", "тендерск", "prema td", "према тд", "u skladu sa zaključenim ugovorom")


def clean(value) -> str:
    """Drop empty values and short "see the tender documentation" placeholders (Latin or Cyrillic)."""
    text = str(value or "").strip()
    low = text.lower().rstrip(".")
    if low in ("", "td", "тд", "n/a", "-") or (len(text) < 80 and any(p in low for p in PLACEHOLDERS)):
        return ""
    return text


def item_xml(lot: dict) -> str:
    notice = lot.get("notice") or {}
    link = LINK_TEMPLATE.format(procedure_id=lot["ProcedureId"], lot_id=lot["Id"],
                                procedure_number=urllib.parse.quote(lot.get("ProcedureNumber") or ""))
    main = lot["cpv"][0] if lot["cpv"] else {"Code": "?", "Description": ""}
    title = f"{lot['ProcedureName'].strip()} — {lot['ContractingAuthorityName'].strip()} ({fmt_km(lot['EstimatedValue'])})"
    proc = PROCEDURE_TYPES.get(lot.get("ProcedureType"), lot.get("ProcedureType") or "")
    ctype = CONTRACT_TYPES.get(lot.get("ContractType"), lot.get("ContractType") or "")
    award = AWARD_CRITERIA.get(lot.get("AwardCriterion"), lot.get("AwardCriterion") or "")
    if lot.get("IsAuctionOnline"):
        award += " (e-aukcija)"
    contact = ", ".join(x for x in (
        clean(notice.get("AdditionalInformationContactPersonName")), clean(notice.get("AdditionalInformationEmailAddress")),
        clean(notice.get("AdditionalInformationPhoneNumber")), clean(notice.get("AdditionalInformationWebSite"))) if x)
    sections = [
        ("Osnovno", [
            ("Ugovorni organ", f"{lot['ContractingAuthorityName']}, {lot.get('ContractingAuthorityCityName') or ''}"),
            ("Procijenjena vrijednost", fmt_km(lot["EstimatedValue"]) + " (bez PDV-a)"),
            ("Rok za ponude", fmt_dt(lot.get("ApplicationDeadlineDateTime"))),
            ("Otvaranje ponuda", fmt_dt(lot.get("BidOpeningDateTime"))),
            ("Objavljeno", fmt_dt(notice.get("Announced"))),
            ("Broj postupka", lot.get("ProcedureNumber") or ""),
            ("Postupak / ugovor", f"{proc} / {ctype}"),
            ("Kriterij dodjele", award),
        ]),
        ("Predmet", [
            ("Opis", clean(lot.get("ShortDescription")) if clean(lot.get("ShortDescription")) != lot["ProcedureName"].strip() else ""),
            ("Trajanje ugovora", clean(lot.get("ContractDuration"))),
            ("Količina / obim", clean(lot.get("Quantity")) if clean(lot.get("Quantity")) != clean(lot.get("ContractDuration")) else ""),
            ("Mjesto izvršenja", clean(lot.get("Location"))),
            ("CPV", "\n".join(f"{c['Code']} {c['Description']}" for c in lot["cpv"])),
        ]),
        ("Uslovi za ponuđače", [
            ("Lična sposobnost", clean(notice.get("ParticipationRestrictions"))),
            ("Ekonomska sposobnost", clean(notice.get("EconomicAbility"))),
            ("Tehnička i profesionalna sposobnost", clean(notice.get("TechnicalAbility"))),
            ("Garancija za ponudu", "Da" if notice.get("OfferGuaranteeRequired") else ""),
        ]),
        ("Kontakt", [("Kontakt", contact)]),
    ]
    parts = []
    for heading, rows in sections:
        rows = [(k, v) for k, v in rows if v]
        if rows:
            parts.append(f"<h4>{heading}</h4><table>" + "".join(
                f"<tr><th align='left' valign='top'>{k}</th><td>{html.escape(str(v)).replace(chr(10), '<br>')}</td></tr>"
                for k, v in rows) + "</table>")
    parts.append("<p><small>Tehnička specifikacija je u tenderskoj dokumentaciji na portalu e-Nabavke "
                 f"(pretraga po broju postupka <b>{html.escape(lot.get('ProcedureNumber') or '')}</b>; "
                 "preuzimanje traži registraciju ponuđača).</small></p>")
    pub = parse_ts(notice.get("Announced")) or parse_ts(lot.get("LastUpdated")) or dt.datetime.now(dt.timezone.utc)
    return (
        "<item>"
        f"<title>{escape(title)}</title>"
        f"<link>{escape(link)}</link>"
        f"<guid isPermaLink='false'>ejn-lot-{lot['Id']}</guid>"
        f"<pubDate>{format_datetime(pub)}</pubDate>"
        f"<category>{escape(main['Code'] + ' ' + main['Description'])}</category>"
        f"<description>{escape(''.join(parts))}</description>"
        "</item>"
    )


def build_feed(lots: list[dict]) -> bytes:
    now = format_datetime(dt.datetime.now(dt.timezone.utc))
    items = "".join(item_xml(l) for l in lots)
    return (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<rss version='2.0'><channel>"
        f"<title>{escape(FEED_TITLE)}</title>"
        "<link>https://next.ejn.gov.ba/</link>"
        f"<description>Otvoreni tenderi, CPV {escape(', '.join(CPV_PREFIXES))}</description>"
        "<language>bs</language>"
        f"<lastBuildDate>{now}</lastBuildDate>"
        f"<ttl>{REFRESH_MINUTES}</ttl>"
        f"{items}</channel></rss>"
    ).encode("utf-8")


class Cache:
    def __init__(self):
        self.feed: bytes | None = None
        self.error: str | None = None
        self.updated: float = 0.0
        self.lock = threading.Lock()

    def refresh(self):
        try:
            feed = build_feed(open_tenders())
            with self.lock:
                self.feed, self.error, self.updated = feed, None, time.time()
        except Exception as exc:  # keep serving the last good feed
            log.exception("refresh failed")
            self.error = repr(exc)

    def loop(self):
        while True:
            self.refresh()
            time.sleep(REFRESH_MINUTES * 60)


CACHE = Cache()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/rss.xml", "/rss"):
            if CACHE.feed is None:
                # A short Retry-After keeps readers such as FreshRSS from backing off for ~25 minutes
                # when they hit the service right after a restart.
                body = ("Feed not built yet" + (f": {CACHE.error}" if CACHE.error else "")).encode()
                self.send_response(503)
                self.send_header("Retry-After", "30")
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self._send(200, "application/rss+xml; charset=utf-8", CACHE.feed)
        elif path == "/health":
            ok = CACHE.feed is not None
            body = json.dumps({"ok": ok, "updated": CACHE.updated, "error": CACHE.error}).encode()
            self._send(200 if ok else 503, "application/json", body)
        else:
            self.send_error(404)

    def _send(self, code: int, ctype: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", metavar="FILE", help="write the feed to FILE and exit")
    args = parser.parse_args()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    if args.once:
        feed = build_feed(open_tenders())
        with open(args.once, "wb") as fh:
            fh.write(feed)
        return
    threading.Thread(target=CACHE.loop, daemon=True).start()
    log.info("serving on :%d (CPV %s, refresh %d min)", PORT, ",".join(CPV_PREFIXES), REFRESH_MINUTES)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
