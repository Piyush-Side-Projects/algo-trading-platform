import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import StructureChart, { volMark, CONFIRMATION_TEXT, FVG_STATUS_TEXT, OB_STATUS_TEXT, PATTERN_INFO, RETEST_TEXT, STRENGTH_TEXT, poolName, visibleSwings, type Layers } from "../components/StructureChart";
import { day, money } from "../format";
import type { ModelStatus, StageBacktest, ConfluenceSetup, SdZone, SweepSetup, VolumeTag, AnalysisParamSpecs, AnalysisResult, Fvg, OrderBlock, ParamSpec, Pattern, Quote, StructureEvent, StructureResult, SwingLevel, Trend } from "../types";

const INTERVALS = ["5m", "15m", "1h", "4h", "1d"]; // swing (1d / 4h) is the default use
const PATTERNS = Object.keys(PATTERN_INFO) as Pattern[];

export const DEFAULT_LAYERS: Layers = {
  externalSwings: true, externalEvents: true, internalSwings: false, internalEvents: false, realignments: false,
  patterns: Object.fromEntries(PATTERNS.map((p) => [p, p !== "bullish_engulfing" && p !== "bearish_engulfing"])) as Record<Pattern, boolean>,
  volume: true,
  minLevel: "minor",
  pullbacks: false,
  confirmation: true,
  activePools: true,
  takenPools: false,
  sweeps: true,
  roundNumbers: true,
  orderBlocks: true,
  obCandidates: false,
  usedOrderBlocks: false,
  fvgs: true,
  usedFvgs: false,
  weakFvgs: false,
  confluence: true,
  volumeProfile: true,
  volumeTags: true,
  // Video 15 session tools are optional (intraday only); Piyush trades swing, so they start off.
  sessions: false,
  openingRange: false,
  prevDay: false,
  sweepSetups: false,
  absorption: true,
  flowReactions: true,
  commitment: false,
  sdZones: true,
  usedSdZones: false,
  sdSetups: true,
  cfGrades: true,
  cfAll: false,
  premiumDiscount: true,
  pastRanges: false,
  inducement: true,
  breaks: true,
  breakers: true,
  amd: true,
  ote: true,
};
const CHECK_NAMES: Record<string, string> = {
  break_candle: "Break candle", volume: "Volume", trend_maturity: "Trend maturity", held_beyond: "Held beyond",
  clean_pullback: "Clean pullback",
  timeframe: "Timeframe", context: "Structural context", freshness: "Freshness",
  displacement: "Displacement", imbalance: "Imbalance (FVG)", location: "Location", structure: "Structure", reaction: "Reaction",
};
const ALIGN_TEXT = { aligned: "with HTF", against: "against HTF", htf_ranging: "HTF ranging" } as const;

// Video 8: more than 5 or 6 swing points on one screen of Daily data means simplify.
const MAX_DAILY_SWINGS_ON_SCREEN = 6;
const LEVELS: { v: SwingLevel; label: string }[] = [
  { v: "minor", label: "All" }, { v: "intermediate", label: "Intermediate+" }, { v: "major", label: "Major" },
];

export const defaults = (specs: ParamSpec[]) => Object.fromEntries(specs.map((s) => [s.name, s.default]));
const pretty = (name: string) => name.replace(/_/g, " ").replace(/\bpct\b/, "(share of range)");
const signed = (x: number) => `${x >= 0 ? "+" : ""}${money(x)}`;

