type Props = { label: string; value: number | string; detail: string; glyph: string };
export function StatCard({ label, value, detail, glyph }: Props) {
  return <article className="stat-card"><div className="stat-glyph">{glyph}</div><div><span>{label}</span><strong>{value}</strong><small>{detail}</small></div></article>;
}
