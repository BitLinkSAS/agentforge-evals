"use client";
import { useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import s from "./obs.module.css";

export function useWidth<T extends HTMLElement>(initial = 600) {
  const ref = useRef<T>(null);
  const [w, setW] = useState(initial);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setW(el.clientWidth);
    const ro = new ResizeObserver(e => setW(Math.floor(e[0].contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function niceTicks(min: number, max: number, count = 4) {
  if (max - min < 1e-9) max = min + 1;
  const raw = (max - min) / count, mag = 10 ** Math.floor(Math.log10(raw)), norm = raw / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = Math.floor(min / step) * step; v <= Math.ceil(max / step) * step + step * 1e-6; v += step) out.push(+v.toFixed(10));
  return out;
}

export interface Series { key: string; label: string; color: string; values: (number | null)[] }
export interface Marker { index: number; label: string }

export function Legend({series}: {series: {key: string; label: string; color: string}[]}) {
  return <div className={s.legend}>{series.map(x => <span key={x.key}><i style={{background:x.color}} />{x.label}</span>)}</div>;
}

const M = {l:52, r:16, t:16, b:26};

function Tip({x, w, title, rows}: {x: number; w: number; title: string; rows: {label: string; color?: string; value: string}[]}) {
  const left = Math.min(Math.max(x + 12, 0), w - 210);
  return <div className={s.tip} style={{left}} role="status">
    <b>{title}</b>
    {rows.map(r => <div key={r.label}>{r.color && <i style={{background:r.color}} />}<span>{r.label}</span><em>{r.value}</em></div>)}
  </div>;
}

function xIndex(e: MouseEvent<SVGRectElement>, n: number, iw: number, band: boolean) {
  const rect = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
  const px = e.clientX - rect.left - M.l;
  const i = band ? Math.floor(px / (iw / n)) : Math.round(px / (iw / Math.max(1, n - 1)));
  return Math.min(n - 1, Math.max(0, i));
}

function YAxis({ticks, y, w, fmt}: {ticks: number[]; y: (v: number) => number; w: number; fmt: (n: number) => string}) {
  return <g className={s.axis}>
    {ticks.map(t => <g key={t}><line x1={M.l} x2={w - M.r} y1={y(t)} y2={y(t)} /><text x={M.l - 8} y={y(t)} dy="0.32em" textAnchor="end">{fmt(t)}</text></g>)}
  </g>;
}

export function LineChart({labels, series, height = 220, fmt, yMin, yMax, threshold, markers = [], label}: {
  labels: string[]; series: Series[]; height?: number; fmt: (n: number) => string; yMin?: number; yMax?: number;
  threshold?: {value: number; label: string}; markers?: Marker[]; label: string;
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const iw = Math.max(10, w - M.l - M.r), ih = height - M.t - M.b, n = labels.length;
  const vals = series.flatMap(x => x.values.filter((v): v is number => v != null));
  if (threshold) vals.push(threshold.value);
  const lo0 = yMin ?? (vals.length ? Math.min(...vals) : 0), hi0 = yMax ?? (vals.length ? Math.max(...vals) : 1);
  const pad = yMin == null && yMax == null ? (hi0 - lo0) * .12 : 0;
  const ticks = niceTicks(lo0 - pad, hi0 + pad).filter(t => (yMin == null || t >= yMin - 1e-9) && (yMax == null || t <= yMax + 1e-9));
  const lo = yMin ?? ticks[0], hi = yMax ?? ticks[ticks.length - 1];
  const x = (i: number) => M.l + (n <= 1 ? iw / 2 : i * iw / (n - 1));
  const y = (v: number) => M.t + ih - (v - lo) / (hi - lo || 1) * ih;
  const pathOf = (vs: (number | null)[]) => vs.reduce((acc, v, i) => v == null ? acc : acc + `${acc && vs[i - 1] != null ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`, "");
  return <div className={s.chart} ref={ref}>
    {series.length > 1 && <Legend series={series} />}
    <svg width={w} height={height} role="img" aria-label={label}>
      <YAxis ticks={ticks} y={y} w={w} fmt={fmt} />
      {threshold && <g className={s.threshold}><line x1={M.l} x2={w - M.r} y1={y(threshold.value)} y2={y(threshold.value)} />
        <text x={w - M.r} y={y(threshold.value) - 6} textAnchor="end">{threshold.label}</text></g>}
      {markers.map((m, k) => <g key={k} className={s.marker}><line x1={x(m.index)} x2={x(m.index)} y1={M.t} y2={M.t + ih} />
        <rect x={x(m.index) - 4} y={M.t - 4} width={8} height={8} transform={`rotate(45 ${x(m.index)} ${M.t})`}><title>{m.label}</title></rect></g>)}
      {series.map(sr => <path key={sr.key} d={pathOf(sr.values)} fill="none" stroke={sr.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />)}
      {/* Un valor sin vecinos no dibuja línea: se marca con un punto para que se vea. */}
      {series.map(sr => sr.values.map((v, i) => v != null && sr.values[i - 1] == null && sr.values[i + 1] == null &&
        <circle key={sr.key + i} cx={x(i)} cy={y(v)} r={3} fill={sr.color} />))}
      {hover != null && <g>
        <line className={s.cross} x1={x(hover)} x2={x(hover)} y1={M.t} y2={M.t + ih} />
        {series.map(sr => sr.values[hover] != null && <circle key={sr.key} cx={x(hover)} cy={y(sr.values[hover]!)} r={4.5} fill={sr.color} className={s.ring} />)}
      </g>}
      <g className={s.axis}>{labels.map((l, i) => i % Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 80)))) === 0 &&
        <text key={i} x={x(i)} y={height - 6} textAnchor="middle">{l}</text>)}</g>
      <rect x={M.l} y={M.t} width={iw} height={ih} fill="transparent" onMouseMove={e => setHover(xIndex(e, n, iw, false))} onMouseLeave={() => setHover(null)} />
    </svg>
    {hover != null && <Tip x={x(hover)} w={w} title={labels[hover] + (markers.filter(m => m.index === hover).map(m => " · " + m.label).join(""))}
      rows={series.map(sr => ({label:sr.label, color:sr.color, value:sr.values[hover] == null ? "—" : fmt(sr.values[hover]!)}))} />}
  </div>;
}

function barPath(x: number, y: number, w: number, h: number, round: boolean) {
  const r = round ? Math.min(4, w / 2, h) : 0;
  return `M${x},${y + h}L${x},${y + r}Q${x},${y} ${x + r},${y}L${x + w - r},${y}Q${x + w},${y} ${x + w},${y + r}L${x + w},${y + h}Z`;
}

export function BarChart({labels, series, height = 220, fmt, label, markers = []}: {
  labels: string[]; series: Series[]; height?: number; fmt: (n: number) => string; label: string; markers?: Marker[];
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const iw = Math.max(10, w - M.l - M.r), ih = height - M.t - M.b, n = labels.length;
  const totals = labels.map((_, i) => series.reduce((acc, sr) => acc + (sr.values[i] ?? 0), 0));
  const ticks = niceTicks(0, Math.max(...totals, 1)), hi = ticks[ticks.length - 1];
  const band = iw / n, bw = Math.max(2, band - (band > 10 ? 3 : 1));
  const x = (i: number) => M.l + i * band + (band - bw) / 2;
  const y = (v: number) => M.t + ih - v / hi * ih;
  const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 80))));
  return <div className={s.chart} ref={ref}>
    {series.length > 1 && <Legend series={series} />}
    <svg width={w} height={height} role="img" aria-label={label}>
      <g className={s.axis}>{ticks.map(t => <g key={t}><line x1={M.l} x2={w - M.r} y1={y(t)} y2={y(t)} /><text x={M.l - 8} y={y(t)} dy="0.32em" textAnchor="end">{fmt(t)}</text></g>)}
        {labels.map((l, i) => i % every === 0 && <text key={i} x={x(i) + bw / 2} y={height - 6} textAnchor="middle">{l}</text>)}</g>
      {labels.map((_, i) => {
        let base = 0;
        const segs = series.map(sr => ({sr, v:sr.values[i] ?? 0})).filter(z => z.v > 0);
        return <g key={i} opacity={hover == null || hover === i ? 1 : .45}>{segs.map((z, k) => {
          const top = y(base + z.v), h = y(base) - top;
          base += z.v;
          const gap = k > 0 ? 2 : 0;
          return <path key={z.sr.key} d={barPath(x(i), top, bw, Math.max(0, h - gap), k === segs.length - 1)} fill={z.sr.color} />;
        })}</g>;
      })}
      {markers.map((m, k) => <g key={k} className={s.marker}><rect x={x(m.index) + bw / 2 - 4} y={M.t - 4} width={8} height={8} transform={`rotate(45 ${x(m.index) + bw / 2} ${M.t})`}><title>{m.label}</title></rect></g>)}
      <rect x={M.l} y={M.t} width={iw} height={ih} fill="transparent" onMouseMove={e => setHover(xIndex(e, n, iw, true))} onMouseLeave={() => setHover(null)} />
    </svg>
    {hover != null && <Tip x={x(hover)} w={w} title={labels[hover]}
      rows={[...series.map(sr => ({label:sr.label, color:sr.color, value:fmt(sr.values[hover] ?? 0)})), ...(series.length > 1 ? [{label:"Total", value:fmt(totals[hover])}] : [])]} />}
  </div>;
}

