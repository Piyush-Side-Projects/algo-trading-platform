// Multi-timeframe analysis (video 16): Higher = context only, Medium = zones only, Lower = entry only.
import { useEffect, useMemo, useState } from "react";
import type { SeriesMarker, Time } from "lightweight-charts";
import { api } from "../api";
import StructureChart, { toTime, type Layers } from "../components/StructureChart";
import type { Zone } from "../components/zones";
import { day, money } from "../format";
import type { AnalysisParamSpecs, AnalysisResult, MtfResult, MtfSetup, Quote, Trend } from "../types";
import { Check, DEFAULT_LAYERS, ParamGroup, defaults } from "./Analysis";

const PRESETS: Record<string, { label: string; tiers: [string, string, string]; lowers: string[] }> = {
  swing: { label: "Swing (Weekly / Daily / 4H), default", tiers: ["1w", "1d", "4h"], lowers: ["4h"] },
  intraday: { label: "Intraday (Daily / 4H / 1H or 15m), secondary", tiers: ["1d", "4h", "1h"], lowers: ["1h", "15m"] },
  scalp: { label: "Scalp (4H / 1H / 15m or 5m), secondary", tiers: ["4h", "1h", "15m"], lowers: ["15m", "5m"] },
  custom: { label: "Custom", tiers: ["1d", "1h", "15m"], lowers: [] },
};
const ALL_TF = ["1w", "1d", "4h", "1h", "15m", "5m"];
const TF_LABEL: Record<string, string> = { "1w": "Weekly", "1d": "Daily", "4h": "4H", "1h": "1H", "15m": "15m", "5m": "5m" };

const OFF = Object.fromEntries(Object.keys(DEFAULT_LAYERS.patterns).map((p) => [p, false])) as Layers["patterns"];
const BASE: Layers = {
  ...DEFAULT_LAYERS, patterns: OFF, internalSwings: false, internalEvents: false, realignments: false, confirmation: false,
  activePools: false, takenPools: false, sweeps: false, roundNumbers: false, obCandidates: false, usedOrderBlocks: false,
  usedFvgs: false, weakFvgs: true, confluence: false, volumeProfile: false, volumeTags: false, sessions: false, openingRange: false,
  prevDay: false, sweepSetups: false, pullbacks: false, absorption: false, flowReactions: false, commitment: false,
  sdZones: false, usedSdZones: false, sdSetups: false, cfGrades: false, cfAll: false,
};
// One job per chart: the higher chart shows context, the medium chart zones, the lower chart entries.
const LAYERS: Record<"higher" | "medium" | "lower", Layers> = {
  higher: { ...BASE, externalSwings: true, externalEvents: true, orderBlocks: true, fvgs: true },
  medium: { ...BASE, externalSwings: true, externalEvents: true, orderBlocks: true, fvgs: true },
  lower: { ...BASE, externalSwings: false, externalEvents: true, orderBlocks: false, fvgs: false },
};

const tone = (t: Trend | null) => (t === "bullish" ? "up" : t === "bearish" ? "down" : "");

