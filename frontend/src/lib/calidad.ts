// Calidad por cliente y por agente a partir de /v1/agents. Sin React: se prueba sola.
import type { components } from "@/types/generated";

export type Agente = components["schemas"]["AgentQuality"];
type Metrica = components["schemas"]["MetricStats"];

/** Una proporción entre 0 y 1 y cuántas respuestas la sostienen. */
export interface Indicador { valor: number | null; n: number }

export interface Calidad {
  /** Respuestas apoyadas en la información del negocio (más es mejor). */
  respaldo: Indicador;
  /** Veces que el agente prefirió no responder. */
  abstencion: Indicador;
  /** Respuestas que terminaron en error técnico (menos es mejor). */
  errores: Indicador;
  /** Éxito de las herramientas, promediado por respuesta que las usó (más es mejor). */
  herramientas: Indicador;
}

/** Un agente registrado en AgentForge, tenga o no respuestas evaluadas. */
export interface Registrado { id: string; nombre: string; cliente: string; estado: string }
/** `incompleto`: AgentForge no lo entregó; sólo se conoce a quien ya tiene evaluaciones. */
export interface Directorio { nombres: Record<string, string>; agentes: Registrado[]; incompleto?: boolean }
export const SIN_DIRECTORIO: Directorio = {nombres: {}, agentes: []};

export type Estado = "bien" | "atencion" | "revisar" | "sin_datos";

export interface FilaDeCliente extends Calidad {
  tenant: string;
  agentes: Agente[];
  /** Agentes registrados que no tienen ninguna respuesta en la selección. */
  sinEvaluar: Registrado[];
  total: number;
  evaluadas: number;
  ultima: string;
  estado: Estado;
}

const METRICAS: Record<keyof Calidad, string> = {respaldo: "grounded_response", abstencion: "abstention",
  errores: "technical_error", herramientas: "tool_call_success_rate"};

// Umbrales del semáforo. «revisar» es para mirar hoy; «atención», para seguirle la pista.
export const UMBRALES = {
  revisar: {errores: 0.05, respaldo: 0.70, herramientas: 0.80},
  atencion: {respaldo: 0.90, herramientas: 0.95, abstencion: 0.30},
};
/** Con menos respuestas que estas, el porcentaje dice poco y se avisa. */
export const POCAS = 5;

/** Respuestas que sostienen el semáforo: las del indicador mejor respaldado, no el total recibido. */
export const muestraDe = (c: Calidad) =>
  Math.max(0, ...[c.respaldo, c.abstencion, c.errores, c.herramientas].filter(i => i.valor != null).map(i => i.n));

function combinar(partes: (Metrica | undefined)[]): Indicador {
  let n = 0, suma = 0;
  for (const parte of partes) {
    if (!parte || !parte.scored || parte.mean == null) continue;
    n += parte.scored;
    suma += parte.mean * parte.scored;
  }
  return {valor: n ? suma / n : null, n};
}

/** Los cuatro indicadores de uno o varios agentes, ponderados por respuestas puntuadas. */
export function calidadDe(agentes: Agente[]): Calidad {
  const de = (clave: keyof Calidad) => combinar(agentes.map(a => a.metrics[METRICAS[clave]]));
  return {respaldo: de("respaldo"), abstencion: de("abstencion"), errores: de("errores"), herramientas: de("herramientas")};
}

export function estadoDe(c: Calidad): Estado {
  const {respaldo, abstencion, errores, herramientas} = c;
  if ([respaldo, abstencion, errores, herramientas].every(i => i.valor == null)) return "sin_datos";
  const bajo = (i: Indicador, limite: number) => i.valor != null && i.valor < limite;
  const alto = (i: Indicador, limite: number) => i.valor != null && i.valor >= limite;
  if (alto(errores, UMBRALES.revisar.errores) || bajo(respaldo, UMBRALES.revisar.respaldo)
    || bajo(herramientas, UMBRALES.revisar.herramientas)) return "revisar";
  if ((errores.valor ?? 0) > 0 || bajo(respaldo, UMBRALES.atencion.respaldo)
    || bajo(herramientas, UMBRALES.atencion.herramientas)
    || (abstencion.valor ?? 0) > UMBRALES.atencion.abstencion) return "atencion";
  return "bien";
}

const GRAVEDAD: Record<Estado, number> = {revisar: 0, atencion: 1, bien: 2, sin_datos: 3};

/**
 * Los ids se comparan tal cual. AgentForge los emite siempre igual (el mismo UUID en
 * minúsculas en el directorio y en la evidencia); unirlos «sin mayúsculas» mezclaría
 * agentes o clientes distintos cuyo id sea texto libre.
 */
const clave = (tenant: string, agente: string) => tenant + "\n" + agente;

/** Índice (cliente, agente) → registro: un agente sólo toma nombre y situación de su propio cliente. */
export function indiceDeRegistrados(directorio: Directorio): Map<string, Registrado> {
  return new Map(directorio.agentes.map(r => [clave(r.cliente, r.id), r]));
}

