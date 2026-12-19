"""Trading psychology (video 22): build a system where fear and greed never get a vote.

* Guardrails, enforced by the risk gate on every new buy (any broker): step away for the day after N losses
  in a row, after a big win either no sizing up or stop for the day, and a cap on new trades a day. The daily
  and weekly loss limits in R (video 20) stay as they are.
* Emotion journal: how you felt before, during and after each trade; the fingerprint shows which feelings
  come before your worst results and your fear / greed mistakes (meaningful after 20-30 trades).
* Fear / greed flags: the table's ten behaviours, where the trade record can show them.
* The video's "one setup, three traders" replay in INR, results in R.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.core.models import Candle
from app.risk.management import VALID_EXITS, ManagementRules, TargetLeg, TradePlan, simulate_plan

IST = timezone(timedelta(hours=5, minutes=30))
EMOTIONS = ("calm", "anxious", "frustrated", "excited")


class PsychParams(BaseModel):
    late_entry_r: float = Field(0.25, ge=0, le=5, description="Late entry (hesitation): filled this many planned R beyond the planned entry.")
    chase_min_rr: float = Field(2.0, ge=0, le=10, description="FOMO chase: reward left to the final target below this many R at the fill.")
    loser_beyond_r: float = Field(1.1, ge=1, le=5, description="Holding a loser: closed at a loss bigger than this many R.")
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Buffer beyond the invalidation level a stop needs (as in video 20).")
    min_stop_ranges: float = Field(0.5, ge=0, le=5, description="Stop closer than this many average ranges to entry = too tight.")
    fingerprint_trades: int = Field(20, ge=5, le=200, description="Trades before the emotional fingerprint is meaningful (video: 20-30).")


# ---------- trade record (kept by the risk gate) ----------

class Emotions(BaseModel):
    before: str | None = None
    during: str | None = None
    after: str | None = None
    note: str = ""


class ExitFill(BaseModel):
    ts: datetime
    price: float
    quantity: int
    reason: str | None
    r: float  # in R of the whole position


class AmendLog(BaseModel):
    ts: datetime
    stop: float | None = None
    targets_changed: bool = False
    bos_confirmed: bool = False
    accepted: bool
    errors: list[str] = []
    warnings: list[str] = []
    while_open: bool = False


class TradeRecord(BaseModel):
    plan_id: str
    symbol: str
    direction: str = "bullish"
    planned_entry: float
    planned_stop: float
    planned_targets: list[float]
    invalidation: float | None = None
    avg_range: float | None = None
    created_at: datetime
    status: str = "planned"  # planned | open | closed | cancelled
    cancelled_at: datetime | None = None
    fill_price: float | None = None
    opened_at: datetime | None = None
    quantity: int = 0
    risk_pct: float | None = None  # risk at entry, % of equity
    exits: list[ExitFill] = []
    amendments: list[AmendLog] = []
    refusals: list[str] = []
    result_r: float | None = None
    closed_at: datetime | None = None
    emotions: Emotions = Emotions()
    tilt_auto: list[str] = []  # tilt signs detected when the order went in (video 23)
    tilt_manual: list[str] = []  # ticked on the journal row: physical_tension, arguing_with_chart
    triggers: list[str] = []  # hidden triggers noted on the journal row
    tag: str | None = None  # "plan" | "tilt", set once calm


def _day(t: datetime):
    return t.astimezone(IST).date()


# ---------- guardrails ----------

class GuardStatus(BaseModel):
    blocked: bool
    reason: str
    losses_in_a_row_today: int
    big_win_today_r: float | None
    max_risk_pct_now: float | None  # after a big win: no more than the risk used on that trade
    new_trades_today: int
    open_trades: int
    open_risk_r: float  # sleep test: total open risk in R


def guard_status(records: list[TradeRecord], now: datetime, p, base_risk_amount: float) -> GuardStatus:
    """p: RiskParams (pause_after_losses, big_win_r, after_big_win, max_new_trades_day)."""
    today = _day(now)
    closed = sorted([r for r in records if r.status == "closed" and r.closed_at and _day(r.closed_at) == today], key=lambda r: r.closed_at)
    streak = 0
    for r in reversed(closed):
        if (r.result_r or 0) < 0:
            streak += 1
        else:
            break
    wins = [r for r in closed if (r.result_r or 0) >= p.big_win_r]
    big = max((r.result_r for r in wins), default=None)
    opened_today = sum(1 for r in records if r.opened_at and _day(r.opened_at) == today)
    open_recs = [r for r in records if r.status == "open"]
    open_risk = sum((r.risk_pct or 0) for r in open_recs) / p.risk_pct if p.risk_pct else 0.0
    reason, cap = "", None
    if p.pause_after_losses and streak >= p.pause_after_losses:
        reason = f"{streak} losses in a row today: step away until the next session (video 22)."
    elif wins and p.after_big_win == 2:
        reason = f"Big win today ({big:+.2f}R): stop for the day rather than ride the high (video 22)."
    elif p.max_new_trades_day and opened_today >= p.max_new_trades_day:
        reason = f"{opened_today} new trades today, the daily maximum: overtrading guard (video 22)."
    if wins and p.after_big_win == 1:
        cap = min(r.risk_pct for r in wins if r.risk_pct) if any(r.risk_pct for r in wins) else p.risk_pct
    return GuardStatus(blocked=bool(reason), reason=reason, losses_in_a_row_today=streak, big_win_today_r=big,
                       max_risk_pct_now=round(cap, 4) if cap is not None else None, new_trades_today=opened_today,
                       open_trades=len(open_recs), open_risk_r=round(open_risk, 2))


# ---------- fear / greed flags ----------

class Flag(BaseModel):
    side: str  # "fear" | "greed"
    code: str
    title: str
    detail: str


FEAR = {"skipped_after_loss": "Skipped a valid setup after a loss", "early_exit": "Exited a winner too early",
        "tight_stop": "Stop too tight (inside structure)", "early_breakeven": "Breakeven before structure confirmed",
        "late_entry": "Hesitated at entry"}
GREED = {"oversizing": "Oversizing", "moved_target": "Moved / removed the target", "fomo_chase": "FOMO chase (poor reward left)",
         "holding_loser": "Held a loser hoping", "overtrading_after_win": "Traded again after a big win"}


def behaviour_flags(rec: TradeRecord, others: list[TradeRecord], risk_pct: float, big_win_r: float,
                    p: PsychParams = PsychParams()) -> list[Flag]:
    bull = rec.direction == "bullish"
    sgn = 1 if bull else -1
    risk = abs(rec.planned_entry - rec.planned_stop)
    out: list[Flag] = []
    add = lambda side, code, detail: out.append(Flag(side=side, code=code, title=(FEAR if side == "fear" else GREED)[code], detail=detail))
    closed_before = lambda t: sorted([o for o in others if o.closed_at and o.closed_at <= t and o.plan_id != rec.plan_id], key=lambda o: o.closed_at)
    # fear 1: skipped
    if rec.status == "cancelled" and rec.cancelled_at:
        prev = closed_before(rec.cancelled_at)
        if prev and (prev[-1].result_r or 0) < 0:
            add("fear", "skipped_after_loss", f"Plan cancelled right after a {prev[-1].result_r:+.2f}R loss: trading the mood, not the edge.")
    # fear 3: tight stop (from the plan, so it shows even before entry)
    if rec.invalidation is not None:
        need = rec.invalidation * (1 - p.stop_buffer_pct / 100) if bull else rec.invalidation * (1 + p.stop_buffer_pct / 100)
        if (rec.planned_stop - need) * sgn > 1e-9:
            add("fear", "tight_stop", f"Stop {rec.planned_stop:,.2f} sits inside the invalidation level {rec.invalidation:,.2f} (+buffer {need:,.2f}).")
    if rec.avg_range and risk < p.min_stop_ranges * rec.avg_range:
        add("fear", "tight_stop", f"Stop only {risk / rec.avg_range:.2f} average ranges from entry: normal noise can take it.")
    # greed 1: oversizing (refused by the gate, or above the base risk)
    over = [x for x in rec.refusals if "above 1R" in x or "sizing up" in x]
    if over:
        add("greed", "oversizing", f"{len(over)} order(s) refused for risking too much: {over[0]}")
    if rec.risk_pct and rec.risk_pct > risk_pct * 1.005:
        add("greed", "oversizing", f"Risked {rec.risk_pct:.2f}% against the {risk_pct:g}% rule.")
    # greed 2: target moves while open
    moved = [a for a in rec.amendments if a.targets_changed and a.while_open]
    if moved:
        add("greed", "moved_target", f"{len(moved)} attempt(s) to move the target mid-trade.")
    # fear 4: early breakeven
    for a in rec.amendments:
        if a.accepted and a.while_open and a.stop is not None and (a.stop - rec.planned_entry) * sgn >= -1e-9 and not a.bos_confirmed:
            add("fear", "early_breakeven", f"Stop moved to {a.stop:,.2f} (breakeven or better) before a BOS in favour.")
            break
    # greed 4: holding losers
    if any(any("widened" in e for e in a.errors) for a in rec.amendments):
        add("greed", "holding_loser", "Tried to widen the stop to avoid taking the loss.")
    if rec.result_r is not None and rec.result_r < -p.loser_beyond_r:
        add("greed", "holding_loser", f"Closed at {rec.result_r:+.2f}R, beyond the planned -1R.")
    if rec.fill_price is not None:
        late = (rec.fill_price - rec.planned_entry) * sgn
        if risk and late >= p.late_entry_r * risk:
            add("fear", "late_entry", f"Filled at {rec.fill_price:,.2f}, {late / risk:.2f}R past the planned {rec.planned_entry:,.2f}: waiting for confirmation cost reward.")
        risk_fill = (rec.fill_price - rec.planned_stop) * sgn
        left = (rec.planned_targets[-1] - rec.fill_price) * sgn
        if risk_fill > 0 and left / risk_fill < p.chase_min_rr:
            add("greed", "fomo_chase", f"At the fill only {left / risk_fill:.2f}R was left to the final target (rule: {p.chase_min_rr:g}R).")
    # fear 2: early exit of a winner
    t1 = rec.planned_targets[0]
    for e in rec.exits:
        if e.reason not in VALID_EXITS and e.r > 0 and (t1 - e.price) * sgn > 0:
            add("fear", "early_exit", f"Sold at {e.price:,.2f} ({e.r:+.2f}R) before the first target {t1:,.2f}, reason '{e.reason or 'none'}'.")
            break
    # greed 5: overtrading after a big win
    if rec.opened_at:
        wins = [o for o in closed_before(rec.opened_at) if (o.result_r or 0) >= big_win_r and _day(o.closed_at) == _day(rec.opened_at)]
        if wins:
            add("greed", "overtrading_after_win", f"Opened the same day as a {wins[-1].result_r:+.2f}R win.")
    return out


# ---------- emotional fingerprint ----------

class EmotionRow(BaseModel):
    phase: str
    emotion: str
    trades: int
    win_rate: float | None
    avg_r: float | None
    fear_flags: int
    greed_flags: int


class Fingerprint(BaseModel):
    trades: int
    logged: int
    meaningful: bool
    rows: list[EmotionRow]
    insights: list[str]


def fingerprint(records: list[TradeRecord], flags: dict[str, list[Flag]], p: PsychParams = PsychParams()) -> Fingerprint:
    done = [r for r in records if r.status == "closed" and r.result_r is not None]
    logged = [r for r in done if r.emotions.before or r.emotions.during or r.emotions.after]
    rows: list[EmotionRow] = []
    for phase in ("before", "during", "after"):
        for emo in EMOTIONS:
            rs = [r for r in logged if getattr(r.emotions, phase) == emo]
            if not rs:
                continue
            fl = [f for r in rs for f in flags.get(r.plan_id, [])]
            rows.append(EmotionRow(phase=phase, emotion=emo, trades=len(rs), win_rate=round(sum(r.result_r > 0 for r in rs) / len(rs) * 100, 1),
                                   avg_r=round(sum(r.result_r for r in rs) / len(rs), 3), fear_flags=sum(f.side == "fear" for f in fl),
                                   greed_flags=sum(f.side == "greed" for f in fl)))
    insights: list[str] = []
    before = [x for x in rows if x.phase == "before" and x.trades >= 2]
    if before:
        worst = min(before, key=lambda x: x.avg_r)
        best = max(before, key=lambda x: x.avg_r)
        if worst.emotion != best.emotion:
            insights.append(f"Trades taken feeling {worst.emotion} average {worst.avg_r:+.2f}R; feeling {best.emotion}, {best.avg_r:+.2f}R.")
        f = max(before, key=lambda x: x.fear_flags)
        g = max(before, key=lambda x: x.greed_flags)
        if f.fear_flags:
            insights.append(f"Most fear mistakes follow '{f.emotion}' before entry ({f.fear_flags}).")
        if g.greed_flags:
            insights.append(f"Most greed mistakes follow '{g.emotion}' before entry ({g.greed_flags}).")
    meaningful = len(logged) >= p.fingerprint_trades
    if not meaningful:
        insights.append(f"{len(logged)} of {p.fingerprint_trades} trades logged with feelings: the fingerprint becomes meaningful after 20-30.")
    return Fingerprint(trades=len(done), logged=len(logged), meaningful=meaningful, rows=rows, insights=insights)


# ---------- one setup, three traders ----------

class TraderRun(BaseModel):
    name: str
    story: str
    entry_index: int
    entry: float
    stop: float
    target: float | None
    risk_pct: float
    shares: int
    capital: float
    result_own_r: float  # in the trader's own risk
    result_r: float  # in R of the 1% rule (₹10,000 on ₹10 lakh)
    pnl: float
    exit_index: int
    exit_price: float
    lesson: str


def three_traders(equity: float = 1_000_000) -> tuple[list[Candle], list[TraderRun]]:
    """The video's setup with its numbers as rupees: entry ₹6,400, stop ₹6,320, target ₹6,640 (3R). A normal
    pullback to ₹6,410 comes before the rally. Sizes ignore the 50% position cap so the three compare like the
    video; the greedy size (4%) would need ₹32 lakh and the risk gate would refuse it."""
    rows = [(6390, 6410, 6360, 6400), (6400, 6445, 6395, 6440), (6440, 6470, 6435, 6460), (6460, 6465, 6410, 6430),
            (6430, 6525, 6425, 6520), (6520, 6610, 6515, 6600), (6600, 6650, 6560, 6580), (6580, 6585, 6470, 6480),
            (6480, 6490, 6410, 6420), (6420, 6450, 6380, 6440)]
    t0 = datetime(2026, 12, 1, 3, 45, tzinfo=timezone.utc)
    cs = [Candle(ts=t0 + timedelta(hours=4 * k), open=o, high=h, low=lo, close=c, volume=1000) for k, (o, h, lo, c) in enumerate(rows)]
    one_r = equity * 0.01
    leave = ManagementRules(timeframe="4h", stop_mode="leave", exit_on_opposing_choch=False, time_stop_candles=200)

    def run(name, story, k, entry, stop, target, risk_pct, lesson, panic_at=None):
        shares = int(equity * risk_pct / 100 // abs(entry - stop))
        tgt = target if target is not None else 7000
        plan = TradePlan(symbol="EXAMPLE", entry=entry, stop=stop, targets=[TargetLeg(price=tgt, close_pct=100)], rules=leave)
        life = simulate_plan(plan, cs[:panic_at + 1] if panic_at is not None else cs, k, shares)
        last = life.events[-1]
        xi, xp = (last.index, last.price) if last.kind != "entry" else (panic_at, cs[panic_at].close)  # panic exit at that close
        return TraderRun(name=name, story=story, entry_index=k, entry=entry, stop=stop, target=target, risk_pct=risk_pct, shares=shares,
                         capital=round(shares * entry, 2), result_own_r=round(life.result_r, 3), result_r=round(life.pnl / one_r, 3),
                         pnl=life.pnl, exit_index=xi, exit_price=xp, lesson=lesson)

    return cs, [
        run("Fearful", "Waits two more green candles, buys ₹6,460 with a tight ₹6,420 stop; the normal pullback to ₹6,410 stops it out, then price rallies to target.",
            2, 6460, 6420, 6640, 1.0, "Hesitation cost the reward and the tight stop sat inside normal noise."),
        run("Greedy", "Buys ₹6,400 risking 4%, removes the ₹6,640 target near ₹6,600 hoping for ₹7,000, panics out at ₹6,420 on the reversal.",
            0, 6400, 6320, None, 4.0, "Four times the risk for almost nothing: the target was the plan.", panic_at=8),
        run("Planned", "Buys ₹6,400 with 1% risk, stop ₹6,320 and target ₹6,640 placed with alerts, then closes the chart; never sees the ₹6,410 pullback.",
            0, 6400, 6320, 6640, 1.0, "Decided everything before entry and let the plan run: +3R."),
    ]
