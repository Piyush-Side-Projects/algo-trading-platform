"""The rule sets the Test tab compares. "now" is what live calls use; the others change one thing each, so a better or
worse result can be put down to that change. None of them touches live calls.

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
from app.backtest.strong import MOM_BUY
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
    RuleSet("now", "Today's rules", "The rules your live calls use."),
    RuleSet("trend", "Weekly trend only", "The trend check asks only for a rising Weekly trend.", tweaks=RuleTweaks(trend_only=True)),
    RuleSet("breakout", "Buy breakouts", "No dip needed: buys a strong close above the last 20 days' high, with the stop under the last 10 days' low."),
]
BY_KEY = {r.key: r for r in RULES}
CALLED = RULES  # the sets the job works out for every stock

# The combinations the job tries (lab.py): what to buy x how to sell x when the market allows buying.
BUYS = {
    "now": ("Today's rules", "Today's calls."),
    "trend": ("Weekly trend only", "Today's calls, with only a rising Weekly trend asked for."),
    "lead": ("Strong stock breakout", "One of the strongest 20% of stocks closes above its last 20 days' high on high volume."),
    "dip": ("Strong stock, small dip", "One of the strongest 20% of stocks comes back to its 20-day average and turns up."),
    "turn": ("Early turn", "A stock that did better than half of the others this month closes back above its 20-day average on more volume than usual."),
    "any": ("Any strong stock buy", "Strong stock breakout, small dip or early turn."),
    "wide": ("Any new high", "Any stock that closes above its last 20 days' high, strong or not."),
    "mom": ("Momentum ranking", "On the first session of each month, the 10 stocks with the best 6 and 12 month rise for how much they swing, a tenth of the money each."),
    "dip3": ("Fallen stock, 3rd dip", "A stock 20% or more below its last high turns up 5% from its 3rd lower low."),
    "dip4": ("Fallen stock, 4th dip", "A stock 20% or more below its last high turns up 5% from its 4th lower low."),
    "dip5": ("Fallen stock, 5th dip", "A stock 20% or more below its last high turns up 5% from its 5th lower low."),
    "va_low": ("Volume profile, back into the value area", "Price fell under the range that holds 70% of the volume of the last 120 days and closes back inside."),
    "poc": ("Volume profile, bounce at the busiest price", "Price comes down to the price with the most volume of the last 120 days and closes up from it."),
    "va_high": ("Volume profile, breakout", "Closes above the range that holds 70% of the volume of the last 120 days, on more volume than usual."),
}
# what the "goal" way to sell waits for
GOALS = {**dict.fromkeys(("dip3", "dip4", "dip5"), ("back to the last high", "Sold only at the stop-loss or back at its last high.")),
         **dict.fromkeys(("va_low", "poc"), ("top of the value area", "Sold only at the stop-loss or at the top of that range."))}
RANKED = ("out of the top 20", "Sold when a later ranking puts it below 20th place.")
EXITS = {
    "today": ("today's selling", "Half is sold at target 1, the rest by the trailed stop or when the trend turns."),
    "three": ("3x target", "Sold only at the stop-loss or at 3x the risk."),
    "avg20": ("20-day average", "Sold at the stop-loss, or after a close under the 20-day average."),
    "avg50": ("50-day average", "Sold at the stop-loss, or after a close under the 50-day average."),
    "atr3": ("trailing stop", "The stop follows 3 average day-ranges under the highest price. No target."),
}
MARKETS = {
    "all": ("any market", "Buys in any market."),
    "nifty50": ("Nifty rising", "Buys only while the Nifty 50 is above its 50-day average."),
    "breadth": ("most stocks rising", "Buys only while more than half of the stocks are above their 20-day average."),
}


def _combo(b: str, x: str, m: str) -> RuleSet:
    how, sells = GOALS[b] if x == "goal" else RANKED if x == "rank" else EXITS[x]
    return RuleSet(f"{b}.{x}.{m}", f"{BUYS[b][0]}, {how}, {MARKETS[m][0]}", f"{BUYS[b][1]} {sells} {MARKETS[m][1]}", calls_from=b, exit=x, market=m,
                   slots=MOM_BUY if x == "rank" else None)


COMBOS = [_combo(b, x, m) for b in BUYS for x in (["rank"] if b == "mom" else [*EXITS, *(["goal"] if b in GOALS else [])]) for m in MARKETS]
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
