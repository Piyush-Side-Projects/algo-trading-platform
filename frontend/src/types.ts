export type Side = "BUY" | "SELL";
export interface Quote { symbol: string; ltp: number; change: number; change_pct: number; ts: string }
export interface Candle { ts: string; open: number; high: number; low: number; close: number; volume: number }
export interface ParamSpec { name: string; type: "int" | "float"; default: number; min?: number; max?: number; description: string }
export interface StrategyInfo { name: string; description: string; params: ParamSpec[] }
export interface Trade { entry_ts: string; entry_price: number; exit_ts?: string; exit_price?: number; quantity: number; pnl?: number }
export interface BacktestResult {
  symbol: string; strategy: string; params: Record<string, number>; starting_cash: number; final_equity: number;
  total_return_pct: number; max_drawdown_pct: number; win_rate_pct: number; trades: Trade[];
  equity_curve: { ts: string; equity: number; close: number }[];
}
export interface Order {
  id: string; symbol: string; side: Side; quantity: number; order_type: "MARKET" | "LIMIT"; limit_price?: number;
  status: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED"; created_at: string; filled_price?: number; message: string;
}
export interface Position { symbol: string; quantity: number; avg_price: number; ltp: number; pnl: number; stop: number | null; risk_amount: number | null; open_r: number | null }
export interface Funds { cash: number; positions_value: number; equity: number; realised_pnl: number }
export interface Health { status: string; data_provider: string; broker: string; live_trading: boolean; currency: string }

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
  // CHoCH only (video 9)
  strength: ChochStrength | null; strength_score: number | null; checks: QualityCheck[];
  confirmation: ChochConfirmation | null; opposing_swing_index: number | null; retest_index: number | null;
  confirmed_index: number | null; failed_index: number | null; counted_index: number | null;
  // BOS only (video 10)
  retest_status: BosRetest | null;
  // higher-timeframe alignment (both kinds)
  htf_trend: Trend | null; htf_alignment: "aligned" | "against" | "htf_ranging" | null;
  volume: VolumeTag | null; // video 14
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
}
// Video 26: breaker and mitigation blocks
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
// Video 25: inducement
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
// Video 24: premium vs discount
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
export interface LocationRow { trader: string; half: PdHalf; entry: number; stop: number; target: number; risk: number; reward: number; r_multiple: number; position_pct: number; shares: number }
export interface LocationExamples {
  comparison: { low: number; high: number; equilibrium: number; rows: LocationRow[]; note: string; market: string; original: VideoOriginal; steps: string[] };
  example: { low: number; high: number; equilibrium: number; order_block: [number, number]; entry: number; stop: number; target: number;
    r_multiple: number; shares: number; capped_shares: number; risk: number; reward: number; position_pct: number; steps: { step: string; detail: string }[]; bearish: string; market: string; original: VideoOriginal };
  inducement: { inducement: number; rows: { trader: string; zone: string; entry: number; stop: number; target: number; shares: number; result_r: number; result_rupees: number; position: number }[]; note: string; market: string; original: VideoOriginal; steps: string[] };
  breaker: { market: string; original: { market: string; summary: string[] }; steps: string[]; sequence: { step: string; price: number }[]; range: [number, number]; equilibrium: number; zone: [number, number];
    rows: { case: string; entry: number; stop: number; target: number; r_multiple: number; risk_pct: number; shares: number; capped_shares: number; result_r: number }[]; note: string };
  breaks: BreakExamples;
  amd: AmdExample;
  ote: OteExample;
  seven_stage: StageExample;
}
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
export interface AnalysisParamSpecs { candle: ParamSpec[]; structure: ParamSpec[]; choch: ParamSpec[]; bos: ParamSpec[]; liquidity: ParamSpec[]; order_blocks: ParamSpec[]; fvg: ParamSpec[]; volume: ParamSpec[]; sessions: ParamSpec[]; mtf: ParamSpec[]; order_flow: ParamSpec[]; supply_demand: ParamSpec[]; confluence: ParamSpec[]; premium_discount: ParamSpec[]; inducement: ParamSpec[]; breakers: ParamSpec[]; breaks: ParamSpec[]; amd: ParamSpec[]; ote: ParamSpec[]; seven_stage: ParamSpec[] }

