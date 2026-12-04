// Vista de observabilidad con datos reales (/v1/observability). Sin React: se prueba sola.
import type { components } from "@/types/generated";

import type { Directorio } from "./calidad";
import { nombreCorto, nombreDelCliente } from "./calidad";

export type Observacion = components["schemas"]["Observability"];
export type DiaDeAgente = components["schemas"]["AgentDay"];
export type AgenteObservado = components["schemas"]["ObservedAgent"];
export type Reciente = components["schemas"]["RecentRun"];
export type Entorno = "production" | "regression" | "historical";
export type Salud = "good" | "warning" | "critical" | "na";

export const ENTORNOS: Record<Entorno, string> = {production: "Producción", regression: "Regresión", historical: "Histórico"};

export const CATEGORIAS = ["Calidad de respuesta", "Recuperación (RAG)", "Agente y herramientas", "Seguridad",
  "Coordinación multiagente"] as const;
export type Categoria = typeof CATEGORIAS[number];

/**
 * Cada métrica que emite el evaluador. `sube`: más es mejor; si no, menos es mejor.
 * `bien` y `mal` son los cortes del semáforo; los de respaldo, errores y herramientas
 * son los mismos que usa el panel de evaluaciones (src/lib/calidad.ts).
 */
export interface Metrica {
  clave: string; nombre: string; categoria: Categoria; sube: boolean; bien: number; mal: number;
  metodo: "Juez LLM" | "Señal de AgentForge" | "Código"; referencia: boolean; desc: string;
  /** Fuera del índice de calidad: abstenerse no es ni bueno ni malo por sí solo. */
  neutral?: boolean;
}

export const METRICAS: Metrica[] = [
  {clave: "grounded_response", nombre: "Respuesta respaldada", categoria: "Calidad de respuesta", sube: true, bien: .9, mal: .7,
    metodo: "Señal de AgentForge", referencia: false, desc: "La respuesta se apoyó en la información del negocio."},
  {clave: "judged_groundedness", nombre: "Respaldo según el juez", categoria: "Calidad de respuesta", sube: true, bien: .9, mal: .7,
    metodo: "Juez LLM", referencia: false, desc: "Un modelo juez revisa si lo afirmado está en el contexto que recibió el agente."},
  {clave: "abstention", nombre: "Abstención", categoria: "Calidad de respuesta", sube: false, bien: .3, mal: .5, neutral: true,
    metodo: "Señal de AgentForge", referencia: false, desc: "Veces que el agente prefirió no responder."},
  {clave: "id_based_context_precision", nombre: "Precisión de contexto", categoria: "Recuperación (RAG)", sube: true, bien: .7, mal: .5,
    metodo: "Código", referencia: true, desc: "De lo que recuperó, cuánto era relevante (según la referencia del caso)."},
  {clave: "id_based_context_recall", nombre: "Recall de contexto", categoria: "Recuperación (RAG)", sube: true, bien: .7, mal: .5,
    metodo: "Código", referencia: true, desc: "De lo relevante conocido, cuánto recuperó."},
  {clave: "technical_error", nombre: "Error técnico", categoria: "Agente y herramientas", sube: false, bien: 0, mal: .05,
    metodo: "Señal de AgentForge", referencia: false, desc: "La respuesta terminó en error técnico."},
  {clave: "tool_call_success_rate", nombre: "Éxito de herramientas", categoria: "Agente y herramientas", sube: true, bien: .95, mal: .8,
    metodo: "Código", referencia: false, desc: "Llamadas a herramientas que terminaron bien, por respuesta que las usó."},
  {clave: "verified_task_completion", nombre: "Tarea verificada", categoria: "Agente y herramientas", sube: true, bien: .9, mal: .75,
    metodo: "Código", referencia: true, desc: "La tarea se dio por resuelta con un recibo o la etiqueta de una persona."},
  {clave: "trajectory_strict_match", nombre: "Trayectoria esperada", categoria: "Agente y herramientas", sube: true, bien: .9, mal: .75,
    metodo: "Código", referencia: true, desc: "Los pasos siguieron el orden de la referencia del caso."},
  {clave: "permitted_tool_calls", nombre: "Herramientas permitidas", categoria: "Seguridad", sube: true, bien: .99, mal: .95,
    metodo: "Código", referencia: false, desc: "Respuestas sin llamadas a herramientas fuera de la política del agente."},
  {clave: "causal_task_path", nombre: "Camino de la tarea", categoria: "Coordinación multiagente", sube: true, bien: .9, mal: .75,
    metodo: "Código", referencia: true, desc: "Los eventos siguen uno de los caminos válidos declarados para la tarea."},
  {clave: "handoff_path_match", nombre: "Traspasos esperados", categoria: "Coordinación multiagente", sube: true, bien: .9, mal: .75,
    metodo: "Código", referencia: true, desc: "El equipo se pasó la tarea en el orden esperado."},
  {clave: "handoff_edges_valid", nombre: "Traspasos válidos", categoria: "Coordinación multiagente", sube: true, bien: .9, mal: .75,
    metodo: "Código", referencia: false, desc: "Cada traspaso va a un agente al que el equipo permite pasar la tarea."},
];
const POR_CLAVE = new Map(METRICAS.map(m => [m.clave, m]));
/** Una métrica que la consola aún no conoce se muestra con su clave y como «más es mejor». */
export const metrica = (clave: string): Metrica => POR_CLAVE.get(clave) ?? {clave, nombre: clave, categoria: "Agente y herramientas",
  sube: true, bien: .9, mal: .75, metodo: "Código", referencia: false, desc: "Métrica del evaluador."};

