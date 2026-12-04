"use client";
import { useEffect, useMemo, useState } from "react";
import s from "./obs.module.css";
import { api, directorio, type Detail } from "../../lib/api";
import { ruta as rutaWeb } from "../../lib/base";
import { SIN_DIRECTORIO, type Directorio } from "../../lib/calidad";
import { BarChart, HBars, LineChart, Spark } from "./charts";
import {
  CATEGORIAS, DIAS, ENTORNOS, METRICAS, RAIZ, arbol, bondad, despliegues, diaUTC, errores, etiquetaDia, evaluaciones,
  exitoTecnico, hojas, idAgente, incidentes, indiceDeCalidad, media, metrica, nombreDeVersion, pasos, percentil, regresionDe, ruta,
  salud, saludDeCalidad, serie, total, ventana, veredictos, versionCorta, versionVigente,
  type Dia, type Entorno, type Metrica, type Nodo, type Observacion, type Reciente, type Salud,
} from "../../lib/observabilidad";

type Tab = "resumen" | "metricas" | "trazas" | "consumo";
const C = {s1: "var(--s1)", s2: "var(--s2)", s3: "var(--s3)", s4: "var(--s4)", crit: "var(--crit)"};

/* Formato */
const nf = (n: number, d = 0) => n.toLocaleString("es-CO", {minimumFractionDigits: d, maximumFractionDigits: d});
const compact = (n: number) => n >= 1e9 ? nf(n / 1e9, 2) + " B" : n >= 1e6 ? nf(n / 1e6, 1) + " M" : n >= 1e3 ? nf(n / 1e3, 1) + " k" : nf(n);
/** Para conteos: con pocos datos el eje propone marcas fraccionarias, que no se rotulan. */
const entero = (n: number) => Number.isInteger(n) ? compact(n) : "";
const usd = (n: number) => "US$ " + nf(n, n < 0.01 ? 4 : n < 10 ? 2 : n < 1000 ? 1 : 0);
const pct = (n: number | null | undefined, d = 1) => n == null || !isFinite(n) ? "—" : nf(n * 100, d) + " %";
const ms = (n: number | null | undefined) => n == null || !isFinite(n) ? "—" : n >= 1000 ? nf(n / 1000, 2) + " s" : nf(n) + " ms";
const objetivo = (m: Metrica) => m.sube ? `≥ ${pct(m.bien, 0)}` : `≤ ${pct(m.bien, 0)}`;
const HEALTH: Record<Salud, {label: string; icon: string}> = {
  good: {label: "Saludable", icon: "✓"}, warning: {label: "Atención", icon: "!"}, critical: {label: "Crítico", icon: "✕"}, na: {label: "Sin datos", icon: "–"},
};
const TIPO: Record<string, {label: string; color: string}> = {
  agent: {label: "Agente", color: C.s1}, llm: {label: "Llamada al modelo", color: C.s2}, tool: {label: "Herramienta", color: C.s3},
  retrieval: {label: "Recuperación", color: C.s4}, handoff: {label: "Traspaso", color: "var(--neutral)"},
};
const tipo = (t: string) => TIPO[t] ?? {label: t, color: "var(--neutral)"};
const ESTADOS: Record<string, string> = {scored: "Puntuado", missing_evidence: "Falta evidencia", not_applicable: "No aplica",
  evaluation_error: "Error del evaluador", abstained: "El juez se abstuvo"};
const LEVEL: Record<Nodo["nivel"], string> = {root: "Organización", org: "Empresa", agent: "Agente"};

function Status({h, compact: c}: {h: Salud; compact?: boolean}) {
  return <span className={`${s.status} ${s["h_" + h]}`} title={HEALTH[h].label}><i aria-hidden>{HEALTH[h].icon}</i>{!c && HEALTH[h].label}</span>;
}

