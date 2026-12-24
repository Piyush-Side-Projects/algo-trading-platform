export type Side = "BUY" | "SELL";
export interface Quote { symbol: string; ltp: number; change: number; change_pct: number; ts: string }
export interface Candle { ts: string; open: number; high: number; low: number; close: number; volume: number }
export interface ParamSpec { name: string; type: "int" | "float"; default: number; min?: number; max?: number; description: string }
export interface Trade { entry_ts: string; entry_price: number; exit_ts?: string; exit_price?: number; quantity: number; pnl?: number }
export interface Order {
  id: string; symbol: string; side: Side; quantity: number; order_type: "MARKET" | "LIMIT"; limit_price?: number;
  status: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED"; created_at: string; filled_price?: number; message: string;
}
export interface Position { symbol: string; quantity: number; avg_price: number; ltp: number; pnl: number; stop: number | null; risk_amount: number | null; open_r: number | null }
export interface Health { status: string; data_provider: string; broker: string; broker_connected: boolean; places_orders: boolean; currency: string }

// ---- Chart analysis (candle analyzer + market structure) ----
export type Direction = "bullish" | "bearish";
export type Trend = Direction | "ranging";
export type Pattern = "bullish_marubozu" | "bearish_marubozu" | "doji" | "hammer" | "inverted_hammer"
  | "bullish_engulfing" | "bearish_engulfing";
