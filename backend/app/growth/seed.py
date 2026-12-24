"""The ten companies Piyush sent on 24 Dec 2026, with the notes from that review, and what was decided on each of them and on the
finds of the first search the same day (REVIEW): only companies that passed a closer look are followed."""

SEED = [
    {"symbol": "SANDUMA", "name": "The Sandur Manganese & Iron Ores Limited",
     "note": "Study first. Debt halved in 18 months, but it sells a commodity: a low P/E can mean profits are near their peak."},
    {"symbol": "BHARATSE", "name": "Bharat Seats Limited",
     "note": "Study. September quarter sales rose 54%. Thin margins, and it relies on Maruti. Same group as NDR Auto: hold only one."},
    {"symbol": "TINNARUBR", "name": "Tinna Rubber and Infrastructure Limited",
     "note": "Study. Profit is growing, but the new plant costs about four years of profit and the promoters' stake fell 6.6% in 3 years."},
    {"symbol": "NDRAUTO", "name": "NDR Auto Components Limited",
     "note": "Wait. Much of the last profit rise came from other income. Same group as Bharat Seats: hold only one."},
    {"symbol": "CRAMC", "name": "Canara Robeco Asset Management Company Limited", "note": "Wait. Clean, but profit grew only 7% last year."},
    {"symbol": "ANTELOPUS", "name": "Antelopus Selan Energy Limited",
     "note": "Wait. Profit depends on the oil price. It left the exchange watch list only on 19 Dec."},
    {"symbol": "NGLFINE", "name": "NGL Fine-Chem Limited", "note": "Wait. The profit jump is mostly a rebound to its level of four years ago. Debt is rising."},
    {"symbol": "ARROWGREEN", "name": "Arrow Greentech Limited",
     "note": "Wait. Sales fell 17% last year, then jumped. A promoter-linked firm reportedly supplies most of its raw material."},
    {"symbol": "SEAMECLTD", "name": "SEAMEC Limited", "stage": "dropped",
     "note": "Dropped. About ₹42 crore of its ₹50 crore September quarter profit was a one-time ship sale."},
    {"symbol": "DANISH", "name": "Danish Power Limited", "stage": "dropped",
     "note": "Dropped. Only 33% of three years' profit came in as cash. It also trades on the SME board, which the app doesn't follow."},
]

# Checked against the September 2026 filings and company reports. `hand` = the checks that were confirmed; the others stay open,
# and there is no buy alert before he has ticked them.
KEEP = {
    "SANDUMA": (["debt", "pledge", "one_off"], "September quarter profit rose 88%, debt is small and nothing is pledged. It sells a commodity: a low P/E can mean profits are near their peak."),
    "BHARATSE": (["debt", "bills", "one_off"], "September quarter sales rose 54% and profit 50%, while debt fell last year. Thin margins, and it relies on Maruti."),
    "EMMVEE": (["debt", "pledge", "one_off"], "Solar panels. September quarter sales rose 39% and profit 61%. New debt pays for a large new plant. Few customers buy much of it, and panel prices can fall."),
    "TINNARUBR": (["debt", "pledge", "one_off"], "September quarter profit rose 45% and debt is falling. Look at unpaid bills first: up 64% last year on 6% more sales. Promoters sold 6 points since 2024."),
}
DROP = {
    "ALKYLAMINE": "Yearly sales are lower than three years ago. The profit jump is a recovery, not growth.",
    "BLS": "September quarter sales rose 32% but profit only 9%, and margins are shrinking.",
    "EPACKPEB": "Half-year profit rose only 2%, and more cash went out than came in.",
    "HBLENGINE": "September quarter profit halved and sales fell 29% on a year ago.",
    "JSLL": "September quarter profit fell 38% on a year ago.",
    "SUPRIYA": "September quarter profit fell 42% on a year ago.",
    "NDRAUTO": "Much of the last profit rise came from other income. Same group as Bharat Seats: one is enough.",
    "CRAMC": "Clean, but profit grew only 7% last year.",
    "ANTELOPUS": "Profit depends on the oil price.",
    "NGLFINE": "The profit jump is mostly a rebound to its level of four years ago. Debt is rising.",
    "ARROWGREEN": "Sales fell 17% last year, then jumped. A promoter-linked firm reportedly supplies most of its raw material.",
}

# What the filings of the four said before the app read them itself (filings.py), looked up on 24 Dec 2026.
_NSE = "https://nsearchives.nseindia.com/corporate/"
_CLEAN = {"ok": True, "as_of": "2026-03-31", "text": "The auditor had no objections to the accounts of the year to 31 Mar 2026"}
FILED = {
    "SANDUMA": {
        "auditor": {**_CLEAN, "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_156169_07052026212908_iXBRL_WEB.html"},
        "related": {"ok": True, "as_of": "2026-09-30", "text": "Deals with related firms were 8% of sales in the half year to 30 Sep 2026",
                    "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_209153_03112026214757_iXBRL_WEB.html"}},
    "EMMVEE": {
        "auditor": {**_CLEAN, "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_153896_28042026232014_iXBRL_WEB.html"},
        "related": {"ok": True, "as_of": "2026-09-30", "text": "Deals with related firms were 4% of sales in the half year to 30 Sep 2026",
                    "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_201238_14102026193945_iXBRL_WEB.html"}},
    "TINNARUBR": {
        "auditor": {**_CLEAN, "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_160438_22052026222834_iXBRL_WEB.html"},
        "related": {"ok": True, "as_of": "2026-03-31", "text": "Deals with related firms were 5% of sales in the half year to 31 Mar 2026",
                    "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_160438_22052026222834_iXBRL_WEB.html"}},
    "BHARATSE": {
        "auditor": {"ok": None, "as_of": "2026-03-31", "text": "The auditor had no objections to the accounts of the year to 31 Mar 2026, but points to an income tax search. Read that part",
                    "link": _NSE + "BHARATSEATS_12052026110721_SE_outcome_revise.pdf"},
        "related": {"ok": False, "as_of": "2026-03-31", "text": "Sales to Suzuki Motorcycle India alone were 20% of sales in the year to 31 Mar 2026",
                    "link": _NSE + "BHARATSEATS_25062026165216_BSL_-_Reg_34_-_Annual_Report26sd.pdf"}},
}