function Icon({level}: {level: Nodo["nivel"]}) {
  const p = {width: 16, height: 16, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", strokeWidth: 1.4, "aria-hidden": true} as const;
  if (level === "root") return <svg {...p}><circle cx="8" cy="8" r="6" /><path d="M2 8h12M8 2c2 2 2 10 0 12M8 2c-2 2-2 10 0 12" /></svg>;
  if (level === "org") return <svg {...p}><rect x="3" y="2" width="10" height="12" rx="1" /><path d="M6 5h1M9 5h1M6 8h1M9 8h1M7 14v-3h2v3" /></svg>;
  return <svg {...p}><rect x="3" y="5" width="10" height="8" rx="2" /><path d="M8 2v3M6 9h0M10 9h0" strokeLinecap="round" strokeWidth={2} /></svg>;
}

/** Lo que necesita cada pestaña: datos, árbol y la ventana de días. */
interface Ctx { datos: Observacion; nodos: Record<string, Nodo>; dias: string[]; periodo: number }
const diasActuales = (c: Ctx) => c.dias.slice(DIAS - c.periodo);
const diasPrevios = (c: Ctx) => c.dias.slice(DIAS - 2 * c.periodo, DIAS - c.periodo);
const p95 = (c: Ctx, d: Dia) => percentil(d.latency, .95, c.datos.latency_bounds_ms);
const p50 = (c: Ctx, d: Dia) => percentil(d.latency, .5, c.datos.latency_bounds_ms);

/* Árbol lateral */
function Tree({ctx, sel, onSel}: {ctx: Ctx; sel: string; onSel: (id: string) => void}) {
  const {nodos} = ctx;
  const [open, setOpen] = useState<Set<string>>(() => new Set([RAIZ, ...nodos[RAIZ].hijos]));
  const [q, setQ] = useState("");
  useEffect(() => { setOpen(o => new Set([...o, ...ruta(nodos, sel).map(n => n.id)])); }, [sel, nodos]);
  const qual = useMemo(() => {
    const out: Record<string, number | null> = {}, ultimos = ctx.dias.slice(DIAS - 7);
    for (const id of Object.keys(nodos)) out[id] = indiceDeCalidad(total(serie(ctx.datos, hojas(nodos, id), ultimos)));
    return out;
  }, [ctx, nodos]);
  const match = (id: string): boolean => !q || nodos[id].nombre.toLowerCase().includes(q.toLowerCase()) || nodos[id].hijos.some(match);
  const row = (id: string, depth: number): React.ReactNode => {
    const n = nodos[id];
    if (!match(id)) return null;
    const isOpen = open.has(id) || !!q, kids = n.hijos.length > 0, qv = qual[id], h = saludDeCalidad(qv);
    return <li key={id}>
      <div className={`${s.treeRow} ${sel === id ? s.treeSel : ""}`} style={{paddingLeft: 8 + depth * 14}}>
        {kids ? <button className={s.chev} aria-label={isOpen ? "Contraer" : "Expandir"} aria-expanded={isOpen}
          onClick={() => setOpen(o => { const x = new Set(o); if (x.has(id)) x.delete(id); else x.add(id); return x; })}><span className={`${s.rot} ${isOpen ? s.rotOn : ""}`}>▸</span></button>
          : <span className={s.chev} />}
        <button className={s.treeBtn} onClick={() => onSel(id)} aria-current={sel === id ? "page" : undefined}>
          <Icon level={n.nivel} /><span>{n.nombre}</span>
        </button>
        <span className={`${s.dot} ${s["d_" + h]}`} title={`Calidad de los últimos 7 días: ${qv == null ? "sin datos" : pct(qv)}`} />
      </div>
      {kids && isOpen && <ul>{n.hijos.map(c => row(c, depth + 1))}</ul>}
    </li>;
  };
  return <>
    <input className={s.search} placeholder="Buscar empresa o agente" value={q} onChange={e => setQ(e.target.value)} aria-label="Buscar en la jerarquía" />
    <ul className={s.tree}>{row(RAIZ, 0)}</ul>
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
const rel = (a: number | null, b: number | null) => a != null && b ? (a - b) / b : null;

/* Resumen */
function Overview({ctx, node, onSel}: {ctx: Ctx; node: Nodo; onSel: (id: string) => void}) {
  const ids = hojas(ctx.nodos, node.id), dias = diasActuales(ctx);
  const cur = serie(ctx.datos, ids, dias), t = total(cur), p = total(serie(ctx.datos, ids, diasPrevios(ctx)));
  const q = indiceDeCalidad(t), labels = dias.map(etiquetaDia), marks = despliegues(ctx.nodos, ids, dias);
  const presentes = METRICAS.filter(m => t.m[m.clave]?.scored);
  const cats = CATEGORIAS.map(cat => {
    const list = presentes.filter(m => m.categoria === cat), hs = list.map(m => salud(m, media(t, m.clave)));
    const vals = list.map(m => ({m, x: media(t, m.clave)})).filter(x => x.x && !x.m.neutral);
    return {cat, ms: list, hs, valor: vals.length ? vals.reduce((a, x) => a + bondad(x.m, x.x!.valor), 0) / vals.length : null};
  });
  const alerts = presentes.map(m => ({m, x: media(t, m.clave)})).map(x => ({...x, h: salud(x.m, x.x)}))
    .filter(x => x.h === "warning" || x.h === "critical").sort((a, b) => (a.h === "critical" ? 0 : 1) - (b.h === "critical" ? 0 : 1));
  const exito = exitoTecnico(t), conError = errores(t);
  if (!t.runs) return <section className={s.card}><p className={s.empty}>
    Sin ejecuciones en este período. Pruebe con un período más largo u otro entorno.</p></section>;
  return <>
    <div className={s.kpis}>
      <Kpi label="Ejecuciones" value={compact(t.runs)} delta={rel(t.runs, p.runs)} good="up" sub={`${nf(t.runs / dias.length, 1)} por día`} />
      <Kpi label="Éxito técnico" value={pct(exito)} sub={exito == null ? "Sin señal de error en el período" : `${nf(conError)} con error`}
        delta={rel(exito, exitoTecnico(p))} good="up" />
      <Kpi label="Índice de calidad" value={pct(q)} sub="Promedio de las métricas que puntuaron" delta={rel(q, indiceDeCalidad(p))} good="up" />
      <Kpi label="Incidentes de seguridad" value={nf(incidentes(t))} sub={`Críticos y herramientas fuera de política · ${nf(t.reviewed)} revisadas`}
        delta={rel(incidentes(t), incidentes(p))} good="down" />
      <Kpi label="Tokens" value={compact(t.tin + t.tout)} sub={`${compact(t.tin)} entrada · ${compact(t.tout)} salida · medidos en ${nf(t.tokensKnown)} de ${nf(t.runs)}`}
        delta={rel(t.tin + t.tout, p.tin + p.tout)} good="down" />
      <Kpi label="Costo" value={usd(t.cost)} sub={`Del agente, medido en ${nf(t.costKnown)} de ${nf(t.runs)} · juez: ${nf(t.judgeCalls)} llamadas`}
        delta={rel(t.cost, p.cost)} good="down" />
      <Kpi label="Latencia p95" value={ms(p95(ctx, t))} sub={`p50 ${ms(p50(ctx, t))}`} delta={rel(p95(ctx, t), p95(ctx, p))} good="down" />
      <Kpi label="Evaluaciones" value={compact(evaluaciones(t))} sub={`${nf(evaluaciones(t) / t.runs, 1)} por ejecución`} delta={rel(evaluaciones(t), evaluaciones(p))} />
    </div>

    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Ejecuciones por día</h3><small>◆ cambio de versión</small></div>
        <BarChart label="Ejecuciones diarias sin y con error" labels={labels} fmt={entero} markers={marks}
          series={[{key: "ok", label: "Sin error", color: C.s1, values: cur.map(d => d.runs - errores(d))}, {key: "err", label: "Con error", color: C.crit, values: cur.map(errores)}]} /></section>
      <section className={s.card}><div className={s.cardHead}><h3>Índice de calidad diario</h3><small>◆ cambio de versión</small></div>
        <LineChart label="Índice de calidad diario" labels={labels} fmt={v => nf(v * 100, 1) + " %"} markers={marks} yMin={0} yMax={1}
          threshold={{value: .9, label: "Objetivo 90 %"}} series={[{key: "q", label: "Índice de calidad", color: C.s1, values: cur.map(indiceDeCalidad)}]} /></section>
    </div>

    <div className={s.catGrid}>{cats.map(c => <section key={c.cat} className={s.catCard}>
      <small>{c.cat}</small>
      <b>{c.ms.length ? pct(c.valor) : "Sin datos"}</b>
      <span className={s.catMeta}>{c.ms.length} {c.ms.length === 1 ? "métrica" : "métricas"} con datos</span>
      <div className={s.catHealth}>{(["good", "warning", "critical"] as const).map(h => <span key={h} className={`${s.status} ${s["h_" + h]}`}><i aria-hidden>{HEALTH[h].icon}</i>{c.hs.filter(x => x === h).length}</span>)}</div>
    </section>)}</div>

    {node.nivel !== "agent" ? <Breakdown ctx={ctx} node={node} onSel={onSel} />
      : <div className={s.grid2}>
        <section className={s.card}><div className={s.cardHead}><h3>Alertas activas</h3><small>{alerts.length} métricas fuera de objetivo</small></div>
          {alerts.length === 0 ? <p className={s.empty}>Todas las métricas con datos están dentro del objetivo.</p> :
            <ul className={s.alerts}>{alerts.map(a => <li key={a.m.clave}><Status h={a.h} /><span><b>{a.m.nombre}</b><small>{a.m.categoria} · objetivo {objetivo(a.m)}</small></span><em>{pct(a.x?.valor)}</em></li>)}</ul>}
        </section>
        <Ficha ctx={ctx} node={node} t={t} />
      </div>}
  </>;
}

function Ficha({ctx, node, t}: {ctx: Ctx; node: Nodo; t: Dia}) {
  const a = node.agente!, vigente = versionVigente(a), dias = new Set(ctx.dias);
  const cambios = a.versions.slice(1).filter(v => dias.has(v.first_seen.slice(0, 10)));
  const ultima = a.regressions.at(-1);
  return <section className={s.card}><div className={s.cardHead}><h3>Ficha del agente</h3></div>
    <dl className={s.facts}>
      <div><dt>Modelo</dt><dd>{a.model ? <code>{a.model}</code> : "No declarado"}</dd></div>
      <div><dt>Versión vigente</dt><dd>{vigente ? nombreDeVersion(a, vigente.version) : "—"}</dd></div>
      {cambios.map(v => <div key={v.version ?? ""}><dt>Cambio de versión</dt><dd>{nombreDeVersion(a, v.version)} · {etiquetaDia(v.first_seen.slice(0, 10))}
        {regresionDe(a, v.version) ? ` · regresión ${regresionDe(a, v.version)}` : ""}</dd></div>)}
      {ultima && <div><dt>Última regresión</dt><dd>{ultima.tag} · {regresionDe(a, ultima.config_hash) ?? ultima.status} · {etiquetaDia(ultima.updated.slice(0, 10))}</dd></div>}
      <div><dt>Métricas con datos</dt><dd>{Object.values(t.m).filter(x => x.scored).length} de {METRICAS.length}</dd></div>
      <div><dt>Costo por ejecución</dt><dd>{t.costKnown ? usd(t.cost / t.costKnown) : "No medido"}</dd></div>
      {a.agent_id && <div><dt>Identificador</dt><dd><code>{a.agent_id}</code></dd></div>}
    </dl>
  </section>;
}

function heat(p: number | null) {
  if (p == null) return {background: "transparent"};
  const steps = ["var(--q1)", "var(--q2)", "var(--q3)", "var(--q4)", "var(--q5)"];
  const i = p < .7 ? 0 : p < .8 ? 1 : p < .9 ? 2 : p < .96 ? 3 : 4;
  return {background: steps[i], color: i >= 3 ? "var(--onDark)" : "var(--ink)"};
}

function Breakdown({ctx, node, onSel}: {ctx: Ctx; node: Nodo; onSel: (id: string) => void}) {
  const dias = diasActuales(ctx);
  const rows = node.hijos.map(id => {
    const cur = serie(ctx.datos, hojas(ctx.nodos, id), dias), t = total(cur);
    return {id, n: ctx.nodos[id], t, q: indiceDeCalidad(t), qs: cur.map(indiceDeCalidad)};
  }).sort((a, b) => b.t.runs - a.t.runs);
  const t = total(rows.map(r => r.t)), mlist = METRICAS.filter(m => t.m[m.clave]?.scored);
  const hijo = node.nivel === "root" ? "empresa" : "agente";
  return <>
    <section className={s.card}>
      <div className={s.cardHead}><h3>Desglose por {hijo}</h3><small>Seleccione una fila para bajar un nivel</small></div>
      <div className={s.scroll}><table className={s.table}>
        <thead><tr><th>{hijo === "empresa" ? "Empresa" : "Agente"}</th><th>Ejecuciones</th><th>Éxito técnico</th><th>Calidad</th><th>Tendencia</th><th>Incidentes</th><th>Tokens</th><th>Costo</th><th>p95</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id} onClick={() => onSel(r.id)} className={s.clickRow}>
          <td><button className={s.linkBtn} onClick={e => { e.stopPropagation(); onSel(r.id); }}><Icon level={r.n.nivel} />{r.n.nombre}</button>
            {r.n.agente && <small className={s.subtle}>{r.n.agente.model ?? "modelo no declarado"} · {nombreDeVersion(r.n.agente, versionVigente(r.n.agente)?.version)}</small>}</td>
          <td>{compact(r.t.runs)}</td><td>{pct(exitoTecnico(r.t))}</td><td>{pct(r.q)}</td>
          <td className={s.sparkCell}><Spark values={r.qs} color={C.s1} label={`Tendencia de calidad de ${r.n.nombre}`} /></td>
          <td>{nf(incidentes(r.t))}</td><td>{compact(r.t.tin + r.t.tout)}</td><td>{r.t.costKnown ? usd(r.t.cost) : "—"}</td><td>{ms(p95(ctx, r.t))}</td>
        </tr>)}</tbody>
      </table></div>
    </section>
    {mlist.length > 0 && <section className={s.card}>
      <div className={s.cardHead}><h3>Mapa de calor · qué tan bien está cada métrica</h3>
        <span className={s.heatLegend}>{["< 70", "70–80", "80–90", "90–96", "≥ 96"].map((l, i) => <span key={l}><i style={heat([.6, .75, .85, .93, .98][i])} />{l} %</span>)}</span></div>
      <div className={s.scroll}><table className={s.heat}>
        <thead><tr><th />{mlist.map(m => <th key={m.clave} title={m.desc}><span>{m.nombre}</span></th>)}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}><th><button className={s.linkBtn} onClick={() => onSel(r.id)}>{r.n.nombre}</button></th>
          {mlist.map(m => { const x = media(r.t, m.clave), b = x ? bondad(m, x.valor) : null; return <td key={m.clave} style={heat(b)}
            title={`${r.n.nombre} · ${m.nombre}: ${x ? pct(x.valor) + " en " + nf(x.n) + " respuestas" : "sin datos"}`}>{b == null ? "·" : nf(b * 100, 0)}</td>; })}
        </tr>)}</tbody>
      </table></div>
    </section>}
  </>;
}

