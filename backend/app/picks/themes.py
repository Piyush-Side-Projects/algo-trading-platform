"""What each company mainly makes, sorted by hand in December 2026: only the label beside a stock, and the most stocks held of one
theme. A stock in no group gets its NSE industry instead."""
from __future__ import annotations

from collections.abc import Sequence
from statistics import median

THEMES = {
    "Transformers & switchgear": "ABB SIEMENS ENRIN CGPOWER POWERINDIA GVT&D TARIL VOLTAMP SHILCTECH ATLANTAELE QPOWER SCHNEIDER HEGAM BHEL",
    "Cables, conductors, winding wire": "POLYCAB KEI RRKABEL FINCABLES DIACABS APARINDS PRECWIRE HAVELLS DYCL RAMRAT UNIVCABLES",
    "Generators, engines, backup power": "CUMMINSIND KIRLOSENG TDPOWERSYS POWERICA GREAVESCOT TRITURBINE",
    "Power line builders & towers": "KEC KPIL SKIPPER TRANSRAILL TECHNOE",
    "Optical fibre & telecom gear": "STLTECH HFCL TEJASNET ITI RAILTEL",
    "Servers, data centres": "NETWEB E2E ANANTRAJ BBOX TATACOMM",
    "Industrial cooling & heat": "BLUESTARCO KRN THERMAX VOLTAS AMBER AEROFLEX",
    "Electronics makers (EMS)": "DIXON KAYNES SYRMA AVALON CENTUM CPPLUS PGEL",
    "Defence electronics & systems": "BEL DATAPATTNS ASTRAMICRO ZENTEC PARAS APOLLO BDL HAL SOLARINDS BEML MIDHANI AXISCADES AVANTEL IDEAFORGE",
    "Shipbuilders": "MAZDOCK COCHINSHIP GRSE",
    "Aerospace precision parts": "AZAD MTARTECH UNIMECH DYNAMATECH PTCIL AEQUS SANSERA BHARATFORG BELRISE",
    "Solar makers": "WAAREEENER PREMIERENE EMMVEE VIKRAMSOLR WEBELSOLAR BORORENEW SWSOLAR WAAREERTL OSWALPUMPS SHAKTIPUMP UTLSOLAR INSOLATION",
    "Wind": "SUZLON INOXWIND",
    "Green power producers": "ADANIGREEN NTPCGREEN ACMESOLAR KPIGREEN JSWENERGY SJVN NHPC TATAPOWER CLEANMAX",
    "Coal & grid utilities": "NTPC POWERGRID ADANIPOWER TORNTPOWER CESC NLCINDIA ADANIENSOL",
    "Smart meters": "GENUSPOWER HPL SECUREMETER",
    "Batteries & storage": "EXIDEIND ARE&M HBLENGINE",
    "Rail": "RVNL IRCON TITAGARH JWL TEXRAIL IRFC RITES RKFORGE",
    "Contract drug makers (CDMO)": "DIVISLAB LAURUSLABS SAILIFE ACUTAAS NEULANDLAB ANTHEM COHANCE SYNGENE PPLPHARMA AETHER SHILPAMED SUVEN BLUEJET AARTIPHARM",
    "Drug exporters": "SUNPHARMA CIPLA DRREDDY LUPIN AUROPHARMA ZYDUSLIFE GLAND GRANULES MARKSANS SENORES RUBICON AJANTPHARM GLENMARK CAPLIPOINT EMCURE ALKEM NATCOPHARM",
    "Hospitals": "APOLLOHOSP MAXHEALTH FORTIS MEDANTA NH ASTERDM KIMS RAINBOW HCG YATHARTH PARKHOSPS NEPHROPLUS",
    "Diagnostics": "LALPATHLAB METROPOLIS THYROCARE VIJAYA",
    "Speciality & fluoro chemicals": "NAVINFLUOR FLUOROCHEM SRF NEOGEN AARTIIND DEEPAKNTR ATUL CLEAN ANURAS PRIVISCL JUBLINGREA PIIND PCBL",
    "Stock exchanges & brokers": "BSE MCX CDSL ANGELONE GROWW MOTILALOFS NUVAMA CAMS KFINTECH IEX",
    "Fund houses & wealth": "HDFCAMC NAM-INDIA ABSLAMC UTIAMC ICICIAMC CRAMC 360ONE ANANDRATHI",
    "PSU banks": "SBIN BANKBARODA PNB CANBK UNIONBANK INDIANB BANKINDIA MAHABANK CENTRALBK UCOBANK IOB",
    "Small private banks": "FEDERALBNK KARURVYSYA CUB DCBBANK SOUTHBANK KTKBANK TMB CSBBANK J&KBANK RBLBANK",
    "Gold loans": "MUTHOOTFIN MANAPPURAM IIFL",
    "Jewellers": "TITAN KALYANKJIL SENCO PNGJL THANGAMAYL SKYGOLD GOLDIAM BLUESTONE PCJEWELLER",
    "Auto parts": "UNOMINDA MOTHERSON SONACOMS GABRIEL LUMAXTECH LUMAXIND MINDACORP PRICOLLTD SJS FIEMIND ENDURANCE CRAFTSMAN SHRIPISTON BANCOINDIA SUNDRMFAST",
    "Vehicle makers": "M&M MARUTI TMPV TMCV ASHOKLEY EICHERMOT TVSMOTOR BAJAJ-AUTO HEROMOTOCO HYUNDAI FORCEMOT ESCORTS",
    "Copper, aluminium, zinc": "HINDCOPPER HINDALCO NATIONALUM HINDZINC VEDL",
    "Steel": "TATASTEEL JSWSTEEL JINDALSTEL SAIL JSL SHYAMMETL GPIL SARDAEN GALLANTT",
    "Pipes for energy": "WELCORP JINDALSAW RATNAMANI MAHSEAMLES",
    "Ships & ports": "GESHIP SCI ADANIPORTS JSWINFRA GPPL AEGISLOG",
    "Internet platforms": "ETERNAL SWIGGY NYKAA PAYTM POLICYBZR CARTRADE NAUKRI MEESHO URBANCO LENSKART",
    "IT services": "TCS INFY WIPRO HCLTECH TECHM COFORGE PERSISTENT MPHASIS LTTS KPITTECH CYIENT BSOFT ZENSARTECH",
    "Builders": "DLF LODHA GODREJPROP PRESTIGE BRIGADE SOBHA OBEROIRLTY PHOENIXLTD SIGNATURE",
    "Hotels & travel": "INDHOTEL CHALET LEMONTREE ITCHOTELS SAMHI THELEELA EIHOTEL",
    "Cement": "ULTRACEMCO SHREECEM AMBUJACEM ACC DALBHARAT JKCEMENT RAMCOCEM BIRLACORPN NUVOCO",
    "Road builders": "KNRCON PNCINFRA HGINFRA IRB ASHOKA DBL CEIGALL NCC",
}
BY_SYMBOL = {s: theme for theme, stocks in THEMES.items() for s in stocks.split()}


