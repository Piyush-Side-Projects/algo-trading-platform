export function Stat({ k, v, cls = "" }: { k: string; v: string; cls?: string }) {
  return <div className="stat"><div className="muted small">{k}</div><div className={`big ${cls}`}>{v}</div></div>;
}