/* Métricas */
function MetricsTab({ctx, node}: {ctx: Ctx; node: Nodo}) {
  const [open, setOpen] = useState<string | null>(null);
  const ids = hojas(ctx.nodos, node.id), cur = serie(ctx.datos, ids, diasActuales(ctx)), t = total(cur);
  const extra = Object.keys(t.m).filter(k => !METRICAS.some(m => m.clave === k)).map(metrica);
  const lista = [...METRICAS, ...extra];
  const toggle = (k: string) => setOpen(o => o === k ? null : k);
  return <section className={s.card}>
    <div className={s.cardHead}><h3>{lista.length} métricas del evaluador</h3><small>Seleccione una fila con datos para ver su tendencia</small></div>
    <div className={s.scroll}><table className={`${s.table} ${s.mtable}`}>
      <thead><tr>
        <th className={s.mChev} aria-label="Desplegar" /><th>Métrica</th><th>Estado</th><th className={s.num}>Valor</th><th>Objetivo</th>
        <th className={s.num}>Puntuadas</th><th className={s.num}>Falta evidencia</th><th className={s.num}>No aplica</th><th>Método</th>
      </tr></thead>
      {CATEGORIAS.map(cat => <tbody key={cat}>
        <tr className={s.groupRow}><th colSpan={9} scope="colgroup">{cat}</th></tr>
        {lista.filter(m => m.categoria === cat).flatMap(m => {
          const x = media(t, m.clave), a = t.m[m.clave], h = salud(m, x), con = !!x, isOpen = open === m.clave;
          const rows = [<tr key={m.clave} className={`${con ? s.clickRow : s.mNa} ${isOpen ? s.rowSel : ""}`} onClick={() => con && toggle(m.clave)}>
            <td className={s.mChev}>{con && <span aria-hidden className={`${s.rot} ${isOpen ? s.rotOn : ""}`}>▸</span>}</td>
            <td>{con
              ? <button className={s.linkBtn} aria-expanded={isOpen} onClick={e => { e.stopPropagation(); toggle(m.clave); }}>{m.nombre}</button>
              : <span className={s.mName}>{m.nombre}</span>}
              <small className={s.subtle} title={m.desc}>{m.desc}</small></td>
            <td><Status h={h} /></td>
            <td className={`${s.num} ${s.mVal}`}>{con ? pct(x!.valor) : "—"}</td>
            <td className={s.mScale}>{m.neutral ? `Vigilar si pasa de ${pct(m.bien, 0)}` : objetivo(m)}</td>
            <td className={s.num}>{a ? compact(a.scored) : "—"}</td>
            <td className={s.num}>{a ? compact(a.missing) : "—"}</td>
            <td className={s.num}>{a ? compact(a.na) : "—"}</td>
            <td className={s.mMethod}>{m.metodo}{m.referencia && <small className={s.subtle}>Necesita referencia del caso</small>}</td>
          </tr>];
          if (isOpen) rows.push(<tr key={m.clave + "-d"} className={s.expandRow}><td colSpan={9}>
            <MetricDetail ctx={ctx} m={m} node={node} cur={cur} />
          </td></tr>);
          return rows;
        })}
      </tbody>)}
    </table></div>
    <p className={s.empty}>«Falta evidencia» suele significar que la métrica necesita una referencia (casos de prueba o una etiqueta humana) que la ejecución no trae.</p>
  </section>;
}

