"""The rule sets the Test tab compares. "now" is what live calls use; the others change one thing each, so a better or
worse result can be put down to that change. None of them touches live calls.

`breakout` is a different way in: it doesn't wait for a dip. A Daily close above the highest high of the last 20
sessions, near the day's high, on above-average volume, above the 50-day average and with the Weekly trend not down, is
bought at the next open. Stop under the low of the last 10 sessions, half sold at 2R, the rest follows the trend
(simulate.py trails the stop and sells when the trend turns).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.analysis.ote import OteParams, RuleTweaks
from app.core.models import Candle

BREAKOUT_DAYS, STOP_DAYS, AVERAGE_DAYS = 20, 10, 50
BREAKOUT_VOLUME = 1.2  # x the average of the 20 sessions before
BREAKOUT_CLOSE = 0.7  # the close is at least this far up the day's range
BREAKOUT_MAX_RISK = 0.10  # no buy when the stop is further than this below the close
BREAKOUT_T1_R, BREAKOUT_FINAL_R = 2, 10  # the final target is only a far limit: the trailed stop ends the trade

HALF = OteParams(zone_low_pct=50, sweet_spot_pct=50, shallow_pct=38)


@dataclass(frozen=True)
class RuleSet:
    key: str
    label: str
    about: str
    ote: OteParams | None = None
    tweaks: RuleTweaks | None = None


RULES = [
    RuleSet("now", "Today's rules", "The rules your live calls use."),
    RuleSet("keep", "Keep good setups", "A new dip or spike no longer cancels a setup that is still good, and a later strong move can confirm a dip.",
            tweaks=RuleTweaks(keep_setup=True)),
    RuleSet("trend", "Weekly trend only", "The trend check asks only for a rising Weekly trend.", tweaks=RuleTweaks(trend_only=True)),
    RuleSet("half", "Buy at half the pullback", "The order waits for price to give back 50% of the move, not 70.5%.", ote=HALF),
    RuleSet("loose", "All three together", "Keep good setups, Weekly trend only and the 50% pullback.",
            ote=HALF, tweaks=RuleTweaks(keep_setup=True, trend_only=True)),
    RuleSet("breakout", "Buy breakouts", "No dip needed: buys a strong close above the last 20 days' high, with the stop under the last 10 days' low."),
]
BY_KEY = {r.key: r for r in RULES}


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
