"""The rule sets the Test tab compares. "now" is what live calls used before the breakout rules; "trend" and "breakout" change one
thing each. Live calls follow one of the combinations below: settings.live_rule, run by app/calls/breakout.py.

`breakout` is a different way in: it doesn't wait for a dip. A Daily close above the highest high of the last 20
sessions, near the day's high, on above-average volume, above the 50-day average and with the Weekly trend not down, is
bought at the next open. Stop under the low of the last 10 sessions, half sold at 2R, the rest follows the trend
(simulate.py trails the stop and sells when the trend turns).
"""
from __future__ import annotations

import hashlib
import inspect
import json
from dataclasses import dataclass

from app.analysis.liquidity import LiquidityParams
from app.analysis.ote import OteParams, RuleTweaks
from app.analysis.seven_stage import StageParams
from app.backtest import setups
from app.backtest.strong import CASH, EARLY, MOM_BUY
from app.calls.sizing import MIN_RR
from app.core.models import Candle

BREAKOUT_DAYS, STOP_DAYS, AVERAGE_DAYS = 20, 10, 50
BREAKOUT_VOLUME = 1.2  # x the average of the 20 sessions before
BREAKOUT_CLOSE = 0.7  # the close is at least this far up the day's range
BREAKOUT_MAX_RISK = 0.10  # no buy when the stop is further than this below the close
BREAKOUT_T1_R, BREAKOUT_FINAL_R = 2, 10  # the final target is only a far limit: the trailed stop ends the trade



@dataclass(frozen=True)
class RuleSet:
    key: str
    label: str
    about: str
    ote: OteParams | None = None
    tweaks: RuleTweaks | None = None
    stages: StageParams | None = None
    liquidity: LiquidityParams | None = None
    min_rr: float = MIN_RR
    # The calls of another rule set, or one of the other entries (strong.py, setups.py), are used.
    calls_from: str | None = None
    exit: str = "today"  # how trades are sold: see EXITS
    slots: int | None = None  # this many equal parts of the account, instead of a size from the risk per trade
    market: str = "all"  # evenings on which buys are allowed: see MARKETS

    @property
    def version(self) -> str:
        """Changes when the calls of this rule set would: only this set is then worked out again."""
        parts = [self.ote, self.tweaks, self.stages, self.liquidity]
        text = json.dumps([p.model_dump() if p else None for p in parts], sort_keys=True) + str(self.min_rr)
        if self.key == "breakout":
            text += inspect.getsource(breakout) + repr((BREAKOUT_DAYS, STOP_DAYS, AVERAGE_DAYS, BREAKOUT_VOLUME, BREAKOUT_CLOSE,
                                                        BREAKOUT_MAX_RISK, BREAKOUT_T1_R, BREAKOUT_FINAL_R))
        return hashlib.sha1(text.encode()).hexdigest()[:8]


RULES = [
    RuleSet("now", "Old 7-step rules", "The rules your live calls used before the breakout rules."),
    RuleSet("trend", "Weekly trend only", "The trend check asks only for a rising Weekly trend.", tweaks=RuleTweaks(trend_only=True)),
    RuleSet("breakout", "Buy breakouts", "No dip needed: buys a strong close above the last 20 days' high, with the stop under the last 10 days' low."),
]
BY_KEY = {r.key: r for r in RULES}
CALLED = RULES  # the sets the job works out for every stock

