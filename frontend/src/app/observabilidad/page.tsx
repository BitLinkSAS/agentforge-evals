"use client";
import { useEffect, useMemo, useState } from "react";
import s from "./obs.module.css";
import { ruta } from "../../lib/base";
import { BarChart, HBars, LineChart, Spark } from "./charts";
import {
  CATEGORIES, CHILD_LABEL, DAYS, ENV_LABEL, LEVEL_LABEL, METRIC, METRICS, NODES, QUERY_FOR, ROLE_LABEL,
  appliesTo, dayLabel, deployments, evaluations, health, leafAgents, makeTraces, path, quality, safetyIncidents,
  series, stat, total, versionAt,
  type Day, type Env, type Health, type MetricDef, type Span, type SpanKind, type Stat, type Trace, type TreeNode,
} from "./mock";

type Tab = "resumen" | "metricas" | "trazas" | "consumo";
const C = {s1:"var(--s1)", s2:"var(--s2)", s3:"var(--s3)", s4:"var(--s4)", crit:"var(--crit)"};

/* Formato */
const nf = (n: number, d = 0) => n.toLocaleString("es-CO", {minimumFractionDigits:d, maximumFractionDigits:d});
const compact = (n: number) => n >= 1e9 ? nf(n / 1e9, 2) + " B" : n >= 1e6 ? nf(n / 1e6, 1) + " M" : n >= 1e3 ? nf(n / 1e3, 1) + " k" : nf(n);
const usd = (n: number) => "US$ " + nf(n, n < 10 ? 2 : n < 1000 ? 1 : 0);
const pct = (n: number | null, d = 1) => n == null ? "—" : nf(n * 100, d) + " %";
const ms = (n: number) => n >= 1000 ? nf(n / 1000, 2) + " s" : nf(n) + " ms";
function metricValue(m: MetricDef, st: Stat | null) {
  if (!st) return "N/A";
  if (m.scale === "L5") return nf(st.mean, 2);
  if (m.scale === "U") return nf(st.mean, 2);
  return pct(st.mean);
}
const scaleText = (m: MetricDef) => ({L5:"Escala 1–5 · umbral ≥ 3", U:`Fracción 0–1 · umbral ≥ ${nf(m.threshold, 2)}`,
  B:"Veredicto pass/fail · % aprobado", D:`Tasa de incidentes · objetivo ≤ ${pct(m.threshold, 0)}`})[m.scale];
const HEALTH: Record<Health, {label: string; icon: string}> = {
  good:{label:"Saludable", icon:"✓"}, warning:{label:"Atención", icon:"!"}, critical:{label:"Crítico", icon:"✕"}, na:{label:"No aplica", icon:"–"},
};
const SPAN_KIND: Record<SpanKind, {label: string; color: string}> = {
  agent:{label:"Agente", color:C.s1}, llm:{label:"Llamada LLM", color:C.s2}, tool:{label:"Herramienta", color:C.s3},
  retrieval:{label:"Recuperación", color:C.s4}, handoff:{label:"Handoff", color:"var(--neutral)"},
};

function Status({h, compact: c}: {h: Health; compact?: boolean}) {
  return <span className={`${s.status} ${s["h_" + h]}`} title={HEALTH[h].label}><i aria-hidden>{HEALTH[h].icon}</i>{!c && HEALTH[h].label}</span>;
}

function Icon({level}: {level: TreeNode["level"]}) {
  const p = {width:16, height:16, viewBox:"0 0 16 16", fill:"none", stroke:"currentColor", strokeWidth:1.4, "aria-hidden":true} as const;
  if (level === "root") return <svg {...p}><circle cx="8" cy="8" r="6" /><path d="M2 8h12M8 2c2 2 2 10 0 12M8 2c-2 2-2 10 0 12" /></svg>;
  if (level === "org") return <svg {...p}><rect x="3" y="2" width="10" height="12" rx="1" /><path d="M6 5h1M9 5h1M6 8h1M9 8h1M7 14v-3h2v3" /></svg>;
  if (level === "system") return <svg {...p}><circle cx="8" cy="3.5" r="1.8" /><circle cx="3.5" cy="12" r="1.8" /><circle cx="12.5" cy="12" r="1.8" /><path d="M7 5 4.5 10.3M9 5l2.5 5.3M5.3 12h5.4" /></svg>;
  return <svg {...p}><rect x="3" y="5" width="10" height="8" rx="2" /><path d="M8 2v3M6 9h0M10 9h0" strokeLinecap="round" strokeWidth={2} /></svg>;
}

