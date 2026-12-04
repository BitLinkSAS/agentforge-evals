// Lo que la cookie de sesión lleva, y cómo se consigue el JWT de evals con ella.
import type { ConfigOidc } from "./config";
import { ErrorDeAcceso, directorioDeAgentForge, renovar, tokenDePlataforma, type AgenteRegistrado, type Buscar, type Identidad, type TokenDeEvals,
  type Tokens } from "./oidc";

export interface Sesion {
  usuario: {sub: string; name?: string; email?: string};
  at: string; atHasta: number;
  rt?: string;
  ev?: TokenDeEvals;
}

/** La cookie dura lo que el refresh token de Django (`REFRESH_TOKEN_EXPIRE_SECONDS`). */
export const VIDA_DE_LA_SESION = 3600;

export function sesionDesde(tokens: Tokens, identidad: Identidad | Sesion["usuario"],
  ahora = Math.floor(Date.now() / 1000)): Sesion {
  return {usuario: {sub: identidad.sub, name: identidad.name, email: identidad.email},
    at: tokens.access_token, atHasta: ahora + (Number(tokens.expires_in) || 300), rt: tokens.refresh_token};
}

// Django rota el refresh token: el viejo deja de valer al usarlo. La página pide
// resumen y listado a la vez, y las dos peticiones traen la misma cookie; sin
// esto la segunda gastaría un refresh ya revocado y cerraría la sesión.
const enCurso = new Map<string, {promesa: Promise<Sesion>; hasta: number}>();

function renovarUnaVez(config: ConfigOidc, sesion: Sesion, buscar: Buscar, ahora: number): Promise<Sesion> {
  if (!sesion.rt) return Promise.reject(new ErrorDeAcceso("sesion_vencida", "La sesión venció."));
  for (const [clave, entrada] of enCurso) if (entrada.hasta < Date.now()) enCurso.delete(clave);
  const previa = enCurso.get(sesion.rt);
  if (previa) return previa.promesa;
  const promesa = renovar(config, sesion.rt, buscar)
    .then(tokens => sesionDesde(tokens, sesion.usuario, ahora))
    .catch(() => { throw new ErrorDeAcceso("sesion_vencida", "La sesión venció."); });
  enCurso.set(sesion.rt, {promesa, hasta: Date.now() + 30_000});
  return promesa;
}

export async function credencialDeEvals(config: ConfigOidc, sesion: Sesion, buscar: Buscar = fetch,
  ahora = Math.floor(Date.now() / 1000)): Promise<{sesion: Sesion; token: string; cambio: boolean; renovada: boolean}> {
  if (sesion.ev && sesion.ev.hasta - 30 > ahora) return {sesion, token: sesion.ev.token, cambio: false, renovada: false};
  let actual = sesion.atHasta - 15 > ahora ? sesion : await renovarUnaVez(config, sesion, buscar, ahora);
  let ev: TokenDeEvals;
  try {
    ev = await tokenDePlataforma(config, actual.at, buscar, ahora);
  } catch (error) {
    // El access token pudo morir entre la lectura de la cookie y la llamada.
    if (!(error instanceof ErrorDeAcceso) || error.codigo !== "sesion_vencida" || actual !== sesion) throw error;
    actual = await renovarUnaVez(config, sesion, buscar, ahora);
    ev = await tokenDePlataforma(config, actual.at, buscar, ahora);
  }
  const nueva = {...actual, ev};
  // `renovada`: cambiaron los tokens OIDC, no sólo el JWT de evals (ver cookiesDeSesion).
  return {sesion: nueva, token: ev.token, cambio: true, renovada: actual !== sesion};
}

/** Los nombres de las organizaciones y la lista de agentes, renovando antes el access token si hace falta. */
export async function nombresParaLaSesion(config: ConfigOidc, sesion: Sesion, buscar: Buscar = fetch,
  ahora = Math.floor(Date.now() / 1000)): Promise<{sesion: Sesion; nombres: Record<string, string>; agentes: AgenteRegistrado[]; incompleto?: boolean; cambio: boolean}> {
  // Al renovar se conserva el JWT de evals: sigue valiendo hasta su propio vencimiento.
  const renovada = async () => ({...await renovarUnaVez(config, sesion, buscar, ahora), ev: sesion.ev});
  let actual = sesion.atHasta - 15 > ahora ? sesion : await renovada();
  let directorio;
  try {
    directorio = await directorioDeAgentForge(config, actual.at, buscar);
  } catch (error) {
    if (!(error instanceof ErrorDeAcceso) || error.codigo !== "sesion_vencida" || actual !== sesion) throw error;
    actual = await renovada();
    directorio = await directorioDeAgentForge(config, actual.at, buscar);
  }
  return {sesion: actual, ...directorio, cambio: actual !== sesion};
}

export function olvidarRenovaciones() { enCurso.clear(); }
