import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { borrarSesion, leerSesion, origenValido, redirigir } from "@/lib/servidor/http";
import { revocar } from "@/lib/servidor/oidc";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const config = leerConfig();
  if (config.modo !== "oidc") return Response.json({detail: "Sin inicio de sesión en modo local"}, {status: 404});
  if (!origenValido(req, config)) return Response.json({detail: "Origen no permitido"}, {status: 403});
  const sesion = leerSesion(req, config);
  if (sesion?.rt) await revocar(config, sesion.rt);
  return redirigir(config, "/?acceso=salida", [borrarSesion(config)], 303);
}