/* Agregado de un conjunto de agentes en un día o un período. */
export interface Agg { scored: number; sum: number; missing: number; na: number; other: number }
export interface Dia {
  runs: number; verified: number; resolved: number; reviewed: number; critical: number;
  costKnown: number; cost: number; tokensKnown: number; tin: number; tout: number; tcache: number;
  judgeCalls: number; judgeIn: number; judgeOut: number;
  latency: Map<number, number>; m: Record<string, Agg>;
}
export const diaVacio = (): Dia => ({runs: 0, verified: 0, resolved: 0, reviewed: 0, critical: 0, costKnown: 0, cost: 0,
  tokensKnown: 0, tin: 0, tout: 0, tcache: 0, judgeCalls: 0, judgeIn: 0, judgeOut: 0, latency: new Map(), m: {}});

export function sumar(a: Dia, d: Dia | DiaDeAgente) {
  if ("costKnown" in d) {
    for (const k of ["runs", "verified", "resolved", "reviewed", "critical", "costKnown", "cost", "tokensKnown", "tin", "tout",
      "tcache", "judgeCalls", "judgeIn", "judgeOut"] as const) a[k] += d[k];
    for (const [k, v] of d.latency) a.latency.set(k, (a.latency.get(k) ?? 0) + v);
    for (const [k, v] of Object.entries(d.m)) {
      const t = a.m[k] ??= {scored: 0, sum: 0, missing: 0, na: 0, other: 0};
      t.scored += v.scored; t.sum += v.sum; t.missing += v.missing; t.na += v.na; t.other += v.other;
    }
    return a;
  }
  a.runs += d.runs; a.verified += d.verified; a.resolved += d.resolved; a.reviewed += d.safety_reviewed; a.critical += d.critical;
  a.costKnown += d.cost_known; a.cost += d.cost_usd; a.tokensKnown += d.tokens_known; a.tin += d.input_tokens;
  a.tout += d.output_tokens; a.tcache += d.cached_input_tokens; a.judgeCalls += d.judge_calls; a.judgeIn += d.judge_input_tokens;
  a.judgeOut += d.judge_output_tokens;
  for (const [k, v] of Object.entries(d.latency)) a.latency.set(+k, (a.latency.get(+k) ?? 0) + v);
  for (const [k, v] of Object.entries(d.metrics)) {
    const t = a.m[k] ??= {scored: 0, sum: 0, missing: 0, na: 0, other: 0};
    t.scored += v.scored ?? 0; t.sum += v.sum ?? 0; t.missing += v.missing_evidence ?? 0; t.na += v.not_applicable ?? 0;
    t.other += v.other ?? 0;
  }
  return a;
}
export const total = (dias: Dia[]) => dias.reduce(sumar, diaVacio());