# The combinations the job tries (lab.py): what to buy x how to sell x when the market allows buying.
FALLEN = "A stock 20% or more below its highest price in a year"
BUYS = {
    "now": ("Old 7-step rules", "The old 7-step calls."),
    "trend": ("Weekly trend only", "The old 7-step calls, with only a rising Weekly trend asked for."),
    "lead": ("Strong stock breakout", "One of the strongest 20% of stocks closes above its last 20 days' high on high volume."),
    "top": ("Best breakout", "One of the strongest 10% of stocks, near its highest price in a year, closes above its last 50 days' high for the first time in 20 days, on high volume."),
    "wide": ("Any new high", "Any stock that closes above its last 20 days' high, strong or not."),
    "high10": ("10-day high", "Any stock that closes above its last 10 days' high."),
    "base": ("Out of a quiet range", "A stock with smaller moves than usual over 2 weeks closes above its last 10 days' high."),
    "surge": ("Jump on volume", "Any stock that rises 4% or more on twice its usual volume and closes near the day's high."),
    "back20": ("Back above its 20-day average", "A stock closes back above its 20-day average after 5 days or more under it."),
    "prints3": ("3 signs of large buyers", "A quiet stock with 3 signs of large buyers closes above its last 5 days' high."),
    "held": ("Heavy delivery while the Nifty falls", "A stock near its 20-day low had 3x its usual delivery on a quiet day, and did not fall over 20 days while the Nifty 50 did."),
    "mom": ("Momentum, monthly", "On the first session of each month, the 10 stocks with the best 6 and 12 month rise for how much they swing, a tenth of the money each."),
    "momw": ("Momentum, weekly", "The same ranking on the first session of each week."),
    "bounce": ("Fallen stock, 5% bounce", f"{FALLEN} turns up 5% from its lowest price."),
    "rsi": ("Fallen stock, RSI recovers", f"{FALLEN} has its 14-day RSI back above 30."),
    "div": ("Fallen stock, RSI divergence", f"{FALLEN} makes a new low while its RSI does not, then closes above the last day's high."),
    "vp": ("Fallen stock, busy price level", f"{FALLEN} turns up from a price at which much was traded in the last year."),
    "vol": ("Fallen stock, volume sign", f"{FALLEN} is sold heavily but closes well off the low, or jumps on high volume."),
    "two": ("Fallen stock, two signs", f"{FALLEN} shows two of the RSI, divergence, price level and volume signs within 5 days."),
    "three": ("Fallen stock, three signs", f"{FALLEN} shows three of those signs within 5 days."),
}
RANKINGS = ("mom", "momw")  # bought from strong.ranking
# what the "goal" way to sell waits for
GOALS = dict.fromkeys(setups.ENTRIES, ("back to the last high", "Sold only at the stop-loss or back at its last high."))
RANKED = {
    "rank": ("sold by its rank only", "Sold when a later ranking puts it below 20th place."),
    "weak": ("out when weaker than market and sector", "Sold below 20th place, or on any evening it closes under its 50-day average and did worse than the Nifty 50 and its sector over 20 days."),
    "cash200": ("cash when the Nifty is weak", "Sold below 20th place. Everything is sold while the Nifty 50 is under its 200-day average, checked once a week."),
    "cash50": ("cash when most stocks are weak", "Sold below 20th place. Everything is sold while half of the stocks or more are under their 50-day average, checked once a week."),
}
LONG = ("week40", "half50")  # need strong.py's `weeks`
SLOW = ("lead", "high10", "surge")  # the buys they are tried with
AGAINST = ("weak", "weak50", "alone50")  # the ways to sell that need strong.py's `against`
EXITS = {
    "today": ("the old selling", "Half is sold at target 1, the rest by the trailed stop or when the trend turns."),
    "three": ("3x target", "Sold only at the stop-loss or at 3x the risk."),
    "avg20": ("20-day average", "Sold at the stop-loss, or after a close under the 20-day average."),
    "avg50": ("50-day average", "Sold at the stop-loss, or after a close under the 50-day average."),
    "weak50": ("50-day average if weaker than market and sector", "Sold at the stop-loss, or under the 50-day average only while it did worse than the Nifty 50 and its sector over 20 days. A fall with the market is held."),
    "alone50": ("50-day average unless the Nifty is weak", "Sold at the stop-loss, or under the 50-day average only while the Nifty 50 is above its own. A fall of the whole market is held."),
    "week40": ("40-week average", "Sold at the stop-loss, or after two weekly closes in a row under the 40-week average (about 200 days). A close under the 50-day average is ignored."),
    "half50": ("half at 50 days and the rest at 40 weeks", "Half is sold after the first close under the 50-day average. The rest is sold at the stop-loss, or after two weekly closes in a row under the 40-week average."),
    "atr3": ("trailing stop", "The stop follows 3 average day-ranges under the highest price. No target."),
}
MARKETS = {
    "all": ("any market", "Buys in any market."),
    "nifty50": ("Nifty rising", "Buys only while the Nifty 50 is above its 50-day average."),
    "breadth": ("most stocks rising", "Buys only while more than half of the stocks are above their 20-day average."),
    "nifty20": ("Nifty turned up", "Buys only while the Nifty 50 is above its 20-day average."),
    "sector": ("sector rising", "Buys only stocks whose sector is above its 50-day average and stronger than half of the sectors."),
    "checks": ("all three rising", "Buys only when the Nifty 50, most stocks and the stock's sector are all rising."),
}
# the signs (strong.py) a market filter asks for
NEEDS = {"nifty20": ("nifty20",), "nifty50": ("nifty50",), "breadth": ("breadth",), "sector": ("sector",), "checks": ("nifty50", "breadth", "sector")}