function MetricDetail({ctx, m, node, cur}: {ctx: Ctx; m: Metrica; node: Nodo; cur: Dia[]}) {
  const dias = diasActuales(ctx), fmt = (v: number) => nf(v * 100, 1) + " %";
  const by = (node.nivel === "agent" ? [node.id] : node.hijos).map(id => {
    const x = media(total(serie(ctx.datos, hojas(ctx.nodos, id), dias)), m.clave);
    return x && {key: id, label: ctx.nodos[id].nombre, value: x.valor, sub: `${compact(x.n)} puntuadas`};
  }).filter(Boolean) as {key: string; label: string; value: number; sub: string}[];
  return <div className={s.expand}>
    <p className={s.desc}>{m.desc}</p>
    <div className={by.length > 1 ? s.detailGrid : ""}>
      <div>
        <h4 className={s.subhead}>Media diaria</h4>
        <LineChart label={`Media diaria de ${m.nombre}`} labels={dias.map(etiquetaDia)} fmt={fmt} yMin={0} yMax={1}
          markers={despliegues(ctx.nodos, hojas(ctx.nodos, node.id), dias)}
          threshold={{value: m.bien, label: `Objetivo ${objetivo(m)}`}}
          series={[{key: "mean", label: m.nombre, color: C.s1, values: cur.map(d => media(d, m.clave)?.valor ?? null)}]} />
      </div>
      {by.length > 1 && <div><h4 className={s.subhead}>Por {node.nivel === "root" ? "empresa" : "agente"}</h4>
        <HBars rows={by} fmt={v => pct(v)} color={C.s1} /></div>}
    </div>
  </div>;
}

