import { useMemo, useState } from "react";
import { ArrowUpRight, Crosshair, Minus, Plus, RotateCcw } from "lucide-react";
import type { Book, GraphResponse } from "../types";

type Neighbor = GraphResponse["neighbors"][number];
type Props = {
  center: Book;
  graph: GraphResponse;
  onRecenter: (neighbor: Neighbor) => void;
  onOpen: (book: Book) => void;
};

type Point = Neighbor & { x: number; y: number; r: number };

function asBook(neighbor: Neighbor): Book {
  return {
    id: neighbor.id,
    title: neighbor.title,
    authors: neighbor.authors || [],
    cover_url: neighbor.cover_url || null,
    subjects: neighbor.shared_subjects || [],
    language: "",
    editions: [],
  };
}

export function BookOrbitCanvas({ center, graph, onRecenter, onOpen }: Props) {
  const [threshold, setThreshold] = useState(0);
  const [labels, setLabels] = useState(true);
  const [scale, setScale] = useState(1);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const points = useMemo<Point[]>(() => {
    const visible = graph.neighbors.filter((item) => item.similarity >= threshold);
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));
    return visible.map((item, index) => {
      const angle = index * goldenAngle - Math.PI / 2;
      const ring = 154 + (1 - Math.max(0, Math.min(1, item.similarity))) * 85 + Math.floor(index / 9) * 25;
      return { ...item, x: 430 + Math.cos(angle) * ring, y: 265 + Math.sin(angle) * ring * 0.72, r: 24 + Math.min(8, item.similarity * 9) };
    });
  }, [graph.neighbors, threshold]);

  const selected = points.find((item) => item.id === selectedId) || null;
  const nodeBook = selected ? asBook(selected) : center;

  return (
    <section className="orbit-explorer" aria-label="Public book relationship graph">
      <div className="orbit-canvas-panel">
        <div className="orbit-controls">
          <label className="orbit-threshold">Similarity <b>{Math.round(threshold * 100)}%</b><input aria-label="Minimum similarity" type="range" min="0" max="0.9" step="0.05" value={threshold} onChange={(event) => { setThreshold(Number(event.target.value)); setSelectedId(null); }} /></label>
          <label className="orbit-label-toggle"><input type="checkbox" checked={labels} onChange={(event) => setLabels(event.target.checked)} /> Labels</label>
          <div className="orbit-zoom-controls">
            <button type="button" onClick={() => setScale((value) => Math.max(0.7, Number((value - 0.1).toFixed(2))))} aria-label="Zoom out"><Minus size={14} /></button>
            <span>{Math.round(scale * 100)}%</span>
            <button type="button" onClick={() => setScale((value) => Math.min(1.6, Number((value + 0.1).toFixed(2))))} aria-label="Zoom in"><Plus size={14} /></button>
            <button type="button" onClick={() => { setScale(1); setSelectedId(null); setThreshold(0); }} aria-label="Reset graph controls"><RotateCcw size={14} /></button>
          </div>
        </div>
        <svg className="orbit-canvas" viewBox="0 0 860 540" role="group" aria-label={`Graph centered on ${graph.center.title}. ${points.length} related books shown.`}>
          <defs>
            <radialGradient id="orbit-backdrop"><stop offset="0" stopColor="#f5f9fc" /><stop offset="1" stopColor="#eaf2f7" /></radialGradient>
            <filter id="orbit-shadow" x="-40%" y="-40%" width="180%" height="180%"><feDropShadow dx="0" dy="4" stdDeviation="5" floodColor="#183b54" floodOpacity=".16" /></filter>
          </defs>
          <rect x="0" y="0" width="860" height="540" rx="24" fill="url(#orbit-backdrop)" />
          {[130, 215, 290].map((radius) => <circle key={radius} cx="430" cy="265" r={radius} className="orbit-guide" />)}
          <g transform={`translate(${430 - 430 * scale} ${265 - 265 * scale}) scale(${scale})`}>
            {points.map((point) => <line key={`edge-${point.id}`} x1="430" y1="265" x2={point.x} y2={point.y} className="orbit-edge" strokeWidth={0.8 + point.similarity * 2.8} opacity={0.28 + point.similarity * 0.58} />)}
            <circle cx="430" cy="265" r="53" className="orbit-center-halo" />
            <circle cx="430" cy="265" r="43" fill="#206ea6" filter="url(#orbit-shadow)" />
            {center.cover_url ? <image href={center.cover_url} x="399" y="219" width="62" height="92" preserveAspectRatio="xMidYMid slice" className="orbit-center-cover" /> : <text x="430" y="279" textAnchor="middle" className="orbit-center-pi">π</text>}
            <text x="430" y="326" textAnchor="middle" className="orbit-center-caption">CENTER WORK</text>
            {points.map((point) => {
              const active = selectedId === point.id;
              const clipId = `orbit-clip-${point.id}`;
              return <g key={point.id} role="button" tabIndex={0} aria-label={`${point.title}, ${Math.round(point.similarity * 100)} percent similarity. ${point.relation}. Select for details.`} aria-pressed={active} className={`orbit-point ${active ? "is-selected" : ""}`} transform={`translate(${point.x} ${point.y})`} onClick={() => setSelectedId(point.id)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setSelectedId(point.id); } }}>
                <title>{point.title} · {point.relation} · {Math.round(point.similarity * 100)}%</title>
                <defs><clipPath id={clipId}><circle r={point.r} /></clipPath></defs>
                <circle r={point.r + 5} className="orbit-point-halo" />
                <circle r={point.r} fill="#d9e5ed" stroke={active ? "#206ea6" : "#ffffff"} strokeWidth={active ? 4 : 2.5} filter="url(#orbit-shadow)" />
                {point.cover_url ? <image href={point.cover_url} x={-point.r} y={-point.r} width={point.r * 2} height={point.r * 2} preserveAspectRatio="xMidYMid slice" clipPath={`url(#${clipId})`} /> : <text textAnchor="middle" dy=".35em" className="orbit-point-initial">{point.title.slice(0, 1).toUpperCase()}</text>}
                <circle r={point.r} fill="none" stroke="#ffffff" strokeWidth="1.2" />
                {labels && <text y={point.r + 17} textAnchor="middle" className="orbit-point-label">{point.title.length > 25 ? `${point.title.slice(0, 23)}…` : point.title}</text>}
                {selectedId === point.id && <circle r={point.r + 8} className="orbit-selection-ring" />}
              </g>;
            })}
          </g>
        </svg>
        <div className="orbit-canvas-footer"><span><i className="legend-dot center-dot" /> Selected work</span><span><i className="legend-dot relation-dot" /> Metadata relationship</span><span>{points.length} of {graph.neighbors.length} neighbors</span></div>
      </div>
      <aside className="orbit-inspector">
        <div className="orbit-inspector-head"><span className="eyebrow">SELECTED RECORD</span><span className="orbit-public-tag">PUBLIC GRAPH</span></div>
        <div className="orbit-inspector-book">
          <div className="orbit-inspector-cover">{nodeBook.cover_url ? <img src={nodeBook.cover_url} alt={`Cover of ${nodeBook.title}`} /> : <span>π</span>}</div>
          <div><h3>{nodeBook.title}</h3><p>{selected?.authors?.join(", ") || center.authors?.join(", ") || "Author metadata unavailable"}</p>{selected && <strong>{Math.round(selected.similarity * 100)}% similarity</strong>}</div>
        </div>
        {selected ? <>
          <div className="orbit-inspector-section"><b>Why it is connected</b><p>{selected.relation}. {selected.shared_subjects.length ? `Shared subjects: ${selected.shared_subjects.join(", ")}.` : "The connection is based on matching bibliographic metadata."}</p></div>
          <div className="orbit-inspector-actions"><button className="secondary" onClick={() => onOpen(nodeBook)}><ArrowUpRight size={15} /> Book details</button><button className="primary" onClick={() => onRecenter(selected)}><Crosshair size={15} /> Center here</button></div>
        </> : <div className="orbit-inspector-section"><b>Explore the relationships</b><p>Select a node to inspect the work, its author, shared subjects and similarity score. The graph uses public catalog metadata and is available without an account.</p></div>}
        <div className="orbit-method"><b>Relationship method</b><p>{graph.method}</p><small>Similarity is a metadata overlap score, not a probability or a learned semantic match.</small></div>
      </aside>
    </section>
  );
}