export interface ChecklistAnswer { question: string; answer: string; value?: number | null }
export interface CandleAnalysis {
  index: number; ts: string; direction: Direction | "neutral"; body: number; upper_wick: number; lower_wick: number;
  range: number; body_pct: number; upper_wick_pct: number; lower_wick_pct: number; close_location: number;
  patterns: Pattern[]; checklist: ChecklistAnswer[]; context: string[];
}
export type SwingLevel = "minor" | "intermediate" | "major";
export interface Swing {
  index: number; ts: string; kind: "high" | "low"; price: number; label: string | null; confirmed_index: number;
  strength: number; level: SwingLevel; move: number; move_pct: number; clearance: number | null;
}
export interface StructureEvent {
  kind: "BOS" | "CHoCH"; direction: Direction; index: number; ts: string; level: number; swing_index: number;
  swing_ts: string; choch_count: number; confirmed_reversal: boolean; trend_after: Trend; trend_bos_count: number;
  // CHoCH only
  strength: ChochStrength | null; strength_score: number | null; checks: QualityCheck[];
  confirmation: ChochConfirmation | null; opposing_swing_index: number | null; retest_index: number | null;
  confirmed_index: number | null; failed_index: number | null; counted_index: number | null;
  // BOS only
  retest_status: BosRetest | null;
  // higher-timeframe alignment (both kinds)
  htf_trend: Trend | null; htf_alignment: "aligned" | "against" | "htf_ranging" | null;
  volume: VolumeTag | null;
}
export type BosRetest = "awaiting" | "retest_held" | "failed" | "no_retest";
export type ChochStrength = "strong" | "weak" | "sweep" | "pending";
export type ChochConfirmation = "awaiting" | "swing_formed" | "retest_held" | "confirmed" | "failed";
export interface QualityCheck { name: string; passed: boolean | null; detail: string }
export interface Pullback { index: number; ts: string; trend: Trend; level: number; swing_index: number; wick_through: boolean }
export type Spacing = "widening" | "shrinking" | "steady" | "n/a";
export interface StructureResult {
  swing_length: number; swings: Swing[]; events: StructureEvent[]; trend: Trend; choch_warnings: number; trend_by_bar: Trend[];
  spacing_highs: Spacing; spacing_lows: Spacing; spacing_note: string; pullbacks: Pullback[];
}
export interface Alignment { index: number; ts: string; direction: Direction; note: string }
export interface AnalysisResult {
  symbol: string; interval: string; candles: Candle[]; candle_analysis: CandleAnalysis[];
  external: StructureResult; internal: StructureResult; realignments: Alignment[];
  htf_interval: string | null; htf_trend: Trend | null; liquidity: LiquidityResult; order_blocks: OrderBlock[]; fvgs: Fvg[];
  volume: VolumeResult;
  sessions: SessionResult;
  order_flow: OrderFlowResult;
  zones: SdZone[];
  confluence: ConfluenceResult;
  premium_discount: PdResult;
  inducement: InducementResult;
  breaks: BreakResult;
  breakers: BreakerResult;
  amd: AmdResult;
  ote: OteResult;
  seven_stage: StageModelResult;
  key_levels?: RankedLevel[]; // untaken external liquidity around the last price, ranked
  phase?: PhaseResult;
  zone_read?: ZoneRead | null;
  book?: BookRead | null;
}
// Volume profile read of the call (backend app/analysis/level_book.py): candles and volume stand in for the order book
export interface BookNote { key: "entry" | "migration" | "sweep" | "partial" | "path" | "stop"; tone: "good" | "bad" | "neutral"; text: string }
export interface BookRead {
  poc: number | null; vah: number | null; val: number | null; window: number;
  entry: "lvn" | "poc" | "discount" | "premium" | "value" | null; entry_in_lvn: boolean; entry_near_poc: boolean;
  migration: "up" | "down" | "balance" | null; acceptance: "above" | "below" | "inside"; failed_auction: boolean; partial_at: number | null;
  tag: string | null; tone: "good" | "bad" | "neutral"; notes: BookNote[];
}
// The candles at the call's demand zone (backend app/analysis/zone_read.py)
export interface ZoneQuestion { key: "approach" | "tests" | "wick" | "close" | "volume" | "structure"; question: string; answer: string; tone: "good" | "bad" | "neutral" | "na" }
export interface ZoneRead {
  kind: "OB" | "FVG" | "swing_low" | "buy_zone"; label: string; top: number; bottom: number; known_index: number;
  source: "setup" | "broken" | "nearest"; state: "waiting" | "approaching" | "testing" | "defended" | "broken"; say: string;
  approach: "fast" | "slowing" | "steady" | null; touch_index: number | null; reaction_index: number | null; break_index: number | null;
  break_quality: "sliced" | "thin" | "plain" | null; volume_ratio: number | null; volume_confirmed: boolean;
  origin: string[]; questions: ZoneQuestion[]; hold_buy: string | null;
  tests?: number; fatigue?: "fresh" | "tested" | "worn" | "exhausted";
}
// Market phase: where the stock sits in the cycle, and which side is pushing (backend app/analysis/phase.py)
export type MarketPhase = "accumulation" | "markup" | "distribution" | "markdown";
export interface PhaseCheck { key: string; met: boolean; detail: string }
export interface PhaseRead {
  interval: string; phase: MarketPhase; confidence: "clear" | "early"; candles: number; since: string; reason: string; checks: PhaseCheck[];
  range_high: number; range_low: number; range_pos: number; context_pos: number;
}
export interface Aggression { side: "buyers" | "sellers" | "none"; score: number; buyer_candles: number; seller_candles: number; window: number; reason: string }
export interface PhaseResult { current: PhaseRead | null; higher: PhaseRead | null; aggression: Aggression | null; buy_block: string | null; basing: boolean }
// Breaker and mitigation blocks
export interface BreakerSetup {
  touch: number; touch_index: number; entry_index: number; entry_ts: string; entry: number; stop: number; target: number | null; target_source: string | null;
  rr: number | null; meets_rr: boolean; location: string | null; inducement_swept: boolean; htf_trend: Trend | null; checklist: QualityCheck[]; passed: number;
  grade: string; verdict: "take" | "take, half size" | "pass"; size_factor: number; outcome: string; outcome_index: number | null; result_r: number | null; note: string;
}
export interface Breaker {
  id: number; kind: "breaker" | "mitigation"; direction: Direction; ob_index: number; ob_ts: string; top: number; bottom: number; swing_index: number; swing_price: number;
  prior_index: number; prior_price: number; sweep_index: number; sweep_price: number; break_index: number; break_kind: string; known_index: number;
  displacement: boolean; displacement_detail: string; touches: number[]; status: "fresh" | "tested" | "depleted" | "invalidated"; invalidated_index: number | null; setups: BreakerSetup[];
}
export interface BreakerResult { breakers: Breaker[]; warnings: string[] }
// Inducement
export interface IndSign { key: string; met: boolean; detail: string }
export interface Inducement { id: string; range_id: string; direction: Direction; index: number; ts: string; confirmed_index: number; level: number; signs: IndSign[]; score: number; labelled: boolean; swept_index: number | null }
export type IndState = "no_poi" | "no_inducement" | "waiting_sweep" | "swept_waiting_poi" | "at_poi" | "entry" | "invalidated" | "missed";
export interface InducementSetup {
  range_id: string; direction: Direction; poi_kind: string | null; poi_id: number | null; poi_top: number | null; poi_bottom: number | null;
  inducement_id: string | null; inducement_level: number | null; state: IndState; swept_index: number | null; poi_index: number | null;
  entry_index: number | null; entry_ts: string | null; entry: number | null; stop: number | null; target: number | null; target_source: string | null;
  rr: number | null; meets_rr: boolean; outcome: "target" | "stopped" | "open" | null; outcome_index: number | null; result_r: number | null; note: string;
}
export interface InducementResult { inducements: Inducement[]; setups: InducementSetup[]; current: InducementSetup | null; checklist: PdCheck[]; warnings: string[]; unlabelled_obvious: number }
// Premium vs discount
export type PdHalf = "premium" | "discount" | "equilibrium";
export type PdLocation = "premium" | "discount" | "straddles";
export interface PdRange {
  id: string; direction: Direction; source: "BOS" | "CHoCH"; break_index: number; known_index: number; start_index: number; start: number;
  end_index: number; end: number; end_fixed_index: number | null; low: number; high: number; equilibrium: number;
  broken_index: number | null; replaced_index: number | null; status: "current" | "broken" | "replaced";
}
export interface PdCheck { question: string; passed: boolean | null; detail: string }
export interface PdState {
  range_id: string | null; trend: Trend; htf_trend: Trend | null; price: number; position_pct: number | null; half: PdHalf | null;
  verdict: "look for buys" | "look for sells" | "wait"; reason: string; checklist: PdCheck[]; warnings: string[]; candles_since_update: number | null;
}
export interface PdResult { ranges: PdRange[]; current: PdRange | null; state: PdState; by_bar: (PdHalf | null)[] }
export interface Fvg {
  id: number; direction: Direction; index: number; ts: string; start_ts: string; known_index: number; bottom: number; top: number;
  size_ratio: number; checks: QualityCheck[]; strength_score: number; strength: "strong" | "weak";
  status: "fresh" | "entered" | "partial" | "mitigated" | "invalidated"; touch_index: number | null; depth: number | null;
  reaction: "close_away" | "engulfing" | null; reaction_index: number | null; invalidated_index: number | null;
  htf_trend: Trend | null; htf_alignment: "aligned" | "against" | "htf_ranging" | null; ob_id: number | null;
  volume: VolumeTag | null;
  pd_location: PdLocation | null; pd_weight: "high" | "medium" | "low" | null;
}
export interface OrderBlock {
  id: number; direction: Direction; index: number; ts: string; high: number; low: number; displacement_end: number;
  known_index: number; displacement: number; checks: QualityCheck[]; criteria_met: number; valid: boolean; location: string[];
  fvg: [number, number] | null; fvg_ids: number[]; status: "untouched" | "mitigating" | "held" | "invalidated"; touch_index: number | null;
  reaction: "wick_close_away" | "engulfing" | "slow" | null; reaction_index: number | null; invalidated_index: number | null;
  htf_trend: Trend | null; htf_alignment: "aligned" | "against" | "htf_ranging" | null;
  interpretation: QualityCheck[]; interpretation_score: number | null;
  pd_location: PdLocation | null; pd_weight: "high" | "medium" | "low" | null;
}
export type PoolSide = "buy_side" | "sell_side";
export interface Pool {
  id: number; side: PoolSide; kind: "swing" | "equal"; level: number; swing_indexes: number[]; touches: number;
  significance: SwingLevel; start_index: number; start_ts: string; status: "active" | "swept" | "tapped" | "broken" | "merged";
  end_index: number | null; end_ts: string | null; merged_into: number | null;
}
export interface Sweep {
  index: number; ts: string; side: PoolSide; direction: Direction; pool_id: number; pool_kind: "swing" | "equal"; level: number;
  extreme: number; wick_pct: number; close_location: number; touches: number; status: "pending" | "held" | "broke_through";
  resolved_index: number | null; note: string; volume: VolumeTag | null;
}
export interface RoundLevel { price: number; side: "above" | "below" }
export interface LiquidityResult { pools: Pool[]; sweeps: Sweep[]; round_step: number; round_levels: RoundLevel[] }
export interface AnalysisParamSpecs { candle: ParamSpec[]; structure: ParamSpec[]; choch: ParamSpec[]; bos: ParamSpec[]; liquidity: ParamSpec[]; order_blocks: ParamSpec[]; fvg: ParamSpec[]; volume: ParamSpec[]; sessions: ParamSpec[]; mtf: ParamSpec[]; order_flow: ParamSpec[]; supply_demand: ParamSpec[]; confluence: ParamSpec[]; premium_discount: ParamSpec[]; inducement: ParamSpec[]; breakers: ParamSpec[]; breaks: ParamSpec[]; amd: ParamSpec[]; ote: ParamSpec[]; seven_stage: ParamSpec[]; phase?: ParamSpec[]; zone_read?: ParamSpec[]; book?: ParamSpec[] }