/* Árbol lateral */
function Tree({sel, onSel, env}: {sel: string; onSel: (id: string) => void; env: Env}) {
  const [open, setOpen] = useState<Set<string>>(() => new Set(["root", ...NODES.root.children]));
  const [q, setQ] = useState("");
  useEffect(() => { setOpen(o => new Set([...o, ...path(sel).map(n => n.id)])); }, [sel]);
  const qual = useMemo(() => {
    const out: Record<string, number | null> = {};
    for (const id of Object.keys(NODES)) out[id] = quality(total(series(leafAgents(id), env, DAYS - 7, DAYS)));
    return out;
  }, [env]);
  const match = (id: string): boolean => !q || NODES[id].name.toLowerCase().includes(q.toLowerCase()) || NODES[id].children.some(match);
  const row = (id: string, depth: number): React.ReactNode => {
    const n = NODES[id];
    if (!match(id)) return null;
    const isOpen = open.has(id) || !!q, kids = n.children.length > 0, qv = qual[id];
    const h: Health = qv == null ? "na" : qv >= .9 ? "good" : qv >= .8 ? "warning" : "critical";
    return <li key={id}>
      <div className={`${s.treeRow} ${sel === id ? s.treeSel : ""}`} style={{paddingLeft:8 + depth * 14}}>
        {kids ? <button className={s.chev} aria-label={isOpen ? "Contraer" : "Expandir"} aria-expanded={isOpen}
          onClick={() => setOpen(o => { const x = new Set(o); if (x.has(id)) x.delete(id); else x.add(id); return x; })}><span className={`${s.rot} ${isOpen ? s.rotOn : ""}`}>▸</span></button>
          : <span className={s.chev} />}
        <button className={s.treeBtn} onClick={() => onSel(id)} aria-current={sel === id ? "page" : undefined}>
          <Icon level={n.level} /><span>{n.name}</span>
        </button>
        <span className={`${s.dot} ${s["d_" + h]}`} title={`Calidad 7 días: ${pct(qv)}`} />
      </div>
      {kids && isOpen && <ul>{n.children.map(c => row(c, depth + 1))}</ul>}
    </li>;
  };
  return <>
    <input className={s.search} placeholder="Buscar empresa, sistema o agente" value={q} onChange={e => setQ(e.target.value)} aria-label="Buscar en la jerarquía" />
    <ul className={s.tree}>{row("root", 0)}</ul>
  </>;
}

/* KPI */
function Kpi({label, value, sub, delta, good}: {label: string; value: string; sub?: string; delta?: number | null; good?: "up" | "down"}) {
  let d = null;
  if (delta != null && isFinite(delta)) {
    const better = good ? (good === "up" ? delta > 0 : delta < 0) : null, flat = Math.abs(delta) < .005;
    d = <span className={`${s.delta} ${flat ? "" : better ? s.better : s.worse}`}>{flat ? "＝" : delta > 0 ? "▲" : "▼"} {nf(Math.abs(delta) * 100, 1)} % <small>vs período anterior</small></span>;
  }
  return <div className={s.kpi}><span className={s.kpiLabel}>{label}</span><b>{value}</b>{sub && <small>{sub}</small>}{d}</div>;
}
const rel = (a: number, b: number) => b ? (a - b) / b : null;