export default function Analysis() {
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [symbol, setSymbol] = useState("");
  const [interval, setInterval_] = useState("1d");
  const [bars, setBars] = useState(250);
  const [specs, setSpecs] = useState<AnalysisParamSpecs | null>(null);
  const [candleP, setCandleP] = useState<Record<string, number>>({});
  const [structP, setStructP] = useState<Record<string, number>>({});
  const [chochP, setChochP] = useState<Record<string, number>>({});
  const [bosP, setBosP] = useState<Record<string, number>>({});
  const [liqP, setLiqP] = useState<Record<string, number>>({});
  const [obP, setObP] = useState<Record<string, number>>({});
  const [fvgP, setFvgP] = useState<Record<string, number>>({});
  const [volP, setVolP] = useState<Record<string, number>>({});
  const [sesP, setSesP] = useState<Record<string, number>>({});
  const [ofP, setOfP] = useState<Record<string, number>>({});
  const [sdP, setSdP] = useState<Record<string, number>>({});
  const [cfP, setCfP] = useState<Record<string, number>>({});
  const [pdP, setPdP] = useState<Record<string, number>>({});
  const [idP, setIdP] = useState<Record<string, number>>({});
  const [brP, setBrP] = useState<Record<string, number>>({});
  const [bkP, setBkP] = useState<Record<string, number>>({});
  const [amP, setAmP] = useState<Record<string, number>>({});
  const [otP, setOtP] = useState<Record<string, number>>({});
  const [ssP, setSsP] = useState<Record<string, number>>({});
  const [htf, setHtf] = useState("auto");
  const [layers, setLayers] = useState<Layers>(DEFAULT_LAYERS);
  const [data, setData] = useState<AnalysisResult | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [range, setRange] = useState<[number, number] | null>(null);

  useEffect(() => {
    api.watchlist().then((q) => { setQuotes(q); if (q.length) setSymbol(q[0].symbol); }).catch((e) => setError(e.message));
    api.analysisParams().then((s) => { setSpecs(s); setCandleP(defaults(s.candle)); setStructP(defaults(s.structure)); setChochP(defaults(s.choch)); setBosP(defaults(s.bos)); setLiqP(defaults(s.liquidity)); setObP(defaults(s.order_blocks)); setFvgP(defaults(s.fvg)); setVolP(defaults(s.volume)); setSesP(defaults(s.sessions)); setOfP(defaults(s.order_flow)); setSdP(defaults(s.supply_demand)); setCfP(defaults(s.confluence)); setPdP(defaults(s.premium_discount)); setIdP(defaults(s.inducement)); setBkP(defaults(s.breakers)); setBrP(defaults(s.breaks)); setAmP(defaults(s.amd)); setOtP(defaults(s.ote)); setSsP(defaults(s.seven_stage)); })
      .catch((e) => setError(e.message));
  }, []);

  // Re-run the analysis shortly after any input changes.
  useEffect(() => {
    if (!symbol || !specs) return;
    const t = setTimeout(() => {
      api.analysis({ symbol, interval, bars, candle: candleP, structure: structP, choch: chochP, bos: bosP, liquidity: liqP, order_blocks: obP, fvg: fvgP, volume: volP, sessions: sesP, order_flow: ofP, supply_demand: sdP, confluence: cfP, premium_discount: pdP, inducement: idP, breakers: bkP, breaks: brP, amd: amP, ote: otP, seven_stage: ssP, htf })
        .then((d) => { setData(d); setError(""); setPinned(null); })
        .catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [symbol, interval, bars, candleP, structP, chochP, bosP, liqP, obP, fvgP, volP, sesP, ofP, sdP, cfP, pdP, idP, bkP, brP, amP, otP, ssP, htf, specs]);

  const shown = hover ?? pinned ?? (data ? data.candles.length - 1 : null);
  const onScreen = data && range
    ? visibleSwings(data.external, layers.minLevel).filter((w) => w.index >= range[0] && w.index <= range[1]).length : 0;
  const tooMany = data?.interval === "1d" && layers.externalSwings && onScreen > MAX_DAILY_SWINGS_ON_SCREEN;
  const profileSettings = useMemo(() => ({ bins: volP.profile_bins ?? 24, hvn: volP.hvn_ratio ?? 1.5, lvn: volP.lvn_ratio ?? 0.5 }), [volP]);
  const toggle = (k: keyof Omit<Layers, "patterns">) => setLayers({ ...layers, [k]: !layers[k] });

  return (
    <div className="grid two">
      <section className="card form">
        <h2>Chart analysis</h2>
        <label>Symbol
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            {quotes.map((q) => <option key={q.symbol}>{q.symbol}</option>)}
          </select>
        </label>
        <div className="seg wide">
          {INTERVALS.map((i) => <button key={i} className={i === interval ? "active" : ""} onClick={() => setInterval_(i)}>{i}</button>)}
        </div>
        <label>Higher timeframe for alignment
          <select value={htf} onChange={(e) => setHtf(e.target.value)}>
            <option value="auto">Auto (next timeframe up)</option>
            <option value="off">Off</option>
            {["1h", "1d", "1w"].map((i) => <option key={i} value={i}>{i}</option>)}
          </select>
        </label>
        <label>Candles <input type="number" min={20} max={2000} value={bars} onChange={(e) => setBars(Number(e.target.value) || 250)} /></label>

        <h3>Show on chart</h3>
        <Check on={layers.externalSwings} set={() => toggle("externalSwings")} text="Swings (HH / HL / LH / LL)" />
        <div className="seg wide" title="Hide swings below this significance">
          {LEVELS.map((l) => (
            <button key={l.v} className={layers.minLevel === l.v ? "active" : ""} onClick={() => setLayers({ ...layers, minLevel: l.v })}>{l.label}</button>
          ))}
        </div>
        <Check on={layers.externalEvents} set={() => toggle("externalEvents")} text="BOS and CHoCH" />
        <Check on={layers.confirmation} set={() => toggle("confirmation")} text="Retests and confirmations (BOS and CHoCH)" />
        <Check on={layers.pullbacks} set={() => toggle("pullbacks")} text="Pullbacks that held (no CHoCH)" />
        <Check on={layers.activePools} set={() => toggle("activePools")} text="Liquidity pools (BSL / SSL / equal highs & lows)" />
        <Check on={layers.takenPools} set={() => toggle("takenPools")} text="Pools already taken" />
        <Check on={layers.sweeps} set={() => toggle("sweeps")} text="Liquidity sweeps" />
        <Check on={layers.roundNumbers} set={() => toggle("roundNumbers")} text="Round numbers" />
        <Check on={layers.orderBlocks} set={() => toggle("orderBlocks")} text="Order blocks (valid)" />
        <Check on={layers.obCandidates} set={() => toggle("obCandidates")} text="Order block candidates (fewer criteria)" />
        <Check on={layers.usedOrderBlocks} set={() => toggle("usedOrderBlocks")} text="Invalidated order blocks" />
        <Check on={layers.fvgs} set={() => toggle("fvgs")} text="Fair value gaps" />
        <Check on={layers.weakFvgs} set={() => toggle("weakFvgs")} text="Weak fair value gaps" />
        <Check on={layers.usedFvgs} set={() => toggle("usedFvgs")} text="Invalidated fair value gaps" />
        <Check on={layers.confluence} set={() => toggle("confluence")} text="OB + FVG confluence" />
        <Check on={layers.internalSwings} set={() => toggle("internalSwings")} text="Internal swings" />
        <Check on={layers.internalEvents} set={() => toggle("internalEvents")} text="Internal BOS / CHoCH" />
        <Check on={layers.realignments} set={() => toggle("realignments")} text="Internal realigns with external" />
        <Check on={layers.volume} set={() => toggle("volume")} text="Volume bars (bright = above average)" />
        <Check on={layers.volumeProfile} set={() => toggle("volumeProfile")} text="Volume profile for the candles on screen" />
        <Check on={layers.premiumDiscount} set={() => toggle("premiumDiscount")} text="Premium / discount of the latest impulse (0 / 50 / 100)" />
        <Check on={layers.pastRanges} set={() => toggle("pastRanges")} text="Earlier impulse ranges (replaced or broken)" />
        <Check on={layers.inducement} set={() => toggle("inducement")} text="Inducement (IDM), its sweep and golden-rule entries" />
        <Check on={layers.breaks} set={() => toggle("breaks")} text="Key-level breaks: sweep vs real breakout, retest / reversal entries" />
        <Check on={layers.breakers} set={() => toggle("breakers")} text="Breaker (BB) / mitigation (MB) blocks" />
        <Check on={layers.amd} set={() => toggle("amd")} text="Power of 3: week / day open, accumulation, manipulation, AMD entries" />
        <Check on={layers.ote} set={() => toggle("ote")} text="OTE: 62–79% zone of qualifying legs, 70.5% line, entries with T1 / final" />
        <Check on={layers.cfGrades} set={() => toggle("cfGrades")} text="Confluence grades A / B at zone entries" />
        <Check on={layers.cfAll} set={() => toggle("cfAll")} text="Also weak confluence (C / D: cut size or pass)" />
        <Check on={layers.sdZones} set={() => toggle("sdZones")} text="Supply and demand zones" />
        <Check on={layers.usedSdZones} set={() => toggle("usedSdZones")} text="Invalidated supply / demand zones" />
        <Check on={layers.sdSetups} set={() => toggle("sdSetups")} text="Zone entries (stop and target)" />
        <Check on={layers.absorption} set={() => toggle("absorption")} text="Absorption ranges at key levels" />
        <Check on={layers.flowReactions} set={() => toggle("flowReactions")} text="Order flow at key levels (defense / unchallenged / conflict)" />
        <Check on={layers.commitment} set={() => toggle("commitment")} text="Large candles: genuine (C) vs thin volume" />
        <Check on={layers.sessions} set={() => toggle("sessions")} text="Optional, intraday: session shading (opening / lull / closing)" />
        <Check on={layers.openingRange} set={() => toggle("openingRange")} text="Optional, intraday: opening range (ORH / ORL)" />
        <Check on={layers.prevDay} set={() => toggle("prevDay")} text="Optional, intraday: previous day high / low" />
        <Check on={layers.sweepSetups} set={() => toggle("sweepSetups")} text="Optional, intraday: range sweep setups" />
        <Check on={layers.volumeTags} set={() => toggle("volumeTags")} text="Volume tags (vol✓ confirms / vol? questions)" />
        <div className="chips">
          {PATTERNS.map((p) => (
            <button key={p} className={`chip ${layers.patterns[p] ? "on" : ""}`}
              onClick={() => setLayers({ ...layers, patterns: { ...layers.patterns, [p]: !layers.patterns[p] } })}>
              {PATTERN_INFO[p].label}
            </button>
          ))}
        </div>

        {specs && <>
          <ParamGroup title="Market structure" specs={specs.structure} values={structP} set={setStructP} />
          <ParamGroup title="Fair value gaps (video 13)" specs={specs.fvg} values={fvgP} set={setFvgP} />
          <ParamGroup title="Volume (video 14)" specs={specs.volume} values={volP} set={setVolP} />
          <ParamGroup title="Confluence (video 19)" specs={specs.confluence} values={cfP} set={setCfP} />
          <ParamGroup title="Premium / discount (video 24)" specs={specs.premium_discount} values={pdP} set={setPdP} />
          <ParamGroup title="Inducement (video 25)" specs={specs.inducement} values={idP} set={setIdP} />
          <ParamGroup title="Sweep vs breakout (video 28)" specs={specs.breaks} values={brP} set={setBrP} />
          <ParamGroup title="Breaker / mitigation blocks (video 26)" specs={specs.breakers} values={bkP} set={setBkP} />
          <ParamGroup title="Power of 3 / AMD (video 29)" specs={specs.amd} values={amP} set={setAmP} />
          <ParamGroup title="Optimal Trade Entry (video 30)" specs={specs.ote} values={otP} set={setOtP} />
          <ParamGroup title="7-stage entry model (video 31)" specs={specs.seven_stage} values={ssP} set={setSsP} />
          <ParamGroup title="Order flow (video 17)" specs={specs.order_flow} values={ofP} set={setOfP} />
          <ParamGroup title="Supply and demand zones (video 18)" specs={specs.supply_demand} values={sdP} set={setSdP} />
          <ParamGroup title="NSE sessions (video 15, optional, intraday)" specs={specs.sessions} values={sesP} set={setSesP} />
          <ParamGroup title="Order blocks (video 12)" specs={specs.order_blocks} values={obP} set={setObP} />
          <ParamGroup title="Liquidity (video 11)" specs={specs.liquidity} values={liqP} set={setLiqP} />
          <ParamGroup title="BOS quality (video 10, plus the shared CHoCH settings below)" specs={specs.bos} values={bosP} set={setBosP} />
          <ParamGroup title="CHoCH quality (video 9; lookback, body, beyond, volume and retest also apply to BOS)" specs={specs.choch} values={chochP} set={setChochP} />
          <ParamGroup title="Candle thresholds" specs={specs.candle} values={candleP} set={setCandleP} />
          <button onClick={() => { setCandleP(defaults(specs.candle)); setStructP(defaults(specs.structure)); setChochP(defaults(specs.choch)); setBosP(defaults(specs.bos)); setLiqP(defaults(specs.liquidity)); setObP(defaults(specs.order_blocks)); setFvgP(defaults(specs.fvg)); setVolP(defaults(specs.volume)); setSesP(defaults(specs.sessions)); setOfP(defaults(specs.order_flow)); setSdP(defaults(specs.supply_demand)); setCfP(defaults(specs.confluence)); setPdP(defaults(specs.premium_discount)); setIdP(defaults(specs.inducement)); setBkP(defaults(specs.breakers)); setBrP(defaults(specs.breaks)); setAmP(defaults(specs.amd)); setOtP(defaults(specs.ote)); setSsP(defaults(specs.seven_stage)); setHtf("auto"); }}>Reset to defaults</button>
        </>}
      </section>

      <div className="stack">
        <section className="card">
          {error && <p className="error">{error}</p>}
          {data && <>
            <div className="row spread">
              <h2>{data.symbol} <span className="muted">{data.interval}</span></h2>
              <div className="row">
                <TrendBadge label="External" s={data.external} />
                <TrendBadge label="Internal" s={data.internal} />
                {data.htf_interval && data.htf_trend && (
                  <span className={`badge ${trendTone(data.htf_trend)}`} title="Structure on the higher timeframe used for the alignment flag">
                    HTF {data.htf_interval}: {data.htf_trend}
                  </span>
                )}
              </div>
            </div>
            <p className="muted small spacing">
              Spacing of highs: <b>{data.external.spacing_highs}</b> · lows: <b>{data.external.spacing_lows}</b>. {data.external.spacing_note}
            </p>
            <LastChoch s={data.external} />
            <LastBos s={data.external} />
            <NearestLiquidity data={data} />
            <ActiveOrderBlocks data={data} />
            <LiveFvgs data={data} />
            <ZonesRead data={data} />
            <FlowRead data={data} />
            <VolumeRead data={data} />
            {(layers.sessions || layers.sweepSetups) && <SessionRead data={data} />}
            {tooMany && (
              <p className="hint">
                {onScreen} swing points on screen. Video 8: more than 5 or 6 on a Daily screen is structural fog. Show
                {" "}<button className="link" onClick={() => setLayers({ ...layers, minLevel: layers.minLevel === "minor" ? "intermediate" : "major" })}>fewer levels</button>,
                raise the swing size, or zoom in.
              </p>
            )}
            <StructureChart data={data} layers={layers} selected={pinned} onHover={setHover} onSelect={setPinned}
              profile={profileSettings}
              onVisibleRange={(a, b) => setRange((r) => (r && r[0] === a && r[1] === b ? r : [a, b]))} />
            <p className="muted small legend">
              <b style={{ color: "#3b82f6" }}>BOS</b> close beyond the last swing with the trend ·{" "}
              <b style={{ color: "#f59e0b" }}>CHoCH n</b> close through the last HL/LH against the trend; n = its place in the reversal count once it has held, ✓ = confirmed reversal ·
              {" "}CHoCH quality: strong / weak / sweep (snapped back) / … (waiting) · Retest, Confirmed, Reclaimed = two-step check ·
              {" "}Liquidity: BSL above swing highs, SSL below swing lows, EQH/EQL ×n equal highs/lows (thicker), sweep ✓ held / ✗ broke through ·
              {" "}Order blocks: green/red boxes from the OB candle's high to low, OB± n/3 = criteria met (ob? = candidate), OB held n/3 = Location + Structure + Reaction ·
              {" "}FVG: blue (bullish) / orange (bearish) boxes, n/4 = strength factors, ↓ partially mitigated, ✓ mitigated; gold box = OB + FVG confluence ·
              {" "}Volume: vol✓ = the key candle's volume confirms it, vol? = low volume questions it (volume never makes a signal on its own); right-hand bars = volume profile of the candles on screen, gold = high-volume node, faint = low-volume node, POC = busiest price ·
              {" "}Confluence: A / B circles at zone entries, n/m = independent factors met of those that apply, 1:3✓ = R:R target met ·
              {" "}Supply/demand: green (demand) / red (supply) ranges, n/3 = quality, fresh / visits / weakened, inner "OB entry" box = nested order block · Order flow: ABS = absorption range (↑/↓ breakout), defense / unchallenged / OB exited / ⚠ flow vs level at key levels ·
              {" "}Sessions (intraday, IST): amber = opening, grey = midday lull, purple = closing hour; OR box = opening range, ORH/ORL and PDH/PDL lines; range sweep setups show the stop (red) and target (green) boxes with 1:R (✓ = meets the minimum) ·
              {" "}Swings: hh minor · HH intermediate · HH★ major (bigger dot = more candles held) ·
              {" "}M marubozu · D doji · H hammer · IH inverted hammer · E engulfing. Hover a candle for its checklist, click to pin it.
            </p>
          </>}
        </section>
        {data && shown !== null && <CandlePanel data={data} i={shown} pinned={pinned === shown} />}
        {data && data.sessions.available && layers.sweepSetups && <SetupsTable data={data} onPick={setPinned} />}
        {data && <PremiumDiscountPanel data={data} />}
        {data && <InducementPanel data={data} />}
        {data && <BreaksPanel data={data} />}
        {data && <BreakerPanel data={data} />}
        {data && <AmdPanel data={data} />}
        {data && <StagePanel data={data} params={{ interval, ote: otP, seven_stage: ssP }} />}
        {data && <OtePanel data={data} />}
        {data && <ConfluencePanel data={data} onPick={setPinned} showWeak={layers.cfAll} />}
        {data && <EventsTable data={data} onPick={setPinned} />}
      </div>
    </div>
  );
}

export function Check({ on, set, text }: { on: boolean; set: () => void; text: string }) {
  return <label className="check"><input type="checkbox" checked={on} onChange={set} /> {text}</label>;
}

export function ParamGroup({ title, specs, values, set, labels = {} }: {
  title: string; specs: ParamSpec[]; values: Record<string, number>; set: (v: Record<string, number>) => void; labels?: Record<string, string>;
}) {
  return <>
    <h3>{title}</h3>
    {specs.map((s) => (
      <label key={s.name} title={s.description}>
        <span>{labels[s.name] ?? pretty(s.name)} <span className="muted small">(default {s.name === "swing_length" && s.default === 0 ? "0 = by timeframe" : s.default})</span></span>
        <input type="number" step={s.type === "int" ? 1 : 0.05} min={s.min ?? undefined} max={s.max ?? undefined}
          value={values[s.name] ?? s.default}
          onChange={(e) => {
            const v = Number(e.target.value);
            if (e.target.value !== "" && !Number.isNaN(v)) set({ ...values, [s.name]: v });
          }} />
        <span className="muted small">{s.description}</span>
      </label>
    ))}
  </>;
}

function trendTone(t: Trend) { return t === "bullish" ? "up" : t === "bearish" ? "down" : ""; }

function TrendBadge({ label, s }: { label: string; s: StructureResult }) {
  const warn = s.choch_warnings > 0 ? ` · ${s.choch_warnings} CHoCH warning` : "";
  return <span className={`badge ${trendTone(s.trend)}`} title={`Swing size ${s.swing_length} candles each side`}>{label} ({s.swing_length}): {s.trend}{warn}</span>;
}

function CandlePanel({ data, i, pinned }: { data: AnalysisResult; i: number; pinned: boolean }) {
  const c = data.candles[i], a = data.candle_analysis[i];
  const pctOf = (x: number) => `${(x * 100).toFixed(0)}%`;
  const events = useMemo(() => [
    ...data.external.events.filter((e) => e.index === i).map((e) => `${e.kind} ${e.direction} at ${money(e.level)}`),
    ...data.internal.events.filter((e) => e.index === i).map((e) => `Internal ${e.kind} ${e.direction} at ${money(e.level)}`),
    ...data.realignments.filter((r) => r.index === i).map((r) => r.note),
  ], [data, i]);
  const swings = data.external.swings.filter((w) => w.index === i);
  const chochs = data.external.events.filter((e) => e.index === i);
  const sweeps = data.liquidity.sweeps.filter((s) => s.index === i);
  const obs = data.order_blocks.filter((o) => o.index === i || o.touch_index === i || o.reaction_index === i);
  const gaps = data.fvgs.filter((g) => g.index === i || g.touch_index === i || g.reaction_index === i);
  return (
    <section className="card">
      <div className="row spread">
        <h2>Candle {day(c.ts)} {a.ts.slice(11, 16) !== "00:00" && <span className="muted">{new Date(c.ts).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</span>}</h2>
        <span className="muted small">{pinned ? "pinned (click another candle to change)" : "hover a candle, click to pin"}</span>
      </div>
      <div className="stats">
        <Stat k="O / H / L / C" v={`${money(c.open)} / ${money(c.high)} / ${money(c.low)} / ${money(c.close)}`} />
        <Stat k="Body" v={`${money(a.body)} (${pctOf(a.body_pct)})`} cls={a.direction === "bullish" ? "up" : a.direction === "bearish" ? "down" : ""} />
        <Stat k="Upper wick" v={`${money(a.upper_wick)} (${pctOf(a.upper_wick_pct)})`} />
        <Stat k="Lower wick" v={`${money(a.lower_wick)} (${pctOf(a.lower_wick_pct)})`} />
        <Stat k="Range" v={money(a.range)} />
      </div>
      <CandleVolumeLine data={data} i={i} />
      <CandleSessionLine data={data} i={i} />
      {data.zones.filter((z) => z.base_end === i || z.visits.includes(i) || z.setups.some((s) => s.entry_index === i)).map((z) => <ZoneDetail key={z.id} z={z} />)}
      {data.confluence.setups.filter((c) => c.entry_index === i).map((c) => <ConfluenceDetail key={`${c.zone_kind}${c.zone_id}`} c={c} />)}
      <FlowPanel data={data} i={i} />
      {a.patterns.length > 0 && <p>{a.patterns.map((p) => <span key={p} className="badge open">{PATTERN_INFO[p].label}</span>)}</p>}
      {swings.map((w) => (
        <p key={w.kind} className="swinginfo">
          <span className="badge open">{w.level} swing {w.kind}{w.label ? ` (${w.label})` : ""}</span>{" "}
          held {w.strength}{w.strength >= 100 ? "+" : ""} candles each side · move into it {money(w.move)} ({w.move_pct.toFixed(1)}%)
          {w.clearance !== null && <> · {w.kind === "high" ? "vs previous high" : "vs previous low"} {signed(w.clearance)}</>}
        </p>
      ))}
      {chochs.map((e) => <ChochDetail key={e.direction} e={e} />)}
      {obs.map((o) => <ObDetail key={o.id} o={o} />)}
      {gaps.map((g) => <FvgDetail key={g.id} g={g} />)}
      {sweeps.map((s) => (
        <p key={s.pool_id} className="swinginfo">
          <span className={`badge ${s.direction === "bullish" ? "up" : "down"}`}>Liquidity sweep{s.touches > 1 ? ` (${s.touches} equal touches)` : ""}</span>{" "}
          {s.note} Pool {money(s.level)}, wick to {money(s.extreme)} ({(s.wick_pct * 100).toFixed(0)}% of range).{" "}
          {s.status === "held" ? "Rejection held." : s.status === "broke_through" ? "Price broke through anyway." : "Waiting to see if it holds."}
          <VolumeLine v={s.volume} />
        </p>
      ))}
      <h3>Four-question checklist</h3>
      <ol className="checklist">
        {a.checklist.map((q) => <li key={q.question}><span className="muted">{q.question}</span><br />{q.answer}</li>)}
      </ol>
      {(a.context.length > 0 || events.length > 0) && <>
        <h3>Context</h3>
        <ul className="checklist">{[...a.context, ...events].map((n) => <li key={n}>{n}</li>)}</ul>
      </>}
    </section>
  );
}

function EventsTable({ data, onPick }: { data: AnalysisResult; onPick: (i: number) => void }) {
  const rows = [...data.external.events].reverse().slice(0, 15);
  return (
    <section className="card">
      <h2>Structure events <span className="muted small">(external, newest first)</span></h2>
      {rows.length === 0 ? <p className="muted">No BOS or CHoCH yet: structure is still ranging or no swing has been closed through.</p> : (
        <table>
          <thead><tr><th>Date</th><th>Event</th><th className="num">Level</th><th>Broken swing</th><th>Quality</th><th>Retest / confirmation</th><th>HTF</th><th>Volume</th><th>Session</th><th>Trend after</th></tr></thead>
          <tbody>
            {rows.map((e) => (
              <tr key={`${e.index}-${e.kind}-${e.direction}`} onClick={() => onPick(e.index)} style={{ cursor: "pointer" }}>
                <td>{day(e.ts)}</td>
                <td className={e.direction === "bullish" ? "up" : "down"}>
                  {e.kind} {e.direction}{e.kind === "CHoCH" && (e.confirmed_reversal ? " (confirmed reversal)" : e.choch_count ? ` (warning ${e.choch_count})`
                    : e.strength === "sweep" ? " (sweep, not counted)" : " (holding…)")}
                </td>
                <td className="num">{money(e.level)}</td>
                <td>{day(e.swing_ts)}</td>
                <td>{e.strength ? `${STRENGTH_TEXT[e.strength]} (${e.strength_score}/${e.checks.length})` : ""}</td>
                <td className="small">{e.confirmation ? CONFIRMATION_TEXT[e.confirmation] : e.retest_status ? RETEST_TEXT[e.retest_status] : ""}</td>
                <td className={`small ${e.htf_alignment === "against" ? "down" : e.htf_alignment === "aligned" ? "up" : ""}`}>
                  {e.htf_alignment ? ALIGN_TEXT[e.htf_alignment] : ""}
                </td>
                <td className={`small ${VERDICT_TONE[e.volume?.verdict ?? "neutral"]}`} title={e.volume?.note}>
                  {e.volume ? `${e.volume.ratio.toFixed(1)}x${volMark(e.volume)}` : ""}
                </td>
                <td className="small">{segLabel(data, e.index)}</td>
                <td className={trendTone(e.trend_after)}>{e.trend_after}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Stat({ k, v, cls = "" }: { k: string; v: string; cls?: string }) {
  return <div className="stat"><div className="muted small">{k}</div><div className={`mid ${cls}`}>{v}</div></div>;
}

function LastChoch({ s }: { s: StructureResult }) {
  const e = [...s.events].reverse().find((x) => x.kind === "CHoCH");
  if (!e || !e.strength || !e.confirmation) return null;
  return (
    <p className="muted small spacing">
      Last CHoCH: <b className={e.direction === "bullish" ? "up" : "down"}>{e.direction}</b> on {day(e.ts)} at {money(e.level)},
      {" "}<b>{STRENGTH_TEXT[e.strength]}</b> ({e.strength_score}/4 checks), {CONFIRMATION_TEXT[e.confirmation]}.
    </p>
  );
}

function LastBos({ s }: { s: StructureResult }) {
  const e = [...s.events].reverse().find((x) => x.kind === "BOS");
  if (!e || !e.strength || !e.retest_status) return null;
  return (
    <p className="muted small spacing">
      Last BOS: <b className={e.direction === "bullish" ? "up" : "down"}>{e.direction}</b> on {day(e.ts)} at {money(e.level)},
      {" "}<b>{e.strength}</b> ({e.strength_score}/{e.checks.length} checks), {RETEST_TEXT[e.retest_status]}
      {e.htf_alignment && <>, {ALIGN_TEXT[e.htf_alignment]}{e.htf_alignment === "against" && " (video 10: avoid breaks against the higher timeframe)"}</>}.
      {e.strength === "weak" && e.retest_status === "awaiting" && " Weak BOS: wait for a retest."}
    </p>
  );
}

function ChochDetail({ e }: { e: StructureEvent }) {
  const status = e.confirmation ? CONFIRMATION_TEXT[e.confirmation] : e.retest_status ? RETEST_TEXT[e.retest_status] : "";
  return (
    <div className="swinginfo">
      <p>
        <span className={`badge ${e.direction === "bullish" ? "up" : "down"}`}>{e.kind} {e.direction} · {STRENGTH_TEXT[e.strength ?? "pending"]} {e.strength_score}/{e.checks.length}</span>
        {" "}{status}{e.htf_alignment && ` · ${ALIGN_TEXT[e.htf_alignment]}`}
      </p>
      <ul className="checklist">
        {e.checks.map((k) => (
          <li key={k.name}>{k.passed === null ? "…" : k.passed ? "✓" : "✗"} <b>{CHECK_NAMES[k.name] ?? k.name}</b>: {k.detail}</li>
        ))}
      </ul>
      <p className="small"><VolumeLine v={e.volume} /></p>
    </div>
  );
}

function NearestLiquidity({ data }: { data: AnalysisResult }) {
  const last = data.candles.at(-1)?.close;
  if (last === undefined) return null;
  const act = data.liquidity.pools.filter((p) => p.status === "active");
  const above = act.filter((p) => p.side === "buy_side" && p.level > last).sort((a, b) => a.level - b.level)[0];
  const below = act.filter((p) => p.side === "sell_side" && p.level < last).sort((a, b) => b.level - a.level)[0];
  const sw = data.liquidity.sweeps.at(-1);
  return (
    <p className="muted small spacing">
      Nearest liquidity: {above ? <>above <b>{poolName(above)} {money(above.level)}</b></> : "nothing above"} ·{" "}
      {below ? <>below <b>{poolName(below)} {money(below.level)}</b></> : "nothing below"}
      {" "}(round step ₹{data.liquidity.round_step.toLocaleString("en-IN")}).
      {sw && <> Last sweep {day(sw.ts)}: {sw.side === "buy_side" ? "buy-side" : "sell-side"} at {money(sw.level)}, {sw.status === "held" ? "held" : sw.status === "broke_through" ? "broke through" : "pending"}.</>}
    </p>
  );
}

function ActiveOrderBlocks({ data }: { data: AnalysisResult }) {
  const live = data.order_blocks.filter((o) => o.valid && o.status !== "invalidated");
  if (!live.length) return <p className="muted small spacing">No valid order block is live right now.</p>;
  const last = data.candles.at(-1)!.close;
  const near = [...live].sort((a, b) => Math.abs((a.high + a.low) / 2 - last) - Math.abs((b.high + b.low) / 2 - last))[0];
  return (
    <p className="muted small spacing">
      {live.length} valid order block{live.length > 1 ? "s" : ""} live. Nearest: <b className={near.direction === "bullish" ? "up" : "down"}>
        {near.direction} OB {money(near.low)}–{money(near.high)}</b> ({day(near.ts)}), {OB_STATUS_TEXT[near.status]}
      {near.htf_alignment && near.htf_alignment !== "htf_ranging" && <>, {near.htf_alignment === "aligned" ? "with" : "against"} the higher timeframe</>}.
    </p>
  );
}

function ObDetail({ o }: { o: OrderBlock }) {
  const reaction = { wick_close_away: "wick in, close away", engulfing: "engulfing", slow: "closed away later" } as const;
  return (
    <div className="swinginfo">
      <p>
        <span className={`badge ${o.direction === "bullish" ? "up" : "down"}`}>
          {o.valid ? "" : "Candidate "}{o.direction} order block {money(o.low)}–{money(o.high)} · {o.criteria_met}/3 criteria
        </span>{" "}
        {OB_STATUS_TEXT[o.status]}{o.reaction && ` (${reaction[o.reaction]})`}
        {o.htf_alignment && ` · ${o.htf_alignment === "aligned" ? "with HTF" : o.htf_alignment === "against" ? "against HTF" : "HTF ranging"}`}
      </p>
      <ul className="checklist">
        {o.checks.map((k) => <li key={k.name}>{k.passed ? "✓" : "✗"} <b>{CHECK_NAMES[k.name] ?? k.name}</b>: {k.detail}</li>)}
      </ul>
      {o.interpretation.length > 0 && <>
        <p className="muted small">On the return to the zone (Location + Structure + Reaction = {o.interpretation_score}/3):</p>
        <ul className="checklist">
          {o.interpretation.map((k) => (
            <li key={k.name}>{k.passed === null ? "…" : k.passed ? "✓" : "✗"} <b>{CHECK_NAMES[k.name] ?? k.name}</b>: {k.detail}</li>
          ))}
        </ul>
      </>}
    </div>
  );
}

function LiveFvgs({ data }: { data: AnalysisResult }) {
  const live = data.fvgs.filter((g) => g.status !== "invalidated" && g.status !== "mitigated");
  const strong = live.filter((g) => g.strength === "strong");
  const conf = data.order_blocks.filter((o) => o.fvg_ids.length && o.status !== "invalidated" && o.valid).length;
  return (
    <p className="muted small spacing">
      Fair value gaps: {live.length} open ({strong.length} strong, {live.filter((g) => g.status === "partial").length} partially mitigated)
      {conf > 0 && <>, {conf} live OB + FVG confluence zone{conf > 1 ? "s" : ""}</>}.
    </p>
  );
}

function FvgDetail({ g }: { g: Fvg }) {
  return (
    <div className="swinginfo">
      <p>
        <span className={`badge ${g.direction === "bullish" ? "up" : "down"}`}>
          {g.direction} FVG {money(g.bottom)}–{money(g.top)} · {g.strength} {g.strength_score}/4
        </span>{" "}
        {FVG_STATUS_TEXT[g.status]}{g.depth !== null && g.status !== "invalidated" && ` · entered ${(g.depth * 100).toFixed(0)}% deep`}
        {g.ob_id !== null && " · overlaps an order block"}
      </p>
      <ul className="checklist">
        {g.checks.map((k) => <li key={k.name}>{k.passed ? "✓" : "✗"} <b>{CHECK_NAMES[k.name] ?? k.name}</b>: {k.detail}</li>)}
      </ul>
      <p className="small"><VolumeLine v={g.volume} /></p>
    </div>
  );
}

// ---- Volume (video 14) ----
const VERDICT_TONE = { confirms: "up", questions: "down", neutral: "" } as const;
const VERDICT_TEXT = { confirms: "Volume confirms", questions: "Volume questions it", neutral: "Volume neutral" } as const;
const SIGNAL_TEXT = {
  continuation: "continuation", exhaustion_warning: "exhaustion warning", healthy_pullback: "healthy pullback",
  counter_trend_conviction: "counter-trend conviction",
} as const;
const COMBO_SHORT = { up_up: "Price up + volume up", up_down: "Price up + volume down", down_up: "Price down + volume up", down_down: "Price down + volume down" } as const;

function VolumeLine({ v }: { v: VolumeTag | null }) {
  if (!v) return null;
  return <> <b className={VERDICT_TONE[v.verdict]}>{VERDICT_TEXT[v.verdict]}</b> <span className="muted">{v.note}</span></>;
}

function CandleVolumeLine({ data, i }: { data: AnalysisResult; i: number }) {
  const v = data.volume.candles[i];
  if (!v) return null;
  return (
    <p className="small">
      <span className="muted">Volume {data.candles[i].volume.toLocaleString("en-IN")} ({v.ratio.toFixed(1)}x average): </span>
      {v.combo ? <>
        <b>{COMBO_SHORT[v.combo]}</b>
        {v.signal && <> · <b className={v.alignment === "aligned" ? "up" : "down"}>{SIGNAL_TEXT[v.signal]}</b> ({v.alignment} with structure)</>}
        {!v.signal && <span className="muted"> · structure ranging, conviction only</span>}
      </> : <span className="muted">{v.note}</span>}
    </p>
  );
}

function VolumeRead({ data }: { data: AnalysisResult }) {
  const s = data.volume.summary;
  const tone = s.overall === "aligned" ? "up" : s.overall === "diverging" ? "down" : "";
  const label = { aligned: "aligned", diverging: "diverging", mixed: "mixed", neutral: "neutral", no_key_candle: "nothing to confirm" }[s.overall];
  return (
    <div className="muted small spacing">
      Volume check (3 steps, {s.key ? `last key candle ${day(s.key.ts)}` : "no key candle"}): <b className={tone}>{label}</b>.{" "}
      {s.steps.map((t, n) => <span key={n}>{n + 1}. {t} </span>)}
    </div>
  );
}

// ---- NSE sessions (video 15) ----
const hhmm = (t: number) => `${Math.floor(t / 100)}:${String(t % 100).padStart(2, "0")}`;
const segLabel = (data: AnalysisResult, i: number) => {
  const k = data.sessions.candle_segments[i];
  return k ? data.sessions.segments.find((s) => s.key === k)?.label ?? "" : "";
};
const OUTCOME_TEXT = { target: "hit target", stopped: "stopped out", end_of_day: "closed at end of day", open: "still open" } as const;

function SessionRead({ data }: { data: AnalysisResult }) {
  const s = data.sessions;
  if (!s.available) return <p className="muted small spacing">Sessions: {s.note}</p>;
  const c = s.current;
  const lastDay = data.candles.at(-1)!.ts.slice(0, 10);
  const today = s.ranges.filter((r) => r.end_index === data.candles.length - 1 || data.candles[r.end_index].ts.slice(0, 10) === lastDay);
  const or = today.find((r) => r.kind === "opening_range"), pd = today.find((r) => r.kind === "prev_day");
  const yes = (b: boolean) => <b className={b ? "up" : "down"}>{b ? "suited" : "not suited"}</b>;
  return (
    <p className="muted small spacing">
      {c ? <>Session at the last candle: <b>{c.label}</b> ({hhmm(c.start)}–{hhmm(c.end)} IST). {c.character} Breakouts: {yes(c.breakouts)} · range sweep entries: {yes(c.range_sweeps)}.</>
        : "Last candle is outside NSE hours."}
      {or && <> Opening range {money(or.low)}–{money(or.high)}.</>}
      {pd && <> PDH {money(pd.high)} · PDL {money(pd.low)}.</>}
      {s.note && <> {s.note}</>}
    </p>
  );
}

function CandleSessionLine({ data, i }: { data: AnalysisResult; i: number }) {
  const s = data.sessions;
  if (!s.available) return null;
  const seg = s.segments.find((x) => x.key === s.candle_segments[i]);
  const setups = s.setups.filter((x) => x.sweep_index === i || x.entry_index === i);
  if (!seg && !setups.length) return null;
  return <>
    {seg && <p className="small"><span className="muted">Session: </span><b>{seg.label}</b> <span className="muted">· {seg.character}</span></p>}
    {setups.map((x) => <p key={`${x.range_kind}${x.side}`} className="swinginfo"><span className={`badge ${x.direction === "bullish" ? "up" : "down"}`}>Range sweep setup</span> {x.note} <span className="muted">Hypothetical: {OUTCOME_TEXT[x.outcome]}.</span></p>)}
  </>;
}

function SetupsTable({ data, onPick }: { data: AnalysisResult; onPick: (i: number) => void }) {
  const rows: SweepSetup[] = [...data.sessions.setups].reverse().slice(0, 15);
  const done = data.sessions.setups.filter((x) => x.result_r !== null);
  const totalR = done.reduce((a, x) => a + (x.result_r ?? 0), 0);
  return (
    <section className="card">
      <h2>Range sweep setups <span className="muted small">(video 15 adapted to NSE; analysis only, no orders)</span></h2>
      {rows.length === 0 ? <p className="muted">No opening-range or previous-day sweep closed back inside before the setup cut-off.</p> : <>
        <p className="muted small">Hypothetical results on this sample data: {done.filter((x) => x.outcome === "target").length} target, {done.filter((x) => x.outcome === "stopped").length} stopped,
          {" "}{done.filter((x) => x.outcome === "end_of_day").length} end of day · total {totalR >= 0 ? "+" : ""}{totalR.toFixed(1)}R.</p>
        <table>
          <thead><tr><th>Entry</th><th>Range</th><th>Setup</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th>R:R</th><th>Session</th><th>Sweep vol</th><th>Outcome</th></tr></thead>
          <tbody>
            {rows.map((x) => (
              <tr key={`${x.entry_index}-${x.range_kind}-${x.side}`} onClick={() => onPick(x.entry_index)} style={{ cursor: "pointer" }}>
                <td>{day(x.entry_ts)} {new Date(x.entry_ts).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" })}</td>
                <td>{x.range_kind === "opening_range" ? "Opening range" : "Previous day"} {x.side}</td>
                <td className={x.direction === "bullish" ? "up" : "down"}>{x.direction === "bullish" ? "Long" : "Short"}</td>
                <td className="num">{money(x.entry)}</td><td className="num">{money(x.stop)}</td>
                <td className="num" title={x.next_target !== null ? `Next structural level ${money(x.next_target)} (1:${x.next_rr})` : ""}>{money(x.target)}</td>
                <td className={x.meets_rr ? "up" : ""}>1:{x.rr.toFixed(1)}{x.next_rr !== null && ` (next 1:${x.next_rr.toFixed(1)})`}{x.meets_rr ? " ✓" : ""}</td>
                <td className={`small ${data.sessions.segments.find((g) => g.key === x.segment)?.range_sweeps ? "" : "down"}`}>{segLabel(data, x.entry_index)}</td>
                <td className="small">{x.sweep_volume_ratio.toFixed(1)}x</td>
                <td className={`small ${x.outcome === "target" ? "up" : x.outcome === "stopped" ? "down" : ""}`}>{OUTCOME_TEXT[x.outcome]}{x.result_r !== null && ` (${x.result_r >= 0 ? "+" : ""}${x.result_r.toFixed(1)}R)`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </>}
    </section>
  );
}

// ---- Order flow (video 17) ----
const FLOW_Q = [
  "Balance of buy vs sell orders?", "Absorption?", "Aggressive buy or sell flow?", "Rejection wick?", "Does volume confirm?",
];

function FlowPanel({ data, i }: { data: AnalysisResult; i: number }) {
  const f = data.order_flow.candles[i];
  if (!f) return null;
  const reacts = data.order_flow.reactions.filter((r) => r.touch_index === i);
  const abs = data.order_flow.absorptions.filter((a) => i >= a.start_index && i <= (a.breakout_index ?? a.end_index));
  return <>
    <h3>Order flow (confirmation only)</h3>
    <p className="small">{f.read}{f.levels.length > 0 && <span className="muted"> At: {f.levels.join(" · ")}.</span>}</p>
    {reacts.map((r) => <p key={r.level} className={`small ${r.conflict ? "hint" : ""}`}><b>{r.level}</b> ({r.side}): {r.note}</p>)}
    {abs.map((a) => <p key={a.start_index} className="small"><b>Absorption</b>: {a.note}</p>)}
    <ol className="checklist">
      {f.checklist.map((q, k) => <li key={k}><span className="muted">{FLOW_Q[k]}</span><br />{q}</li>)}
    </ol>
  </>;
}

function FlowRead({ data }: { data: AnalysisResult }) {
  const rs = data.order_flow.reactions;
  const last = rs.at(-1);
  const conflict = [...rs].reverse().find((r) => r.conflict);
  const abs = data.order_flow.absorptions.at(-1);
  if (!last && !abs) return null;
  return (
    <p className="muted small spacing">
      Order flow: {last && <>last key-level test {day(data.candles[last.touch_index].ts)} at <b>{last.level}</b>: {last.approach}{last.outcome !== "pending" && `, ${last.outcome}`}{last.defender_exited && ", defender exited"}.</>}
      {abs && <> Last absorption range {day(data.candles[abs.start_index].ts)}: {abs.status === "forming" ? "still forming" : abs.status.replace("_", " ")}.</>}
      {conflict && <b className="down"> Conflict on {day(data.candles[conflict.touch_index].ts)}: structure expected {conflict.level} to hold, but flow charged into it.</b>}
    </p>
  );
}

// ---- Supply and demand zones (video 18) ----
const SD_CHECK = { aggressive_departure: "Aggressive departure", strong_move: "Strong move", time_at_origin: "Time at origin" } as Record<string, string>;
const SD_OUTCOME = { target: "hit target", stopped: "stopped out", open: "open" } as const;

function ZonesRead({ data }: { data: AnalysisResult }) {
  const last = data.candles.at(-1)?.close;
  if (last === undefined) return null;
  const live = data.zones.filter((z) => z.status !== "invalidated");
  const dem = live.filter((z) => z.kind === "demand" && z.top < last).sort((a, b) => b.top - a.top)[0];
  const sup = live.filter((z) => z.kind === "supply" && z.bottom > last).sort((a, b) => a.bottom - b.bottom)[0];
  const desc = (z: SdZone) => `${money(z.bottom)}–${money(z.top)} (${z.quality}, ${z.status === "tested" ? `${z.visits.length} visit${z.visits.length > 1 ? "s" : ""}` : z.status})`;
  return (
    <p className="muted small spacing">
      Supply / demand: {live.length} live zone{live.length === 1 ? "" : "s"}. Nearest demand below {dem ? <b className="up">{desc(dem)}</b> : "none"} ·
      {" "}nearest supply above {sup ? <b className="down">{desc(sup)}</b> : "none"}.
    </p>
  );
}

function ZoneDetail({ z }: { z: SdZone }) {
  return (
    <div className="swinginfo">
      <p><span className={`badge ${z.direction === "bullish" ? "up" : "down"}`}>{z.kind} zone {money(z.bottom)}–{money(z.top)} · {z.quality} {z.score}/3</span> {z.note}</p>
      <ul className="checklist">
        {z.checks.map((k) => <li key={k.name}>{k.passed ? "✓" : "✗"} <b>{SD_CHECK[k.name] ?? k.name}</b>: {k.detail}</li>)}
      </ul>
      {z.setups.map((s) => (
        <p key={s.entry_index} className="small">
          Visit {s.visit}: {s.confirmation} → {z.direction === "bullish" ? "long" : "short"} at {money(s.entry)}, stop {money(s.stop)} beyond the whole zone
          {s.target !== null ? <>, target {money(s.target)} ({s.target_source}), <b className={s.meets_rr ? "up" : ""}>1:{s.rr?.toFixed(1)}</b></> : ", no target level"}.
          <span className="muted"> Hypothetical: {SD_OUTCOME[s.outcome]}{s.result_r !== null && ` (${s.result_r >= 0 ? "+" : ""}${s.result_r.toFixed(1)}R)`}.</span>
        </p>
      ))}
    </div>
  );
}

// ---- Confluence (video 19) ----
const FACTOR_TEXT = { structure: "HTF structure", level: "Significant level", liquidity: "Liquidity sweep", time: "Session timing", reaction: "Actual reaction" } as const;
const CHECK8: Record<string, string> = {
  htf_structure: "HTF structure", zone_from_bos: "Zone from BOS displacement", nested_ob: "Nested order block", discount: "Discount (below 50% of the impulse)",
  premium: "Premium (above 50% of the impulse)", sweep: "Sweep before the zone", session: "Session", ltf_choch_bos: "LTF CHoCH / BOS in zone", rejection_close: "Rejection close out of the zone",
};
const STEP_ICON = { ok: "✓", wait: "…", warn: "!", "n/a": "–" } as const;
const mark = (s: "met" | "not_met" | "n/a" | boolean | null) => (s === "met" || s === true ? "✓" : s === "n/a" || s === null ? "–" : "✗");

function ConfluencePanel({ data, onPick, showWeak }: { data: AnalysisResult; onPick: (i: number) => void; showWeak: boolean }) {
  const all = data.confluence.setups;
  const rows = [...all].filter((c) => showWeak || c.grade === "A" || c.grade === "B").reverse().slice(0, 15);
  const good = all.filter((c) => c.verdict === "meaningful confluence" && c.result_r !== null);
  const total = good.reduce((a, c) => a + (c.result_r ?? 0), 0);
  return (
    <section className="card">
      <h2>Confluence <span className="muted small">(video 19; analysis only, no orders)</span></h2>
      <h3>6-step workflow, now</h3>
      <ol className="checklist">
        {data.confluence.workflow.map((w) => (
          <li key={w.step}><b className={w.status === "ok" ? "up" : w.status === "warn" ? "down" : ""}>{STEP_ICON[w.status]} {w.title}</b>: {w.detail}</li>
        ))}
      </ol>
      <h3>Setups at zones {showWeak ? "" : <span className="muted small">(grade A / B; tick "Also weak confluence" for all)</span>}</h3>
      <p className="muted small">{all.length} confirmed zone tests scored; {all.filter((c) => c.verdict === "meaningful confluence").length} meaningful (3+ independent factors, at most one reducer, not against the higher timeframe).
        {good.length > 0 && <> Hypothetical result of those: {total >= 0 ? "+" : ""}{total.toFixed(1)}R over {good.length}.</>}</p>
      {rows.length === 0 ? <p className="muted">No setup with meaningful confluence yet.</p> : (
        <table>
          <thead><tr><th>Entry</th><th>Zone</th><th>Setup</th><th>Factors</th><th>Location</th><th>Grade</th><th>Reducers</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th>R:R</th><th>Outcome</th></tr></thead>
          <tbody>
            {rows.map((c) => (
              <tr key={`${c.zone_kind}-${c.zone_id}-${c.entry_index}`} onClick={() => onPick(c.entry_index)} style={{ cursor: "pointer" }} title={c.note}>
                <td>{day(c.entry_ts)}</td>
                <td className="small">{c.zone_kind} {money(c.bottom)}–{money(c.top)}</td>
                <td className={c.direction === "bullish" ? "up" : "down"}>{c.direction === "bullish" ? "long" : "short"}</td>
                <td className="small">{c.factors.map((f) => `${mark(f.status)}`).join(" ")} ({c.met}/{c.applicable})</td>
                <td className={`small ${locTone(c)}`}>{c.location ?? "—"}{c.position_pct !== null ? ` ${c.position_pct.toFixed(0)}%` : ""}</td>
                <td className={c.grade === "A" || c.grade === "B" ? "up" : "down"}><b>{c.grade}</b> <span className="small">{c.verdict === "cut size or pass" ? "cut size or pass" : ""}</span></td>
                <td className="small">{c.reducers.length || ""}</td>
                <td className="num">{money(c.entry)}</td><td className="num">{money(c.stop)}</td>
                <td className="num" title={c.target_source ?? ""}>{c.target !== null ? money(c.target) : "—"}</td>
                <td className={c.meets_rr ? "up" : ""}>{c.rr !== null ? `1:${c.rr.toFixed(1)}${c.meets_rr ? " ✓" : ""}` : "—"}</td>
                <td className={`small ${c.outcome === "target" ? "up" : c.outcome === "stopped" ? "down" : ""}`}>{c.outcome === "open" ? "open" : c.outcome === "target" ? "target" : "stopped"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted small">Factors column: structure · level · liquidity · time · reaction (– = not applicable; session timing is not used on 4H / Daily).</p>
    </section>
  );
}

function ConfluenceDetail({ c }: { c: ConfluenceSetup }) {
  return (
    <div className="swinginfo">
      <p><span className={`badge ${c.grade === "A" || c.grade === "B" ? "up" : "down"}`}>Confluence {c.grade} · {c.met}/{c.applicable} independent factors</span>{" "}
        <b className={c.verdict === "meaningful confluence" ? "up" : "down"}>{c.verdict}</b>. {c.note}</p>
      <ul className="checklist">
        {c.factors.map((f) => <li key={f.key}>{mark(f.status)} <b>{FACTOR_TEXT[f.key]}</b>: {f.detail}</li>)}
      </ul>
      <p className="muted small">The video's 8-factor checklist ({c.direction === "bullish" ? "bullish" : "bearish mirror"}):</p>
      <ul className="checklist">
        {c.checklist.map((q) => <li key={q.name}>{mark(q.passed)} <b>{CHECK8[q.name] ?? q.name}</b>: {q.detail}</li>)}
      </ul>
      <p className="muted small">Premium / discount, the video's 5 questions (video 24):</p>
      <ul className="checklist">
        {c.pd_checklist.map((q) => <li key={q.name}>{mark(q.passed)} <b>{PD_Q[q.name] ?? q.name}</b>: {q.detail}</li>)}
      </ul>
      {c.break_verdict && <p className={`small ${c.break_verdict === "mixed" ? "down" : ""}`}>Last key-level break before the entry (video 28): {c.break_verdict} at {money(c.break_level!)}.</p>}
      {c.amd_note && <p className="small">{c.amd_note}</p>}
      {c.ote_note && <p className="small">{c.ote_note}</p>}
      {c.inducement_level !== null && <p className={`small ${c.inducement_swept ? "up" : "down"}`}>Inducement (video 25): {c.inducement_swept ? `the bait at ${money(c.inducement_level)} was swept before price reached this zone.` : `this zone sits on the bait at ${money(c.inducement_level)}; a better zone is beyond it.`}</p>}
      {c.reducers.length > 0 && <p className="small down">Reducers: {c.reducers.join(" ")}</p>}
      <p className="small">Entry {money(c.entry)}, stop {money(c.stop)} beyond the whole zone and sweep wick
        {c.target !== null ? <>, target {money(c.target)} ({c.target_source}), <b className={c.meets_rr ? "up" : ""}>1:{c.rr?.toFixed(1)}</b></> : ", no target level"}.</p>
    </div>
  );
}

// ---- Premium vs discount (video 24) ----
const PD_Q: Record<string, string> = {
  trend: "1. Trend on the main timeframe", range_from_latest_impulse: "2. Range from the latest impulse that broke structure",
  correct_half: "3. Price in the correct half", zone_in_half: "4. Valid zone inside that half", sweep_and_reaction: "5. Liquidity swept, price reacted",
};
const locTone = (c: ConfluenceSetup) => !c.location ? "" : c.location === (c.direction === "bullish" ? "discount" : "premium") ? "up" : c.location === "straddles" ? "" : "down";

function PremiumDiscountPanel({ data }: { data: AnalysisResult }) {
  const pd = data.premium_discount, st = pd.state, r = pd.current;
  const tone = st.verdict === "wait" ? "" : "up";
  const weighted = (xs: { pd_location: string | null; pd_weight: string | null; direction: string }[]) =>
    xs.filter((x) => x.pd_weight === "high").length;
  const liveOb = data.order_blocks.filter((o) => o.valid && o.status !== "invalidated");
  const liveZ = data.zones.filter((z) => z.status !== "invalidated");
  return (
    <section className="card">
      <h2>Premium vs discount <span className="muted small">(video 24; analysis only, no orders)</span></h2>
      <div className="stats">
        <div className="stat"><div className="k">Filter now</div><div className={`v ${tone}`}>{st.verdict}</div></div>
        <div className="stat"><div className="k">Price in</div><div className={`v ${st.half === "discount" ? "up" : st.half === "premium" ? "down" : ""}`}>{st.half ?? "no range"}{st.position_pct !== null ? ` (${st.position_pct.toFixed(0)}%)` : ""}</div></div>
        {r && <div className="stat"><div className="k">{r.direction} leg ({r.source})</div><div className="v">{money(r.low)} – {money(r.high)}</div></div>}
        {r && <div className="stat"><div className="k">Equilibrium 50%</div><div className="v">{money(r.equilibrium)}</div></div>}
        {st.candles_since_update !== null && <div className="stat"><div className="k">Range drawn</div><div className="v">{st.candles_since_update} candles ago</div></div>}
      </div>
      <p className="small">{st.reason}</p>
      <h3>Pre-trade 5-question checklist <span className="muted small">(any "no" = wait)</span></h3>
      <ol className="checklist">
        {st.checklist.map((q) => <li key={q.question}>{mark(q.passed)} <b>{q.question}</b> {q.detail}</li>)}
      </ol>
      {st.warnings.length > 0 && <>
        <h3>Watch out</h3>
        <ul className="checklist">{st.warnings.map((w) => <li key={w} className="down">! {w}</li>)}</ul>
      </>}
      <p className="muted small">
        Zone weight by location: {weighted(liveOb)} of {liveOb.length} live order blocks and {weighted(liveZ)} of {liveZ.length} live supply/demand zones
        formed in the correct half of a range pointing their way (high weight). A confluence setup whose zone sits in the wrong half gets a reducer and is marked "cut size or pass".
        The range redraws on every BOS (and on a CHoCH that confirms a reversal); {pd.ranges.length} ranges in this window.
      </p>
    </section>
  );
}

// ---- Inducement (video 25) ----
const IND_STATE: Record<string, string> = {
  no_poi: "no real zone", no_inducement: "no inducement, no entry", waiting_sweep: "wait for the sweep", swept_waiting_poi: "swept: wait for the zone",
  at_poi: "at the zone: wait for a reaction", entry: "entry (all 3 steps done)", invalidated: "zone failed", missed: "ran without a sweep (missed)",
};

function InducementPanel({ data }: { data: AnalysisResult }) {
  const ind = data.inducement, cur = ind.current;
  const done = ind.setups.filter((s) => s.state === "entry" && s.result_r !== null);
  const total = done.reduce((a, s) => a + (s.result_r ?? 0), 0);
  const steps = cur ? [
    ["Inducement swept", cur.swept_index !== null], ["Price at the real zone", cur.poi_index !== null], ["Reaction (close back out)", cur.state === "entry"],
  ] as const : [];
  return (
    <section className="card">
      <h2>Inducement <span className="muted small">(video 25; no inducement, no entry)</span></h2>
      <div className="stats">
        <div className="stat"><div className="k">Now</div><div className={`v ${cur?.state === "entry" ? "up" : ""}`}>{cur ? IND_STATE[cur.state] : "no live range"}</div></div>
        {cur?.poi_top != null && <div className="stat"><div className="k">Real zone ({cur.poi_kind})</div><div className="v">{money(cur.poi_bottom!)} – {money(cur.poi_top)}</div></div>}
        {cur?.inducement_level != null && <div className="stat"><div className="k">Inducement</div><div className="v">{money(cur.inducement_level)}</div></div>}
        {done.length > 0 && <div className="stat"><div className="k">Golden-rule entries (hypothetical)</div><div className={`v ${total >= 0 ? "up" : "down"}`}>{total >= 0 ? "+" : ""}{total.toFixed(1)}R over {done.length}</div></div>}
      </div>
      {cur && <p className="small">{cur.note}</p>}
      {steps.length > 0 && <p className="small">{steps.map(([t, ok], k) => <span key={t}>{k > 0 && " → "}<b className={ok ? "up" : "muted"}>{ok ? "✓" : "…"} {t}</b></span>)}</p>}
      <h3>Pre-trade 5-question inducement checklist</h3>
      <ol className="checklist">{ind.checklist.map((q) => <li key={q.question}>{mark(q.passed)} <b>{q.question}</b> {q.detail}</li>)}</ol>
      {ind.warnings.length > 0 && <><h3>Watch out</h3><ul className="checklist">{ind.warnings.map((w) => <li key={w} className="down">! {w}</li>)}</ul></>}
      <p className="muted small">Five signs of bait: first pullback after the BOS, too obvious (textbook swing or 3rd trendline touch), in premium, a better untouched zone beyond it, equal lows. 2+ signs and a real zone behind it = inducement (IDM on the chart). {ind.inducements.filter((i) => i.labelled).length} labelled in this window.</p>
    </section>
  );
}

// ---- Sweep vs real breakout (video 28) ----
const BREAK_VERDICT: Record<string, string> = { sweep: "sweep (rejection)", breakout: "real breakout (acceptance)", mixed: "mixed: pass", developing: "developing" };
const SIGN_NAME: Record<string, string> = { close: "Close", follow_through: "Follow-through", displacement: "Displacement & volume", context: "Context", timing: "Timing" };
const LEAN_MARK: Record<string, string> = { rejection: "✗ sweep", acceptance: "✓ breakout", neutral: "– neutral", pending: "… pending" };
const SETUP_STATE: Record<string, string> = { waiting_choch: "wait for the CHoCH", waiting_fvg: "wait for the pullback into the FVG", waiting_retest: "wait for the retest", entry: "entry", missed: "missed / failed" };

function BreaksPanel({ data }: { data: AnalysisResult }) {
  const br = data.breaks;
  const [pick, setPick] = useState<number | null>(null);
  const list = [...br.breaks].reverse();
  const cur = list.find((b) => b.id === pick) ?? list[0];
  const counts = br.breaks.reduce((a, b) => ({ ...a, [b.verdict]: (a[b.verdict] ?? 0) + 1 }), {} as Record<string, number>);
  const done = br.breaks.filter((b) => b.setup?.result_r != null);
  const total = done.reduce((a, b) => a + (b.setup!.result_r ?? 0), 0);
  return (
    <section className="card">
      <h2>Sweep or real breakout? <span className="muted small">(video 28; never trade the break, trade the reaction to it)</span></h2>
      <div className="stats">
        {(["sweep", "breakout", "mixed", "developing"] as const).map((v) => <div key={v} className="stat"><div className="k">{BREAK_VERDICT[v]}</div><div className="v">{counts[v] ?? 0}</div></div>)}
        {done.length > 0 && <div className="stat"><div className="k">Retest / reversal entries (hypothetical)</div><div className={`v ${total >= 0 ? "up" : "down"}`}>{total >= 0 ? "+" : ""}{total.toFixed(1)}R over {done.length}</div></div>}
      </div>
      {!cur ? <p className="muted">No key level taken in this window.</p> : (
        <>
          <label className="small">Break
            <select value={cur.id} onChange={(e) => setPick(Number(e.target.value))}>
              {list.map((b) => <option key={b.id} value={b.id}>{day(b.ts)}: {b.side === "up" ? "above" : "below"} {b.pool_kind === "equal" ? "equal " + (b.side === "up" ? "highs" : "lows") : "swing " + (b.side === "up" ? "high" : "low")} {money(b.level)} → {BREAK_VERDICT[b.verdict]}</option>)}
            </select></label>
          <p className="small"><b className={cur.verdict === "breakout" ? "up" : cur.verdict === "sweep" ? "down" : "muted"}>{BREAK_VERDICT[cur.verdict]}</b> ({cur.acceptance} acceptance, {cur.rejection} rejection). {cur.plan}</p>
          <table className="small">
            <thead><tr><th>Sign</th><th>Leans</th><th>What happened</th></tr></thead>
            <tbody>{cur.signs.map((s) => (
              <tr key={s.key}><td>{SIGN_NAME[s.key]}</td><td className={s.lean === "acceptance" ? "up" : s.lean === "rejection" ? "down" : "muted"}>{LEAN_MARK[s.lean]}</td><td>{s.detail}</td></tr>
            ))}</tbody>
          </table>
          {cur.setup && (
            <p className="small"><b>{cur.setup.kind === "retest" ? "Retest entry" : "Reversal entry"}: {SETUP_STATE[cur.setup.state]}.</b> {cur.setup.note}
              {cur.setup.result_r != null && <> Result: <b className={cur.setup.result_r > 0 ? "up" : "down"}>{cur.setup.result_r > 0 ? "+" : ""}{cur.setup.result_r}R</b>.</>}
              {cur.setup.cash_note && <span className="muted"> {cur.setup.cash_note}</span>}</p>
          )}
          {cur.mistakes.length > 0 && <ul className="checklist">{cur.mistakes.map((m) => <li key={m} className="down">! {m}</li>)}</ul>}
        </>
      )}
      <h3>The 5-question break checklist</h3>
      <ol className="checklist">{br.checklist.map((q) => <li key={q}>{q}</li>)}</ol>
      <p className="muted small">Mostly acceptance = breakout: wait for the retest. Mostly rejection = sweep: enter the other way after a CHoCH. Mixed = pass. A buy plan can carry the verdict (Trade management tab); the risk gate refuses mixed or developing breaks, buying a swept high and fading a real breakdown.</p>
      <h3>Four mistakes</h3>
      <ol className="checklist">{br.mistakes.map((m) => <li key={m}>{m}</li>)}</ol>
    </section>
  );
}

// ---- Breaker and mitigation blocks (video 26) ----
const BK_Q: Record<string, string> = {
  displacement_break: "1. Structure broken with strong displacement", old_ob: "2. The old order block that failed", prior_sweep: "3. Sweep before the break (breaker)",
  discount: "4. Zone in discount", premium: "4. Zone in premium", inducement_swept: "5. Inducement swept on the pullback", first_return: "6. First return to the zone",
  reaction: "7. Confirming reaction in the zone", stop_and_rr: "8. Stop beyond the zone, solid R:R",
};

function BreakerPanel({ data }: { data: AnalysisResult }) {
  const all = data.breakers.breakers;
  const live = all.filter((b) => b.status !== "invalidated");
  const setups = all.flatMap((b) => b.setups.map((s) => ({ b, s }))).sort((x, y) => y.s.entry_index - x.s.entry_index);
  const latest = setups[0];
  const taken = setups.filter(({ s }) => s.verdict !== "pass" && s.result_r !== null);
  const total = taken.reduce((a, { s }) => a + (s.result_r ?? 0) * s.size_factor, 0);
  return (
    <section className="card">
      <h2>Breaker and mitigation blocks <span className="muted small">(video 26; failed order blocks that flipped)</span></h2>
      <p className="small">{live.length} live: {live.filter((b) => b.kind === "breaker").length} breaker(s) (sweep before the break, stronger), {live.filter((b) => b.kind === "mitigation").length} mitigation block(s) (no sweep, half size).
        {taken.length > 0 && <> Takes so far: {total >= 0 ? "+" : ""}{total.toFixed(1)}R over {taken.length} (mitigation at half size).</>}</p>
      {live.length > 0 && (
        <table>
          <thead><tr><th>Type</th><th>Zone</th><th>Break</th><th>Displacement</th><th>Touches</th><th>Status</th></tr></thead>
          <tbody>{live.slice(-6).reverse().map((b) => (
            <tr key={b.id}><td className={b.direction === "bullish" ? "up" : "down"}>{b.kind === "breaker" ? "Breaker" : "Mitigation"} {b.direction === "bullish" ? "+" : "−"}</td>
              <td className="small">{money(b.bottom)}–{money(b.top)}</td><td className="small">{b.break_kind} {day(data.candles[b.break_index].ts)}</td>
              <td className={`small ${b.displacement ? "up" : "down"}`}>{b.displacement ? "yes" : "weak"}</td><td>{b.touches.length}</td><td className="small">{b.status}</td></tr>
          ))}</tbody>
        </table>
      )}
      {latest && <>
        <h3>Latest return: {latest.b.kind} {day(latest.s.entry_ts)} <span className={latest.s.verdict === "pass" ? "down" : "up"}>{latest.s.verdict}</span> (grade {latest.s.grade})</h3>
        <ol className="checklist">{latest.s.checklist.map((q) => <li key={q.name}>{mark(q.passed)} <b>{BK_Q[q.name] ?? q.name}</b>: {q.detail}</li>)}</ol>
        <p className="small">Entry {money(latest.s.entry)}, stop {money(latest.s.stop)}{latest.s.target !== null ? <>, target {money(latest.s.target)} ({latest.s.target_source}), 1:{latest.s.rr?.toFixed(1)}</> : ", no target level"}. {latest.s.note}</p>
      </>}
      {data.breakers.warnings.length > 0 && <><h3>Watch out</h3><ul className="checklist">{data.breakers.warnings.map((w) => <li key={w} className="down">! {w}</li>)}</ul></>}
    </section>
  );
}

// ---- Power of 3 / AMD (video 29) ----
const AMD_STATE: Record<string, string> = {
  no_bias: "no bias: no trade", accumulating: "accumulation: mark it, don't trade inside", waiting_manipulation: "wait for the manipulation",
  manipulating: "manipulation under way: wait for the close back inside", waiting_confirmation: "wait for CHoCH + FVG", waiting_entry: "wait for the FVG pullback",
  entry: "entry", invalidated: "invalidated: it was the real move", no_manipulation: "ran without manipulation: don't chase", missed: "missed",
};

function AmdPanel({ data }: { data: AnalysisResult }) {
  const a = data.amd;
  const [pick, setPick] = useState<string | null>(null);
  if (!a.parent) return null;
  const list = [...a.periods].reverse();
  const cur = list.find((p) => p.key === pick) ?? list[0];
  const word = a.parent === "1w" ? "week" : "day";
  const done = a.periods.filter((p) => p.result_r != null);
  const total = done.reduce((s, p) => s + (p.result_r ?? 0), 0);
  const clean = a.periods.filter((p) => p.candle?.clean).length, closed = a.periods.filter((p) => p.candle).length;
  return (
    <section className="card">
      <h2>Power of 3 (AMD) <span className="muted small">(video 29; the {word} candle: the wick is the trap, the body is the real move)</span></h2>
      <div className="stats">
        <div className="stat"><div className="k">Clean AMD {word}s</div><div className="v">{clean} of {closed}</div></div>
        {done.length > 0 && <div className="stat"><div className="k">AMD entries (hypothetical)</div><div className={`v ${total >= 0 ? "up" : "down"}`}>{total >= 0 ? "+" : ""}{total.toFixed(1)}R over {done.length}</div></div>}
      </div>
      {cur && (
        <>
          <label className="small">{word === "week" ? "Week" : "Day"}
            <select value={cur.key} onChange={(e) => setPick(e.target.value)}>
              {list.map((p) => <option key={p.key} value={p.key}>{p.key}: bias {p.bias} → {AMD_STATE[p.state] ?? p.state}</option>)}
            </select></label>
          <table className="small"><tbody>
            <tr><td>Bias first</td><td className={cur.bias === "bullish" ? "up" : cur.bias === "bearish" ? "down" : "muted"}>{cur.bias}</td><td>{cur.bias_reasons.join("; ")}</td></tr>
            <tr><td>{word === "week" ? "Weekly" : "Daily"} open</td><td>{money(cur.open)}</td><td>{cur.bias === "bullish" ? "Best buys form below it." : cur.bias === "bearish" ? "Best sells form above it." : ""}</td></tr>
            <tr><td>Accumulation</td><td>{money(cur.accum_low)}–{money(cur.accum_high)}</td><td>{cur.accum_tight ? "tight" : "wide"} ({cur.accum_ratio} avg candle ranges). Don't trade inside.</td></tr>
            <tr><td>Manipulation</td><td>{cur.manipulation_extreme != null ? money(cur.manipulation_extreme) : "–"}</td><td>{cur.manipulation_index == null ? "Not yet." : `${day(data.candles[cur.manipulation_index].ts)}${cur.beyond_open ? ", beyond the open" : ""}${cur.back_inside_index != null ? `, closed back inside ${day(data.candles[cur.back_inside_index].ts)}` : ""}.`}</td></tr>
            <tr><td>Distribution</td><td>{cur.fvg ? `FVG ${money(cur.fvg[0])}–${money(cur.fvg[1])}` : "–"}</td><td>{cur.choch_index != null ? `CHoCH ${day(data.candles[cur.choch_index].ts)}.` : "No CHoCH yet."}</td></tr>
          </tbody></table>
          <p className="small"><b>{AMD_STATE[cur.state] ?? cur.state}.</b> {cur.note}
            {cur.result_r != null && <> Result: <b className={cur.result_r > 0 ? "up" : "down"}>{cur.result_r > 0 ? "+" : ""}{cur.result_r}R</b>.</>}
            {cur.cash_note && <span className="muted"> {cur.cash_note}</span>}</p>
          {cur.candle && <p className="small muted">The {word}'s candle: {cur.candle.path}. {cur.candle.note}</p>}
        </>
      )}
      <h3>The 6-step AMD plan (swing: the week)</h3>
      <ol className="checklist">{a.plan.map((q) => <li key={q}>{q}</li>)}</ol>
      <h3>Four mistakes</h3>
      <ol className="checklist">{a.mistakes.map((m) => <li key={m}>{m}</li>)}</ol>
    </section>
  );
}

// ---- Optimal Trade Entry (video 30) ----
const OTE_STATE: Record<string, string> = {
  forming: "leg still forming", waiting: "waiting for the pullback into the zone", entry: "entry", missed: "missed: let it go",
  shallow: "shallow reversal: not an OTE", invalidated: "invalidated: broke the origin", against_bias: "against the trend: not traded",
};
const OTE_FACTOR: Record<string, string> = { fvg: "FVG in the zone", order_block: "Order block in the zone", period_open: "Right side of the week / day open", session: "Active session" };
const OTE_OUTCOME: Record<string, string> = { open: "open", t1_open: "T1 hit, rest running at breakeven", t1_then_be: "T1 hit, rest out at breakeven", final: "final target hit", stopped: "stopped" };

function OtePanel({ data }: { data: AnalysisResult }) {
  const o = data.ote;
  const [pick, setPick] = useState<number | null>(null);
  const list = [...o.setups].reverse();
  const cur = list.find((s) => s.id === pick) ?? list.find((s) => s.state === "entry" || s.state === "waiting") ?? list[0];
  const done = o.setups.filter((s) => s.result_r != null);
  const total = done.reduce((a, s) => a + (s.result_r ?? 0), 0);
  return (
    <section className="card">
      <h2>Optimal Trade Entry (OTE) <span className="muted small">(video 30; 62–79% of a leg that swept, displaced and broke structure; 70.5% the sweet spot)</span></h2>
      <div className="stats">
        <div className="stat"><div className="k">Qualifying legs</div><div className="v">{o.setups.length}</div></div>
        <div className="stat"><div className="k">With the trend</div><div className="v">{o.setups.filter((s) => s.bias !== "against").length}</div></div>
        {done.length > 0 && <div className="stat"><div className="k">OTE entries (hypothetical, half at T1)</div><div className={`v ${total >= 0 ? "up" : "down"}`}>{total >= 0 ? "+" : ""}{total.toFixed(1)}R over {done.length}</div></div>}
      </div>
      {!cur ? <p className="muted">No qualifying leg (sweep + displacement + break of structure) in this window. No leg, no fib.</p> : (
        <>
          <label className="small">Leg
            <select value={cur.id} onChange={(e) => setPick(Number(e.target.value))}>
              {list.map((s) => <option key={s.id} value={s.id}>{day(data.candles[s.end_index].ts)}: {s.direction} {money(s.origin)} → {money(s.extreme)} → {OTE_STATE[s.state]}</option>)}
            </select></label>
          <table className="small"><tbody>
            <tr><td>Leg (wick to wick)</td><td>{money(cur.origin)} → {money(cur.extreme)}</td><td>Sweep {day(data.candles[cur.sweep_index].ts)}, {cur.break_kind} {day(data.candles[cur.break_index].ts)}, {cur.leg_ranges} average candle ranges.</td></tr>
            <tr><td>Levels</td><td colSpan={2}>50% {money(cur.levels["50"])} · <b>62% {money(cur.levels["62"])} · 70.5% {money(cur.levels["70.5"])} · 79% {money(cur.levels["79"])}</b></td></tr>
            <tr><td>Bias</td><td className={cur.bias === "aligned" ? "up" : cur.bias === "against" ? "down" : "muted"}>{cur.bias}</td><td>Higher timeframe {cur.htf_trend ?? "n/a"}.</td></tr>
            {cur.factors.map((f) => <tr key={f.key}><td>{OTE_FACTOR[f.key]}</td><td>{mark(f.met)}</td><td>{f.detail}</td></tr>)}
            <tr><td>Plan</td><td colSpan={2}>Entry {cur.entry != null ? money(cur.entry) : `limit ${money(cur.limit_entry)}`} ({cur.entry_mode === "limit" ? "70.5% limit" : "CHoCH inside the zone"}), stop {money(cur.stop)} beyond the origin,
              T1 {money(cur.t1)}{cur.r_t1 != null ? ` (${cur.r_t1}R)` : ""}{cur.final != null ? `, final ${money(cur.final)} (${cur.r_final}R, ${cur.final_source})` : ", no final target"}.</td></tr>
          </tbody></table>
          <p className="small"><b>{OTE_STATE[cur.state]}{cur.quality === "high" ? "" : " (thin confluence)"}.</b> {cur.note}
            {cur.state === "entry" && <> Outcome: {OTE_OUTCOME[cur.outcome]}{cur.result_r != null && <>, <b className={cur.result_r > 0 ? "up" : cur.result_r < 0 ? "down" : ""}>{cur.result_r > 0 ? "+" : ""}{cur.result_r}R</b></>}.</>}
            {cur.cash_note && <span className="muted"> {cur.cash_note}</span>}</p>
        </>
      )}
      <h3>The 7-step OTE checklist</h3>
      <ol className="checklist">{o.checklist.map((q) => <li key={q}>{q}</li>)}</ol>
      <p className="muted small">A buy plan can carry the leg (Trade management tab): the risk gate then refuses a buy above the 62% level and a stop that isn't beyond the origin.</p>
      <h3>Four mistakes</h3>
      <ol className="checklist">{o.mistakes.map((m) => <li key={m}>{m}</li>)}</ol>
    </section>
  );
}

// ---- The 7-stage entry model (video 31) ----
const STAGE_MARK = { pass: "✓", fail: "✗", skipped: "·" } as const;

function StagePanel({ data, params }: { data: AnalysisResult; params: Record<string, unknown> }) {
  const m = data.seven_stage;
  const list = [...m.setups].reverse();
  const [pick, setPick] = useState<number | null>(null);
  const [bt, setBt] = useState<StageBacktest | null>(null);
  const [busy, setBusy] = useState(false);
  const [ms, setMs] = useState<ModelStatus | null>(null);
  useEffect(() => { api.modelStatus().then(setMs).catch(() => {}); }, []);
  const cur = list.find((s) => s.id === pick) ?? list.find((s) => s.first_failed === null) ?? list[0];
  const order = ["bias", "levels", "time", "trap", "confirmation", "entry", "risk"];
  const ro = bt?.stats ?? m.rollout;
  return (
    <section className="card">
      <h2>7-stage entry model <span className="muted small">(video 31; each stage is a hard filter: the first failure stops the trade)</span></h2>
      <div className="stats">
        <div className="stat"><div className="k">Sweeps checked</div><div className="v">{m.setups.length}</div></div>
        <div className="stat"><div className="k">All 7 passed</div><div className="v up">{m.stage_counts.all_passed ?? 0}</div></div>
        <div className="stat"><div className="k">Rules version</div><div className="v">{m.rules_version}</div></div>
      </div>
      <table className="small"><thead><tr><th>Stopped at</th>{order.map((k) => <th key={k} className="num">{k}</th>)}</tr></thead>
        <tbody><tr><td>setups</td>{order.map((k) => <td key={k} className="num">{m.stage_counts[k] ?? 0}</td>)}</tr></tbody></table>
      {!cur ? <p className="muted">No liquidity sweep in this window: nothing to check. Slow days are for sitting on your hands.</p> : (
        <>
          <label className="small">Setup
            <select value={cur.id} onChange={(e) => setPick(Number(e.target.value))}>
              {list.map((s) => <option key={s.id} value={s.id}>{day(data.candles[s.sweep_index].ts)}: {s.direction}, {s.first_failed ? `stopped at ${s.first_failed}` : "all 7 passed"}</option>)}
            </select></label>
          <table className="small"><tbody>
            {cur.stages.map((st) => (
              <tr key={st.stage}><td>{st.title}</td><td className={st.status === "pass" ? "up" : st.status === "fail" ? "down" : "muted"}>{STAGE_MARK[st.status]}</td><td className={st.status === "skipped" ? "muted" : ""}>{st.detail}</td></tr>
            ))}
          </tbody></table>
          <p className="small"><b>{cur.first_failed ? `Sit on your hands: ${cur.blocker}` : "All 7 stages passed."}</b> {cur.note}
            {cur.result_r != null && <> Result: <b className={cur.result_r > 0 ? "up" : cur.result_r < 0 ? "down" : ""}>{cur.result_r > 0 ? "+" : ""}{cur.result_r}R</b>.</>}
            {cur.cash_note && <span className="muted"> {cur.cash_note}</span>}</p>
          <p className="muted small">{cur.first_failed ? `A plan for this setup would carry ${cur.passed}/7 stages (failed: ${cur.first_failed}): the risk gate refuses it.`
            : `To trade it, write a plan on the Trade management tab labelled "7-stage model" with 7/7 stages and rules version ${m.rules_version}. The stage record stays on the journal row.`}</p>
        </>
      )}
      <h3>Rollout: judge it over {ro.target} setups</h3>
      <div className="stats">
        <div className="stat"><div className="k">Setups (all 7)</div><div className="v">{ro.setups} / {ro.target}</div></div>
        <div className="stat"><div className="k">Win rate</div><div className="v">{ro.win_rate == null ? "–" : `${ro.win_rate}%`}</div></div>
        <div className="stat"><div className="k">Expectancy</div><div className={`v ${(ro.expectancy_r ?? 0) >= 0 ? "up" : "down"}`}>{ro.expectancy_r == null ? "–" : `${ro.expectancy_r}R`}</div></div>
        <div className="stat"><div className="k">Total / max drawdown</div><div className="v">{ro.total_r}R / {ro.max_drawdown_r}R</div></div>
      </div>
      <p className="small">{bt ? `Scan of ${bt.symbols.join(", ")} on ${bt.interval}: ` : "This chart only: "}{ro.note} {bt?.note}</p>
      <button disabled={busy} onClick={async () => { setBusy(true); try { setBt(await api.stageBacktest({ ...params, bars: 1000 })); } finally { setBusy(false); } }}>{busy ? "Scanning…" : "Scan the watchlist for the first 50 setups"}</button>
      {ms && <p className="small">Live: {ms.frozen_version ? `rules frozen at ${ms.frozen_version}, ${ms.trades_on_version} of ${ms.freeze_trades} trades on it` : "no 7-stage trade yet"}; risk now <b>{ms.risk_pct_now}%</b>. {ms.note}</p>}
      <ol className="checklist small">{m.rollout_plan.map((q) => <li key={q}>{q}</li>)}</ol>
      <h3>Four mistakes that break it</h3>
      <ol className="checklist">{m.mistakes.map((q) => <li key={q}>{q}</li>)}</ol>
    </section>
  );
}