// ---- Volume: confirms or questions structure, never a standalone signal ----
export type VolumeLevel = "high" | "average" | "low";
export interface VolumeTag { index: number; ratio: number; level: VolumeLevel; verdict: "confirms" | "questions" | "neutral"; note: string }
export interface CandleVolume {
  index: number; ratio: number; level: VolumeLevel; price: "up" | "down" | "flat";
  combo: "up_up" | "up_down" | "down_up" | "down_down" | null;
  signal: "continuation" | "exhaustion_warning" | "healthy_pullback" | "counter_trend_conviction" | null;
  alignment: "aligned" | "diverging" | null; note: string;
}
export interface ProfileRow { low: number; high: number; volume: number; node: "hvn" | "lvn" | "normal" }
export interface VolumeProfile { start_index: number; end_index: number; rows: ProfileRow[]; poc: number | null; vah?: number | null; val?: number | null }
export interface KeyCandle { index: number; ts: string; kind: "BOS" | "CHoCH" | "sweep" | "FVG"; direction: Direction; tag: VolumeTag }
export interface VolumeSummary {
  trend: Trend; key: KeyCandle | null; steps: string[]; overall: "aligned" | "diverging" | "mixed" | "neutral" | "no_key_candle"; recent_warnings: number;
}
export interface VolumeResult { candles: CandleVolume[]; profile: VolumeProfile; key_candles: KeyCandle[]; summary: VolumeSummary }

