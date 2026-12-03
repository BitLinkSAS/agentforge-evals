// Prefijo con el que se publica la consola (`EVAL_BASE_PATH` al construir, p. ej.
// /evaluaciones dentro del dominio del panel). Next lo aplica a sus rutas y a
// <Link>, pero no a fetch, <a href> ni <form action>: esas pasan por aquí.
export const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
export const ruta = (camino: string) => BASE + camino;
