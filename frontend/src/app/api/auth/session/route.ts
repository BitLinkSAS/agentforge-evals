import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { json, leerSesion, origenValido } from "@/lib/servidor/http";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const config = leerConfig();
  if (config.modo !== "oidc") return json({modo: "local"});
  if (!origenValido(req, config)) return json({detail: "Origen no permitido"}, 403);
  const sesion = leerSesion(req, config);
  return sesion ? json({modo: "oidc", usuario: sesion.usuario}) : json({modo: "oidc"}, 401);
}
