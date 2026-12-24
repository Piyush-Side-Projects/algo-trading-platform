"""The auditor's word on the yearly accounts, read by the app from the company's own report on NSE's public file server.

From May 2027 the results files say it in one field (filings.py). The reports of the year before are only readable text, and NSE's feeds
name just their last 20, so their links were looked up once, on 25 Dec 2026. A stock without a link stays open until its next accounts."""
from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable

from app.cloud.store import Store, now_iso
from app.data import nse_eod
from app.growth import book, filings

log = logging.getLogger(__name__)
YEAR_END = "2026-03-31"
A_RUN = 6  # reports of up to 20 MB
_AR, _CO = "https://nsearchives.nseindia.com/annual_reports/", "https://nsearchives.nseindia.com/corporate/"
LINKS = {
    "AEGISLOG": _CO + "xbrl/INTEGRATED_FILING_INDAS_1676185_29052026053423_WEB.xml",
    "AGARWALEYE": _CO + "DRAGARWALS_28082026172952_1_C38__AHCL_AR_Notice_SE.pdf",
    "ANANDRATHI": _AR + "AR_29250_ANANDRATHI_2025_2026_A_10849687_27042026203150.pdf",
    "APLLTD": _AR + "AR_29713_APLLTD_2025_2026_A_8582854_10072026163400.pdf",
    "AVALON": _CO + "AVALON2022_06052026213541_Q4BM_Final_1.pdf",
    "BLISSGVS": _AR + "AR_29434_BLISSGVS_2025_2026_A_5960045_23062026184100.pdf",
    "CRAFTSMAN": _AR + "AR_29469_CRAFTSMAN_2025_2026_A_2505573_27062026180337.pdf",
    "DIACABS": _CO + "DIACABS_23072026175627_CFS2026.pdf",
    "FINEORG": _AR + "AR_30027_FINEORG_2025_2026_A_9926522_27072026212549.pdf",
    "GLAND": _CO + "GLAND_15052026165934_OutcomeBMQ4FY26_Final.pdf",
    "GMMPFAUDLR": _CO + "GMMPFAUDLR_10072026161516_GMM_Pfaudler_Annual_Report_FY26.pdf",
    "HONASA": _AR + "AR_31317_HONASA_2025_2026_A_15554218_03092026205359.pdf",
    "IGIL": _CO + "IGIINDIA_20052026165520_SE_outcome_20052026.pdf",
    "KMEW": _AR + "AR_31931_KMEW_2025_2026_A_7378626_08092026193823.pdf",
    "KRISHANA": _CO + "KRISHANA_20042026182800_NSEOCRReplyFinal20042026TOUP.pdf",
    "LUMAXTECH": _CO + "LUMAXTECH_29052026171920_LATLOutcome29052026.pdf",
    "MBAPL": _CO + "MBAPL_17042026104610_NSEMBAPL.pdf",
    "MINDACORP": _AR + "AR_30048_MINDACORP_2025_2026_A_20207494_29072026094753.pdf",
    "NEULANDLAB": _CO + "NEULANDLAB_12052026160925_SignedBMOutcome.pdf",
    "PTCIL": _CO + "PTCINDUSTRIES_08092026221018_Exchange_Intimation_for_AGM_63rd_AGM.pdf",
    "ROSSTECH": _AR + "AR_30972_ROSSTECH_2025_2026_A_10811843_01092026142458.pdf",
    "RPEL": _AR + "AR_29351_RPEL_2025_2026_A_12931070_05062026143509.pdf",
    "SANSERA": _AR + "AR_31064_SANSERA_2025_2026_A_17800772_02092026110844.pdf",
    "SHAILY": _AR + "AR_31408_SHAILY_2025_2026_A_7379360_04092026181046.pdf",
    "SYRMA": _CO + "SYRMASGS_11052026181222_OutcomeofBM11052026.pdf",
    "TFCILTD": _AR + "AR_30051_TFCILTD_2025_2026_A_3635585_29072026170016.pdf",
}

# The headings every auditor's report must carry (Standards on Auditing 700 and 705): a clean one has "Basis for Opinion".
CLEAN = re.compile(r"\bbasis\s+(?:for|of)\s+(?:our\s+)?opinion", re.I)
OBJECTS = re.compile(r"\bbasis\s+(?:for|of)\s+(?:the\s+|our\s+)?(?:qualified|adverse|disclaimer)", re.I)
DOUBT = re.compile(r"(?<!un)(?<!un-)\bqualified\s+opinion|\badverse\s+opinion|\bdisclaimer\s+of\s+opinion|^\s*material\s+uncertainty\s+related\s+to\s+going\s+concern", re.I | re.M)
YEAR = re.compile(r"march\s*,?\s*(?:31\s*(?:st)?\s*,?\s*)?2026", re.I)
_one = threading.Lock()  # PDFium is not thread-safe


def text_of(raw: bytes) -> str:
    import pypdfium2 as pdfium

    with _one:
        doc = pdfium.PdfDocument(raw)
        try:
            out = []
            for i in range(len(doc)):
                page = doc[i]
                part = page.get_textpage()
                out.append(part.get_text_bounded())
                part.close()
                page.close()
            return "\n".join(out)
        finally:
            doc.close()


def opinion(text: str) -> dict:
    """The auditor check from a report's text. Anything but a plain yes or a plain no stays open."""
    row = {"ok": None, "as_of": YEAR_END, "text": "The app found no clear auditor's opinion in the report for the year to 31 Mar 2026. Read it yourself"}
    if not YEAR.search(text):
        return row
    if OBJECTS.search(text):
        return {**row, "ok": False, "text": "The auditor had objections to the accounts of the year to 31 Mar 2026"}
    if DOUBT.search(text):
        return {**row, "text": "The report for the year to 31 Mar 2026 speaks of an objection or a doubt. Read the auditor's part yourself"}
    if CLEAN.search(text):
        return {**row, "ok": True, "text": "The auditor had no objections to the accounts of the year to 31 Mar 2026"}
    return row


def judge(link: str, raw: bytes) -> dict:
    if not link.endswith(".xml"):
        return opinion(text_of(raw))
    said = filings.facts(raw).get("auditor")
    return said if said and said["as_of"] == YEAR_END else opinion("")


def read(store: Store, get: Callable[[str], bytes] = filings.download, links: dict[str, str] | None = None) -> dict:
    """Open the reports not read yet, a few a run. A newer answer from the results files is never replaced."""
    known, out, left = book.by_symbol(store, book.FILED), {"read": 0, "failed": []}, A_RUN
    for sym, link in (LINKS if links is None else links).items():
        have = known.get(sym) or {}
        checks = dict(have.get("checks") or {})
        if have.get("report") == link or (checks.get("auditor") or {}).get("as_of", "") >= YEAR_END:
            continue
        if not left:
            break
        left -= 1
        try:
            raw = get(link)
        except nse_eod.NseError as e:  # the next run tries again
            log.warning("report of %s: %s", sym, e)
            out["failed"].append(sym)
            continue
        try:
            found = judge(link, raw)
        except Exception as e:  # a damaged file says nothing: open, not passed
            log.warning("report of %s can't be read: %s", sym, e)
            out["failed"].append(sym)
            found = opinion("")
        checks["auditor"] = {**found, "link": link}
        book.save(store, book.FILED, sym, {**have, "checks": checks, "report": link, "read": now_iso()})
        out["read"] += 1
    return out
