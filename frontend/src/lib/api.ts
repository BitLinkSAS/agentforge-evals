import type { components } from "@/types/generated";

import { ruta } from "./base";

export type Summary = components["schemas"]["Summary"];
export type Page = components["schemas"]["Page"];
export type Detail = components["schemas"]["Detail"];
export type Agents = components["schemas"]["AgentsPage"];

/** Id → nombre de las organizaciones. Si no se pueden traer, vacío: la consola muestra el id. */
export async function nombres(signal: AbortSignal): Promise<Record<string, string>> {
  try {
    const response = await fetch(ruta("/api/nombres"), {cache: "no-store", signal});
    const datos = response.ok ? await response.json() : null;
    return datos && typeof datos.organizations === "object" && datos.organizations ? datos.organizations : {};
  } catch {
    return {};
  }
}

export async function api<T>(path: string, query: URLSearchParams, signal: AbortSignal): Promise<T> {
  if (!/^(summary|agents|runs|runs\/[1-9]\d*)$/.test(path)) throw new Error("Ruta no admitida");
  const response = await fetch(ruta("/api/evaluations/" + path) + "?" + query, {cache: "no-store", signal});
  if (response.status === 401) throw new Error("Tu sesión terminó. Recarga la página para volver a entrar.");
  if (!response.ok) throw new Error("No se pudo consultar el servicio (" + response.status + ").");
  return response.json();
}
