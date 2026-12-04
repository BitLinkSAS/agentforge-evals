import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { borrarSesion, cookiesDeSesion, json, leerSesion, origenValido } from "@/lib/servidor/http";
import { ErrorDeAcceso } from "@/lib/servidor/oidc";
import { nombresParaLaSesion } from "@/lib/servidor/sesion";

export const dynamic = "force-dynamic";

// Id → nombre de las organizaciones y la lista completa de agentes: la consola
// muestra a todos, también a los que aún no tienen respuestas evaluadas.
// En modo local no hay AgentForge a quien preguntar: la consola muestra el id.
export async function GET(req: NextRequest) {
  const config = leerConfig();
  if (config.modo !== "oidc") return json({organizations: {}, agents: []});
  if (!origenValido(req, config)) return json({detail: "Origen no permitido"}, 403);
  const sesion = leerSesion(req, config);
  if (!sesion) return json({detail: "Inicia sesión con tu cuenta de AgentForge.", login: "/api/auth/login"}, 401);
  try {
    const r = await nombresParaLaSesion(config, sesion);
    return json({organizations: r.nombres, agents: r.agentes, incomplete: r.incompleto === true}, 200, r.cambio ? cookiesDeSesion(r.sesion, config, {oidc: true}) : []);
  } catch (error) {
    if (error instanceof ErrorDeAcceso && error.codigo === "sesion_vencida") {
      return json({detail: error.message, login: "/api/auth/login"}, 401, borrarSesion(config));
    }
    return json({organizations: {}, agents: [], incomplete: true});
  }
}