// ---- NSE sessions ----
export type SegmentKey = "opening" | "morning" | "lull" | "afternoon" | "closing";
export interface Segment { key: SegmentKey; label: string; start: number; end: number; character: string; breakouts: boolean; range_sweeps: boolean }
export interface DayRange { kind: "opening_range" | "prev_day"; day: string; high: number; low: number; start_index: number; known_index: number; end_index: number }
export interface SweepSetup {
  day: string; range_kind: "opening_range" | "prev_day"; side: "high" | "low"; direction: Direction; range_high: number; range_low: number;
  sweep_index: number; sweep_ts: string; extreme: number; entry_index: number; entry_ts: string; entry: number; stop: number; target: number;
  rr: number; next_target: number | null; next_rr: number | null; meets_rr: boolean; segment: SegmentKey; sweep_volume_ratio: number;
  outcome: "target" | "stopped" | "end_of_day" | "open"; outcome_index: number | null; result_r: number | null; note: string;
}
export interface SessionResult {
  available: boolean; note: string; segments: Segment[]; candle_segments: (SegmentKey | null)[]; ranges: DayRange[];
  setups: SweepSetup[]; current: Segment | null;
}

// ---- Order flow ----
export interface CandleFlow {
  index: number; elements: string[]; read: string; defense: "buyers" | "sellers" | null; commitment: "genuine" | "thin" | null;
  aggressive: Direction | null; volume_ratio: number; levels: string[]; checklist: string[];
}
export interface Absorption {
  start_index: number; end_index: number; high: number; low: number; level: string;
  status: "forming" | "broke_up" | "broke_down" | "expired"; breakout_index: number | null; aggressive_breakout: boolean; note: string;
}
export interface Reaction {
  level: string; level_kind: string; side: "support" | "resistance"; touch_index: number; approach: "defense" | "unchallenged" | "mixed";
  outcome: "held" | "broke" | "pending"; outcome_index: number | null; defender_exited: boolean; expected_hold: boolean; conflict: boolean; note: string;
}
export interface OrderFlowResult { candles: CandleFlow[]; absorptions: Absorption[]; reactions: Reaction[] }

// ---- Supply and demand zones ----
export interface ZoneSetup {
  visit: number; touch_index: number; entry_index: number; entry_ts: string; confirmation: string; entry: number; stop: number;
  target: number | null; target_source: string | null; rr: number | null; meets_rr: boolean;
  outcome: "target" | "stopped" | "open"; outcome_index: number | null; result_r: number | null;
}
export interface SdZone {
  id: number; kind: "supply" | "demand"; direction: Direction; top: number; bottom: number; base_start: number; base_end: number;
  departure_end: number; known_index: number; ts: string; base_candles: number; move_ratio: number; checks: QualityCheck[];
  score: number; quality: "high" | "medium" | "low"; visits: number[]; strong_reactions: number;
  status: "fresh" | "tested" | "weakened" | "invalidated"; invalidated_index: number | null;
  pd_location: PdLocation | null; pd_weight: "high" | "medium" | "low" | null;
  ob_id: number | null; ob_top: number | null; ob_bottom: number | null; setups: ZoneSetup[]; note: string;
}

// ---- Confluence ----
export interface ConfluenceFactor { key: "structure" | "level" | "liquidity" | "time" | "reaction"; status: "met" | "not_met" | "n/a"; detail: string }
export interface ConfluenceSetup {
  zone_kind: "supply" | "demand" | "OB" | "FVG"; zone_id: number; direction: Direction; top: number; bottom: number;
  touch_index: number; entry_index: number; entry_ts: string; confirmation: string; factors: ConfluenceFactor[];
  met: number; applicable: number; checklist: QualityCheck[]; reducers: string[]; grade: "A" | "B" | "C" | "D";
  verdict: "meaningful confluence" | "cut size or pass"; entry: number; stop: number; target: number | null;
  target_source: string | null; rr: number | null; meets_rr: boolean; outcome: "target" | "stopped" | "open";
  outcome_index: number | null; result_r: number | null; note: string;
  location: PdLocation | null; range_low: number | null; range_high: number | null; equilibrium: number | null;
  position_pct: number | null; pd_checklist: QualityCheck[];
  inducement_level: number | null; inducement_swept: boolean | null;
  break_verdict: string | null; break_level: number | null;
  amd_note: string | null;
  ote_note: string | null;
}
export interface WorkflowStep { step: number; title: string; status: "ok" | "wait" | "warn" | "n/a"; detail: string }
export interface ConfluenceResult { setups: ConfluenceSetup[]; workflow: WorkflowStep[] }

