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
export interface Position { symbol: string; quantity: number; avg_price: number; ltp: number; pnl: number }
export interface Funds { cash: number; positions_value: number; equity: number; realised_pnl: number }
export interface Health { status: string; data_provider: string; broker: string; live_trading: boolean; currency: string }