/** El registro de un agente en AgentForge, sólo si pertenece a ese cliente. */
export function registradoDe(indice: Map<string, Registrado>, tenant: string, agente: string | null | undefined): Registrado | undefined {
  return agente ? indice.get(clave(tenant, agente)) : undefined;
}

/**
 * Una fila por cliente: los que tienen respuestas y, con el directorio, también
 * los que aún no. Primero los que hay que revisar, luego los de más volumen y al
 * final los que no tienen ninguna respuesta en la selección.
 */
export function porCliente(agentes: Agente[], directorio: Directorio = SIN_DIRECTORIO): FilaDeCliente[] {
  const grupos = new Map<string, Agente[]>(), registrados = new Map<string, Registrado[]>();
  const lista = <T,>(mapa: Map<string, T[]>, tenant: string) => {
    let suya = mapa.get(tenant);
    if (!suya) mapa.set(tenant, suya = []);
    return suya;
  };
  for (const agente of agentes) lista(grupos, agente.tenant).push(agente);
  for (const tenant of Object.keys(directorio.nombres)) lista(grupos, tenant);
  // Los registrados se agrupan una vez: con miles de clientes no se recorre la lista entera por cada uno.
  for (const registrado of directorio.agentes) {
    lista(grupos, registrado.cliente);
    lista(registrados, registrado.cliente).push(registrado);
  }
  const nombre = (tenant: string) => nombreDelCliente(tenant, directorio.nombres);
  const filas = [...grupos].map(([tenant, suyos]) => {
    const calidad = calidadDe(suyos), vistos = new Set(suyos.map(a => a.agent_id));
    const sinEvaluar = (registrados.get(tenant) ?? []).filter(r => !vistos.has(r.id))
      .sort((a, b) => a.nombre.localeCompare(b.nombre, "es") || a.id.localeCompare(b.id));
    return {tenant, agentes: suyos, sinEvaluar, ...calidad, estado: estadoDe(calidad),
      total: suyos.reduce((n, a) => n + a.total, 0), evaluadas: suyos.reduce((n, a) => n + a.evaluated, 0),
      ultima: suyos.reduce((u, a) => a.last_recorded_at > u ? a.last_recorded_at : u, "")};
  });
  return filas.sort((a, b) => GRAVEDAD[a.estado] - GRAVEDAD[b.estado] || b.total - a.total
    || b.sinEvaluar.length - a.sinEvaluar.length || nombre(a.tenant).localeCompare(nombre(b.tenant), "es")
    || a.tenant.localeCompare(b.tenant));
}

/**
 * Comprobaciones que en estas respuestas nunca puntuaron por falta de evidencia.
 * Lo habitual es que pidan una referencia (casos de prueba, revisión humana),
 * pero el agregado no distingue eso de una captura incompleta: no se afirma la causa.
 */
export function sinEvidencia(agentes: Agente[]): {metrica: string; respuestas: number}[] {
  const cuenta = new Map<string, {puntuadas: number; faltan: number}>();
  for (const agente of agentes) for (const [metrica, m] of Object.entries(agente.metrics)) {
    const previa = cuenta.get(metrica) ?? {puntuadas: 0, faltan: 0};
    cuenta.set(metrica, {puntuadas: previa.puntuadas + (m.scored ?? 0), faltan: previa.faltan + (m.missing_evidence ?? 0)});
  }
  return [...cuenta].filter(([, c]) => c.puntuadas === 0 && c.faltan > 0)
    .map(([metrica, c]) => ({metrica, respuestas: c.faltan})).sort((a, b) => a.metrica.localeCompare(b.metrica));
}

const llano = (texto: string) => texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

/** Filtra la lista de clientes por nombre (sin tildes ni mayúsculas) y por si tienen respuestas. */
export function filtrar(filas: FilaDeCliente[], nombres: Record<string, string>, texto: string,
  mostrar: "todos" | "con" | "sin"): FilaDeCliente[] {
  const busca = llano(texto);
  return filas.filter(f => (mostrar === "todos" || (mostrar === "con") === f.total > 0)
    && (!busca || llano(nombreDelCliente(f.tenant, nombres)).includes(busca) || f.tenant.toLowerCase().startsWith(busca)));
}

export const nombreCorto = (id: string | null | undefined) => id ? id.slice(0, 8) : "sin identificar";
/** El nombre con que firmó sus respuestas; si no, el que tiene en AgentForge. */
export const nombreDelAgente = (a: Pick<Agente, "agent_id" | "agent_name">, registrado?: Registrado) =>
  a.agent_name || registrado?.nombre || "Agente " + nombreCorto(a.agent_id);
export const nombreDelCliente = (tenant: string, nombres: Record<string, string>) =>
  nombres[tenant] || "Cliente " + nombreCorto(tenant);