// ---- Risk management ----
export interface LossStatus { day_r: number; week_r: number; daily_limit_r: number; weekly_limit_r: number; blocked: boolean; reason: string; trades_today: number; trades_this_week: number }
export interface GateRisk { params: Record<string, number>; status: LossStatus }
// ---- Trade management ----
export interface JournalEntry {
  plan_id: string; symbol: string; style: string; status: "open" | "closed"; opened_at: string; closed_at: string | null; result_r: number | null;
  exit_reason: string | null; warnings: string[]; gate_breaches: string[]; emotions: Emotions; flags: Flag[]; tilt_signs: string[];
  stages_passed: number | null; rules_version: string | null; adopted: boolean; kite_avg_price: number | null;
}
export interface Journal { entries: JournalEntry[]; emotions: string[] }

// ---- Psychology ----
export interface GuardStatus { blocked: boolean; reason: string; losses_in_a_row_today: number; big_win_today_r: number | null; max_risk_pct_now: number | null; new_trades_today: number; open_trades: number; open_risk_r: number }
export interface Emotions { before: string | null; during: string | null; after: string | null; note: string }
export interface Flag { side: "fear" | "greed"; code: string; title: string; detail: string }
// ---- Tilt ----
export interface TiltStatus { tilt_signs_today: string[]; tilt_score: number; blocked: boolean; reason: string; cooldown_until: string | null; journal_needed: string | null; losses_in_a_row: number; recovery_day: boolean; risk_factor: number; risk_reasons: string[]; rules_fired: string[] }
export interface TriggerRule { trigger: string; action: "break" | "stop_day" | "half_risk"; minutes: number }
export interface TiltInfo { status: TiltStatus; signs: Record<string, string>; manual_signs: string[]; triggers: string[]; rules: TriggerRule[] }
// Liquidity sweep vs real breakout
export interface BreakSign { key: "close" | "follow_through" | "displacement" | "context" | "timing"; lean: "rejection" | "acceptance" | "neutral" | "pending"; detail: string }
export interface BreakSetup {
  kind: "sweep_reversal" | "retest"; direction: Direction; state: "waiting_choch" | "waiting_fvg" | "waiting_retest" | "entry" | "missed";
  entry_index: number | null; entry: number | null; stop: number | null; target: number | null; target_source: string | null;
  rr: number | null; meets_rr: boolean; outcome: "open" | "target" | "stopped"; outcome_index: number | null; result_r: number | null;
  cash_note: string | null; note: string;
}
export interface Break {
  id: number; pool_id: number; pool_kind: string; side: "up" | "down"; level: number; index: number; ts: string; extreme: number;
  signs: BreakSign[]; rejection: number; acceptance: number; verdict: "sweep" | "breakout" | "mixed" | "developing"; plan: string;
  known_index: number; setup: BreakSetup | null; mistakes: string[];
}
export interface BreakResult { breaks: Break[] }
// Power of 3 (AMD)
export interface AmdCandleRead { open: number; high: number; low: number; close: number; direction: string; wick: number; wick_pct: number; body_pct: number; clean: boolean; path: string; note: string }
export interface AmdPeriod {
  key: string; start_index: number; end_index: number; complete: boolean; open: number; bias: "bullish" | "bearish" | "none"; bias_reasons: string[];
  accum_high: number; accum_low: number; accum_end: number; accum_tight: boolean; accum_ratio: number;
  manipulation_index: number | null; manipulation_extreme: number | null; beyond_open: boolean | null; back_inside_index: number | null;
  choch_index: number | null; fvg: number[] | null; state: string; entry_index: number | null; entry: number | null; stop: number | null;
  target: number | null; target_source: string | null; rr: number | null; meets_rr: boolean; below_open: boolean | null;
  outcome: "open" | "target" | "stopped"; outcome_index: number | null; result_r: number | null; candle: AmdCandleRead | null; cash_note: string | null; note: string;
}
export interface AmdResult { parent: string | null; periods: AmdPeriod[]; current: AmdPeriod | null }
// Ranked liquidity: external (where price goes) vs internal (stepping stones on the way)
export interface RankedLevel { price: number; side: "buy_side" | "sell_side"; scope: "external" | "internal"; tag: string; why: string; score: number; age: number; r: number | null; tests?: number; path?: "thin" | "heavy" | "normal" | null }
// The 7-stage entry model
export interface StageResult { stage: string; title: string; status: "pass" | "fail" | "skipped"; detail: string }
export interface StageSetup {
  id: number; sweep_index: number; direction: Direction; stages: StageResult[]; passed: number; first_failed: string | null; blocker: string | null;
  levels: { name: string; price: number }[]; ote_id: number | null; entry_index: number | null; entry: number | null; limit_entry: number | null;
  zone: [number, number] | null; ote_state: string | null; plan_ready: boolean; stop: number | null; t1: number | null;
  final: number | null; r_t1: number | null; r_final: number | null; outcome: string | null; result_r: number | null; cash_note: string | null; note: string;
  final_tag?: string | null; final_why?: string | null; final_scope?: "external" | "internal" | null; steps?: RankedLevel[];
  swept_tag?: string | null; swept_scope?: "external" | "internal" | null;
}
export interface RolloutStats { setups: number; target: number; wins: number; losses: number; scratches: number; win_rate: number | null; expectancy_r: number | null; total_r: number; max_drawdown_r: number; ready: boolean; note: string }
export interface StageModelResult { setups: StageSetup[]; current: StageSetup | null; stage_counts: Record<string, number>; rollout: RolloutStats; rules_version: string }
export interface ModelStatus { frozen_version: string | null; trades_on_version: number; freeze_trades: number; live_expectancy_r: number | null; backtest_expectancy_r: number; risk_pct_now: number; full_risk: boolean; note: string }
// Optimal Trade Entry
export interface OteFactor { key: "fvg" | "order_block" | "period_open" | "session"; met: boolean | null; detail: string }
export interface OteSetup {
  id: number; direction: Direction; sweep_index: number; origin_index: number; origin: number; break_index: number; break_kind: string;
  end_index: number; extreme: number; known_index: number; leg_ranges: number; levels: Record<"50" | "62" | "70.5" | "79", number>; zone: [number, number];
  bias: "aligned" | "against" | "unclear"; htf_trend: string | null; factors: OteFactor[]; factor_count: number; quality: "high" | "thin";
  deepest_pct: number | null; state: "forming" | "waiting" | "entry" | "missed" | "shallow" | "invalidated" | "against_bias"; entry_mode: "limit" | "confirm";
  limit_entry: number; zone_index: number | null; entry_index: number | null; entry: number | null; stop: number; t1: number; final: number | null; final_source: string | null;
  final_tag?: string | null; final_scope?: "external" | "internal" | null; steps?: RankedLevel[];
  r_t1: number | null; r_final: number | null; meets_rr: boolean; outcome: "open" | "t1_then_be" | "final" | "stopped" | "t1_open"; outcome_index: number | null;
  result_r: number | null; cash_note: string | null; note: string;
}
export interface OteResult { setups: OteSetup[]; current: OteSetup | null }
// ---- Kite account (read-only) ----
export interface AccountStatus { broker: string; connected: boolean; message: string; user: string | null; login_url: string | null }
export interface BrokerOrder {
  order_id: string; symbol: string; exchange: string; side: Side; order_type: string; product: string; quantity: number; filled_quantity: number;
  price: number | null; trigger_price: number | null; average_price: number | null; status: string; status_message: string | null; placed_at: string | null;
}
export interface Fill { trade_id: string; order_id: string; symbol: string; exchange: string; side: Side; quantity: number; price: number; product: string; filled_at: string | null }
export interface BrokerPosition { symbol: string; exchange: string; product: string; quantity: number; average_price: number; last_price: number; pnl: number }
export interface Holding { symbol: string; exchange: string; quantity: number; average_price: number; last_price: number; pnl: number }
export interface AccountFunds { cash: number; used: number; net: number }
export interface KiteSnapshot { status: AccountStatus; orders: BrokerOrder[]; trades: Fill[]; positions: BrokerPosition[]; holdings: Holding[]; funds: AccountFunds | null;
  account_value: number | null } // cash + shares; calls are sized from it, null = not read