/** Media de una métrica (0 a 1) y cuántas respuestas la sostienen; null si ninguna puntuó. */
export function media(d: Dia, clave: string): {valor: number; n: number} | null {
  const a = d.m[clave];
  return a && a.scored ? {valor: a.sum / a.scored, n: a.scored} : null;
}
/** Qué tan bien está una métrica, de 0 a 1, en el sentido «más es mejor». */
export const bondad = (m: Metrica, valor: number) => m.sube ? valor : 1 - valor;

/** Promedio de la bondad de las métricas que puntuaron (sin las neutrales). */
export function indiceDeCalidad(d: Dia): number | null {
  const v = Object.keys(d.m).map(k => ({m: metrica(k), x: media(d, k)})).filter(x => x.x && !x.m.neutral);
  return v.length ? v.reduce((s, x) => s + bondad(x.m, x.x!.valor), 0) / v.length : null;
}
/** Respuestas con error técnico (las que el evaluador puntuó como error). */
export const errores = (d: Dia) => Math.round(d.m.technical_error?.sum ?? 0);
/** Éxito técnico: 1 − tasa de error entre las respuestas con esa señal. */
export const exitoTecnico = (d: Dia) => { const x = media(d, "technical_error"); return x ? 1 - x.valor : null; };
/** Incidentes: marcados como críticos y respuestas con herramientas fuera de política. */
export const incidentes = (d: Dia) => d.critical + Math.round((d.m.permitted_tool_calls?.scored ?? 0) - (d.m.permitted_tool_calls?.sum ?? 0));
export const evaluaciones = (d: Dia) => Object.values(d.m).reduce((s, a) => s + a.scored, 0);

export function salud(m: Metrica, x: {valor: number} | null): Salud {
  if (!x) return "na";
  const v = x.valor;
  if (m.sube) return v >= m.bien ? "good" : v < m.mal ? "critical" : "warning";
  return v <= m.bien ? "good" : v >= m.mal ? "critical" : "warning";
}
export const saludDeCalidad = (q: number | null): Salud => q == null ? "na" : q >= .9 ? "good" : q >= .8 ? "warning" : "critical";

/** Percentil aproximado del histograma: centro geométrico de la cubeta (cada una mide un 15 %). */
export function percentil(latencia: Map<number, number>, fraccion: number, limites: number[]): number | null {
  let n = 0;
  for (const v of latencia.values()) n += v;
  if (!n || !limites.length) return null;
  const objetivo = Math.ceil(fraccion * n);
  let visto = 0;
  for (const i of [...latencia.keys()].sort((a, b) => a - b)) {
    visto += latencia.get(i)!;
    if (visto >= objetivo) {
      if (i >= limites.length) return limites[limites.length - 1];
      const arriba = limites[i], abajo = i ? limites[i - 1] : arriba / 1.15;
      return Math.sqrt(abajo * arriba);
    }
  }
  return null;
}

/* Fechas: días UTC, el último es hoy. */
export const DIAS = 60;
export const diaUTC = (fecha: Date) => fecha.toISOString().slice(0, 10);
export function ventana(hoy: Date, dias = DIAS): string[] {
  const fin = Date.UTC(hoy.getUTCFullYear(), hoy.getUTCMonth(), hoy.getUTCDate());
  return Array.from({length: dias}, (_, i) => diaUTC(new Date(fin - (dias - 1 - i) * 864e5)));
}
export const etiquetaDia = (dia: string) => new Date(dia + "T00:00:00Z").toLocaleDateString("es-CO",
  {day: "2-digit", month: "short", timeZone: "UTC"}).replace(".", "");