/* Trazas: últimas ejecuciones reales del alcance elegido. */
function TracesTab({ctx, node, env}: {ctx: Ctx; node: Nodo; env: Entorno}) {
  const [items, setItems] = useState<Reciente[] | null>(null);
  const [error, setError] = useState("");
  const [selId, setSelId] = useState<number | null>(null);
  const [filter, setFilter] = useState<"all" | "error" | "low">("all");
  const desde = diasActuales(ctx)[0];
  useEffect(() => {
    const ac = new AbortController(), q = new URLSearchParams({mode: env, since: desde});
    if (node.tenant) q.set("org", node.tenant);
    if (node.agente?.agent_id) q.set("agent", node.agente.agent_id);
    setItems(null); setError(""); setSelId(null);
    api<Observacion>("observability", q, ac.signal).then(d => { if (!ac.signal.aborted) setItems(d.recent); })
      .catch((e: Error) => { if (!ac.signal.aborted) setError(e.message); });
    return () => ac.abort();
  }, [node.id, node.tenant, node.agente?.agent_id, env, desde]);
  if (error) return <section className={s.card}><p className={s.empty}>{error}</p></section>;
  if (!items) return <section className={s.card}><p className={s.empty}>Cargando ejecuciones…</p></section>;
  const calidad = (r: Reciente) => {
    const v = Object.entries(r.scores).map(([k, x]) => ({m: metrica(k), x})).filter(x => !x.m.neutral);
    return v.length ? v.reduce((a, x) => a + bondad(x.m, x.x), 0) / v.length : null;
  };
  const conError = (r: Reciente) => r.scores.technical_error === 1;
  const shown = items.filter(r => filter === "all" || (filter === "error" ? conError(r) : (calidad(r) ?? 1) < .8));
  const nodo = (r: Reciente) => ctx.nodos[idAgente(r.tenant, r.agent_id)];
  return <>
    <div className={s.toolbar}>
      <div className={s.segmented} role="group" aria-label="Filtrar ejecuciones">
        {([["all", `Todas (${items.length})`], ["error", `Con error (${items.filter(conError).length})`], ["low", `Calidad < 80 % (${items.filter(r => (calidad(r) ?? 1) < .8).length})`]] as const)
          .map(([k, l]) => <button key={k} aria-pressed={filter === k} className={filter === k ? s.segOn : ""} onClick={() => setFilter(k)}>{l}</button>)}
      </div>
      <small>Las {items.length} más recientes desde el {etiquetaDia(desde)} · {ENTORNOS[env]}</small>
    </div>
    {items.length === 0 ? <section className={s.card}><p className={s.empty}>Sin ejecuciones en este período.</p></section> :
    <div className={selId != null ? s.traceSplit : ""}>
      <section className={s.card}><div className={s.scroll}><table className={s.table}>
        <thead><tr><th>Hora (UTC)</th><th>Ejecución</th><th>Agente</th><th>Estado</th><th>Duración</th><th>Tokens</th><th>Costo</th><th>Calidad</th></tr></thead>
        <tbody>{shown.map(r => { const q = calidad(r); return <tr key={r.id} className={`${s.clickRow} ${r.id === selId ? s.rowSel : ""}`} onClick={() => setSelId(r.id)}>
          <td>{r.recorded_at.slice(5, 16).replace("T", " ")}</td>
          <td><button className={s.linkBtn} onClick={e => { e.stopPropagation(); setSelId(r.id); }}><code>#{r.id}</code></button>
            <small className={s.subtle}>{r.task_verified === true ? "Resuelta" : r.task_verified === false ? "No resuelta" : "Sin etiqueta"}{r.critical_incident ? " · incidente crítico" : ""}</small></td>
          <td>{nodo(r)?.nombre ?? "Agente"}</td>
          <td><Status h={r.scores.technical_error == null ? "na" : conError(r) ? "critical" : "good"} /></td>
          <td>{ms(r.duration_ms)}</td><td>{r.input_tokens == null ? "—" : compact(r.input_tokens + (r.output_tokens ?? 0))}</td>
          <td>{r.cost_usd == null ? "—" : usd(r.cost_usd)}</td>
          <td><Status h={saludDeCalidad(q)} compact /> {pct(q, 0)}</td>
        </tr>; })}</tbody>
      </table></div></section>
      {selId != null && <TraceDetail id={selId} nodo={nodo(items.find(r => r.id === selId)!)} onClose={() => setSelId(null)} />}
    </div>}
  </>;
}