// ---- Calls and check-ins ----
export type CallAction = "hold" | "book_partial" | "move_stop" | "exit" | "no_plan";
export interface PositionCall {
  symbol: string; quantity: number; entry_quantity: number; avg_price: number; ltp: number; open_r: number | null; plan_id: string | null;
  entry: number | null; stop: number | null; initial_stop: number | null; t1: number | null; target: number | null; t1_hit: boolean;
  action: CallAction; headline: string; detail: string; book_quantity: number | null; exit_reason: string | null; as_of: string | null;
  adopted: boolean; kite_avg_price: number | null;
  rule: "breakout" | "multibagger" | "old" | null; // bought on the live rules, held for the long run, or managed by the plan it had before them
  average: number | null; // the average it is sold under: 50 days for a breakout, 40 weeks for a multibagger
}

// ---- The Multibagger list (backend app/growth) ----
export interface GrowthCheck { key: string; ok?: boolean | null; text: string } // ok missing or null: not known
export interface Filing { id: string; at: string; level: "serious" | "good" | "minor"; kind: string; title: string; text?: string; link?: string | null; reviewed?: boolean }
export interface GrowthRow {
  symbol: string; name: string | null; stage: "found" | "watching" | "dropped"; note: string | null; by: "you" | "screen";
  hand: string[]; checked: boolean; // hand checks that are ticked; all of them are
  figures: { checks: GrowthCheck[]; passed: boolean; read: string; quarter?: string; stalled?: boolean } | null;
  price: { day: string; close: number; change: number; beat: number; ready: boolean; checks: GrowthCheck[] } | null;
  news: Filing[]; review: number; // filings waiting to be read
  full_pct: number; // largest position, % of the account; half of it first
}
export interface Multibagger {
  rows: GrowthRow[]; others: Record<string, Filing[]>; // filings of held stocks outside the list
  hand_checks: { key: string; text: string; where: string }[]; sell: string[];
  screen: { season?: string | null; finished?: string | null; total?: number | null; found?: number | null; unread?: number | null; note?: string | null; left: number; next: string };
  news_checked: string | null; news_problem: boolean;
}

