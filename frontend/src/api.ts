import type { StageBacktest, ModelStatus, ExecCheckResult, ExecExample, ExecParams, ExecPeriod, TiltInfo, TriggerRule, DoublingResult, ComparisonRow, PsychologyResult, TraderRun, AmendResult, ExampleResult, LocationExamples, Journal, PartialCase, StylesResult, TradePlan, AccountResult, GateRisk, ParamSpec, PlanResult, ToolsResult, MtfResult, AnalysisParamSpecs, AnalysisResult, BacktestResult, Candle, Funds, Health, Order, Position, Quote, Side, StrategyInfo } from "./types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
  health: () => req<Health>("/health"),
  watchlist: () => req<Quote[]>("/watchlist"),
  history: (symbol: string, interval = "1d", bars = 250) =>
    req<Candle[]>(`/history/${symbol}?interval=${interval}&bars=${bars}`),
  strategies: () => req<StrategyInfo[]>("/strategies"),
  backtest: (body: {
    symbol: string; strategy: string; params: Record<string, number>; interval: string; bars: number;
    starting_cash: number; position_fraction: number; cost_bps: number;
  }) => req<BacktestResult>("/backtest", { method: "POST", body: JSON.stringify(body) }),
  orders: () => req<Order[]>("/broker/orders"),
  placeOrder: (o: { symbol: string; side: Side; quantity: number; order_type: "MARKET" | "LIMIT"; limit_price?: number; plan_id?: string; exit_reason?: string }) =>
    req<Order>("/broker/orders", { method: "POST", body: JSON.stringify(o) }),
  cancelOrder: (id: string) => req<Order>(`/broker/orders/${id}`, { method: "DELETE" }),
  positions: () => req<Position[]>("/broker/positions"),
  funds: () => req<Funds>("/broker/funds"),
  analysisParams: () => req<AnalysisParamSpecs>("/analysis/params"),
  analysis: (body: { symbol: string; interval: string; bars: number; candle: Record<string, number>; structure: Record<string, number>; choch: Record<string, number>; bos: Record<string, number>; liquidity: Record<string, number>; order_blocks: Record<string, number>; fvg: Record<string, number>; volume: Record<string, number>; sessions: Record<string, number>; order_flow: Record<string, number>; supply_demand: Record<string, number>; confluence: Record<string, number>; premium_discount: Record<string, number>; inducement: Record<string, number>; breakers: Record<string, number>; breaks: Record<string, number>; amd: Record<string, number>; ote: Record<string, number>; seven_stage: Record<string, number>; htf: string }) =>
    req<AnalysisResult>("/analysis", { method: "POST", body: JSON.stringify(body) }),
  stageBacktest: (body: Record<string, unknown>) => req<StageBacktest>("/analysis/seven-stage/backtest", { method: "POST", body: JSON.stringify(body) }),
  modelStatus: () => req<ModelStatus>("/broker/model-status"),
  mtf: (body: Record<string, unknown>) => req<MtfResult>("/mtf", { method: "POST", body: JSON.stringify(body) }),
  riskParams: () => req<ParamSpec[]>("/risk/params"),
  riskPlan: (body: Record<string, unknown>) => req<PlanResult>("/risk/plan", { method: "POST", body: JSON.stringify(body) }),
  riskTools: (body: Record<string, number>) => req<ToolsResult>("/risk/tools", { method: "POST", body: JSON.stringify(body) }),
  riskAccount: (body: Record<string, unknown>) => req<AccountResult>("/risk/account", { method: "POST", body: JSON.stringify(body) }),
  gateRisk: () => req<GateRisk>("/broker/risk"),
  setGateRisk: (p: Record<string, number>) => req<GateRisk>("/broker/risk", { method: "PUT", body: JSON.stringify(p) }),
  moveStop: (symbol: string, stop: number) => req<Position>(`/broker/positions/${symbol}/stop`, { method: "PUT", body: JSON.stringify({ stop }) }),
  plans: () => req<TradePlan[]>("/broker/plans"),
  createPlan: (p: Record<string, unknown>) => req<TradePlan>("/broker/plans", { method: "POST", body: JSON.stringify(p) }),
  amendPlan: (id: string, a: Record<string, unknown>) => req<AmendResult>(`/broker/plans/${id}`, { method: "PUT", body: JSON.stringify(a) }),
  journal: () => req<Journal>("/broker/journal"),
  partials: (b: Record<string, number>) => req<PartialCase[]>("/risk/partials", { method: "POST", body: JSON.stringify(b) }),
  example: (c: "A" | "B") => req<ExampleResult>(`/risk/example/${c}`),
  location: () => req<LocationExamples>("/risk/location"),
  execCheck: (b: { symbol: string; side: Side; quantity: number; entry?: number; stop?: number; depth: "none" | "simulated"; thin?: boolean }) =>
    req<ExecCheckResult>("/execution/check", { method: "POST", body: JSON.stringify(b) }),
  execSettings: () => req<ExecParams>("/execution/settings"),
  setExecSettings: (params: ExecParams, depth: "none" | "simulated") =>
    req<ExecParams>("/execution/settings", { method: "PUT", body: JSON.stringify({ params, depth }) }),
  execStatus: () => req<{ period: ExecPeriod; gate_depth: string; thin_market_rule: number; spread_rule: number }>("/execution/status"),
  execExample: () => req<ExecExample>("/execution/example"),
  styles: (b: Record<string, unknown>) => req<StylesResult>("/risk/styles", { method: "POST", body: JSON.stringify(b) }),
  psychology: () => req<PsychologyResult>("/broker/psychology", { method: "POST", body: "{}" }),
  setEmotions: (id: string, e: Record<string, string>) => req<unknown>(`/broker/plans/${id}/emotions`, { method: "PUT", body: JSON.stringify(e) }),
  cancelPlan: (id: string) => req<TradePlan>(`/broker/plans/${id}`, { method: "DELETE" }),
  threeTraders: () => req<{ candles: Candle[]; traders: TraderRun[] }>("/risk/three-traders"),
  tilt: () => req<TiltInfo>("/broker/tilt"),
  setTriggerRules: (r: TriggerRule[]) => req<TriggerRule[]>("/broker/trigger-rules", { method: "PUT", body: JSON.stringify(r) }),
  markTilt: (id: string, m: Record<string, unknown>) => req<unknown>(`/broker/plans/${id}/tilt`, { method: "PUT", body: JSON.stringify(m) }),
  doubling: (b: Record<string, number>) => req<DoublingResult>("/risk/doubling", { method: "POST", body: JSON.stringify(b) }),
  revenge: () => req<ComparisonRow[]>("/risk/revenge-vs-planned"),
  reset: () => req<{ status: string }>("/broker/reset", { method: "POST" }),
};