function TraceDetail({id, nodo, onClose}: {id: number; nodo: Nodo | undefined; onClose: () => void}) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [paso, setPaso] = useState<string | null>(null);
  useEffect(() => {
    const ac = new AbortController();
    setD(null); setError(""); setPaso(null);
    api<Detail>("runs/" + id, new URLSearchParams(), ac.signal).then(x => { if (!ac.signal.aborted) setD(x); })
      .catch((e: Error) => { if (!ac.signal.aborted) setError(e.message); });
    return () => ac.abort();
  }, [id]);
  const lista = useMemo(() => d ? pasos(d.evidence) : [], [d]);
  if (error) return <section className={`${s.card} ${s.traceDetail}`}><p className={s.empty}>{error}</p></section>;
  if (!d) return <section className={`${s.card} ${s.traceDetail}`}><p className={s.empty}>Cargando la ejecución…</p></section>;
  const sel = lista.find(p => p.id === paso) ?? lista[0];
  const max = Math.max(1, ...lista.map(p => p.duracion ?? 0));
  const vs = veredictos(d.jobs as {status: string; results?: unknown}[]);
  const app = (d.consumption as {application?: Record<string, number | null>}).application ?? {};
  const tipos = [...new Set(lista.map(p => p.tipo))];
  return <section className={`${s.card} ${s.traceDetail}`}>
    <div className={s.cardHead}><div><small>Ejecución #{d.run.id} · {nodo?.nombre ?? "Agente"} · versión {nodo?.agente ? nombreDeVersion(nodo.agente, d.run.application_version) : versionCorta(d.run.application_version)}</small>
      <h3>{d.run.recorded_at.slice(0, 19).replace("T", " ")} UTC</h3></div><button className={s.ghost} onClick={onClose}>Cerrar</button></div>
    <div className={s.traceStats}>
      <span><small>Duración</small><b>{ms(d.run.duration_ms)}</b></span>
      <span><small>Tokens</small><b>{app.input_tokens == null ? "—" : compact((app.input_tokens ?? 0) + (app.output_tokens ?? 0))}</b></span>
      <span><small>Costo</small><b>{app.cost_usd == null ? "—" : usd(app.cost_usd)}</b></span>
      <span><small>Pasos</small><b>{lista.length}</b></span>
      <span><small>Evaluaciones</small><b>{vs.filter(v => v.estado === "scored").length} puntuadas</b></span>
    </div>
    {lista.length === 0 ? <p className={s.empty}>La evidencia de esta ejecución no trae pasos.</p> : <>
      <div className={s.legend}>{tipos.map(k => <span key={k}><i style={{background: tipo(k).color}} />{tipo(k).label}</span>)}
        <span>Barras: duración de cada paso (la evidencia no trae la hora de inicio)</span></div>
      <div className={s.waterfall} role="tree" aria-label="Pasos de la ejecución">
        {lista.map(p => <button key={p.id} role="treeitem" aria-selected={p.id === sel?.id} className={`${s.wfRow} ${p.id === sel?.id ? s.wfSel : ""}`} onClick={() => setPaso(p.id)}>
          <span className={s.wfName} style={{paddingLeft: p.profundidad * 16}}>
            {p.estado === "error" && <span className={`${s.status} ${s.h_critical}`}><i aria-hidden>✕</i></span>}{p.nombre}
          </span>
          <span className={s.wfTrack}><i style={{left: 0, width: `${Math.max(.4, (p.duracion ?? 0) / max * 100)}%`, background: tipo(p.tipo).color}}
            className={p.estado === "error" ? s.wfErr : ""} /></span>
          <span className={s.wfDur}>{ms(p.duracion)}</span>
        </button>)}
      </div></>}
    <div className={s.grid2}>
      {sel ? <dl className={s.facts}>
        <div><dt>Paso</dt><dd>{sel.nombre}</dd></div>
        <div><dt>Tipo</dt><dd>{tipo(sel.tipo).label}</dd></div>
        <div><dt>Duración</dt><dd>{ms(sel.duracion)}</dd></div>
        <div><dt>Estado</dt><dd>{sel.estado === "ok" ? "OK" : sel.estado === "error" ? "Error" : "Sin estado"}{sel.detalle ? ` · ${sel.detalle}` : ""}</dd></div>
      </dl> : <div />}
      <div>
        <h4 className={s.subhead}>Evaluaciones de la ejecución</h4>
        {vs.length === 0 ? <p className={s.empty}>Aún sin evaluar.</p> :
          <ul className={s.evalList}>{vs.map(v => { const m = metrica(v.metrica), h = v.estado !== "scored" || v.puntuacion == null ? "na" as const
            : bondad(m, v.puntuacion) >= .5 ? "good" as const : "critical" as const; return <li key={v.metrica}>
            <Status h={h} compact />
            <span>{m.nombre}<small>{m.categoria}</small></span>
            <em>{v.estado === "scored" && v.puntuacion != null ? pct(v.puntuacion, 0) : ESTADOS[v.estado] ?? v.estado}</em>
          </li>; })}</ul>}
      </div>
    </div>
  </section>;
}