export function Spark({values, color, height = 34, label}: {values: (number | null)[]; color: string; height?: number; label: string}) {
  const [ref, w] = useWidth<HTMLDivElement>(160);
  const v = values.filter((x): x is number => x != null);
  if (v.length < 2) return <div ref={ref} className={s.spark} style={{height}} />;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1, n = values.length;
  const pts = values.map((x, i) => x == null ? null : [3 + i * (w - 6) / (n - 1), 3 + (height - 6) * (1 - (x - lo) / span)] as const);
  const d = pts.reduce((acc, p, i) => p ? acc + `${acc && pts[i - 1] ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}` : acc, "");
  const last = pts.filter(Boolean).at(-1)!;
  return <div ref={ref} className={s.spark}>
    <svg width={w} height={height} role="img" aria-label={label}><path d={d} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r={3} fill={color} /></svg>
  </div>;
}

export function HBars({rows, fmt, color}: {rows: {key: string; label: string; value: number; sub?: string}[]; fmt: (n: number) => string; color: string}) {
  const max = Math.max(...rows.map(r => r.value), 1e-9);
  return <div className={s.hbars}>{rows.map(r => <div key={r.key} className={s.hbar}>
    <span className={s.hbarLabel}>{r.label}{r.sub && <small>{r.sub}</small>}</span>
    <span className={s.hbarTrack}><i style={{transform:`scaleX(${Math.max(.005, r.value / max)})`, background:color}} /></span>
    <b>{fmt(r.value)}</b>
  </div>)}</div>;
}