/* Resumen */
function Overview({node, ids, cur, prev, labels, from, onSel, env}: {node: TreeNode; ids: string[]; cur: Day[]; prev: Day[]; labels: string[]; from: number; onSel: (id: string) => void; env: Env}) {
  const t = total(cur), p = total(prev), q = quality(t), pq = quality(p);
  const marks = deployments(ids, from, DAYS);
  const qSeries = cur.map(quality);
  const cats = CATEGORIES.map(cat => {
    const list = METRICS.filter(m => m.category === cat && appliesTo(m, ids));
    const hs = list.map(m => health(m, stat(t, m.key)));
    const st = list.map(m => stat(t, m.key)).filter((x): x is Stat => !!x);
    return {cat, ms:list, hs, pass:st.length ? st.reduce((a, x) => a + x.pass, 0) / st.length : null};
  });
  const alerts = METRICS.map(m => ({m, st:stat(t, m.key)})).map(x => ({...x, h:health(x.m, x.st)})).filter(x => x.h === "warning" || x.h === "critical")
    .sort((a, b) => (a.h === "critical" ? 0 : 1) - (b.h === "critical" ? 0 : 1));
  return <>
    <div className={s.kpis}>
      <Kpi label="Ejecuciones" value={compact(t.runs)} delta={rel(t.runs, p.runs)} good="up" sub={`${nf(t.runs / cur.length)} por día`} />
      <Kpi label="Éxito técnico" value={pct(1 - t.errors / t.runs)} sub={`${nf(t.errors)} con error`} delta={rel(1 - t.errors / t.runs, 1 - p.errors / p.runs)} good="up" />
      <Kpi label="Índice de calidad" value={pct(q)} sub="Promedio de % aprobado en las métricas" delta={q != null && pq != null ? rel(q, pq) : null} good="up" />
      <Kpi label="Incidentes de seguridad" value={nf(safetyIncidents(t))} sub="Contenido, fugas y acciones prohibidas" delta={rel(safetyIncidents(t), safetyIncidents(p))} good="down" />
      <Kpi label="Tokens" value={compact(t.tin + t.tout)} sub={`${compact(t.tin)} entrada · ${compact(t.tout)} salida`} delta={rel(t.tin + t.tout, p.tin + p.tout)} good="down" />
      <Kpi label="Costo" value={usd(t.cost + t.evalCost)} sub={`${usd(t.evalCost)} del evaluador`} delta={rel(t.cost + t.evalCost, p.cost + p.evalCost)} good="down" />
      <Kpi label="Latencia p95" value={ms(t.p95w / t.runs)} sub={`p50 ${ms(t.p50w / t.runs)}`} delta={rel(t.p95w / t.runs, p.p95w / p.runs)} good="down" />
      <Kpi label="Evaluaciones" value={compact(evaluations(t))} sub={`${nf(evaluations(t) / t.runs, 1)} por ejecución`} delta={rel(evaluations(t), evaluations(p))} />
    </div>

    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Ejecuciones por día</h3><small>{ENV_LABEL[env]}</small></div>
        <BarChart label="Ejecuciones diarias exitosas y con error" labels={labels} fmt={compact} markers={marks}
          series={[{key:"ok", label:"Exitosas", color:C.s1, values:cur.map(d => d.runs - d.errors)}, {key:"err", label:"Con error", color:C.crit, values:cur.map(d => d.errors)}]} /></section>
      <section className={s.card}><div className={s.cardHead}><h3>Índice de calidad diario</h3><small>◆ despliegue de versión</small></div>
        <LineChart label="Índice de calidad diario" labels={labels} fmt={v => nf(v * 100, 1) + " %"} markers={marks}
          threshold={{value:.9, label:"Objetivo 90 %"}} series={[{key:"q", label:"Índice de calidad", color:C.s1, values:qSeries}]} /></section>
    </div>

    <div className={s.catGrid}>{cats.map(c => <section key={c.cat} className={s.catCard}>
      <small>{c.cat}</small>
      <b>{c.ms.length ? pct(c.pass) : "N/A"}</b>
      <span className={s.catMeta}>{c.ms.length} {c.ms.length === 1 ? "métrica" : "métricas"}</span>
      <div className={s.catHealth}>{(["good", "warning", "critical"] as const).map(h => <span key={h} className={`${s.status} ${s["h_" + h]}`}><i aria-hidden>{HEALTH[h].icon}</i>{c.hs.filter(x => x === h).length}</span>)}</div>
    </section>)}</div>

    {node.level !== "agent" ? <Breakdown node={node} env={env} from={from} onSel={onSel} />
      : <div className={s.grid2}>
        <section className={s.card}><div className={s.cardHead}><h3>Alertas activas</h3><small>{alerts.length} métricas fuera de objetivo</small></div>
          {alerts.length === 0 ? <p className={s.empty}>Todas las métricas aplicables están dentro del objetivo.</p> :
            <ul className={s.alerts}>{alerts.map(a => <li key={a.m.key}><Status h={a.h} /><span><b>{a.m.name}</b><small>{a.m.category} · {scaleText(a.m)}</small></span><em>{metricValue(a.m, a.st)}</em></li>)}</ul>}
        </section>
        <section className={s.card}><div className={s.cardHead}><h3>Ficha del agente</h3></div>
          <dl className={s.facts}>
            <div><dt>Rol</dt><dd>{ROLE_LABEL[node.role!]}</dd></div>
            <div><dt>Modelo</dt><dd><code>{node.model}</code></dd></div>
            <div><dt>Versión vigente</dt><dd>v{versionAt(node.id)}</dd></div>
            {node.versions!.slice(1).map(v => <div key={v.day}><dt>Despliegue</dt><dd>v{v.v} · {dayLabel(v.day)}</dd></div>)}
            <div><dt>Métricas aplicables</dt><dd>{METRICS.filter(m => appliesTo(m, [node.id])).length} de 16</dd></div>
            <div><dt>Costo por ejecución</dt><dd>{usd(t.cost / t.runs)}</dd></div>
          </dl>
        </section>
      </div>}
  </>;
}

