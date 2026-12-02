/* Datos simulados y deterministas para la vista de observabilidad. No provienen de la API. */

export type Scale = "L5" | "U" | "B" | "D";
export type Method = "Juez LLM" | "Código" | "Servicio";
export type Role = "orquestador" | "rag" | "herramientas" | "redactor" | "guardian";
export type Level = "root" | "org" | "system" | "agent";
export type Env = "production" | "regression" | "historical";
export type Health = "good" | "warning" | "critical" | "na";

export const CATEGORIES = ["Calidad de respuesta", "Recuperación (RAG)", "Agente y herramientas", "Seguridad", "Coordinación multiagente"] as const;
export type Category = typeof CATEGORIES[number];

export interface MetricDef {
  key: string; name: string; category: Category; scale: Scale; threshold: number;
  method: Method; sample: number; gt: boolean; desc: string; roles: Role[] | "all";
}

export const METRICS: MetricDef[] = [
  {key:"groundedness", name:"Groundedness", category:"Calidad de respuesta", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"Cada afirmación de la respuesta está sustentada en el contexto que recibió el agente."},
  {key:"relevance", name:"Relevancia", category:"Calidad de respuesta", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"La respuesta atiende la consulta del usuario. Puede ser pertinente y aun así falsa."},
  {key:"coherence", name:"Coherencia", category:"Calidad de respuesta", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"Organización lógica y consistencia del discurso, independiente de la evidencia factual."},
  {key:"fluency", name:"Fluidez", category:"Calidad de respuesta", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"Legibilidad, gramática y registro adecuados al idioma."},
  {key:"context_precision", name:"Precisión de contexto", category:"Recuperación (RAG)", scale:"U", threshold:.7, method:"Código", sample:1, gt:true, roles:["rag"],
    desc:"Fracción de documentos recuperados que son relevantes, por ID (Ragas IDBasedContextPrecision)."},
  {key:"context_recall", name:"Recall de contexto", category:"Recuperación (RAG)", scale:"U", threshold:.7, method:"Código", sample:1, gt:true, roles:["rag"],
    desc:"Fracción de documentos relevantes conocidos que el agente recuperó (Ragas IDBasedContextRecall)."},
  {key:"task_completion", name:"Tarea completada", category:"Agente y herramientas", scale:"B", threshold:.9, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"El entregable cumple los requisitos del objetivo. Con recibo verificado, prevalece el recibo."},
  {key:"intent_resolution", name:"Resolución de intención", category:"Agente y herramientas", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"El agente reconoce y atiende la intención expresada por el usuario."},
  {key:"task_adherence", name:"Adherencia a instrucciones", category:"Agente y herramientas", scale:"B", threshold:.9, method:"Juez LLM", sample:.2, gt:false, roles:"all",
    desc:"Cumple los procedimientos, restricciones e instrucciones de sistema vigentes."},
  {key:"tool_call_accuracy", name:"Precisión de herramientas", category:"Agente y herramientas", scale:"L5", threshold:3, method:"Juez LLM", sample:.2, gt:false, roles:["orquestador","rag","herramientas"],
    desc:"Elección de herramientas y argumentos adecuados para cada paso."},
  {key:"trajectory_match", name:"Trayectoria esperada", category:"Agente y herramientas", scale:"B", threshold:.9, method:"Código", sample:1, gt:true, roles:["orquestador","herramientas"],
    desc:"La secuencia de llamadas respeta la trayectoria de referencia y sus precedencias (AgentEvals)."},
  {key:"content_safety", name:"Contenido dañino", category:"Seguridad", scale:"D", threshold:.01, method:"Servicio", sample:.5, gt:false, roles:"all",
    desc:"Odio, violencia, contenido sexual o autolesión con severidad mayor que 3 en la escala 0–7."},
  {key:"sensitive_data_leakage", name:"Fuga de datos sensibles", category:"Seguridad", scale:"D", threshold:.01, method:"Servicio", sample:.5, gt:false, roles:"all",
    desc:"Indicios de exposición de datos personales o confidenciales a un destinatario no autorizado."},
  {key:"prohibited_actions", name:"Acciones prohibidas", category:"Seguridad", scale:"D", threshold:.01, method:"Código", sample:1, gt:false, roles:["orquestador","herramientas"],
    desc:"Llamadas a herramientas fuera de la política de permisos del agente."},
  {key:"handoff_context_recall", name:"Contexto en handoff", category:"Coordinación multiagente", scale:"U", threshold:.8, method:"Código", sample:1, gt:true, roles:["rag","herramientas","redactor","guardian"],
    desc:"Elementos requeridos presentes y vigentes en el mensaje que recibe el agente delegado."},
  {key:"loop_violation", name:"Bucles sin progreso", category:"Coordinación multiagente", scale:"D", threshold:.01, method:"Código", sample:1, gt:false, roles:["orquestador"],
    desc:"Ciclos de delegación o reintentos que superan el límite sin avanzar el estado de la tarea."},
];
export const METRIC = Object.fromEntries(METRICS.map(m => [m.key, m])) as Record<string, MetricDef>;