def _combo(b: str, x: str, m: str) -> RuleSet:
    how, sells = GOALS[b] if x == "goal" else RANKED[x] if x in RANKED else EXITS[x]
    return RuleSet(f"{b}.{x}.{m}", f"{BUYS[b][0]}, {how}, {MARKETS[m][0]}", f"{BUYS[b][1]} {sells} {MARKETS[m][1]}", calls_from=b, exit=x, market=m,
                   slots=MOM_BUY if x in RANKED else None)



def _tried(b: str) -> tuple:
    """(ways to sell, market checks) worth trying for a buy."""
    if b in RANKINGS:
        return tuple(RANKED), ("all", "nifty50", "breadth", "sector", "checks")
    if b in GOALS:  # the Nifty's 20-day average is the early one: a fallen stock turns before the slower checks do
        return ("three", "avg20", "avg50", "atr3", "goal"), ("all", "nifty20", "breadth")
    if b in EARLY:
        return ("three", "avg20", "avg50", "weak50", *(("week40", "half50") if b in SLOW else ()), "atr3"), ("all", "nifty20", "breadth")
    if b in ("now", "trend"):
        return tuple(x for x in EXITS if x not in AGAINST and x not in LONG), ("all", "nifty50", "breadth", "sector", "checks")
    return tuple(x for x in EXITS if b in SLOW or x not in LONG and x != "alone50"), (*(("nifty20",) if b == "wide" else ()), "all", "nifty50", "breadth", "sector", "checks")


COMBOS = [_combo(b, x, m) for b in BUYS for x in _tried(b)[0] for m in (("all", "sector") if x in CASH else _tried(b)[1])]
BY_KEY.update({r.key: r for r in COMBOS})


def breakout(known: list[Candle]) -> tuple[float, float, float, float] | None:
    """(price, stop, T1, final) when the last candle is a breakout, before the Weekly trend is checked."""
    if len(known) < AVERAGE_DAYS + 1:
        return None
    c, before = known[-1], known[-1 - BREAKOUT_DAYS:-1]
    rng = c.high - c.low
    if c.close <= max(x.high for x in before) or rng <= 0 or (c.close - c.low) / rng < BREAKOUT_CLOSE:
        return None
    if c.volume < BREAKOUT_VOLUME * sum(x.volume for x in before) / len(before):
        return None
    if c.close <= sum(x.close for x in known[-AVERAGE_DAYS:]) / AVERAGE_DAYS:
        return None
    stop = round(min(x.low for x in known[-STOP_DAYS:]) * 0.999, 2)
    risk = c.close - stop
    if risk <= 0 or risk > BREAKOUT_MAX_RISK * c.close:
        return None
    return round(c.close, 2), stop, round(c.close + BREAKOUT_T1_R * risk, 2), round(c.close + BREAKOUT_FINAL_R * risk, 2)
