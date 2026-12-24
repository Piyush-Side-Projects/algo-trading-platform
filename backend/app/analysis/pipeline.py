"""One full chart analysis for a list of candles.

Shared by the single-chart endpoint and the multi-timeframe view, which runs it once per tier.
"""
from __future__ import annotations

import bisect

from datetime import timedelta
from functools import cached_property

from pydantic import BaseModel, Field

from app.analysis.breaks import BreakParams, BreakResult, analyze_breaks
from app.analysis.power_of_three import AmdParams, AmdResult, analyze_amd
from app.analysis.ote import OteParams, OteResult, RuleTweaks, analyze_ote
from app.analysis.phase import PhaseParams, PhaseResult, analyze_phase
from app.analysis.zone_read import ZoneRead, ZoneReadParams, read_zone
from app.analysis.level_book import BookParams, BookRead, read_book
from app.analysis.range_liquidity import LiquidityRankParams, RankedLevel, build_levels, current_levels
from app.analysis.seven_stage import StageModelResult, StageParams, analyze_stages
from app.analysis.candles import CandleAnalysis, CandleParams, analyze_candles
from app.analysis.fvg import INTERVAL_MINUTES, Fvg, FvgParams, analyze_fvgs
from app.analysis.liquidity import LiquidityParams, LiquidityResult, analyze_liquidity
from app.analysis.orderflow import OrderFlowParams, OrderFlowResult, analyze_order_flow
from app.analysis.supplydemand import SdZone, SupplyDemandParams, analyze_supply_demand
from app.analysis.confluence import ConfluenceParams, ConfluenceResult, analyze_confluence
from app.analysis.orderblocks import OrderBlock, OrderBlockParams, analyze_order_blocks
from app.analysis.breakers import BreakerParams, BreakerResult, analyze_breakers
from app.analysis.inducement import InducementParams, InducementResult, analyze_inducement
from app.analysis.premium_discount import PdParams, PdResult, analyze_premium_discount, range_as_of, range_at, zone_location
from app.analysis.sessions import SessionParams, SessionResult, analyze_sessions
from app.analysis.structure import (Alignment, BosParams, ChochParams, StructureParams, StructureResult,
                                    analyze_structure, annotate_htf, htf_lookup, internal_realignments)
from app.analysis.volume import VolumeParams, VolumeResult, analyze_volume
from app.core.models import Candle


class AnalysisRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    bars: int = Field(default=250, ge=20, le=2000)
    candle: CandleParams = CandleParams()
    structure: StructureParams = StructureParams()
    choch: ChochParams = ChochParams()
    bos: BosParams = BosParams()
    liquidity: LiquidityParams = LiquidityParams()
    order_blocks: OrderBlockParams = OrderBlockParams()
    fvg: FvgParams = FvgParams()
    volume: VolumeParams = VolumeParams()
    sessions: SessionParams = SessionParams()
    order_flow: OrderFlowParams = OrderFlowParams()
    supply_demand: SupplyDemandParams = SupplyDemandParams()
    confluence: ConfluenceParams = ConfluenceParams()
    premium_discount: PdParams = PdParams()
    inducement: InducementParams = InducementParams()
    breaks: BreakParams = BreakParams()
    breakers: BreakerParams = BreakerParams()
    amd: AmdParams = AmdParams()
    ote: OteParams = OteParams()
    seven_stage: StageParams = StageParams()
    liquidity_rank: LiquidityRankParams = LiquidityRankParams()
    phase: PhaseParams = PhaseParams()
    zone_read: ZoneReadParams = ZoneReadParams()
    book: BookParams = BookParams()
    htf: str = Field(default="auto", description='Higher timeframe for alignment: "auto", "off", or an interval like "1d".')


class AnalysisResult(BaseModel):
    symbol: str
    interval: str
    candles: list[Candle]
    candle_analysis: list[CandleAnalysis]
    external: StructureResult
    internal: StructureResult
    realignments: list[Alignment]
    htf_interval: str | None = None
    htf_trend: str | None = None
    liquidity: LiquidityResult
    order_blocks: list[OrderBlock]
    fvgs: list[Fvg]
    volume: VolumeResult
    sessions: SessionResult
    order_flow: OrderFlowResult
    zones: list[SdZone]
    confluence: ConfluenceResult
    premium_discount: PdResult
    inducement: InducementResult
    breaks: BreakResult
    breakers: BreakerResult
    amd: AmdResult
    ote: OteResult
    seven_stage: StageModelResult
    phase: PhaseResult = PhaseResult()  # market phase (accumulation / markup / distribution / markdown) and aggression
    zone_read: ZoneRead | None = None  # the candles at the call's demand zone: defended / broken / waiting
    key_levels: list[RankedLevel] = []  # untaken external liquidity around the last price, ranked (a few per side)
    book: BookRead | None = None  # volume profile read of the call: the way to the target, the area around the stop