// ---- The live rules (backend app/calls/breakout.py) ----
export interface MarketCheck { date: string | null; nifty: number | null; average: number | null; rising: boolean | null }
export type BuyState = "buy" | "login" | "spare" | "held" | "blocked" | "skip" | "no_money" | "over";
export interface BuyOrder {
  symbol: string; rank: number; state: BuyState; why: string; session: string; close: number; price: number; stop: number; highest: number;
  shares: number | null; amount: number | null; risk: number | null; risk_pct: number | null; risk_money: number | null; cut: string;
}
export interface Buys { as_of: string | null; market: MarketCheck | null; note: string; orders: BuyOrder[] }
export interface RuleGroup { title: string; rules: string[] }
export interface Strategy {
  rule: string; base: RuleGroup; on_top: RuleGroup[];
  evidence: { trades: number; return_pct: number; first_year_pct: number; second_year_pct: number; fall_pct: number | null;
    random_low: number | null; random_middle: number | null; random_high: number | null; tried: number } | null;
}
export type Phase = "before" | "during" | "after";
export interface CheckIn { id: string; plan_id: string | null; symbol: string; phase: Phase; side: Side; quantity: number; price: number; ts: string | null; message: string }
export interface SyncResult {
  connected: boolean; message: string; new_fills: number; check_ins: CheckIn[]; booked: CheckIn[]; adopted: string[]; closed_outside: string[];
}

// ---- Report ----
export interface ReportMetrics {
  source: "kite" | "app";
  portfolio_value: number | null;
  unrealised_pnl: number | null;
  realised_pnl: number | null;
  cagr_pct: number | null;
  alpha_pct: number | null;
  portfolio_return_pct: number | null;
  nifty_return_pct: number | null;
  max_drawdown_pct: number | null;
  days: number;
}
export interface CurvePoint { date: string; portfolio: number; nifty: number | null }
export interface SectorSlice { sector: string; value: number; pct: number; symbols: string[] }
export interface CallOutcome { symbol: string; as_of: string; entry: number | null; stop: number | null; target: number | null; outcome: "hit" | "miss" | "open"; closed_on: string | null }
export interface Scorecard { total: number; hits: number; misses: number; open: number; hit_rate_pct: number | null; miss_rate_pct: number | null; calls: CallOutcome[] }
export interface TradeAudit {
  trades: number; target: number; wins: number; losses: number; win_rate_pct: number | null; avg_win_r: number | null; avg_loss_r: number | null;
  expectancy_r: number | null; breakeven_win_rate_pct: number | null; early_exits: number; moved_stops: number;
}
export interface Runway {
  risk_pct: number; losses_left_today: number; losses_left_week: number; daily_limit_r: number; weekly_limit_r: number; pause_after_losses: number; streak_shown: number;
  streak_fall_pct: number; plan_streak: number | null; plan_streak_fall_pct: number | null;
}
export interface Recovery { current_drawdown_pct: number | null; recovery_needed_pct: number | null; max_drawdown_pct: number | null; max_recovery_pct: number | null }
export interface Edge { audit: TradeAudit; runway: Runway | null; recovery: Recovery; r_curve: { date: string; r: number }[]; drawdown: { date: string; dd: number }[] }
export interface Report { metrics: ReportMetrics; curve: CurvePoint[]; sectors: SectorSlice[]; scorecard: Scorecard; edge?: Edge; notes: string[] }