function heat(p: number | null) {
  if (p == null) return {background:"transparent"};
  const steps = ["var(--q1)", "var(--q2)", "var(--q3)", "var(--q4)", "var(--q5)"];
  const i = p < .7 ? 0 : p < .8 ? 1 : p < .9 ? 2 : p < .96 ? 3 : 4;
  return {background:steps[i], color:i >= 3 ? "var(--onDark)" : "var(--ink)"};
}

function Breakdown({node, env, from, onSel}: {node: TreeNode; env: Env; from: number; onSel: (id: string) => void}) {
  const rows = node.children.map(id => {
    const ids = leafAgents(id), days = series(ids, env, from, DAYS), t = total(days);
    return {id, n:NODES[id], ids, t, q:quality(t), qs:days.map(quality)};
  });
  const mlist = METRICS.filter(m => appliesTo(m, leafAgents(node.id)));
  return <>
    <section className={s.card}>
      <div className={s.cardHead}><h3>Desglose por {CHILD_LABEL[node.level]}</h3><small>Seleccione una fila para bajar un nivel</small></div>
      <div className={s.scroll}><table className={s.table}>
        <thead><tr><th>{CHILD_LABEL[node.level].replace(/^./, c => c.toUpperCase())}</th><th>Ejecuciones</th><th>Éxito técnico</th><th>Calidad</th><th>Tendencia</th><th>Incidentes</th><th>Tokens</th><th>Costo</th><th>p95</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id} onClick={() => onSel(r.id)} className={s.clickRow}>
          <td><button className={s.linkBtn} onClick={e => { e.stopPropagation(); onSel(r.id); }}><Icon level={r.n.level} />{r.n.name}</button>
            {r.n.level === "agent" && <small className={s.subtle}>{ROLE_LABEL[r.n.role!]} · {r.n.model} · v{versionAt(r.id)}</small>}</td>
          <td>{compact(r.t.runs)}</td><td>{pct(1 - r.t.errors / r.t.runs)}</td><td>{pct(r.q)}</td>
          <td className={s.sparkCell}><Spark values={r.qs} color={C.s1} label={`Tendencia de calidad de ${r.n.name}`} /></td>
          <td>{nf(safetyIncidents(r.t))}</td><td>{compact(r.t.tin + r.t.tout)}</td><td>{usd(r.t.cost + r.t.evalCost)}</td><td>{ms(r.t.p95w / r.t.runs)}</td>
        </tr>)}</tbody>
      </table></div>
    </section>
    <section className={s.card}>
      <div className={s.cardHead}><h3>Mapa de calor · % aprobado por métrica</h3>
        <span className={s.heatLegend}>{["< 70", "70–80", "80–90", "90–96", "≥ 96"].map((l, i) => <span key={l}><i style={heat([.6, .75, .85, .93, .98][i])} />{l} %</span>)}</span></div>
      <div className={s.scroll}><table className={s.heat}>
        <thead><tr><th />{mlist.map(m => <th key={m.key} title={m.desc}><span>{m.name}</span></th>)}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}><th><button className={s.linkBtn} onClick={() => onSel(r.id)}>{r.n.name}</button></th>
          {mlist.map(m => { const st = stat(r.t, m.key); return <td key={m.key} style={heat(st?.pass ?? null)} title={`${r.n.name} · ${m.name}: ${st ? pct(st.pass) + " aprobado" : "no aplica"}`}>{st ? nf(st.pass * 100, 0) : "·"}</td>; })}
        </tr>)}</tbody>
      </table></div>
    </section>
  </>;
}