export default function Mtf() {
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [symbol, setSymbol] = useState("");
  const [preset, setPreset] = useState("swing");
  const [lower, setLower] = useState("4h");
  const [custom, setCustom] = useState<[string, string, string]>(["1d", "1h", "15m"]);
  const [bars, setBars] = useState(300);
  const [specs, setSpecs] = useState<AnalysisParamSpecs | null>(null);
  const [mtfP, setMtfP] = useState<Record<string, number>>({});
  const [showSkipped, setShowSkipped] = useState(true);
  const [data, setData] = useState<MtfResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pinned, setPinned] = useState<number | null>(null);

  useEffect(() => {
    api.watchlist().then((q) => { setQuotes(q); setSymbol(q[0]?.symbol ?? ""); }).catch((e) => setError(String(e)));
    api.analysisParams().then((s) => { setSpecs(s); setMtfP(defaults(s.mtf)); }).catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!symbol || !specs) return;
    setBusy(true);
    const body = preset === "custom" ? { symbol, preset, tiers: custom, bars, mtf: mtfP } : { symbol, preset, lower, bars, mtf: mtfP };
    api.mtf(body).then((r) => { setData(r); setError(""); }).catch((e) => setError(String(e))).finally(() => setBusy(false));
  }, [symbol, preset, lower, custom, bars, mtfP, specs]);

  const pick = (p: string) => { setPreset(p); if (PRESETS[p].lowers.length) setLower(PRESETS[p].tiers[2]); };
  const visible = useMemo(() => (data ? data.setups.filter((s) => showSkipped || s.status === "taken") : []), [data, showSkipped]);
  const overlay = useMemo(() => (data ? lowerOverlay(data, visible) : { zones: [], markers: [] }), [data, visible]);
  const [h, m, l] = data?.tiers ?? PRESETS[preset].tiers;

  return (
    <div className="grid two">
      <section className="card form">
        <h2>Multi-timeframe</h2>
        <label>Symbol
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            {quotes.map((q) => <option key={q.symbol}>{q.symbol}</option>)}
          </select>
        </label>
        <label>Style
          <select value={preset} onChange={(e) => pick(e.target.value)}>
            {Object.entries(PRESETS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        {PRESETS[preset].lowers.length > 1 && (
          <div className="seg wide">
            {PRESETS[preset].lowers.map((x) => <button key={x} className={x === lower ? "active" : ""} onClick={() => setLower(x)}>Entry on {TF_LABEL[x]}</button>)}
          </div>
        )}
        {preset === "custom" && (["Higher", "Medium", "Lower"] as const).map((role, k) => (
          <label key={role}>{role}
            <select value={custom[k]} onChange={(e) => { const c = [...custom] as [string, string, string]; c[k] = e.target.value; setCustom(c); }}>
              {ALL_TF.map((t) => <option key={t} value={t}>{TF_LABEL[t]}</option>)}
            </select>
          </label>
        ))}
        <label>Lower-tier candles <input type="number" min={50} max={2000} value={bars} onChange={(e) => setBars(Number(e.target.value) || 300)} /></label>
        <Check on={showSkipped} set={() => setShowSkipped(!showSkipped)} text="Show skipped setups (tiers not aligned)" />
        {specs && <>
          <ParamGroup title="Multi-timeframe (video 16)" specs={specs.mtf} values={mtfP} set={setMtfP} />
          <button onClick={() => setMtfP(defaults(specs.mtf))}>Reset to defaults</button>
        </>}
        <p className="muted small">All three tiers are built from one price series so their levels line up. The other analysis settings use their defaults here.</p>
      </section>

      <div className="stack">
        <section className="card">
          {error && <p className="error">{error}</p>}
          {busy && !data && <p className="muted">Loading…</p>}
          {data && <>
            <div className="row spread">
              <h2>{data.higher.symbol} <span className="muted">{TF_LABEL[h]} / {TF_LABEL[m]} / {TF_LABEL[l]}</span></h2>
              <div className="row">
                <span className={`badge ${tone(data.current.higher_bias)}`}>Higher {TF_LABEL[h]}: {data.current.higher_bias ?? "n/a"}</span>
                <span className={`badge ${tone(data.current.medium_trend)}`}>Medium {TF_LABEL[m]}: {data.current.medium_trend ?? "n/a"}</span>
                <span className={`badge ${tone(data.current.lower_trend)}`}>Lower {TF_LABEL[l]}: {data.current.lower_trend}</span>
                <span className={`badge ${data.current.score === 3 ? "up" : data.current.score <= 1 ? "down" : ""}`}>Alignment {data.current.score}/3</span>
              </div>
            </div>
            {data.current.warning && <p className="hint">{data.current.warning}</p>}
            {data.current.in_zone.length > 0 && (
              <p className="muted small spacing">Price is inside {data.current.in_zone.length} zone{data.current.in_zone.length > 1 ? "s" : ""} of interest now:{" "}
                {data.current.in_zone.map((id) => { const z = data.zones[id]; return `${z.tier} ${z.direction} ${z.kind} ${money(z.bottom)}–${money(z.top)}`; }).join(" · ")}. Wait for a lower-tier confirmation.</p>
            )}
            <p className="muted small spacing">
              Tier ratios (video: 4x to 6x): {data.ratios.map((r) => <span key={r.upper} className={r.ok ? "" : "down"}>{r.note} </span>)}
            </p>
            {data.four_hour_note && <p className="muted small spacing">{data.four_hour_note}</p>}
          </>}
        </section>
        {data && <>
          <TierChart title={`Higher ${TF_LABEL[h]}: context and key levels only (never an entry)`} a={data.higher} layers={LAYERS.higher} height={260} bars={120} />
          <TierChart title={`Medium ${TF_LABEL[m]}: structure and zones of interest (never an entry)`} a={data.medium} layers={LAYERS.medium} height={300} bars={150} />
          <section className="card">
            <h3>Lower {TF_LABEL[l]}: entries only, inside a zone with a confirmation</h3>
            <StructureChart data={data.lower} layers={LAYERS.lower} selected={pinned} onHover={() => {}} onSelect={setPinned}
              height={440} extraZones={overlay.zones} extraMarkers={overlay.markers} />
            <p className="muted small legend">
              Shaded boxes = live medium (solid) and higher (faint) order blocks / FVGs projected onto this chart · dotted lines = higher-tier key levels
              {" "}(H HH / H LL swings, H BOS) · each setup: red box = entry to stop, green box = entry to target, 1:R (✓ = meets the minimum), n/3 = tiers aligned.
            </p>
          </section>
          <SetupsTable data={data} rows={visible} onPick={setPinned} />
        </>}
      </div>
    </div>
  );
}

function TierChart({ title, a, layers, height, bars }: { title: string; a: AnalysisResult; layers: Layers; height: number; bars: number }) {
  return (
    <section className="card">
      <h3>{title}</h3>
      <StructureChart data={a} layers={layers} selected={null} onHover={() => {}} onSelect={() => {}} height={height} initialBars={bars} />
    </section>
  );
}

// Medium/higher zones and higher key levels, mapped onto the lower chart's candles.
function lowerOverlay(d: MtfResult, setups: MtfSetup[]): { zones: Zone[]; markers: SeriesMarker<Time>[] } {
  const cs = d.lower.candles;
  if (!cs.length) return { zones: [], markers: [] };
  const first = Date.parse(cs[0].ts), lastTs = cs[cs.length - 1].ts;
  const snap = (ts: string) => { // first lower candle at or after ts
    const t = Date.parse(ts);
    if (t <= first) return cs[0].ts;
    const i = cs.findIndex((c) => Date.parse(c.ts) >= t);
    return i < 0 ? null : cs[i].ts;
  };
  const zones: Zone[] = [];
  for (const z of d.zones) {
    const from = snap(z.known_ts);
    if (!from) continue;
    const to = z.invalidated_ts ? snap(z.invalidated_ts) ?? lastTs : lastTs;
    if (Date.parse(to) <= first) continue;
    const bull = z.direction === "bullish", a = z.tier === "medium" ? 0.12 : 0.05;
    zones.push({ from: toTime(from), to: toTime(to), top: z.top, bottom: z.bottom,
      fill: bull ? `rgba(34,197,94,${a})` : `rgba(239,68,68,${a})`, border: bull ? "rgba(34,197,94,.45)" : "rgba(239,68,68,.45)",
      label: `${z.tier === "medium" ? "M" : "H"} ${z.kind}` });
  }
  for (const k of d.key_levels) {
    zones.push({ from: toTime(cs[0].ts), to: toTime(lastTs), top: k.top, bottom: k.bottom, fill: "transparent", border: "rgba(226,232,240,.45)", label: k.label });
  }
  const markers: SeriesMarker<Time>[] = [];
  for (const s of setups) {
    const bull = s.direction === "bullish", taken = s.status === "taken";
    const end = toTime(cs[s.outcome_index ?? Math.min(s.entry_index + 15, cs.length - 1)].ts), start = toTime(s.entry_ts);
    if (taken) {
      zones.push({ from: start, to: end, top: Math.max(s.entry, s.stop), bottom: Math.min(s.entry, s.stop), fill: "rgba(239,68,68,.18)", border: "rgba(239,68,68,.6)" });
      if (s.target !== null) zones.push({ from: start, to: end, top: Math.max(s.entry, s.target), bottom: Math.min(s.entry, s.target),
        fill: "rgba(34,197,94,.16)", border: "rgba(34,197,94,.6)", label: s.rr !== null ? `1:${s.rr.toFixed(1)}${s.meets_rr ? " ✓" : ""}` : undefined });
    }
    markers.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown",
      color: taken ? (bull ? "#22c55e" : "#ef4444") : "#8b95a7", size: taken ? 1.2 : 0.7,
      text: `${taken ? (bull ? "Long" : "Short") : "skip"} ${s.score}/3` });
  }
  return { zones, markers };
}