// ---- Volume (video 14): confirms or questions structure, never a standalone signal ----
export type VolumeLevel = "high" | "average" | "low";
export interface VolumeTag { index: number; ratio: number; level: VolumeLevel; verdict: "confirms" | "questions" | "neutral"; note: string }
export interface CandleVolume {
  index: number; ratio: number; level: VolumeLevel; price: "up" | "down" | "flat";
  combo: "up_up" | "up_down" | "down_up" | "down_down" | null;
  signal: "continuation" | "exhaustion_warning" | "healthy_pullback" | "counter_trend_conviction" | null;
  alignment: "aligned" | "diverging" | null; note: string;
}
export interface ProfileRow { low: number; high: number; volume: number; node: "hvn" | "lvn" | "normal" }
export interface VolumeProfile { start_index: number; end_index: number; rows: ProfileRow[]; poc: number | null }
export interface KeyCandle { index: number; ts: string; kind: "BOS" | "CHoCH" | "sweep" | "FVG"; direction: Direction; tag: VolumeTag }
export interface VolumeSummary {
  trend: Trend; key: KeyCandle | null; steps: string[]; overall: "aligned" | "diverging" | "mixed" | "neutral" | "no_key_candle"; recent_warnings: number;
}
export interface VolumeResult { candles: CandleVolume[]; profile: VolumeProfile; key_candles: KeyCandle[]; summary: VolumeSummary }

// ---- NSE sessions (video 15) ----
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

// ---- Multi-timeframe (video 16) ----
export interface TierRatio { upper: string; lower: string; ratio: number; ok: boolean; note: string }
export interface KeyLevel { tier: "higher" | "medium"; kind: string; direction: Direction | null; top: number; bottom: number; ts: string; label: string }
export interface MtfZone { id: number; tier: "medium" | "higher"; kind: "OB" | "FVG"; direction: Direction; top: number; bottom: number; ts: string; known_ts: string; invalidated_ts: string | null }
export interface MtfSetup {
  zone_id: number; direction: Direction; touch_index: number; entry_index: number; entry_ts: string;
  confirmation: string; entry: number; stop: number; target: number | null; target_source: string | null; rr: number | null;
  higher_target: number | null; higher_rr: number | null; meets_rr: boolean; higher_bias: Trend | null; medium_trend: Trend | null;
  score: number; alignment: "aligned" | "partial" | "against"; status: "taken" | "skipped";
  outcome: "target" | "stopped" | "open"; outcome_index: number | null; result_r: number | null; note: string;
}
export interface MtfResult {
  preset: string; tiers: string[]; four_hour_note: string; ratios: TierRatio[];
  higher: AnalysisResult; medium: AnalysisResult; lower: AnalysisResult; key_levels: KeyLevel[]; zones: MtfZone[]; setups: MtfSetup[];
  current: { higher_bias: Trend | null; medium_trend: Trend | null; lower_trend: Trend; score: number; warning: string | null; in_zone: number[] };
}

// ---- Order flow (video 17) ----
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

// ---- Supply and demand zones (video 18) ----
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

// ---- Confluence (video 19) ----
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

// ---- Risk management (video 20) ----
export interface SizeResult {
  equity: number; risk_pct: number; risk_amount: number; stop_distance: number; exact_size: number; shares: number; shares_by_risk: number;
  capital_required: number; position_pct: number; actual_risk: number; actual_risk_r: number; capped_by: string | null; warnings: string[];
}
export interface StopCheck { name: string; passed: boolean; detail: string }
export interface StopResult { verdict: "ok" | "flag" | "reject"; structural_stop: number; checks: StopCheck[] }
export interface LossStatus { day_r: number; week_r: number; daily_limit_r: number; weekly_limit_r: number; blocked: boolean; reason: string; trades_today: number; trades_this_week: number }
export interface ChecklistItem { name: string; passed: boolean; detail: string }
export interface PlanResult { size: SizeResult; stop: StopResult; loss: LossStatus; checklist: ChecklistItem[]; ready: boolean; target_r: number | null; target_pnl: number | null }
export interface StreakRow { loss: number; equity: number; drawdown_pct: number; recovery_needed_pct: number }
export interface Expectancy { per_trade_r: number; trades: number; wins: number; losses: number; win_r_total: number; loss_r_total: number; net_r: number; approx_return_pct: number; compounded_return_pct: number; breakeven_win_rate: number }
export interface ToolsResult { streak: StreakRow[]; streak_compare: StreakRow[]; recovery: { drawdown_pct: number; recovery_needed_pct: number }[]; expectancy: Expectancy }
export interface GateRisk { params: Record<string, number>; status: LossStatus }
export interface AccountTrade {
  entry_index: number; entry_ts: string; direction: string; zone: string; grade: string; entry: number; stop: number; target: number | null;
  shares: number; capital: number; capped_by: string | null; one_r: number; outcome: string; result_r: number; pnl: number; equity_after: number; stop_moves: number;
}
export interface RStep { n: number; result_r: number; one_r: number; pnl: number; equity: number }
export interface AccountResult { management: string; trades: AccountTrade[]; curve: RStep[]; net_r: number; win_rate: number | null; max_drawdown_pct: number; longest_losing_streak: number; open_trades: number }