// ---- Strategy test (backend app/backtest/report.py) ----
export interface TestCharges { brokerage: number; stt: number; exchange: number; sebi: number; gst: number; stamp: number; dp: number }
export type ExitReason = "stop" | "breakeven" | "trail" | "target" | "choch" | "average" | "rank" | "cash" | "weak" | "open";
export interface TestTrade {
  symbol: string; opened: string; closed: string | null; entry: number; exit: number | null; shares: number; invested: number;
  gross: number; charges: number; net: number; result_r: number; days_held: number; reason: ExitReason;
}
export interface TestRuleRow {
  key: string; label: string; about: string; trades: number; win_rate_pct: number | null; net_profit: number; return_pct: number;
  first_half_pct: number; second_half_pct: number; max_drawdown_pct: number | null; expectancy_r: number | null; rallies_bought: number;
  late_pct: number | null; rallies_traded: number; avg_win: number | null; avg_loss: number | null; open_profit: number; calls: number; no_money: number; needed_win_pct: number | null; full_risk_pct: number | null; first_half_trades: number;
}
export interface TestSign { label: string; rallies_pct: number; all_pct: number; up_pct: number | null; first_half_pct: number | null; second_half_pct: number | null }
export interface TestTradeSign { label: string; winners_pct: number; losers_pct: number }
export interface TestDip { dip: number; cases: number; fallen_pct: number; turned_pct: number | null; first_half_pct: number | null; second_half_pct: number | null; share_pct: number | null }
export interface TestSpread { low: number; middle: number; high: number; won_pct: number }
export interface TestLuck { key: string; label: string; return_pct: number; order: TestSpread; missed: TestSpread }
export interface TestBottom {
  key: string; cases: number; above_pct: number; held_pct: number | null; needs_pct: number; first_half_pct: number | null; second_half_pct: number | null;
  timed_pct: number | null; timed_cases: number; late_pct: number | null; left_pct: number | null;
}
export interface TestLoss { key: string; label: string; losers: number; was_up_pct: number; rose_later_pct: number; fell_pct: number; stop_pct: number; lost_pct: number }
export interface TestMoney {
  key: string; label: string; returns: number[]; base_profit: number; base_year_pct: number; base_drawdown_pct: number | null;
  times: number; in_pct: number; extra_profit: number; extra_year_pct: number | null; drawdown_pct: number | null;
}
export interface TestFall { pct: number; start: string; end: string; nifty_pct: number | null }
export interface TestDipKind {
  label: string; market_up: boolean; cases: number; back_pct: number | null; fell_pct: number | null; higher_pct: number | null; after_pct: number | null;
  low_pct: number | null; first_half_pct: number | null; second_half_pct: number | null;
}
export interface TestExit {
  key: string; buy: string; sell: string; trades: number; return_pct: number; first_half_pct: number; second_half_pct: number; fall: TestFall | null;
  cost: number; sold: number; back_pct: number | null; fell_pct: number | null; stayed: number;
}
export interface TestHold {
  key: string; label: string; buys: number; average_pct: number; middle_pct: number; won_pct: number; first_half_pct: number | null; second_half_pct: number | null;
  worst_pct: number; days: number; open: number;
}
export interface TestLab {
  amount: number; rallies: number; up_pct: number | null; signs: TestSign[]; groups: TestSign[]; started: { label: string; count: number }[];
  tried: number; passed: number; combos: TestRuleRow[]; ideas: TestRuleRow[]; dips: TestDip[]; average_dips: number | null; today: TestRuleRow | null; widest: TestRuleRow | null; picked: TestRuleRow | null; luck: TestLuck[];
  bottoms: TestBottom[]; losses: TestLoss[]; money: TestMoney[]; amounts: number[]; extra: number; checks: TestRuleRow[]; early: TestRuleRow[];
  prints: TestSign[]; print_groups: TestSign[]; prints_up_pct: number | null;
  stay_dips: TestDipKind[]; stay_exits: TestExit[]; stay_holds: TestHold[]; early_better_pct: number | null; early_breaks: number; swap_pct: number;
}
export interface TestRally { symbol: string; low_day: string; high_day: string; rise_pct: number; running: boolean; bought: string | null; late_pct: number | null; why: string }
export interface TestRallies { rise_pct: number; fall_pct: number; total: number; bought: number; late_pct: number | null; missed: { label: string; count: number }[]; rows: TestRally[] }
export interface TestResult {
  status: "ok" | "preparing"; message: string; updating: string; stocks_ready: number; stocks_total: number;
  as_of: string | null; start: string | null; end: string | null; days: number; universe: string; stocks: number; amount: number; risk_pct: number;
  warnings: string[]; end_value: number; net_profit: number; return_pct: number; cagr_pct: number | null;
  max_drawdown_pct: number | null; max_drawdown_rs: number; fall: TestFall | null; nifty_return_pct: number | null; gross_profit: number;
  charges: TestCharges; charges_total: number; trades: number; open_trades: number; wins: number; losses: number; win_rate_pct: number | null;
  avg_win: number | null; avg_loss: number | null; avg_win_r: number | null; avg_loss_r: number | null; best: number | null; worst: number | null;
  profit_factor: number | null; expectancy_r: number | null; losing_streak: number; avg_days_held: number | null; exposure_pct: number;
  calls: number; unfilled: number; no_money: number; blocked: number; dips: number; stopped_at: { label: string; count: number }[];
  curve: { date: string; value: number; drawdown: number; nifty: number | null }[]; months: { month: string; pnl: number; pct: number }[]; rows: TestTrade[];
  rules: string; rules_label: string; compare: TestRuleRow[]; rallies: TestRallies | null; common: TestTradeSign[]; lab: TestLab | null;
}