def theme_of(symbol: str, sector: str | None = None) -> str:
    return BY_SYMBOL.get(symbol) or sector or ""


FEWEST = 3  # companies a theme needs before its middle says anything
GROWING = 0.25  # yearly profit growth that counts as growing (rules.YEAR_UP)


def trends(stocks: dict[str, Sequence], sectors: dict[str, str], six: dict[str, float]) -> dict[str, dict]:
    """Theme -> how its companies do: {"companies", "growing" (how many with yearly profit up over 25%), "six" (the middle change of
    price in 6 months), "pe" (the middle P/E)}. Context beside a stock, never a condition of the setup. `stocks`: profits.read, symbol ->
    value, P/E, growth in a year, growth in 6 months. `six`: the stocks whose candles are loaded."""
    groups: dict[str, list[str]] = {}
    for sym in {*stocks, *six}:
        if theme := theme_of(sym, sectors.get(sym)):
            groups.setdefault(theme, []).append(sym)
    out = {}
    for theme, syms in groups.items():
        known = [stocks[s] for s in syms if s in stocks and stocks[s][2] is not None]
        moves = [six[s] for s in syms if s in six]
        if len(known) < FEWEST:
            continue
        out[theme] = {"companies": len(known), "growing": sum(1 for n in known if n[2] > GROWING), "pe": round(median(n[1] for n in known), 1),
                      "six": round(median(moves), 4) if len(moves) >= FEWEST else None}
    return out