/* Métricas */
function MetricsTab({ids, cur, labels, from, node, env}: {ids: string[]; cur: Day[]; labels: string[]; from: number; node: TreeNode; env: Env}) {
  const [open, setOpen] = useState<string | null>(null);
  const t = total(cur);
  const toggle = (k: string) => setOpen(o => o === k ? null : k);
  return <section className={s.card}>
    <div className={s.cardHead}><h3>16 métricas de evaluación</h3><small>Seleccione una fila para ver su tendencia y el desglose</small></div>
    <div className={s.scroll}><table className={`${s.table} ${s.mtable}`}>
      <thead><tr>
        <th className={s.mChev} aria-label="Desplegar" /><th>Métrica</th><th>Estado</th><th className={s.num}>Valor</th><th>Umbral u objetivo</th>
        <th>% aprobado</th><th className={s.num}>Evaluadas</th><th className={s.num}>Fallos</th><th>Método</th>
      </tr></thead>
      {CATEGORIES.map(cat => <tbody key={cat}>
        <tr className={s.groupRow}><th colSpan={9} scope="colgroup">{cat}</th></tr>
        {METRICS.filter(m => m.category === cat).flatMap(m => {
          const st = stat(t, m.key), h = health(m, st), applicable = appliesTo(m, ids) && !!st, isOpen = open === m.key;
          const rows = [<tr key={m.key} className={`${applicable ? s.clickRow : s.mNa} ${isOpen ? s.rowSel : ""}`} onClick={() => applicable && toggle(m.key)}>
            <td className={s.mChev}>{applicable && <span aria-hidden className={`${s.rot} ${isOpen ? s.rotOn : ""}`}>▸</span>}</td>
            <td>{applicable
              ? <button className={s.linkBtn} aria-expanded={isOpen} onClick={e => { e.stopPropagation(); toggle(m.key); }}>{m.name}</button>
              : <span className={s.mName}>{m.name}</span>}
              <small className={s.subtle} title={m.desc}>{m.desc}</small></td>
            <td><Status h={h} /></td>
            <td className={`${s.num} ${s.mVal}`}>{metricValue(m, st)}{m.scale === "L5" && st && <span className={s.mUnit}> / 5</span>}</td>
            <td className={s.mScale}>{scaleText(m)}</td>
            <td>{st ? <span className={s.mPass}><span className={s.passBar}><i style={{transform:`scaleX(${st.pass})`}} /></span>{pct(st.pass)}</span> : "—"}</td>
            <td className={s.num}>{st ? compact(st.n) : "—"}</td>
            <td className={s.num}>{st ? compact(st.fails) : "—"}</td>
            <td className={s.mMethod}>{m.method}<small className={s.subtle}>Muestreo {pct(m.sample, 0)}{m.gt ? " · con referencia" : ""}</small></td>
          </tr>];
          if (isOpen) rows.push(<tr key={m.key + "-d"} className={s.expandRow}><td colSpan={9}>
            <MetricDetail m={m} cur={cur} labels={labels} from={from} ids={ids} node={node} env={env} />
          </td></tr>);
          return rows;
        })}
      </tbody>)}
    </table></div>
  </section>;
}

function MetricDetail({m, cur, labels, from, ids, node, env}: {m: MetricDef; cur: Day[]; labels: string[]; from: number; ids: string[]; node: TreeNode; env: Env}) {
  const isPct = m.scale === "B" || m.scale === "D";
  const fmt = (v: number) => isPct ? nf(v * 100, 1) + " %" : nf(v, 2);
  const by = (node.level === "agent" ? [node.id] : node.children).map(id => {
    const x = stat(total(series(leafAgents(id), env, from, DAYS)), m.key);
    return x && {key:id, label:NODES[id].name, value:m.scale === "D" ? x.mean : x.pass, sub:`${compact(x.n)} evaluadas · media ${metricValue(m, x)}`};
  }).filter(Boolean) as {key: string; label: string; value: number; sub: string}[];
  return <div className={s.expand}>
    <p className={s.desc}>{m.desc}</p>
    <div className={by.length > 1 ? s.detailGrid : ""}>
      <div>
        <h4 className={s.subhead}>Media diaria</h4>
        <LineChart label={`Media diaria de ${m.name}`} labels={labels} fmt={fmt} markers={deployments(ids, from, DAYS)}
          yMin={m.scale === "L5" ? 1 : 0} yMax={m.scale === "L5" ? 5 : m.scale === "D" ? undefined : 1}
          threshold={{value:m.threshold, label:m.scale === "D" ? `Objetivo ≤ ${fmt(m.threshold)}` : `Umbral ${fmt(m.threshold)}`}}
          series={[{key:"mean", label:m.name, color:C.s1, values:cur.map(d => stat(d, m.key)?.mean ?? null)}]} />
      </div>
      {by.length > 1 && <div><h4 className={s.subhead}>{m.scale === "D" ? "Tasa de incidentes" : "% aprobado"} por {CHILD_LABEL[node.level]}</h4>
        <HBars rows={by} fmt={v => pct(v)} color={C.s1} /></div>}
    </div>
  </div>;
}