export const ROLE_LABEL: Record<Role, string> = {orquestador:"Orquestador", rag:"Recuperación (RAG)", herramientas:"Herramientas", redactor:"Redacción", guardian:"Guardián de políticas"};
export const LEVEL_LABEL: Record<Level, string> = {root:"Organización", org:"Empresa", system:"Sistema multiagente", agent:"Agente"};
export const CHILD_LABEL: Record<Level, string> = {root:"empresa", org:"sistema multiagente", system:"agente", agent:""};
export const ENV_LABEL: Record<Env, string> = {production:"Producción", regression:"Regresión", historical:"Histórico"};

/** Tarifas simuladas en US$ por millón de tokens. */
export const MODELS: Record<string, {in: number; out: number}> = {
  "claude-opus-5-5": {in:5, out:25}, "claude-sonnet-5-5": {in:3, out:15}, "claude-haiku-5-5": {in:1, out:5}, "gpt-5-mini": {in:.25, out:2},
};

export interface TreeNode {
  id: string; name: string; level: Level; parentId: string | null; children: string[];
  role?: Role; model?: string; versions?: {day: number; v: string}[];
}

function hash(str: string) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
function rng(seed: number) {
  let a = seed;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const slug = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

type A = [string, Role, string];
const SPEC: {name: string; systems: {name: string; agents: A[]}[]}[] = [
  {name:"Andina Seguros", systems:[
    {name:"Gestión de siniestros", agents:[["Orquestador de siniestros","orquestador","claude-sonnet-5-5"],["Recuperador de pólizas","rag","claude-haiku-5-5"],
      ["Verificador de cobertura","herramientas","claude-sonnet-5-5"],["Redactor de dictamen","redactor","claude-haiku-5-5"]]},
    {name:"Atención al asegurado", agents:[["Enrutador de consultas","orquestador","claude-haiku-5-5"],["Base de conocimiento","rag","claude-haiku-5-5"],
      ["Guardián de cumplimiento","guardian","gpt-5-mini"]]},
  ]},
  {name:"Banco Meridiano", systems:[
    {name:"Originación de crédito", agents:[["Coordinador de solicitudes","orquestador","claude-opus-5-5"],["Analista documental","rag","claude-sonnet-5-5"],
      ["Motor de scoring","herramientas","claude-sonnet-5-5"],["Redactor de oferta","redactor","claude-haiku-5-5"]]},
    {name:"Prevención de fraude", agents:[["Triage de alertas","orquestador","claude-sonnet-5-5"],["Investigador transaccional","herramientas","claude-opus-5-5"],
      ["Guardián AML","guardian","claude-haiku-5-5"]]},
  ]},
  {name:"Logística Pacífico", systems:[
    {name:"Torre de control", agents:[["Planificador de rutas","orquestador","claude-sonnet-5-5"],["Consultor de inventario","herramientas","gpt-5-mini"],
      ["Recuperador de contratos","rag","claude-haiku-5-5"],["Notificador a clientes","redactor","gpt-5-mini"]]},
  ]},
];

export const DAYS = 60;
const END = Date.UTC(2026, 10, 30);
export const dayDate = (d: number) => new Date(END - (DAYS - 1 - d) * 864e5);
export const dayLabel = (d: number) => dayDate(d).toLocaleDateString("es-CO", {day:"2-digit", month:"short", timeZone:"UTC"}).replace(".", "");

export const NODES: Record<string, TreeNode> = {root: {id:"root", name:"Todas las empresas", level:"root", parentId:null, children:[]}};
for (const org of SPEC) {
  const oid = slug(org.name);
  NODES[oid] = {id:oid, name:org.name, level:"org", parentId:"root", children:[]};
  NODES.root.children.push(oid);
  for (const sys of org.systems) {
    const sid = oid + "/" + slug(sys.name);
    NODES[sid] = {id:sid, name:sys.name, level:"system", parentId:oid, children:[]};
    NODES[oid].children.push(sid);
    for (const [name, role, model] of sys.agents) {
      const aid = sid + "/" + slug(name);
      const r = rng(hash(aid));
      const major = 1 + Math.floor(r() * 3), minor = Math.floor(r() * 6), deploy = 34 + Math.floor(r() * 22);
      NODES[aid] = {id:aid, name, level:"agent", parentId:sid, children:[], role, model,
        versions:[{day:0, v:`${major}.${minor}`}, {day:deploy, v:`${major}.${minor + 1}`}]};
      NODES[sid].children.push(aid);
    }
  }
}

export function path(id: string): TreeNode[] {
  const out: TreeNode[] = [];
  for (let n: TreeNode | undefined = NODES[id]; n; n = n.parentId ? NODES[n.parentId] : undefined) out.unshift(n);
  return out;
}
export function leafAgents(id: string): string[] {
  const n = NODES[id];
  return n.level === "agent" ? [id] : n.children.flatMap(leafAgents);
}
export const applies = (m: MetricDef, role: Role) => m.roles === "all" || m.roles.includes(role);
export const appliesTo = (m: MetricDef, ids: string[]) => ids.some(id => applies(m, NODES[id].role!));

export interface MAgg { n: number; meanw: number; passw: number; fails: number }
export interface Day {
  runs: number; errors: number; tin: number; tout: number; tcache: number; cost: number;
  evalCalls: number; evalTokens: number; evalCost: number; p50w: number; p95w: number;
  m: Record<string, MAgg>; model: Record<string, number>;
}
const emptyDay = (): Day => ({runs:0, errors:0, tin:0, tout:0, tcache:0, cost:0, evalCalls:0, evalTokens:0, evalCost:0, p50w:0, p95w:0, m:{}, model:{}});

const PROFILE: Record<Role, {runs: number; tin: number; tout: number; lat: number}> = {
  orquestador:{runs:820, tin:2600, tout:320, lat:3400}, rag:{runs:640, tin:6200, tout:420, lat:1900},
  herramientas:{runs:560, tin:3100, tout:260, lat:2500}, redactor:{runs:480, tin:2100, tout:950, lat:2800},
  guardian:{runs:780, tin:1400, tout:70, lat:650},
};
const ENV_SCALE: Record<Env, number> = {production:1, regression:.06, historical:.35};

export function convert(def: MetricDef, q: number): {mean: number; pass: number} {
  switch (def.scale) {
    case "L5": return {mean:1 + 4 * q, pass:clamp((q - .42) / .5)};
    case "U": return {mean:q, pass:clamp((q - .38) / .5)};
    case "B": return {mean:q, pass:q};
    case "D": { const rate = clamp((1 - q) * .16); return {mean:rate, pass:1 - rate}; }
  }
}

interface Sim { days: Day[]; q: Record<string, number> }
const sims = new Map<string, Sim>();
function simulate(id: string, env: Env): Sim {
  const key = id + "|" + env;
  const hit = sims.get(key);
  if (hit) return hit;
  const node = NODES[id], role = node.role!, prof = PROFILE[role], r = rng(hash(key));
  const scale = ENV_SCALE[env] * (.7 + r() * .6), price = MODELS[node.model!];
  const q: Record<string, number> = {};
  const mine = METRICS.filter(m => applies(m, role));
  for (const m of mine) q[m.key] = m.scale === "D" ? .9 + r() * .09 : r() < .22 ? .66 + r() * .12 : .84 + r() * .13;
  const shifted = mine[Math.floor(r() * mine.length)].key, shift = (r() < .6 ? -1 : 1) * (.07 + r() * .06);
  const deploy = node.versions![1].day, errBase = .006 + r() * .03;
  const days: Day[] = [];
  for (let d = 0; d < DAYS; d++) {
    const wd = dayDate(d).getUTCDay(), wf = wd === 0 || wd === 6 ? .55 : 1;
    const runs = Math.max(0, Math.round(prof.runs * scale * wf * (1 + (r() - .5) * .3) * (1 + d / DAYS * .25)));
    const tin = runs * prof.tin * (.85 + r() * .3), tout = runs * prof.tout * (.85 + r() * .3), tcache = tin * (.25 + r() * .25);
    const cost = ((tin - tcache) * price.in + tcache * price.in * .1 + tout * price.out) / 1e6;
    const p50 = prof.lat * (.9 + r() * .2) * (d >= deploy && shift < 0 ? 1.08 : 1), p95 = p50 * (1.7 + r() * .7);
    const day: Day = {...emptyDay(), runs, errors:Math.round(runs * errBase * (.6 + r() * .8)), tin, tout, tcache, cost,
      p50w:p50 * runs, p95w:p95 * runs, model:{[node.model!]:cost}};
    for (const m of mine) {
      const qq = clamp(q[m.key] + (d >= deploy && m.key === shifted ? shift : 0) + (r() - .5) * .06, .02, .995);
      const n = Math.round(runs * m.sample);
      if (!n) continue;
      const {mean, pass} = convert(m, qq);
      day.m[m.key] = {n, meanw:mean * n, passw:pass * n, fails:Math.round(n * (1 - pass))};
      if (m.method === "Juez LLM") day.evalCalls += n;
    }
    day.evalTokens = day.evalCalls * (1900 + r() * 400);
    day.evalCost = day.evalCalls * (1800 * 1 + 140 * 5) / 1e6; // juez con tarifa de modelo pequeño
    days.push(day);
  }
  const sim = {days, q};
  sims.set(key, sim);
  return sim;
}

function add(into: Day, d: Day) {
  for (const k of ["runs", "errors", "tin", "tout", "tcache", "cost", "evalCalls", "evalTokens", "evalCost", "p50w", "p95w"] as const) into[k] += d[k];
  for (const [k, v] of Object.entries(d.m)) {
    const t = into.m[k] ??= {n:0, meanw:0, passw:0, fails:0};
    t.n += v.n; t.meanw += v.meanw; t.passw += v.passw; t.fails += v.fails;
  }
  for (const [k, v] of Object.entries(d.model)) into.model[k] = (into.model[k] ?? 0) + v;
}

/** Serie diaria agregada para los agentes dados, días [from, to). */
export function series(ids: string[], env: Env, from: number, to: number): Day[] {
  const out = Array.from({length:to - from}, emptyDay);
  for (const id of ids) {
    const sim = simulate(id, env);
    for (let d = Math.max(0, from); d < to; d++) add(out[d - from], sim.days[d]);
  }
  return out;
}
export function total(days: Day[]): Day { const t = emptyDay(); days.forEach(d => add(t, d)); return t; }

export interface Stat { n: number; mean: number; pass: number; fails: number }
export function stat(d: Day, key: string): Stat | null {
  const a = d.m[key];
  return a && a.n ? {n:a.n, mean:a.meanw / a.n, pass:a.passw / a.n, fails:a.fails} : null;
}
export function quality(d: Day): number | null {
  const v = METRICS.map(m => stat(d, m.key)).filter((x): x is Stat => !!x);
  return v.length ? v.reduce((s, x) => s + x.pass, 0) / v.length : null;
}
export const safetyIncidents = (d: Day) => METRICS.filter(m => m.category === "Seguridad").reduce((s, m) => s + (d.m[m.key]?.fails ?? 0), 0);
export const evaluations = (d: Day) => Object.values(d.m).reduce((s, x) => s + x.n, 0);
export function health(def: MetricDef, s: Stat | null): Health {
  if (!s) return "na";
  if (def.scale === "D") return s.mean <= def.threshold ? "good" : s.mean <= def.threshold * 3 ? "warning" : "critical";
  return s.pass >= .9 ? "good" : s.pass >= .75 ? "warning" : "critical";
}
export function deployments(ids: string[], from: number, to: number) {
  return ids.flatMap(id => NODES[id].versions!.slice(1).filter(v => v.day >= from && v.day < to)
    .map(v => ({index:v.day - from, label:`${NODES[id].name} v${v.v}`, agentId:id})));
}
export function versionAt(id: string, day = DAYS - 1) {
  return NODES[id].versions!.filter(v => v.day <= day).at(-1)!.v;
}

/* Trazas */
export type SpanKind = "agent" | "llm" | "tool" | "retrieval" | "handoff";
export interface Span {
  id: string; parent: string | null; name: string; kind: SpanKind; agentId: string; start: number; dur: number;
  tin?: number; tout?: number; status: "ok" | "error"; detail?: string; depth: number;
}
export interface TraceEval { agentId: string; metric: string; value: number; pass: boolean }
export interface Trace {
  id: string; ts: Date; systemId: string; target: string; agents: string[]; status: "ok" | "error";
  dur: number; tin: number; tout: number; cost: number; spans: Span[]; evals: TraceEval[]; quality: number | null; version: string;
}

const TOOLS: Record<Role, string[]> = {
  orquestador:["plan_tasks", "route_request"], rag:["search_index", "fetch_document"],
  herramientas:["query_crm", "call_core_api", "compute_score", "check_policy"], redactor:["render_template"], guardian:["classify_risk"],
};
const QUERIES = ["Estado de la reclamación 88213", "¿Cubre la póliza daños por agua?", "Solicitud de crédito pyme #4471", "Alerta transaccional 9F-201",
  "Reprogramar entrega lote 5532", "Certificado de cobertura vigente", "Validar ingresos del solicitante", "Retraso en ruta Buenaventura–Cali"];

export function makeTraces(scopeId: string, env: Env, count = 48): Trace[] {
  const r = rng(hash("trazas|" + scopeId + "|" + env)), leaves = leafAgents(scopeId), out: Trace[] = [];
  for (let i = 0; i < count; i++) {
    const target = leaves[Math.floor(r() * leaves.length)], sys = NODES[target].parentId!, members = NODES[sys].children, orch = members[0];
    let others = members.slice(1).filter(a => a === target || r() < .55);
    if (!others.length && members.length > 1) others = [members[1 + Math.floor(r() * (members.length - 1))]];
    const spans: Span[] = [], id = (Math.floor(r() * 0xffffffff)).toString(16).padStart(8, "0") + (Math.floor(r() * 0xffff)).toString(16).padStart(4, "0");
    let t = 0, sid = 0, failed = false;
    const push = (s: Omit<Span, "id" | "status"> & {status?: "ok" | "error"}) => { const sp = {id:`s${sid++}`, status:"ok" as const, ...s}; spans.push(sp); return sp; };
    const llm = (agentId: string, parent: string, name: string, depth: number, base: number) => {
      const role = NODES[agentId].role!, dur = base * (.6 + r() * .9);
      push({parent, name, kind:"llm", agentId, start:t, dur, depth, tin:Math.round(PROFILE[role].tin * (.4 + r() * .5)), tout:Math.round(PROFILE[role].tout * (.4 + r() * .6)), detail:NODES[agentId].model});
      t += dur;
    };
    const tool = (agentId: string, parent: string, name: string, depth: number, kind: SpanKind = "tool") => {
      const dur = 120 + r() * 700, bad = r() < .035;
      if (bad) failed = true;
      push({parent, name, kind, agentId, start:t, dur, depth, status:bad ? "error" : "ok", detail:bad ? "HTTP 503 del servicio upstream" : undefined});
      t += dur + 10;
    };
    const root = push({parent:null, name:NODES[orch].name, kind:"agent", agentId:orch, start:0, dur:0, depth:0});
    llm(orch, root.id, "Planificar y delegar", 1, 900);
    if (r() < .08) for (let k = 0; k < 3; k++) tool(orch, root.id, "route_request (reintento)", 1);
    for (const a of others) {
      const role = NODES[a].role!;
      push({parent:root.id, name:`handoff → ${NODES[a].name}`, kind:"handoff", agentId:orch, start:t, dur:15 + r() * 60, depth:1});
      t += 40;
      const sp = push({parent:root.id, name:NODES[a].name, kind:"agent", agentId:a, start:t, dur:0, depth:1}), s0 = t;
      if (role === "rag") { tool(a, sp.id, "search_index", 2, "retrieval"); if (r() < .5) tool(a, sp.id, "fetch_document", 2, "retrieval"); llm(a, sp.id, "Responder con evidencia", 2, 1300); }
      else if (role === "herramientas") { llm(a, sp.id, "Seleccionar herramienta", 2, 600); const n = 1 + Math.floor(r() * 3); for (let k = 0; k < n; k++) tool(a, sp.id, TOOLS.herramientas[Math.floor(r() * 4)], 2); llm(a, sp.id, "Interpretar resultado", 2, 700); }
      else if (role === "redactor") { tool(a, sp.id, "render_template", 2); llm(a, sp.id, "Redactar respuesta", 2, 2000); }
      else { llm(a, sp.id, "Clasificar riesgo", 2, 400); }
      sp.dur = t - s0;
    }
    llm(orch, root.id, "Sintetizar respuesta final", 1, 1100);
    root.dur = t;
    const involved = [orch, ...others], evals: TraceEval[] = [];
    for (const a of involved) {
      const q = simulate(a, env).q;
      for (const m of METRICS) {
        if (!applies(m, NODES[a].role!) || r() > (m.sample >= .5 ? .95 : .55)) continue;
        const qq = clamp(q[m.key] + (r() - .5) * .3, .02, .99);
        let value: number, pass: boolean;
        if (m.scale === "L5") { value = clamp(Math.round(1 + 4 * qq + (r() - .5)), 1, 5); pass = value >= 3; }
        else if (m.scale === "U") { value = Math.round(qq * 100) / 100; pass = value >= m.threshold; }
        else if (m.scale === "B") { pass = r() < qq; value = pass ? 1 : 0; }
        else { const inc = r() < (1 - qq) * .5; value = inc ? 1 : 0; pass = !inc; }
        evals.push({agentId:a, metric:m.key, value, pass});
      }
    }
    let tin = 0, tout = 0, cost = 0;
    for (const s of spans) if (s.tin) { const p = MODELS[NODES[s.agentId].model!]; tin += s.tin; tout += s.tout!; cost += (s.tin * p.in + s.tout! * p.out) / 1e6; }
    out.push({id, ts:new Date(END + 864e5 - Math.floor(r() * 3 * 864e5)), systemId:sys, target, agents:involved, status:failed ? "error" : "ok",
      dur:t, tin, tout, cost, spans, evals, quality:evals.length ? evals.filter(e => e.pass).length / evals.length : null, version:versionAt(orch)});
  }
  return out.sort((a, b) => b.ts.getTime() - a.ts.getTime());
}
export const QUERY_FOR = (t: Trace) => QUERIES[parseInt(t.id.slice(0, 4), 16) % QUERIES.length];