const OUTCOME = { target: "hit target", stopped: "stopped out", open: "open" } as const;

function SetupsTable({ data, rows, onPick }: { data: MtfResult; rows: MtfSetup[]; onPick: (i: number) => void }) {
  const taken = data.setups.filter((s) => s.status === "taken" && s.result_r !== null);
  const total = taken.reduce((a, s) => a + (s.result_r ?? 0), 0);
  return (
    <section className="card">
      <h2>Lower-tier setups <span className="muted small">(analysis only, no orders; newest first)</span></h2>
      <p className="muted small">Taken setups on this sample data: {taken.filter((s) => s.outcome === "target").length} target, {taken.filter((s) => s.outcome === "stopped").length} stopped,
        {" "}total {total >= 0 ? "+" : ""}{total.toFixed(1)}R (hypothetical). Skipped = the higher and medium tiers didn't both agree with the trade.</p>
      {rows.length === 0 ? <p className="muted">No lower-tier confirmation inside a zone of interest yet.</p> : (
        <table>
          <thead><tr><th>Entry</th><th>Setup</th><th>Zone</th><th>Confirmation</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th>R:R</th><th>Aligned</th><th>Outcome</th></tr></thead>
          <tbody>
            {[...rows].reverse().slice(0, 25).map((s) => {
              const z = data.zones[s.zone_id];
              return (
                <tr key={`${s.zone_id}-${s.entry_index}`} onClick={() => onPick(s.entry_index)} style={{ cursor: "pointer", opacity: s.status === "taken" ? 1 : 0.55 }} title={s.note}>
                  <td>{day(s.entry_ts)} {new Date(s.entry_ts).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" })}</td>
                  <td className={s.direction === "bullish" ? "up" : "down"}>{s.status === "skipped" ? "Skipped " : ""}{s.direction === "bullish" ? "long" : "short"}</td>
                  <td className="small">{z.tier} {z.kind} {money(z.bottom)}–{money(z.top)}</td>
                  <td className="small">{s.confirmation}</td>
                  <td className="num">{money(s.entry)}</td><td className="num">{money(s.stop)}</td>
                  <td className="num" title={s.target_source ?? ""}>{s.target !== null ? money(s.target) : "—"}</td>
                  <td className={s.meets_rr ? "up" : ""}>{s.rr !== null ? `1:${s.rr.toFixed(1)}` : "—"}{s.higher_rr !== null && ` (H 1:${s.higher_rr.toFixed(1)})`}{s.meets_rr ? " ✓" : ""}</td>
                  <td className={`small ${s.alignment === "aligned" ? "up" : s.alignment === "against" ? "down" : ""}`}>{s.score}/3 {s.alignment}</td>
                  <td className={`small ${s.outcome === "target" ? "up" : s.outcome === "stopped" ? "down" : ""}`}>{OUTCOME[s.outcome]}{s.result_r !== null && ` (${s.result_r >= 0 ? "+" : ""}${s.result_r.toFixed(1)}R)`}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
