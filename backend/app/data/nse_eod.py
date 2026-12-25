"""NSE end-of-day bhavcopy (UDiFF format), the free official source for daily candles.

The file for a trading day appears on nsearchives.nseindia.com at about 6 PM IST:
  BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip
It holds every cash-market instrument that day, with its ISIN, series and turnover. Only EQ-series rows become
candles (BE / BZ are trade-to-trade and are excluded from the universe).
Prices are NOT adjusted for splits / bonuses, so the evening job checks each new bar for a gap that looks like a
corporate action and refetches the stock's adjusted history from Upstox when it sees one.

NSE sometimes refuses requests from cloud servers (403). fetch_bhavcopy raises NseError and the job falls back to
Upstox's daily bar, flagging the series' source.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone

from app.core.models import Candle

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
NIFTY200_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty200list.csv"
INDEX_LIST_URLS = {
    "nifty200": NIFTY200_URL,
    "nifty500": "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
}
INDEX_CLOSE_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv"
FO_BAN_URL = "https://nsearchives.nseindia.com/archives/fo/sec_ban/fo_secban_{d:%d%m%Y}.csv"
NSE_HOME = "https://www.nseindia.com/"
SURVEILLANCE_URL = "https://nsearchives.nseindia.com/content/cm/REG1_IND{d:%d%m%y}.csv"
PR_URL = "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip"
PE_URL = "https://nsearchives.nseindia.com/content/equities/peDetail/PE_{d:%d%m%y}.csv"
DELIVERY_URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"


class NseError(RuntimeError):
    pass


class NotPublished(NseError):
    """No file for that date (holiday, weekend, or not out yet)."""


def day_start(d: date) -> datetime:
    """Daily candles are stamped at the session open (9:15 IST), matching the rest of the app."""
    return datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).astimezone(timezone.utc)


@dataclass
class BhavRow:
    symbol: str
    isin: str
    series: str
    candle: Candle
    turnover: float  # rupees traded that day


def parse_bhavcopy(raw_csv: str) -> dict[str, BhavRow]:
    """Symbol -> that day's row, for every equity series (EQ preferred when a stock has two)."""
    out: dict[str, BhavRow] = {}
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        series = row.get("SctySrs", "")
        if series not in ("EQ", "BE", "BZ", "SM", "ST"):
            continue
        try:
            d = datetime.strptime(row["TradDt"], "%Y-%m-%d").date()
            c = Candle(ts=day_start(d), open=float(row["OpnPric"]), high=float(row["HghPric"]), low=float(row["LwPric"]),
                       close=float(row["ClsPric"]), volume=int(float(row.get("TtlTradgVol") or 0)))
            turnover = float(row.get("TtlTrfVal") or 0)
        except (KeyError, ValueError):
            continue
        sym = row["TckrSymb"]
        if sym not in out or series == "EQ":
            out[sym] = BhavRow(symbol=sym, isin=row.get("ISIN", ""), series=series, candle=c, turnover=turnover)
    return out


def _get(url: str, timeout: float = 30, headers: dict | None = None, opener=None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": NSE_HOME, **(headers or {})})
    with (opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)) as res:
        return res.read()


def parse_index_list(raw_csv: str) -> list[dict]:
    """NSE index constituents CSV: Company Name, Industry, Symbol, Series, ISIN Code."""
    out = []
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if row.get("Symbol") and row.get("ISIN Code"):
            out.append({"symbol": row["Symbol"], "isin": row["ISIN Code"], "name": row.get("Company Name", ""),
                        "sector": row.get("Industry", ""), "series": row.get("Series", "")})
    return out


def fetch_index_list(url: str = NIFTY200_URL) -> list[dict]:
    try:
        rows = parse_index_list(_get(url).decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError) as e:
        raise NseError(f"index list: {e}")
    if len(rows) < 50:
        raise NseError(f"index list looks wrong ({len(rows)} rows)")
    return rows