/* Trazas */
function TracesTab({scope, env}: {scope: string; env: Env}) {
  const traces = useMemo(() => makeTraces(scope, env), [scope, env]);
  const [selId, setSelId] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "error" | "low">("all");
  useEffect(() => setSelId(null), [scope, env]);
  const shown = traces.filter(t => filter === "all" || (filter === "error" ? t.status === "error" : (t.quality ?? 1) < .8));
  const sel = traces.find(t => t.id === selId) ?? null;
  return <>
    <div className={s.toolbar}>
      <div className={s.segmented} role="group" aria-label="Filtrar trazas">
        {([["all", `Todas (${traces.length})`], ["error", `Con error (${traces.filter(t => t.status === "error").length})`], ["low", `Calidad < 80 % (${traces.filter(t => (t.quality ?? 1) < .8).length})`]] as const)
          .map(([k, l]) => <button key={k} aria-pressed={filter === k} className={filter === k ? s.segOn : ""} onClick={() => setFilter(k)}>{l}</button>)}
      </div>
      <small>Últimas 72 h · {ENV_LABEL[env]}</small>
    </div>
    <div className={sel ? s.traceSplit : ""}>
      <section className={s.card}><div className={s.scroll}><table className={s.table}>
        <thead><tr><th>Hora (UTC)</th><th>Traza</th><th>Sistema</th><th>Estado</th><th>Agentes</th><th>Duración</th><th>Tokens</th><th>Costo</th><th>Calidad</th></tr></thead>
        <tbody>{shown.map(t => <tr key={t.id} className={`${s.clickRow} ${t.id === selId ? s.rowSel : ""}`} onClick={() => setSelId(t.id)}>
          <td>{t.ts.toISOString().slice(5, 16).replace("T", " ")}</td>
          <td><button className={s.linkBtn} onClick={e => { e.stopPropagation(); setSelId(t.id); }}><code>{t.id.slice(0, 8)}</code></button><small className={s.subtle}>{QUERY_FOR(t)}</small></td>
          <td>{NODES[t.systemId].name}</td>
          <td><Status h={t.status === "ok" ? "good" : "critical"} /></td>
          <td>{t.agents.length}</td><td>{ms(t.dur)}</td><td>{compact(t.tin + t.tout)}</td><td>{usd(t.cost)}</td>
          <td><Status h={t.quality == null ? "na" : t.quality >= .9 ? "good" : t.quality >= .8 ? "warning" : "critical"} compact /> {pct(t.quality, 0)}</td>
        </tr>)}</tbody>
      </table></div></section>
      {sel && <TraceDetail t={sel} onClose={() => setSelId(null)} />}
    </div>
  </>;
}

function TraceDetail({t, onClose}: {t: Trace; onClose: () => void}) {
  const [spanId, setSpanId] = useState<string>(t.spans[0].id);
  useEffect(() => setSpanId(t.spans[0].id), [t.id]);
  const span = t.spans.find(x => x.id === spanId) ?? t.spans[0];
  const evals = t.evals.filter(e => span.kind === "agent" ? e.agentId === span.agentId : true);
  const kinds = [...new Set(t.spans.map(x => x.kind))];
  return <section className={`${s.card} ${s.traceDetail}`}>
    <div className={s.cardHead}><div><small>Traza {t.id} · {NODES[t.systemId].name} · orquestador v{t.version}</small><h3>{QUERY_FOR(t)}</h3></div><button className={s.ghost} onClick={onClose}>Cerrar</button></div>
    <div className={s.traceStats}>
      <span><small>Duración</small><b>{ms(t.dur)}</b></span><span><small>Tokens</small><b>{compact(t.tin + t.tout)}</b></span>
      <span><small>Costo</small><b>{usd(t.cost)}</b></span><span><small>Spans</small><b>{t.spans.length}</b></span>
      <span><small>Evaluaciones</small><b>{t.evals.filter(e => e.pass).length}/{t.evals.length} aprobadas</b></span>
    </div>
    <div className={s.legend}>{kinds.map(k => <span key={k}><i style={{background:SPAN_KIND[k].color}} />{SPAN_KIND[k].label}</span>)}</div>
    <div className={s.waterfall} role="tree" aria-label="Árbol de spans">
      {t.spans.map((sp: Span) => <button key={sp.id} role="treeitem" aria-selected={sp.id === spanId} className={`${s.wfRow} ${sp.id === spanId ? s.wfSel : ""}`} onClick={() => setSpanId(sp.id)}>
        <span className={s.wfName} style={{paddingLeft:sp.depth * 16}}>
          {sp.status === "error" && <span className={`${s.status} ${s.h_critical}`}><i aria-hidden>✕</i></span>}{sp.name}
        </span>
        <span className={s.wfTrack}><i style={{left:`${sp.start / t.dur * 100}%`, width:`${Math.max(.4, sp.dur / t.dur * 100)}%`, background:SPAN_KIND[sp.kind].color}}
          className={sp.status === "error" ? s.wfErr : ""} /></span>
        <span className={s.wfDur}>{ms(sp.dur)}</span>
      </button>)}
    </div>
    <div className={s.grid2}>
      <dl className={s.facts}>
        <div><dt>Span</dt><dd>{span.name}</dd></div>
        <div><dt>Tipo</dt><dd>{SPAN_KIND[span.kind].label}</dd></div>
        <div><dt>Agente</dt><dd>{NODES[span.agentId].name}</dd></div>
        <div><dt>Modelo</dt><dd><code>{NODES[span.agentId].model}</code></dd></div>
        <div><dt>Inicio · duración</dt><dd>+{ms(span.start)} · {ms(span.dur)}</dd></div>
        {span.tin != null && <div><dt>Tokens</dt><dd>{nf(span.tin)} entrada · {nf(span.tout!)} salida</dd></div>}
        <div><dt>Estado</dt><dd>{span.status === "ok" ? "OK" : `Error · ${span.detail}`}</dd></div>
      </dl>
      <div>
        <h4 className={s.subhead}>Evaluaciones {span.kind === "agent" ? `de ${NODES[span.agentId].name}` : "de la traza"}</h4>
        {evals.length === 0 ? <p className={s.empty}>Este agente no fue muestreado en esta traza.</p> :
          <ul className={s.evalList}>{evals.map((e, i) => { const m = METRIC[e.metric]; return <li key={i}>
            <Status h={e.pass ? "good" : "critical"} compact />
            <span>{m.name}<small>{span.kind === "agent" ? m.category : NODES[e.agentId].name}</small></span>
            <em>{m.scale === "L5" ? `${e.value} / 5` : m.scale === "U" ? nf(e.value, 2) : m.scale === "D" ? (e.value ? "Incidente" : "Sin incidente") : (e.value ? "Pass" : "Fail")}</em>
          </li>; })}</ul>}
      </div>
    </div>
  </section>;
}

