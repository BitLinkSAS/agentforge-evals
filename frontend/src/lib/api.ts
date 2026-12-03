import type { components } from "@/types/generated";

import { ruta } from "./base";

export type Summary = components["schemas"]["Summary"];
export type Page = components["schemas"]["Page"];
export type Detail = components["schemas"]["Detail"];

export async function api<T>(path: string, query: URLSearchParams, signal: AbortSignal): Promise<T> {
  if (!/^(summary|runs|runs\/[1-9]\d*)$/.test(path)) throw new Error("Ruta no admitida");
  const response = await fetch(ruta("/api/evaluations/" + path) + "?" + query, {cache: "no-store", signal});
  if (response.status === 401) throw new Error("Tu sesión terminó. Recarga la página para volver a entrar.");
  if (!response.ok) throw new Error("No se pudo consultar el servicio (" + response.status + ").");
  return response.json();
}