/* Consumo */
function CostTab({ctx, node}: {ctx: Ctx; node: Nodo}) {
  const ids = hojas(ctx.nodos, node.id), dias = diasActuales(ctx), labels = dias.map(etiquetaDia);
  const cur = serie(ctx.datos, ids, dias), t = total(cur), p = total(serie(ctx.datos, ids, diasPrevios(ctx)));
  const kids = (node.nivel === "agent" ? [] : node.hijos).map(id => {
    const x = total(serie(ctx.datos, hojas(ctx.nodos, id), dias));
    return {key: id, label: ctx.nodos[id].nombre, value: x.cost, sub: `${compact(x.tin + x.tout)} tokens · ${x.costKnown ? usd(x.cost / x.costKnown) + " por ejecución" : "sin costo medido"}`};
  }).filter(k => k.value > 0).sort((a, b) => b.value - a.value);
  const porTokens = (x: Dia) => x.tokensKnown ? (x.tin + x.tout) / x.tokensKnown : null;
  return <>
    <div className={s.kpis}>
      <Kpi label="Tokens de entrada" value={compact(t.tin)} sub={`${pct(t.tin ? t.tcache / t.tin : null)} servidos desde caché`} delta={rel(t.tin, p.tin)} good="down" />
      <Kpi label="Tokens de salida" value={compact(t.tout)} delta={rel(t.tout, p.tout)} good="down" />
      <Kpi label="Tokens por ejecución" value={porTokens(t) == null ? "—" : compact(porTokens(t)!)} sub={`Medidos en ${nf(t.tokensKnown)} de ${nf(t.runs)} ejecuciones`}
        delta={rel(porTokens(t), porTokens(p))} good="down" />
      <Kpi label="Costo del agente" value={usd(t.cost)} delta={rel(t.cost, p.cost)} good="down" sub={t.costKnown ? `${usd(t.cost / t.costKnown)} por ejecución medida` : "Sin costo medido"} />
      <Kpi label="Juez (evaluador)" value={`${nf(t.judgeCalls)} llamadas`} sub={`${compact(t.judgeIn)} tokens de entrada · ${compact(t.judgeOut)} de salida`} delta={rel(t.judgeCalls, p.judgeCalls)} good="down" />
      <Kpi label="Costo por tarea resuelta" value={t.resolved && t.costKnown ? usd(t.cost / t.resolved) : "—"} sub={`${nf(t.resolved)} resueltas de ${nf(t.verified)} etiquetadas`} />
    </div>
    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Tokens por día</h3><small>Del agente</small></div>
        <BarChart label="Tokens diarios por tipo" labels={labels} fmt={compact}
          series={[{key: "in", label: "Entrada sin caché", color: C.s1, values: cur.map(d => d.tin - d.tcache)},
            {key: "cache", label: "Entrada en caché", color: C.s2, values: cur.map(d => d.tcache)},
            {key: "out", label: "Salida", color: C.s3, values: cur.map(d => d.tout)}]} /></section>
      <section className={s.card}><div className={s.cardHead}><h3>Costo diario</h3><small>El juez no tiene tarifa registrada: se cuenta en tokens</small></div>
        <BarChart label="Costo diario en dólares" labels={labels} fmt={v => "$" + nf(v, v < 1 ? 3 : v < 10 ? 1 : 0)}
          series={[{key: "app", label: "Agente", color: C.s1, values: cur.map(d => d.cost)}]} /></section>
    </div>
    <div className={s.grid2}>
      <section className={s.card}><div className={s.cardHead}><h3>Latencia diaria</h3><small>Aproximada por cubetas del 15 %</small></div>
        <LineChart label="Latencia p50 y p95" labels={labels} fmt={v => ms(v)} yMin={0}
          series={[{key: "p50", label: "p50", color: C.s1, values: cur.map(d => p50(ctx, d))}, {key: "p95", label: "p95", color: C.s2, values: cur.map(d => p95(ctx, d))}]} /></section>
      {kids.length > 0 ? <section className={s.card}><div className={s.cardHead}><h3>Costo por {node.nivel === "root" ? "empresa" : "agente"}</h3></div><HBars rows={kids} fmt={usd} color={C.s1} /></section>
        : <section className={s.card}><div className={s.cardHead}><h3>Juez por día</h3></div>
          <BarChart label="Llamadas diarias al juez" labels={labels} fmt={entero}
            series={[{key: "judge", label: "Llamadas al juez", color: C.s2, values: cur.map(d => d.judgeCalls)}]} /></section>}
    </div>
  </>;
}