def build_analysis(symbol: str, interval: str, candles: list[Candle], req: AnalysisRequest,
                   htf: tuple[str, list[Candle], timedelta] | None = None) -> AnalysisResult:
    """`htf` = (interval, candles, step) of the timeframe used for the alignment flag, or None."""
    s = req.structure
    levels = (s.intermediate_min_candles, s.major_min_candles)
    external = analyze_structure(candles, s.resolved_swing_length(interval), s.choch_to_reverse, *levels,
                                 req.choch, req.bos)
    internal = analyze_structure(candles, s.internal_swing_length, s.choch_to_reverse, *levels, req.choch, req.bos)

    # Higher-timeframe alignment: structure on the next timeframe up, as of each event.
    htf_name = htf_trend = trend_at = htf_bundle = None
    higher = None
    if htf:
        htf_name, hc, step = htf
        h = analyze_structure(hc, s.resolved_swing_length(htf_name), s.choch_to_reverse, *levels, req.choch, req.bos)
        annotate_htf(external, h, hc, step)
        annotate_htf(internal, h, hc, step)
        htf_trend = h.trend
        trend_at = htf_lookup(h, hc, step)
        closes = [c.ts + step for c in hc]
        htf_bundle = (h, hc, lambda t: bisect.bisect_right(closes, candles[t].ts) - 1)
        # Higher-timeframe phase as of the chart's last candle (no later weeks).
        upto = bisect.bisect_right([c.ts for c in hc], candles[-1].ts) if candles else 0
        higher = (htf_name, hc[:upto], h.trend_by_bar[:upto])
    liquidity = analyze_liquidity(candles, external.swings, req.liquidity, req.choch.snapback_candles)
    fvgs = analyze_fvgs(candles, interval, external.events, external.trend_by_bar, req.fvg, trend_at)
    order_blocks = analyze_order_blocks(candles, external.swings, external.events, liquidity.sweeps,
                                        external.trend_by_bar, req.order_blocks, trend_at, fvgs)
    volume = analyze_volume(candles, external.events, liquidity.sweeps, fvgs, external.trend_by_bar,
                            external.trend, req.volume)
    sessions = analyze_sessions(candles, INTERVAL_MINUTES.get(interval, 24 * 60), external.swings, req.sessions,
                                req.volume.lookback)
    order_flow = analyze_order_flow(candles, external.swings, order_blocks, fvgs, external.trend_by_bar,
                                    req.candle, req.volume, req.order_flow)
    zones = analyze_supply_demand(candles, external.swings, internal.events, order_blocks, req.supply_demand)
    mins = INTERVAL_MINUTES.get(interval, 24 * 60)
    pd = analyze_premium_discount(candles, mins, external, htf_trend, trend_at, zones, order_blocks, liquidity.sweeps,
                                  req.premium_discount)
    eqp = req.premium_discount.equilibrium_pct
    for z, top, bottom, k in ([(o, o.high, o.low, o.known_index) for o in order_blocks] +
                              [(z, z.top, z.bottom, z.known_index) for z in zones] +
                              [(g, g.top, g.bottom, g.known_index) for g in fvgs]):
        r = range_at(pd.ranges, k, eqp) if k < len(candles) else None
        z.pd_location, z.pd_weight = zone_location(z.direction, top, bottom, range_as_of(candles, r, k, eqp) if r else None)
    ind = analyze_inducement(candles, mins, internal, pd.ranges, pd.current, order_blocks, zones, liquidity,
                             req.inducement, eqp, req.premium_discount.ltf_max_minutes)
    brk = analyze_breakers(candles, external, liquidity, pd.ranges, ind.inducements, trend_at, mins, req.breakers, eqp,
                           req.premium_discount.ltf_max_minutes)
    brks = analyze_breaks(candles, mins, external, internal, liquidity, fvgs, trend_at, pd.ranges, eqp, req.breaks)
    amd = analyze_amd(candles, interval, external, internal, fvgs, liquidity.pools, trend_at, pd.ranges, eqp, req.amd)
    tol = req.liquidity.equal_tolerance_pct
    levels = build_levels(candles, mins, liquidity.pools, fvgs, tol)
    ote = analyze_ote(candles, external, internal, liquidity, fvgs, order_blocks, trend_at, amd.periods, req.ote,
                      levels, req.liquidity_rank, req.book, req.volume)
    stages = analyze_stages(candles, mins, external, liquidity, fvgs, order_blocks, trend_at, pd.ranges, eqp, amd.periods,
                            ote.setups, req.seven_stage, req.ote, levels, req.liquidity_rank, req.book)
    key = current_levels(levels, len(candles) - 1, candles[-1].close, tol, age_full=req.liquidity_rank.age_full,
                         candles=candles, book=req.book) if candles else []
    confluence = analyze_confluence(candles, INTERVAL_MINUTES.get(interval, 24 * 60), external, internal, liquidity,
                                    order_blocks, fvgs, volume, sessions, zones, htf_trend, trend_at, htf_bundle,
                                    req.volume.low_ratio, req.supply_demand, req.confluence,
                                    pd.ranges, req.premium_discount, ind.inducements, brks.breaks, brk.breakers, amd.periods, ote.setups)
    return AnalysisResult(symbol=symbol, interval=interval, candles=candles,
                          candle_analysis=analyze_candles(candles, req.candle), external=external,
                          internal=internal, realignments=internal_realignments(external, internal),
                          htf_interval=htf_name, htf_trend=htf_trend,
                          liquidity=liquidity, order_blocks=order_blocks, fvgs=fvgs, volume=volume, sessions=sessions, order_flow=order_flow, zones=zones, confluence=confluence,
                          premium_discount=pd, inducement=ind, breakers=brk, breaks=brks, amd=amd, ote=ote, seven_stage=stages,
                          phase=analyze_phase(candles, interval, external.trend_by_bar, req.phase, higher),
                          zone_read=read_zone(candles, stages.current, order_blocks, fvgs, external.swings, order_flow.absorptions,
                                              htf_trend, htf_name, req.candle, req.volume, req.zone_read, req.book),
                          key_levels=key, book=read_book(candles, stages.current, req.volume, req.book))


