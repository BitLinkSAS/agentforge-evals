import type { components } from "@/types/generated";

import { ruta } from "./base";
import type { Directorio } from "./calidad";

export type Summary = components["schemas"]["Summary"];
export type Page = components["schemas"]["Page"];
export type Detail = components["schemas"]["Detail"];
export type Agents = components["schemas"]["AgentsPage"];

/**
 * Nombres de las organizaciones y lista completa de agentes de AgentForge.
 * Si no se pueden traer, vacío: la consola muestra sólo lo que tiene evaluaciones, por su id.
 */
export async function directorio(signal: AbortSignal): Promise<Directorio> {
  try {
    const response = await fetch(ruta("/api/nombres"), {cache: "no-store", signal});
    const datos = response.ok ? await response.json() : null;
    return {nombres: datos && typeof datos.organizations === "object" && datos.organizations ? datos.organizations : {},
      agentes: Array.isArray(datos?.agents) ? datos.agents : [], incompleto: !datos || datos.incomplete === true
        || typeof datos.organizations !== "object" || !datos.organizations || !Array.isArray(datos.agents)};
  } catch (error) {
    // Una petición cancelada al salir de la vista no es un fallo de AgentForge.
    return {nombres: {}, agentes: [], incompleto: !signal.aborted && !(error instanceof DOMException && error.name === "AbortError")};
  }
}

export async function api<T>(path: string, query: URLSearchParams, signal: AbortSignal): Promise<T> {
  if (!/^(summary|agents|observability|runs|runs\/[1-9]\d*)$/.test(path)) throw new Error("Ruta no admitida");
  const response = await fetch(ruta("/api/evaluations/" + path) + "?" + query, {cache: "no-store", signal});
  if (response.status === 401) throw new Error("Tu sesión terminó. Recarga la página para volver a entrar.");
  if (!response.ok) throw new Error("No se pudo consultar el servicio (" + response.status + ").");
  return response.json();
}