// ---- Trade management (video 21) ----
export interface TargetLeg { price: number; close_pct: number; label?: string }
export interface ManagementRules {
  timeframe: string; stop_mode: "leave" | "breakeven_after_bos" | "trail_structure"; breakeven_level: number | null; trail_buffer_pct: number;
  exit_zone_close: number | null; exit_on_opposing_choch: boolean; news_dates: string[]; time_stop_candles: number; time_stop_progress_r: number;
}
export interface TradePlan { id: string; symbol: string; direction: string; entry: number; stop: number; targets: TargetLeg[]; rules: ManagementRules; note: string; status: string; locked: boolean; created_at: string | null; range_low?: number | null; range_high?: number | null; inducement_level?: number | null; zone_kind?: string | null; break_side?: "up" | "down" | null; break_verdict?: string | null; period_open?: number | null; manipulation_low?: number | null; ote_origin?: number | null; ote_extreme?: number | null; entry_method?: "limit" | "confirm" | null; entry_model?: string | null; stages_passed?: number | null; first_failed_stage?: string | null; rules_version?: string | null }
export interface AmendResult { accepted: boolean; errors: string[]; warnings: string[]; plan: TradePlan }
export interface PartialCase { case: string; full_r: number; partial_r: number }
export interface LifeEvent { index: number; ts: string; kind: string; price: number; shares: number; r: number; detail: string }
export interface Lifecycle { shares: number; events: LifeEvent[]; result_r: number; pnl: number; exit_reason: string; stop_moves: number }
export interface ExampleResult { plan: TradePlan; candles: Candle[]; lifecycle: Lifecycle }
export interface StyleStats { style: string; trades: number; win_rate: number | null; total_r: number; avg_r: number | null; max_drawdown_r: number; best_r: number | null; worst_r: number | null }
export interface StylesResult { stats: StyleStats[]; trades: { entry_ts: string; zone: string; direction: string; results: Record<string, number>; exits: Record<string, string> }[]; timeframe: string; note: string }
export interface JournalEntry { plan_id: string; symbol: string; style: string; status: string; opened_at: string; closed_at: string | null; result_r: number | null; exit_reason: string | null; warnings: string[]; emotions: Emotions; flags: Flag[]; tilt_signs: string[]; tag: string | null; suggested_tag: string; triggers: string[]; entry_model: string | null; stages_passed: number | null; first_failed_stage: string | null; rules_version: string | null }
export interface Journal { entries: JournalEntry[]; by_style: StyleStats[]; fingerprint: Fingerprint; emotions: string[]; note: string }

// ---- Psychology (video 22) ----
export interface GuardStatus { blocked: boolean; reason: string; losses_in_a_row_today: number; big_win_today_r: number | null; max_risk_pct_now: number | null; new_trades_today: number; open_trades: number; open_risk_r: number }
export interface Emotions { before: string | null; during: string | null; after: string | null; note: string }
export interface TradeRecord {
  plan_id: string; symbol: string; direction: string; planned_entry: number; planned_stop: number; planned_targets: number[]; status: string;
  fill_price: number | null; opened_at: string | null; risk_pct: number | null; result_r: number | null; closed_at: string | null; created_at: string; emotions: Emotions;
}
export interface Flag { side: "fear" | "greed"; code: string; title: string; detail: string }
export interface EmotionRow { phase: string; emotion: string; trades: number; win_rate: number | null; avg_r: number | null; fear_flags: number; greed_flags: number }
export interface Fingerprint { trades: number; logged: number; meaningful: boolean; rows: EmotionRow[]; insights: string[] }
export interface PsychologyResult { guard: GuardStatus; log: { record: TradeRecord; flags: Flag[] }[]; fear_count: number; greed_count: number; by_code: Record<string, number> }
export interface TraderRun { name: string; story: string; entry_index: number; entry: number; stop: number; target: number | null; risk_pct: number; shares: number; capital: number; result_own_r: number; result_r: number; pnl: number; exit_index: number; exit_price: number; lesson: string }