class _Dips:
    """The sweeps under one liquidity setting, and what depends on them."""

    def __init__(self, base: "DecisionBase", p: LiquidityParams) -> None:
        n = len(base.candles)
        self.liquidity = analyze_liquidity(base.candles, base.external.swings, p, base.req.choch.snapback_candles)
        recent = [x for x in self.liquidity.sweeps if x.index >= max(1, n - base.lookback)]
        self.any_bullish = any(x.direction == "bullish" for x in recent)
        self.newest_bullish = bool(recent) and recent[-1].direction == "bullish"
        # Only the recent sweeps can be the current setup. A sweep up to `leg_max_candles` older can have used the same
        # break of structure first, so those are kept as well; anything older can't change the answer.
        since = n - base.lookback - base.req.ote.leg_max_candles - 1
        self.recent = self.liquidity.model_copy(update={"sweeps": [x for x in self.liquidity.sweeps if x.index >= since]})
        self.order_blocks: list[OrderBlock] | None = None
        self.legs: dict[tuple, OteResult] = {}


class DecisionBase:
    """The reads every rule set shares for one evening, worked out once: see build_decision."""

    def __init__(self, symbol: str, interval: str, candles: list[Candle], req: AnalysisRequest,
                 htf: tuple[str, list[Candle], timedelta], setups: bool = True, lookback: int = 20) -> None:
        self.symbol, self.interval, self.candles, self.req, self.lookback = symbol, interval, candles, req, lookback
        s = req.structure
        self.levels = (s.intermediate_min_candles, s.major_min_candles)
        self.external = analyze_structure(candles, s.resolved_swing_length(interval), s.choch_to_reverse, *self.levels, req.choch, req.bos)
        self.setups = setups
        self._htf = htf
        self._dips: dict[str, _Dips] = {}

    @cached_property
    def h(self) -> StructureResult:
        """Structure of the higher timeframe."""
        name, hc, _ = self._htf
        s = self.req.structure
        return analyze_structure(hc, s.resolved_swing_length(name), s.choch_to_reverse, *self.levels, self.req.choch, self.req.bos)

    @cached_property
    def trend_at(self):
        return htf_lookup(self.h, self._htf[1], self._htf[2])

    @cached_property
    def phase(self) -> PhaseResult:
        name, hc, _ = self._htf
        upto = bisect.bisect_right([c.ts for c in hc], self.candles[-1].ts)
        return analyze_phase(self.candles, self.interval, self.external.trend_by_bar, self.req.phase, (name, hc[:upto], self.h.trend_by_bar[:upto]))

    @cached_property
    def _shared(self) -> dict:
        """What doesn't depend on which candles count as a sweep. The pools' levels and lives are the same under every
        sweep setting, only their status differs, and nothing here reads that beyond merged or not."""
        c, req, s, (_, hc, step) = self.candles, self.req, self.req.structure, self._htf
        internal = analyze_structure(c, s.internal_swing_length, s.choch_to_reverse, *self.levels, req.choch, req.bos)
        annotate_htf(self.external, self.h, hc, step)
        annotate_htf(internal, self.h, hc, step)
        pools = next(iter(self._dips.values())).liquidity.pools
        fvgs = analyze_fvgs(c, self.interval, self.external.events, self.external.trend_by_bar, req.fvg, self.trend_at)
        mins, eqp = INTERVAL_MINUTES.get(self.interval, 24 * 60), req.premium_discount.equilibrium_pct
        pd = analyze_premium_discount(c, mins, self.external, self.h.trend, self.trend_at, [], [], [], req.premium_discount)
        amd = analyze_amd(c, self.interval, self.external, internal, fvgs, pools, self.trend_at, pd.ranges, eqp, req.amd)
        return dict(internal=internal, fvgs=fvgs, mins=mins, eqp=eqp, ranges=pd.ranges, periods=amd.periods,
                    ranked=build_levels(c, mins, pools, fvgs, req.liquidity.equal_tolerance_pct))

    def decide(self, ote_params: OteParams | None = None, tweaks: RuleTweaks | None = None, stage_params: StageParams | None = None,
               liquidity: LiquidityParams | None = None, full: bool = True) -> AnalysisResult:
        """The call under the request's rules, or with other settings / test switches. `full` off: the phase and the read of
        the zone are left out when one of the first 5 steps already said no, as neither changes that."""
        out = dict(symbol=self.symbol, interval=self.interval, candles=self.candles, external=self.external, seven_stage=None, zone_read=None)
        if not self.setups:
            return AnalysisResult.model_construct(**out)
        key = liquidity.model_dump_json() if liquidity else ""
        d = self._dips.get(key)
        if d is None:
            d = self._dips[key] = _Dips(self, liquidity or self.req.liquidity)
        if not (d.any_bullish if tweaks and tweaks.keep_setup else d.newest_bullish):
            return AnalysisResult.model_construct(**out)
        c, req, op, x = self.candles, self.req, ote_params or self.req.ote, self._shared
        if d.order_blocks is None:
            d.order_blocks = analyze_order_blocks(c, self.external.swings, self.external.events, d.liquidity.sweeps,
                                                  self.external.trend_by_bar, req.order_blocks, self.trend_at, x["fvgs"])
        leg = (op.model_dump_json(), bool(tweaks and tweaks.keep_setup))
        ote = d.legs.get(leg)
        if ote is None:
            ote = d.legs[leg] = analyze_ote(c, self.external, x["internal"], d.recent, x["fvgs"], d.order_blocks, self.trend_at, x["periods"], op,
                                            x["ranked"], req.liquidity_rank, req.book, req.volume, tweaks)
        stages = analyze_stages(c, x["mins"], self.external, d.recent, x["fvgs"], d.order_blocks, self.trend_at, x["ranges"], x["eqp"],
                                x["periods"], ote.setups, stage_params or req.seven_stage, op, x["ranked"], req.liquidity_rank, req.book, tweaks)
        out.update(internal=x["internal"], htf_interval=self._htf[0], htf_trend=self.h.trend, liquidity=d.liquidity, fvgs=x["fvgs"],
                   order_blocks=d.order_blocks, ote=ote, seven_stage=stages)
        if full or stages.current.first_failed in (None, "entry", "risk"):
            out.update(phase=self.phase,
                       zone_read=read_zone(c, stages.current, d.order_blocks, x["fvgs"], self.external.swings, [], self.h.trend, self._htf[0],
                                           req.candle, req.volume, req.zone_read, req.book))
        return AnalysisResult.model_construct(**out)


def build_decision(symbol: str, interval: str, candles: list[Candle], req: AnalysisRequest,
                   htf: tuple[str, list[Candle], timedelta], setups: bool = True, lookback: int = 20) -> AnalysisResult:
    """Only the parts of build_analysis that decide a call (scanner.classify and sizing.buy_order), for replaying
    hundreds of days per stock in a backtest. The rest of the result is left unset. The steps, inputs and order are the
    same as build_analysis; tests/test_backtest.py checks that both give the same call.

    `seven_stage` is None when no buy call is possible, so the slow steps are skipped: `setups` is off, or the latest
    sweep isn't a bullish one from the last `lookback` candles (the scanner drops those)."""
    return DecisionBase(symbol, interval, candles, req, htf, setups, lookback).decide()