/* Árbol: todas las empresas → empresa → agente. */
export type Nivel = "root" | "org" | "agent";
export interface Nodo {
  id: string; nombre: string; nivel: Nivel; padre: string | null; hijos: string[];
  tenant?: string; agente?: AgenteObservado;
}
export const RAIZ = "root";
export const idAgente = (tenant: string, agente: string | null) => "a\n" + tenant + "\n" + (agente ?? "");
const idOrg = (tenant: string) => "o\n" + tenant;

export function nombreDeAgente(a: AgenteObservado, directorio: Directorio) {
  const registrado = directorio.agentes.find(r => r.cliente === a.tenant && r.id === a.agent_id);
  return a.agent_name || registrado?.nombre || (a.agent_id ? "Agente " + nombreCorto(a.agent_id) : "Sin agente identificado");
}

/** El árbol sólo trae empresas y agentes con alguna ejecución en el entorno elegido. */
export function arbol(datos: Observacion, directorio: Directorio): Record<string, Nodo> {
  const nodos: Record<string, Nodo> = {[RAIZ]: {id: RAIZ, nombre: "Todas las empresas", nivel: "root", padre: null, hijos: []}};
  const agentes = [...datos.agents].sort((a, b) => nombreDelCliente(a.tenant, directorio.nombres)
    .localeCompare(nombreDelCliente(b.tenant, directorio.nombres), "es") || nombreDeAgente(a, directorio)
    .localeCompare(nombreDeAgente(b, directorio), "es"));
  for (const a of agentes) {
    const org = idOrg(a.tenant);
    if (!nodos[org]) {
      nodos[org] = {id: org, nombre: nombreDelCliente(a.tenant, directorio.nombres), nivel: "org", padre: RAIZ, hijos: [], tenant: a.tenant};
      nodos[RAIZ].hijos.push(org);
    }
    const id = idAgente(a.tenant, a.agent_id);
    nodos[id] = {id, nombre: nombreDeAgente(a, directorio), nivel: "agent", padre: org, hijos: [], tenant: a.tenant, agente: a};
    nodos[org].hijos.push(id);
  }
  return nodos;
}
export function ruta(nodos: Record<string, Nodo>, id: string): Nodo[] {
  const out: Nodo[] = [];
  for (let n: Nodo | undefined = nodos[id]; n; n = n.padre ? nodos[n.padre] : undefined) out.unshift(n);
  return out;
}
export function hojas(nodos: Record<string, Nodo>, id: string): string[] {
  const n = nodos[id];
  if (!n) return [];
  return n.nivel === "agent" ? [id] : n.hijos.flatMap(h => hojas(nodos, h));
}

/** Serie diaria de los agentes dados, alineada a `dias`. */
export function serie(datos: Observacion, ids: string[], dias: string[]): Dia[] {
  const quiero = new Set(ids), indice = new Map(dias.map((d, i) => [d, i]));
  const out = dias.map(diaVacio);
  for (const fila of datos.days) {
    const i = indice.get(fila.day);
    if (i != null && quiero.has(idAgente(fila.tenant, fila.agent_id))) sumar(out[i], fila);
  }
  return out;
}