def parse_delivery(raw_csv: str) -> dict[str, list[float]]:
    """Symbol -> [delivery % of the traded shares, rupees per trade] from NSE's full security-wise file (EQ series)."""
    out = {}
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if row.get("SERIES") != "EQ":
            continue
        try:
            out[row["SYMBOL"]] = [float(row["DELIV_PER"]), round(float(row["TURNOVER_LACS"]) * 100_000 / float(row["NO_OF_TRADES"]))]
        except (KeyError, ValueError, ZeroDivisionError):  # "-" when nothing was delivered or traded
            continue
    return out


def fetch_delivery(d: date, timeout: float = 30) -> dict[str, list[float]]:
    try:
        rows = parse_delivery(_get(DELIVERY_URL.format(d=d), timeout=timeout).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No delivery file for {d}")
        raise NseError(f"delivery file: {e}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise NseError(f"delivery file: {e}")
    if not rows:
        raise NseError(f"delivery file of {d} could not be read")
    return rows


def parse_share_counts(raw_csv: str) -> dict[str, int]:
    """Symbol -> issued shares, from the market value file in NSE's daily report zip."""
    out = {}
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        try:
            n = int(float(row["Issue Size"]))
        except (KeyError, ValueError):
            continue
        if n > 0 and (row.get("Series") == "EQ" or row["Symbol"] not in out):
            out[row["Symbol"]] = n
    return out


def fetch_share_counts(d: date, timeout: float = 30) -> dict[str, int]:
    try:
        with zipfile.ZipFile(io.BytesIO(_get(PR_URL.format(d=d), timeout=timeout))) as z:
            name = next(n for n in z.namelist() if n.lower().startswith("mcap"))
            rows = parse_share_counts(z.read(name).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No daily report for {d}")
        raise NseError(f"share counts: {e}")
    except (urllib.error.URLError, TimeoutError, zipfile.BadZipFile, StopIteration) as e:
        raise NseError(f"share counts: {e}")
    if not rows:
        raise NseError(f"share counts of {d} could not be read")
    return rows


@dataclass
class DayReport:
    """What the setup reads from NSE's daily report zip."""
    caps: dict[str, float]  # symbol -> company value in crore
    news: list[tuple[str, str]]  # (symbol, text) of every announcement since the afternoon before
    splits: dict[str, tuple[float, float]] = field(default_factory=dict)  # parse_splits: that day's splits and bonuses


def parse_market_caps(raw_csv: str) -> dict[str, float]:
    out = {}
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        try:
            cap = float(next(v for k, v in row.items() if k.startswith("Market Cap"))) / 1e7
        except (ValueError, StopIteration):
            continue
        if cap > 0 and row.get("Series") in ("EQ", "BE") and (row["Series"] == "EQ" or row["Symbol"] not in out):
            out[row["Symbol"]] = cap
    return out


def parse_announcements(raw: str) -> list[tuple[str, str]]:
    """Lines of "Company Name SYMBOL : text"."""
    out = []
    for line in raw.splitlines()[1:]:
        who, sep, text = line.partition(" : ")
        if sep and who.split():
            out.append((who.split()[-1], " ".join(text.split())))
    return out


BONUS = re.compile(r"BONUS\s*-?\s*(\d+)\s*:\s*(\d+)", re.I)
SPLIT = re.compile(r"FV\s*SPL\w*\s*FRM\s*R[SE]\.?\s*([\d.]+)\s*TO\s*(?:R[SE]\.?)?\s*([\d.]+)", re.I)
NOT_SHARES = re.compile(r"NCRPS|NCD|DEBENT|WARR|DVR", re.I)  # a "bonus" of something else


def parse_splits(actions_csv: str, prices_csv: str, day: date) -> dict[str, tuple[float, float]]:
    """Symbol -> (factor, gap) of the shares that trade after a split or bonus from `day` on. Factor: what the prices before it are
    multiplied by, 0.5 for a 1:1 bonus. Gap: the day's open against the close before, as traded: a stored series with this gap was not
    adjusted yet. NSE's list also names the days to come, which can still move, so only the day itself counts."""
    parts: dict[str, dict[str, float]] = {}
    for row in csv.reader(io.StringIO(actions_csv)):
        if len(row) < 10 or row[0].strip() not in ("EQ", "BE") or NOT_SHARES.search(row[9]):
            continue
        at = row[6].strip()  # 14/08/2025, since 2026 also 2026-11-06
        if at not in (day.isoformat(), f"{day:%d/%m/%Y}"):
            continue
        mine = parts.setdefault(row[1].strip(), {})  # both on one day are two rows, or one row with both
        if (m := BONUS.search(row[9])) and int(m[2]):
            mine["bonus"] = int(m[2]) / (int(m[1]) + int(m[2]))
        if (m := SPLIT.search(row[9])) and float(m[1]):
            mine["split"] = float(m[2]) / float(m[1])
    out: dict[str, tuple[float, float]] = {}
    for raw in csv.DictReader(io.StringIO(prices_csv)):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items() if isinstance(v, str)}
        factor = math.prod(parts.get(row.get("SYMBOL", ""), {}).values())
        if row.get("SERIES") not in ("EQ", "BE") or factor == 1:
            continue
        try:
            out[row["SYMBOL"]] = (round(factor, 6), round(float(row["OPEN_PRICE"]) / float(row["PREV_CL_PR"]), 4))
        except (KeyError, ValueError, ZeroDivisionError):
            continue
    return out


def fetch_day_report(d: date, timeout: float = 30) -> DayReport:
    try:
        with zipfile.ZipFile(io.BytesIO(_get(PR_URL.format(d=d), timeout=timeout))) as z:
            read = lambda start: z.read(next(n for n in z.namelist() if re.match(rf"{start}\d", n.lower()))).decode("latin-1")
            out = DayReport(parse_market_caps(read("mcap")), parse_announcements(read("an")))
            try:
                out.splits = parse_splits(read("bc"), read("pd"), d)
            except StopIteration:  # the company values are still worth reading
                log.warning("daily report of %s has no list of splits", d)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No daily report for {d}")
        raise NseError(f"daily report: {e}")
    except (urllib.error.URLError, TimeoutError, StopIteration) as e:
        raise NseError(f"daily report of {d}: {e}")
    except zipfile.BadZipFile:  # NSE answers a day without a file with a web page
        raise NotPublished(f"No daily report for {d}")
    if not out.caps:
        raise NseError(f"daily report of {d} could not be read")
    return out


def parse_pe(raw_csv: str) -> dict[str, float]:
    """Symbol -> P/E on the last four quarters. A company with a loss has none."""
    out = {}
    for row in csv.DictReader(io.StringIO(raw_csv)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        try:
            pe = float(row["SYMBOL P/E"])
        except (KeyError, ValueError):
            continue
        if pe > 0:
            out[row["SYMBOL"]] = pe
    return out


def fetch_pe(d: date, timeout: float = 30) -> dict[str, float]:
    try:
        rows = parse_pe(_get(PE_URL.format(d=d), timeout=timeout).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No P/E file for {d}")
        raise NseError(f"P/E file: {e}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise NseError(f"P/E file: {e}")
    if len(rows) < 500:
        raise NotPublished(f"No P/E file for {d}")
    return rows


def fetch_fo_ban(d: date) -> set[str]:
    """Stocks in the F&O ban period that day (NSE archive CSV)."""
    try:
        raw = _get(FO_BAN_URL.format(d=d)).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No F&O ban file for {d}")
        raise NseError(f"F&O ban: {e}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise NseError(f"F&O ban: {e}")
    out = set()
    for line in raw.splitlines()[1:]:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[1]:
            out.add(parts[1])
    return out


def nse_api(path: str) -> object:
    """www.nseindia.com JSON APIs need the cookies the home page sets. They often refuse cloud servers, so callers
    treat NseError as "not checked" and say so."""
    import http.cookiejar

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        _get(NSE_HOME, timeout=15, opener=opener)
        return json.loads(_get(NSE_HOME + "api/" + path, timeout=20, headers={"Accept": "application/json"}, opener=opener))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise NseError(f"nseindia.com/api/{path}: {e}")


def _symbols(payload: object) -> set[str]:
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    out: set[str] = set()
    if isinstance(rows, dict):  # some reports nest lists by stage
        for v in rows.values():
            out |= _symbols(v)
    elif isinstance(rows, list):
        for r in rows:
            if isinstance(r, dict) and r.get("symbol"):
                out.add(str(r["symbol"]).strip())
    return out


def parse_surveillance(raw_csv: str) -> set[str]:
    """Symbols under GSM, long-term or short-term ASM."""
    return _flagged(raw_csv, ("gsm", "long term additional surv", "short term additional surv"))


def parse_pledged(raw_csv: str) -> set[str]:
    """Symbols NSE lists for a very high pledge: under its pledge measures, or over half of the company's shares locked by the promoters."""
    return _flagged(raw_csv, ("pledge", "total pledge", "the overall encumbered share"))


def _flagged(raw_csv: str, names: tuple[str, ...]) -> set[str]:
    """From NSE's daily surveillance indicator file (REG1_IND). 100 or blank = not under it; every other value is a stage, 0 included."""
    rows = csv.reader(io.StringIO(raw_csv))
    head = [h.strip().lower().replace("_", " ") for h in next(rows, [])]
    try:
        sym = head.index("symbol")
        cols = [next(i for i, h in enumerate(head) if h.startswith(name)) for name in names]
    except (ValueError, StopIteration):  # never read a changed file as "nothing is under surveillance"
        raise NseError("surveillance file: its columns have changed")
    out, seen = set(), 0
    for r in rows:
        if len(r) <= max(cols) or not r[sym].strip():
            continue
        seen += 1
        if any(r[i].strip() not in ("", "100", "NA") for i in cols):
            out.add(r[sym].strip())
    if seen < 1000 or len(out) > seen // 2:
        raise NseError(f"surveillance file looks wrong ({len(out)} of {seen} stocks flagged)")
    return out


def _surveillance_file(today: date | None) -> str:
    """The newest daily file of the past week."""
    today, why = today or datetime.now(IST).date(), "none published in the past week"
    for back in range(7):
        try:
            return _get(SURVEILLANCE_URL.format(d=today - timedelta(days=back))).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            why = str(e)
            if e.code != 404:
                break
        except (urllib.error.URLError, TimeoutError) as e:
            why = str(e)
            break
    raise NseError(f"surveillance file: {why}")


def fetch_surveillance(today: date | None = None) -> set[str]:
    """Stocks under ASM (long + short term) or GSM. The website's own lists refuse cloud servers (403), so they are only the fallback."""
    try:
        return parse_surveillance(_surveillance_file(today))
    except NseError as e:
        why = e
    try:
        return _symbols(nse_api("reportASM")) | _symbols(nse_api("reportGSM"))
    except NseError as e:
        raise NseError(f"{why}; {e}")


def fetch_pledged(today: date | None = None) -> set[str]:
    return parse_pledged(_surveillance_file(today))


BOARD_MEETINGS_RSS = "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml"
_DATE_FORMATS = ("%d-%b-%Y", "%d-%B-%Y", "%d %b %Y", "%d %B %Y", "%d/%m/%Y", "%d-%m-%Y", "%b %d, %Y", "%B %d, %Y")
_DATE_RE = re.compile(r"\b(\d{1,2}[-/ ](?:\d{1,2}|[A-Za-z]{3,9})[-/ ]\d{4}|[A-Za-z]{3,9} \d{1,2}, \d{4})\b")
_SUFFIX = re.compile(r"\b(limited|ltd|the|india|company|co|corporation|corp)\b\.?")


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _SUFFIX.sub(" ", name.lower())).strip()


def _dates(text: str) -> list[date]:
    out = []
    for m in _DATE_RE.findall(text):
        for f in _DATE_FORMATS:
            try:
                out.append(datetime.strptime(m, f).date())
                break
            except ValueError:
                continue
    return out


def parse_board_meetings_rss(raw: bytes, names: dict[str, str], today: date) -> dict[str, str]:
    """NSE's board meetings RSS (on nsearchives, which cloud servers can reach) -> symbol: next results date.
    Items name the company, not the symbol, so they are matched on the company name from the index list (or a
    symbol written in the item). Only meetings that mention results, on or after today, count."""
    import xml.etree.ElementTree as ET

    by_name = {_norm_name(n): s for s, n in names.items() if n}
    out: dict[str, str] = {}
    for item in ET.fromstring(raw).iter("item"):
        title = (item.findtext("title") or "").strip()
        text = " ".join(filter(None, [title, item.findtext("description") or ""]))
        if "result" not in text.lower():
            continue
        sym = by_name.get(_norm_name(title)) or next(
            (s for s in re.findall(r"\b[A-Z][A-Z0-9&-]{1,19}\b", text) if s in names), None)
        when = [d for d in _dates(text) if d >= today]
        if not sym or not when:
            continue
        d = min(when).isoformat()
        if sym not in out or d < out[sym]:
            out[sym] = d
    return out


def fetch_results_calendar(names: dict[str, str] | None = None) -> dict[str, str]:
    """Symbol -> next results date (YYYY-MM-DD). NSE's event calendar API first; it refuses most cloud servers
    (403), so the board meetings RSS on nsearchives is the fallback. names: symbol -> company name."""
    try:
        payload = nse_api("event-calendar")
    except NseError:
        if not names:
            raise
        return parse_board_meetings_rss(_get(BOARD_MEETINGS_RSS, timeout=20), names,
                                        datetime.now(timezone(timedelta(hours=5, minutes=30))).date())
    out: dict[str, str] = {}
    for r in payload if isinstance(payload, list) else []:
        sym, when, purpose = r.get("symbol"), r.get("date"), (r.get("purpose") or "") + (r.get("bm_desc") or "")
        if not (sym and when and "result" in purpose.lower()):
            continue
        try:
            d = datetime.strptime(when, "%d-%b-%Y").date().isoformat()
        except ValueError:
            continue
        if sym not in out or d < out[sym]:
            out[sym] = d
    return out


def fetch_bhavcopy(d: date, retries: int = 2, timeout: float = 30) -> dict[str, BhavRow]:
    url = URL.format(d=d)
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
            with urllib.request.urlopen(req, timeout=timeout) as res:
                data = res.read()
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
                return parse_bhavcopy(z.read(name).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotPublished(f"No bhavcopy for {d} (holiday or not published yet)")
            last = e
        except (urllib.error.URLError, TimeoutError, zipfile.BadZipFile, StopIteration) as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise NseError(f"Bhavcopy {d}: {last}")


def parse_index_close(raw_csv: str, d: date, name: str = "Nifty 50") -> Candle | None:
    """One index's daily bar from NSE's all-indices close file (ind_close_all_DDMMYYYY.csv)."""
    for r in csv.DictReader(io.StringIO(raw_csv.lstrip("\ufeff"))):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if r.get("Index Name", "").lower() != name.lower():
            continue
        try:
            num = lambda k: float(r[k].replace(",", ""))
            close = num("Closing Index Value")
            o, h, lo = (num(k) if r.get(k) not in ("", "-") else close for k in
                        ("Open Index Value", "High Index Value", "Low Index Value"))
        except (KeyError, ValueError):
            return None
        return Candle(ts=day_start(d), open=o, high=max(h, o, close), low=min(lo, o, close), close=close, volume=0)
    return None


def index_key(name: str) -> str:
    """NSE spells an index differently from file to file ("NIFTY200 MOMENTUM 30", "Nifty200 Momentum 30")."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


def parse_index_closes(raw_csv: str) -> dict[str, float]:
    """index_key -> close, for every index in the file."""
    out = {}
    for r in csv.DictReader(io.StringIO(raw_csv.lstrip("\ufeff"))):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
        try:
            out[index_key(r["Index Name"])] = float(r["Closing Index Value"].replace(",", ""))
        except (KeyError, ValueError):
            continue
    return out


def fetch_index_close(d: date, name: str = "Nifty 50", timeout: float = 30) -> Candle | None:
    """The index's bar for day d; NotPublished on holidays / before ~6 PM."""
    return parse_index_close(_index_file(d, timeout), d, name)


def fetch_index_closes(d: date, timeout: float = 30) -> dict[str, float]:
    return parse_index_closes(_index_file(d, timeout))


def _index_file(d: date, timeout: float) -> str:
    try:
        raw = _get(INDEX_CLOSE_URL.format(d=d), timeout=timeout, headers={"Referer": "https://www.nseindia.com/"})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotPublished(f"No index file for {d}")
        raise NseError(f"Index file {d}: {e}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise NseError(f"Index file {d}: {e}")
    return raw.decode("utf-8", "replace")