// ---- Tilt (video 23) ----
export interface TiltStatus { tilt_signs_today: string[]; tilt_score: number; blocked: boolean; reason: string; cooldown_until: string | null; journal_needed: string | null; losses_in_a_row: number; recovery_day: boolean; risk_factor: number; risk_reasons: string[]; rules_fired: string[] }
export interface TriggerRule { trigger: string; action: "break" | "stop_day" | "half_risk"; minutes: number }
export interface TiltInfo { status: TiltStatus; signs: Record<string, string>; manual_signs: string[]; triggers: string[]; rules: TriggerRule[] }
export interface DoublingResult { rows: { loss: number; risk_pct: number; loss_amount: number; total_loss: number; drawdown_pct: number; normal_total_loss: number }[]; total_loss: number; drawdown_pct: number; recovery_needed_pct: number; normal_drawdown_pct: number }
export interface ComparisonRow { approach: string; action: string; entry: number; stop: number; target: number | null; risk_pct: number; shares: number; capital: number; trade_r: number; day_r: number; day_rupees: number; note: string }

// Video 28: liquidity sweep vs real breakout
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
export interface BreakResult { breaks: Break[]; checklist: string[]; mistakes: string[] }
export interface BreakTrade { entry: number; stop: number; target: number; risk_per_share: number; rr: number; shares: number; position: number; risk_rupees: number; win_rupees: number }
export interface BreakExample {
  title: string;
  original: { market: string; direction: string; story: string[]; entry: number; stop: number; target: number; rr: number };
  nse: BreakTrade & { market: string; direction: string; why_changed: string; steps: string[] };
}
export interface BreakExamples { examples: BreakExample[]; one_r: number; takeaway: string; breakout_candle_entry: BreakTrade & { note: string } }
export interface VideoOriginal { market: string; summary: string[] }
// Video 27: execution (order book, slippage, order type, stop realism, stop clusters)
export interface BookLevel { price: number; qty: number }
export interface OrderBook { symbol: string; ts: string; last: number; bids: BookLevel[]; asks: BookLevel[]; source: string }
export interface BookFill {
  side: string; quantity: number; filled: number; unfilled: number; avg_price: number | null; levels: BookLevel[];
  reference: number; slippage: number | null; slippage_total: number | null; slippage_pct: number | null;
}
export interface ExecPeriod { key: string; label: string; thin: boolean; event_day: boolean; detail: string }
export interface StopRealism {
  entry: number; trigger: number; expected_fill: number; worst_fill: number; planned_risk: number;
  expected_risk_r: number; worst_risk_r: number; shares_planned: number | null; shares_slippage_aware: number | null; note: string;
}
export interface StopCluster { side: string; level: number; zone_low: number; zone_high: number; kind: string; touches: number; significance: string }
export interface ExecCheck { key: string; passed: boolean | null; detail: string }
export interface ExecAdvice {
  symbol: string; side: string; quantity: number; period: ExecPeriod; depth_source: string;
  best_bid: number | null; best_ask: number | null; spread: number | null; spread_pct: number | null;
  market_fill: BookFill | null; slippage_r: number | null; recommended: "LIMIT" | "MARKET"; limit_price: number | null;
  reasons: string[]; stop: StopRealism | null; cluster: StopCluster | null; clusters: StopCluster[]; checklist: ExecCheck[];
}
export interface ExecCheckResult { advice: ExecAdvice; book: OrderBook | null; gate_depth: string; one_r: number }
export interface ExecParams {
  max_spread_pct: number; open_avoid_minutes: number; close_avoid_minutes: number; event_dates: string[];
  thin_market_rule: number; spread_rule: number; stop_slippage_pct: number; gap_slippage_pct: number;
  size_for_slippage: number; cluster_band_pct: number;
}
export interface ExecExampleRow { trader: string; order: string; entry: number; stop: number; target: number; shares_for_1r: number; shares: number; position: number; risk_rupees: number; result_r: number; result_rupees: number; account_r: number; note: string }
export interface SlippageCase { market: string; note: string; levels: number[][]; qty: number; chart: number; fill: BookFill }
export interface ExecExample {
  market: string; original: { market: string; summary: string[] }; steps: string[];
  swing_low: number; demand: number[]; sweep_low: number; equal_highs: number; rows: ExecExampleRow[];
  slippage: { original: SlippageCase; nse: SlippageCase }; note: string;
}
// Video 29: Power of 3 (AMD)
export interface AmdCandleRead { open: number; high: number; low: number; close: number; direction: string; wick: number; wick_pct: number; body_pct: number; clean: boolean; path: string; note: string }
export interface AmdPeriod {
  key: string; start_index: number; end_index: number; complete: boolean; open: number; bias: "bullish" | "bearish" | "none"; bias_reasons: string[];
  accum_high: number; accum_low: number; accum_end: number; accum_tight: boolean; accum_ratio: number;
  manipulation_index: number | null; manipulation_extreme: number | null; beyond_open: boolean | null; back_inside_index: number | null;
  choch_index: number | null; fvg: number[] | null; state: string; entry_index: number | null; entry: number | null; stop: number | null;
  target: number | null; target_source: string | null; rr: number | null; meets_rr: boolean; below_open: boolean | null;
  outcome: "open" | "target" | "stopped"; outcome_index: number | null; result_r: number | null; candle: AmdCandleRead | null; cash_note: string | null; note: string;
}
export interface AmdResult { parent: string | null; periods: AmdPeriod[]; current: AmdPeriod | null; plan: string[]; mistakes: string[] }
// Video 31: the 7-stage entry model
export interface StageResult { stage: string; title: string; status: "pass" | "fail" | "skipped"; detail: string }
export interface StageSetup {
  id: number; sweep_index: number; direction: Direction; stages: StageResult[]; passed: number; first_failed: string | null; blocker: string | null;
  levels: { name: string; price: number }[]; ote_id: number | null; entry_index: number | null; entry: number | null; stop: number | null; t1: number | null;
  final: number | null; r_t1: number | null; r_final: number | null; outcome: string | null; result_r: number | null; cash_note: string | null; note: string;
}
export interface RolloutStats { setups: number; target: number; wins: number; losses: number; scratches: number; win_rate: number | null; expectancy_r: number | null; total_r: number; max_drawdown_r: number; ready: boolean; note: string }
export interface StageModelResult { setups: StageSetup[]; current: StageSetup | null; stage_counts: Record<string, number>; rollout: RolloutStats; rules_version: string; mistakes: string[]; rollout_plan: string[] }
export interface StageBacktest { interval: string; rules_version: string; symbols: string[]; stats: RolloutStats; trades: { symbol: string; ts: string; entry: number; stop: number; r_t1: number; r_final: number | null; outcome: string; result_r: number }[]; note: string }
export interface ModelStatus { frozen_version: string | null; trades_on_version: number; freeze_trades: number; live_expectancy_r: number | null; backtest_expectancy_r: number; risk_pct_now: number; full_risk: boolean; note: string }
export interface StageExample {
  original: { market: string; stages: [string, string][]; entry: number; stop: number; t1: number; final: number; r_t1: number; r_final: number };
  nse: { market: string; why_changed: string; stages: [string, string][]; entry: number; stop: number; t1: number; final: number; r_t1: number; r_final: number; both_r: number; shares: number; position: number; risk_rupees: number };
  skip: string[]; one_r: number;
}
// Video 30: Optimal Trade Entry
export interface OteFactor { key: "fvg" | "order_block" | "period_open" | "session"; met: boolean | null; detail: string }
export interface OteSetup {
  id: number; direction: Direction; sweep_index: number; origin_index: number; origin: number; break_index: number; break_kind: string;
  end_index: number; extreme: number; known_index: number; leg_ranges: number; levels: Record<"50" | "62" | "70.5" | "79", number>; zone: [number, number];
  bias: "aligned" | "against" | "unclear"; htf_trend: string | null; factors: OteFactor[]; factor_count: number; quality: "high" | "thin";
  deepest_pct: number | null; state: "forming" | "waiting" | "entry" | "missed" | "shallow" | "invalidated" | "against_bias"; entry_mode: "limit" | "confirm";
  limit_entry: number; zone_index: number | null; entry_index: number | null; entry: number | null; stop: number; t1: number; final: number | null; final_source: string | null;
  r_t1: number | null; r_final: number | null; meets_rr: boolean; outcome: "open" | "t1_then_be" | "final" | "stopped" | "t1_open"; outcome_index: number | null;
  result_r: number | null; cash_note: string | null; note: string;
}
export interface OteResult { setups: OteSetup[]; current: OteSetup | null; checklist: string[]; mistakes: string[] }
export interface OteExample {
  original: { market: string; story: string[]; entry: number; stop: number; t1: number; final: number; r_t1: number; r_final: number; levels: Record<string, number> };
  nse: { market: string; why_changed: string; steps: string[]; levels: Record<string, number>; entry: number; stop: number; t1: number; final: number; risk_per_share: number;
    r_t1: number; r_final: number; shares: number; position: number; risk_rupees: number; t1_rupees: number; final_rupees: number; both_r: number };
  stop_at_79: { stop: number; note: string }; one_r: number;
}
export interface AmdExample {
  original: { market: string; story: string[]; entry: number; stop: number; target: number; rr: number };
  nse: { market: string; why_changed: string; steps: string[]; entry: number; stop: number; target: number; rr: number; shares: number; position: number; risk_rupees: number; win_rupees: number };
  candle: { open: number; low: number; high: number; close: number; read: string }; one_r: number;
}