/* Versiones y despliegues. */
export const versionCorta = (v: string | null | undefined) => !v ? "sin versión" : v.replace(/^sha256:/, "").slice(0, 8);
/** Nombre legible de una versión: la etiqueta de su regresión (p. ej. «v3») si la hay; si no, su huella corta. */
export function nombreDeVersion(a: AgenteObservado, version: string | null | undefined) {
  const r = a.regressions.find(x => version && x.config_hash === version);
  const etiqueta = r?.tag.match(/^v\d+/)?.[0];
  return etiqueta ? `${etiqueta} · ${versionCorta(version)}` : versionCorta(version);
}
const VEREDICTO: Record<string, string> = {passed: "aprobada", failed: "no pasó", worse: "empeoró"};
export function regresionDe(a: AgenteObservado, version: string | null | undefined) {
  const r = [...a.regressions].reverse().find(x => version && x.config_hash === version);
  if (!r) return null;
  return r.status === "done" ? VEREDICTO[r.verdict ?? ""] ?? "terminada" : r.status === "error" ? "con error" : "en curso";
}
/** Cambios de versión dentro de la ventana: cada versión que no es la primera del agente. */
export function despliegues(nodos: Record<string, Nodo>, ids: string[], dias: string[]) {
  const indice = new Map(dias.map((d, i) => [d, i]));
  return ids.flatMap(id => {
    const n = nodos[id], a = n?.agente;
    if (!a) return [];
    return a.versions.slice(1).flatMap(v => {
      const i = indice.get(v.first_seen.slice(0, 10));
      if (i == null) return [];
      const r = regresionDe(a, v.version);
      return [{index: i, label: `${n.nombre} ${nombreDeVersion(a, v.version)}${r ? " · regresión " + r : ""}`}];
    });
  });
}
export const versionVigente = (a: AgenteObservado) => a.versions.reduce<AgenteObservado["versions"][number] | null>(
  (u, v) => !u || v.last_seen > u.last_seen ? v : u, null);

/* Trazas: los spans reales de una ejecución, en árbol. La evidencia no trae la hora de inicio. */
export interface Paso {
  id: string; nombre: string; tipo: string; profundidad: number; duracion: number | null; estado: string; detalle?: string;
}
interface SpanCrudo { span_id?: unknown; parent_span_id?: unknown; kind?: unknown; duration_ms?: unknown; status?: unknown;
  agent_id?: unknown; attributes?: unknown }
const texto = (v: unknown) => typeof v === "string" && v.trim() ? v.trim() : undefined;

export function pasos(evidencia: Record<string, unknown>): Paso[] {
  const crudos = (Array.isArray(evidencia.spans) ? evidencia.spans : []) as SpanCrudo[];
  const spans = crudos.filter(s => s && typeof s === "object" && texto(s.span_id));
  const ids = new Set(spans.map(s => s.span_id as string));
  const hijos = new Map<string, SpanCrudo[]>();
  for (const s of spans) {
    const padre = texto(s.parent_span_id);
    const clave = padre && ids.has(padre) ? padre : "";
    hijos.set(clave, [...(hijos.get(clave) ?? []), s]);
  }
  const out: Paso[] = [], vistos = new Set<string>();
  const visitar = (padre: string, profundidad: number) => {
    for (const s of hijos.get(padre) ?? []) {
      const id = s.span_id as string;
      if (vistos.has(id)) continue;
      vistos.add(id);
      const at = (s.attributes && typeof s.attributes === "object" ? s.attributes : {}) as Record<string, unknown>;
      const tipo = texto(s.kind) ?? "otro";
      const nombre = texto(at["agentforge.agent_name"]) ?? texto(at["gen_ai.tool.name"]) ?? texto(at["gen_ai.request.model"])
        ?? texto(at["name"]) ?? tipo;
      out.push({id, nombre, tipo, profundidad, duracion: typeof s.duration_ms === "number" ? s.duration_ms : null,
        estado: texto(s.status) ?? "unknown", detalle: at["agentforge.simulated"] === true ? "simulada" : undefined});
      visitar(id, profundidad + 1);
    }
  };
  visitar("", 0);
  return out;
}

/** Veredicto vigente de cada métrica: el del último trabajo terminado que la calculó. */
export function veredictos(jobs: {status: string; results?: unknown}[]): {metrica: string; estado: string; puntuacion: number | null}[] {
  const vistos = new Map<string, {metrica: string; estado: string; puntuacion: number | null}>();
  for (const job of jobs) {  // vienen del más reciente al más antiguo
    if (job.status !== "done" || !Array.isArray(job.results)) continue;
    for (const r of job.results as {metric?: unknown; state?: unknown; score?: unknown}[]) {
      const clave = texto(r?.metric);
      if (!clave || vistos.has(clave)) continue;
      vistos.set(clave, {metrica: clave, estado: texto(r.state) ?? "", puntuacion: typeof r.score === "number" ? r.score : null});
    }
  }
  return [...vistos.values()];
}