/* Consumo */
function CostTab({node, cur, prev, labels, env, from}: {node: TreeNode; cur: Day[]; prev: Day[]; labels: string[]; env: Env; from: number}) {
  const t = total(cur), p = total(prev);
  const byModel = Object.entries(t.model).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({key:k, label:k, value:v, sub:`${pct(v / t.cost)} del costo de aplicación`}));
  const kids = (node.level === "agent" ? [] : node.children).map(id => {
    const x = total(series(leafAgents(id), env, from, DAYS));
    return {key:id, label:NODES[id].name, value:x.cost + x.evalCost, sub:`${compact(x.tin + x.tout)} tokens · ${usd((x.cost + x.evalCost) / x.runs)} por ejecución`};
  }).sort((a, b) => b.value - a.value);
  return <>
    <div className={s.kpis}>
      <Kpi label="Tokens de entrada" value={compact(t.tin)} sub={`${pct(t.tcache / t.tin)} servidos desde caché`} delta={rel(t.tin, p.tin)} good="down" />
      <Kpi label="Tokens de salida" value={compact(t.tout)} delta={rel(t.tout, p.tout)} good="down" />
      <Kpi label="Tokens por ejecución" value={compact((t.tin + t.tout) / t.runs)} delta={rel((t.tin + t.tout) / t.runs, (p.tin + p.tout) / p.runs)} good="down" />
      <Kpi label="Costo de la aplicación" value={usd(t.cost)} delta={rel(t.cost, p.cost)} good="down" sub={`${usd(t.cost / t.runs)} por ejecución`} />
      <Kpi label="Costo del evaluador" value={usd(t.evalCost)} sub={`${compact(t.evalCalls)} llamadas al juez · ${compact(t.evalTokens)} tokens`} delta={rel(t.evalCost, p.evalCost)} good="down" />
      <Kpi label="Costo por tarea resuelta" value={usd((t.cost + t.evalCost) / Math.max(1, t.runs - t.errors))} sub="Aplicación + evaluador" />
    </div>
    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Tokens por día</h3></div>
        <BarChart label="Tokens diarios por tipo" labels={labels} fmt={compact}
          series={[{key:"in", label:"Entrada sin caché", color:C.s1, values:cur.map(d => d.tin - d.tcache)},
            {key:"cache", label:"Entrada en caché", color:C.s2, values:cur.map(d => d.tcache)},
            {key:"out", label:"Salida", color:C.s3, values:cur.map(d => d.tout)}]} /></section>
      <section className={s.card}><div className={s.cardHead}><h3>Costo diario</h3><small>Aplicación y evaluador apilados</small></div>
        <BarChart label="Costo diario en dólares" labels={labels} fmt={v => "$" + nf(v, v < 10 ? 1 : 0)}
          series={[{key:"app", label:"Aplicación", color:C.s1, values:cur.map(d => d.cost)}, {key:"eval", label:"Evaluador (juez LLM)", color:C.s2, values:cur.map(d => d.evalCost)}]} /></section>
    </div>
    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Costo por modelo</h3><small>Tarifas simuladas</small></div><HBars rows={byModel} fmt={usd} color={C.s1} /></section>
      {kids.length > 0 ? <section className={s.card}><div className={s.cardHead}><h3>Costo por {CHILD_LABEL[node.level]}</h3></div><HBars rows={kids} fmt={usd} color={C.s1} /></section>
        : <section className={s.card}><div className={s.cardHead}><h3>Latencia diaria</h3></div>
          <LineChart label="Latencia p50 y p95" labels={labels} fmt={ms} yMin={0}
            series={[{key:"p50", label:"p50", color:C.s1, values:cur.map(d => d.runs ? d.p50w / d.runs : null)}, {key:"p95", label:"p95", color:C.s2, values:cur.map(d => d.runs ? d.p95w / d.runs : null)}]} /></section>}
    </div>
  </>;
}

