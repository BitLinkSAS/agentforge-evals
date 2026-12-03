// Dos modos. «local» es la validación en 127.0.0.1 de siempre (EVAL_UI_KEY, sólo
// loopback). «oidc» es la consola publicada (opción B del contrato 04): la persona
// entra con su cuenta de AgentForge y la consola pide el token de plataforma.
import { hkdfSync } from "node:crypto";

export interface ConfigOidc {
  modo: "oidc";
  /** El `OIDC_ISSUER` de Django, exacto: `https://<panel>/o`. */
  emisor: string;
  /** Base para las llamadas de servidor a servidor (token, JWKS, token de plataforma). */
  api: string;
  clienteId: string;
  secretoDelCliente: string;
  /** Dirección pública de la consola, sin barra final; puede llevar ruta (https://panel/evaluaciones). */
  urlPublica: string;
  claveDeSesion: Buffer;
  urlEvals: string;
}

export type Config = { modo: "local" } | ConfigOidc;

const quitarBarra = (url: string) => url.replace(/\/+$/, "");

export class ConfiguracionIncompleta extends Error {}

export function leerConfig(env: NodeJS.ProcessEnv = process.env): Config {
  if ((env.EVAL_AUTH ?? "local") !== "oidc") return {modo: "local"};
  const faltan = ["EVAL_OIDC_ISSUER", "EVAL_OIDC_CLIENT_ID", "EVAL_OIDC_CLIENT_SECRET", "EVAL_PUBLIC_URL",
    "EVAL_SESSION_SECRET", "EVAL_API_URL"].filter(nombre => !env[nombre]?.trim());
  if (faltan.length) throw new ConfiguracionIncompleta("Faltan variables: " + faltan.join(", "));
  const secreto = env.EVAL_SESSION_SECRET!.trim();
  // Un secreto corto se adivina, y con él cualquiera fabrica una sesión de plataforma.
  if (secreto.length < 32) throw new ConfiguracionIncompleta("EVAL_SESSION_SECRET necesita al menos 32 caracteres.");
  const emisor = quitarBarra(env.EVAL_OIDC_ISSUER!.trim());
  const urlPublica = quitarBarra(env.EVAL_PUBLIC_URL!.trim());
  if (!urlPublica.startsWith("https://") && !/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/[a-z0-9-]+)*$/.test(urlPublica)) {
    // Las cookies de sesión son `Secure`: por http no volverían nunca.
    throw new ConfiguracionIncompleta("EVAL_PUBLIC_URL tiene que ser https.");
  }
  return {
    modo: "oidc", emisor, urlPublica,
    api: quitarBarra(env.EVAL_AGENTFORGE_API_URL?.trim() || new URL(emisor).origin),
    clienteId: env.EVAL_OIDC_CLIENT_ID!.trim(),
    secretoDelCliente: env.EVAL_OIDC_CLIENT_SECRET!.trim(),
    claveDeSesion: Buffer.from(hkdfSync("sha256", secreto, "agentforge-evals", "consola:sesion", 32)),
    urlEvals: quitarBarra(env.EVAL_API_URL!.trim()),
  };
}