/* Página */
export default function Observabilidad() {
  const [sel, setSel] = useState(RAIZ);
  const [env, setEnv] = useState<Entorno>("production");
  const [periodo, setPeriodo] = useState(30);
  const [tab, setTab] = useState<Tab>("resumen");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [datos, setDatos] = useState<Observacion | null>(null);
  const [dir, setDir] = useState<Directorio>(SIN_DIRECTORIO);
  const [error, setError] = useState("");
  const [vuelta, setVuelta] = useState(0);
  useEffect(() => { if (matchMedia("(prefers-color-scheme: dark)").matches) setTheme("dark"); }, []);
  const dias = useMemo(() => ventana(new Date()), [vuelta]);
  useEffect(() => {
    const ac = new AbortController();
    setDatos(null); setError("");
    Promise.all([api<Observacion>("observability", new URLSearchParams({mode: env, since: dias[0]}), ac.signal), directorio(ac.signal)])
      .then(([d, nombres]) => { if (!ac.signal.aborted) { setDatos(d); setDir(nombres); } })
      .catch((e: Error) => { if (!ac.signal.aborted) setError(e.message); });
    return () => ac.abort();
  }, [env, dias]);
  const nodos = useMemo(() => datos ? arbol(datos, dir) : null, [datos, dir]);
  const ctx = useMemo(() => datos && nodos ? {datos, nodos, dias, periodo} : null, [datos, nodos, dias, periodo]);
  const node = nodos?.[sel] ?? nodos?.[RAIZ];
  useEffect(() => { if (nodos && !nodos[sel]) setSel(RAIZ); }, [nodos, sel]);
  const crumbs = nodos && node ? ruta(nodos, node.id) : [];
  const nAgentes = nodos && node ? hojas(nodos, node.id).length : 0;
  const sub = !node ? "" : node.nivel === "agent" ? `${node.agente?.model ?? "Modelo no declarado"} · ${nombreDeVersion(node.agente!, versionVigente(node.agente!)?.version)}`
    : node.nivel === "root" ? `${node.hijos.length} ${node.hijos.length === 1 ? "empresa" : "empresas"} · ${nAgentes} ${nAgentes === 1 ? "agente" : "agentes"} con ejecuciones`
    : `${nAgentes} ${nAgentes === 1 ? "agente" : "agentes"} con ejecuciones`;
  return <div className={s.app} data-theme={theme}>
    <aside className={s.side}>
      <div className={s.brand}><span className={s.logo} aria-hidden>◆</span><div><b>Bitlink</b><small>Observabilidad de agentes</small></div></div>
      {ctx ? <Tree ctx={ctx} sel={node!.id} onSel={setSel} /> : <p className={s.empty}>{error ? "" : "Cargando…"}</p>}
      <div className={s.sideFoot}><a href={rutaWeb("/")}>← Panel de evaluaciones</a><small>Datos reales · días en UTC · hasta {etiquetaDia(diaUTC(new Date()))}</small></div>
    </aside>
    <div className={s.main}>
      <div className={s.top}>
        <ol className={s.crumbs} aria-label="Ruta">{crumbs.map((c, i) => <li key={c.id}>{i < crumbs.length - 1 ? <button onClick={() => setSel(c.id)}>{c.nombre}</button> : <span aria-current="page">{c.nombre}</span>}</li>)}</ol>
        <div className={s.filters}>
          <label><span>Entorno</span><select value={env} onChange={e => setEnv(e.target.value as Entorno)}>{(Object.keys(ENTORNOS) as Entorno[]).map(k => <option key={k} value={k}>{ENTORNOS[k]}</option>)}</select></label>
          <div className={s.segmented} role="group" aria-label="Período">{[7, 14, 30].map(p => <button key={p} aria-pressed={periodo === p} className={periodo === p ? s.segOn : ""} onClick={() => setPeriodo(p)}>{p} d</button>)}</div>
          <button className={s.ghost} onClick={() => setVuelta(v => v + 1)}>Actualizar</button>
          <button className={s.ghost} onClick={() => setTheme(t => t === "dark" ? "light" : "dark")} aria-label="Cambiar tema">{theme === "dark" ? "☀ Claro" : "☾ Oscuro"}</button>
        </div>
      </div>
      {error ? <div className={s.content}><section className={s.card}><p className={s.empty}>{error}</p></section></div>
        : !ctx || !node ? <div className={s.content}><section className={s.card}><p className={s.empty}>Cargando datos de evaluación…</p></section></div>
        : node.hijos.length === 0 && node.nivel === "root" ? <div className={s.content}><section className={s.card}><p className={s.empty}>
          Aún no hay ejecuciones en {ENTORNOS[env].toLowerCase()} en los últimos {DIAS} días.</p></section></div>
        : <>
          <div className={s.titleRow}>
            <span className={s.levelIcon}><Icon level={node.nivel} /></span>
            <div><small>{LEVEL[node.nivel]}</small><h1>{node.nombre}</h1><p>{sub}</p></div>
          </div>
          <div className={s.tabs} role="tablist">{([["resumen", "Resumen"], ["metricas", "Métricas"], ["trazas", "Trazas"], ["consumo", "Consumo y costo"]] as const)
            .map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? s.tabOn : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
          <div className={s.content} key={node.id + "|" + tab}>
            {tab === "resumen" && <Overview ctx={ctx} node={node} onSel={setSel} />}
            {tab === "metricas" && <MetricsTab ctx={ctx} node={node} />}
            {tab === "trazas" && <TracesTab ctx={ctx} node={node} env={env} />}
            {tab === "consumo" && <CostTab ctx={ctx} node={node} />}
          </div>
        </>}
    </div>
  </div>;
}