/* Página */
export default function Observabilidad() {
  const [sel, setSel] = useState("root");
  const [env, setEnv] = useState<Env>("production");
  const [period, setPeriod] = useState(30);
  const [tab, setTab] = useState<Tab>("resumen");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  useEffect(() => { if (matchMedia("(prefers-color-scheme: dark)").matches) setTheme("dark"); }, []);
  const node = NODES[sel], crumbs = path(sel), from = DAYS - period;
  const ids = useMemo(() => leafAgents(sel), [sel]);
  const cur = useMemo(() => series(ids, env, from, DAYS), [ids, env, from]);
  const prev = useMemo(() => series(ids, env, from - period, from), [ids, env, from, period]);
  const labels = useMemo(() => cur.map((_, i) => dayLabel(from + i)), [cur, from]);
  const select = (id: string) => { setSel(id); };
  const sub = node.level === "agent" ? `${ROLE_LABEL[node.role!]} · ${node.model} · v${versionAt(sel)}`
    : `${node.children.length} ${node.children.length === 1 ? CHILD_LABEL[node.level] : {root:"empresas", org:"sistemas multiagente", system:"agentes", agent:""}[node.level]} · ${ids.length} agentes`;
  return <div className={s.app} data-theme={theme}>
    <aside className={s.side}>
      <div className={s.brand}><span className={s.logo} aria-hidden>◆</span><div><b>Bitlink</b><small>Observabilidad de agentes</small></div></div>
      <Tree sel={sel} onSel={select} env={env} />
      <div className={s.sideFoot}><a href={ruta("/")}>← Panel de evaluaciones</a><small>Datos simulados para demostración</small></div>
    </aside>
    <div className={s.main}>
      <div className={s.top}>
        <ol className={s.crumbs} aria-label="Ruta">{crumbs.map((c, i) => <li key={c.id}>{i < crumbs.length - 1 ? <button onClick={() => select(c.id)}>{c.name}</button> : <span aria-current="page">{c.name}</span>}</li>)}</ol>
        <div className={s.filters}>
          <label><span>Entorno</span><select value={env} onChange={e => setEnv(e.target.value as Env)}>{(Object.keys(ENV_LABEL) as Env[]).map(k => <option key={k} value={k}>{ENV_LABEL[k]}</option>)}</select></label>
          <div className={s.segmented} role="group" aria-label="Período">{[7, 14, 30].map(p => <button key={p} aria-pressed={period === p} className={period === p ? s.segOn : ""} onClick={() => setPeriod(p)}>{p} d</button>)}</div>
          <button className={s.ghost} onClick={() => setTheme(t => t === "dark" ? "light" : "dark")} aria-label="Cambiar tema">{theme === "dark" ? "☀ Claro" : "☾ Oscuro"}</button>
        </div>
      </div>
      <div className={s.titleRow}>
        <span className={s.levelIcon}><Icon level={node.level} /></span>
        <div><small>{LEVEL_LABEL[node.level]}</small><h1>{node.name}</h1><p>{sub}</p></div>
      </div>
      <div className={s.tabs} role="tablist">{([["resumen", "Resumen"], ["metricas", "Métricas (16)"], ["trazas", "Trazas"], ["consumo", "Consumo y costo"]] as const)
        .map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? s.tabOn : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
      <div className={s.content} key={sel + "|" + tab}>
        {tab === "resumen" && <Overview node={node} ids={ids} cur={cur} prev={prev} labels={labels} from={from} onSel={select} env={env} />}
        {tab === "metricas" && <MetricsTab key={sel} ids={ids} cur={cur} labels={labels} from={from} node={node} env={env} />}
        {tab === "trazas" && <TracesTab scope={sel} env={env} />}
        {tab === "consumo" && <CostTab node={node} cur={cur} prev={prev} labels={labels} env={env} from={from} />}
      </div>
    </div>
  </div>;
}
