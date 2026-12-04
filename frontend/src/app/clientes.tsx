"use client";
// La vista de plataforma: todos los clientes → los agentes de un cliente → un agente.
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { api, directorio as traerDirectorio, type Agents } from "../lib/api";
import { calidadDe, estadoDe, filtrar, indiceDeRegistrados, muestraDe, registradoDe, SIN_DIRECTORIO, nombreDelAgente, nombreDelCliente, POCAS, porCliente, sinEvidencia, UMBRALES,
  type Agente, type Calidad, type Directorio, type Estado, type Indicador } from "../lib/calidad";

/** Dónde está la persona. Período y origen van con el lugar: un enlace o «atrás» los conserva. */
export interface Lugar { cliente?: string; agente?: string; periodo: string; origen: string }

export const PERIODO = "30", ORIGEN = "production";
export const periodos = [["7","Últimos 7 días"],["30","Últimos 30 días"],["90","Últimos 90 días"],["todo","Todo el período"]];
export const origenes = [["production","Conversaciones reales"],["regression","Casos de prueba"],["historical","Histórico importado"],["todos","Todos"]];
const estados: Record<Estado,string> = {bien:"Bien", atencion:"Atención", revisar:"Revisar", sin_datos:"Sin datos"};
const SIN_EVALUAR = "Sin conversaciones evaluadas";
// Cómo está el agente en el panel de AgentForge; «activo» no se anota.
const situaciones: Record<string,string> = {draft:"borrador", inactive:"inactivo", training:"en entrenamiento", subscription_paused:"pausado por suscripción"};
const Situacion = ({estado}: {estado?: string}) => estado && estado!=="active" ? <small className="situacion">{situaciones[estado] ?? estado}</small> : null;
const sinEvaluar = <span className="estado sin_datos" title="No llegó ninguna respuesta con el período y el origen elegidos"><i aria-hidden="true"/>{SIN_EVALUAR}</span>;
/** Filas que se pintan de entrada; el resto, con «Ver más». */
const TANDA = 100;
const vacias = <><td>—</td><td>—</td><td>—</td><td>—</td></>;
const comprobaciones: Record<string,string> = {id_based_context_precision:"Precisión de la búsqueda",
  id_based_context_recall:"Cobertura de la búsqueda", trajectory_strict_match:"Trayectoria de herramientas esperada",
  causal_task_path:"Precedencia entre agentes", verified_task_completion:"Tarea cumplida y verificada",
  judged_groundedness:"Respaldo según el juez"};

const entero = (n: number) => n.toLocaleString("es-CO");
const pct = (i: Indicador) => i.valor == null ? "—" : (i.valor*100).toLocaleString("es-CO",{maximumFractionDigits:0})+" %";
const segundos = (ms: number | null) => ms == null ? "—" : (ms/1000).toLocaleString("es-CO",{maximumFractionDigits:1})+" s";
const fecha = (iso: string) => iso ? new Date(iso).toLocaleDateString("es-CO",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"}) : "—";
const pct0 = (v: number) => (v*100).toFixed(0)+" %";

function Semaforo({c}: {c: Calidad}) {
  const estado = estadoDe(c), muestra = muestraDe(c);
  return <span className={"estado "+estado} title={estado==="sin_datos" ? undefined : "Según "+entero(muestra)+" respuestas con nota"}><i aria-hidden="true"/>{estados[estado]}
    {estado!=="sin_datos" && muestra<POCAS && <small>pocas respuestas</small>}</span>;
}

function Celdas({c}: {c: Calidad}) {
  return <><td title={c.respaldo.n+" respuestas"}>{pct(c.respaldo)}</td><td title={c.abstencion.n+" respuestas"}>{pct(c.abstencion)}</td>
    <td title={c.errores.n+" respuestas"} className={c.errores.valor ? "risk" : ""}>{pct(c.errores)}</td>
    <td title={c.herramientas.n+" respuestas con herramientas"}>{pct(c.herramientas)}</td></>;
}

const columnas = <><th>Con respaldo</th><th>Se abstuvo</th><th>Error técnico</th><th>Herramientas OK</th></>;

function Leyenda() {
  const {revisar, atencion} = UMBRALES;
  return <details className="leyenda"><summary>Cómo se lee</summary>
    <p><strong>Con respaldo:</strong> respuestas apoyadas en la información del negocio. <strong>Se abstuvo:</strong> veces
      que el agente prefirió no responder. <strong>Error técnico:</strong> respuestas que fallaron. <strong>Herramientas OK:</strong> éxito
      de las herramientas, promediado entre las respuestas que las usaron. Un «—» significa que ninguna respuesta del período tuvo ese dato.</p>
    <p><span className="estado revisar"><i aria-hidden="true"/>Revisar</span> error técnico desde {pct0(revisar.errores)}, respaldo
      bajo {pct0(revisar.respaldo)} o herramientas bajo {pct0(revisar.herramientas)}. <span className="estado atencion"><i aria-hidden="true"/>Atención</span> algún
      error técnico, respaldo bajo {pct0(atencion.respaldo)}, herramientas bajo {pct0(atencion.herramientas)} o más
      de {pct0(atencion.abstencion)} de abstenciones. <span className="estado bien"><i aria-hidden="true"/>Bien</span> el resto.
      Con menos de {POCAS} respuestas con nota el porcentaje dice poco.</p>
    <p><strong>{SIN_EVALUAR}:</strong> el cliente o el agente existe en AgentForge, pero no llegó ninguna respuesta suya con el período
      y el origen elegidos. No es una mala nota: todavía no hay nada que calificar.</p></details>;
}

export function Clientes({lugar, ir, epoch, registro}: {lugar: Lugar; ir: (l: Lugar) => void; epoch: number;
  registro: (org: string, agente: string, origen: string, periodo: string) => ReactNode}) {
  const {periodo, origen} = lugar;
  const dias = periodo==="todo" ? "" : periodo, modo = origen==="todos" ? "" : origen;
  // Lo recibido se guarda con la consulta que lo pidió: al cambiar de cliente o de
  // filtro no se pinta, ni un instante, la respuesta de la consulta anterior.
  const clave = [lugar.cliente ?? "",dias,modo,epoch].join("|");
  const [datos,setDatos] = useState<{clave: string; items: Agente[]}|null>(null), [dir,setDir] = useState<Directorio|null>(null);
  // Hasta tener el directorio no se pinta la lista: si no, saldrían primero sólo los evaluados.
  const agentes = dir && datos?.clave===clave ? datos.items : null, nombres = dir?.nombres ?? {};
  const [error,setError] = useState(""), [busca,setBusca] = useState(""), [mostrar,setMostrar] = useState<"todos"|"con"|"sin">("todos"), [tope,setTope] = useState(TANDA);
  useEffect(()=>{
    const ac = new AbortController();
    traerDirectorio(ac.signal).then(d=>{if(!ac.signal.aborted)setDir(d);});
    return ()=>ac.abort();
  },[epoch]);
  useEffect(()=>{
    const ac = new AbortController(), q = new URLSearchParams();
    // Dentro de un cliente sólo se piden sus agentes.
    if (lugar.cliente) q.set("org",lugar.cliente);
    if (modo) q.set("mode",modo);
    if (dias) { const d = new Date(); d.setUTCDate(d.getUTCDate()-Number(dias)+1); q.set("since",d.toISOString().slice(0,10)); }
    setError("");
    api<Agents>("agents",q,ac.signal).then(r=>{if(!ac.signal.aborted)setDatos({clave,items:r.items});})
      .catch((e:Error)=>{if(!ac.signal.aborted)setError(e.message);});
    return ()=>ac.abort();
  },[lugar.cliente,dias,modo,epoch,clave]);

  const filas = useMemo(()=>agentes && dir ? porCliente(agentes,dir) : [],[agentes,dir]);
  const visibles = useMemo(()=>filtrar(filas,nombres,busca,mostrar),[filas,nombres,busca,mostrar]);
  const aviso = dir?.incompleto && <p role="alert">No se pudo traer de AgentForge la lista completa de clientes y agentes: por ahora sólo se muestran los que ya tienen respuestas evaluadas. Pulsa «Actualizar» para reintentar.</p>;
  // El nombre y la situación de un agente sólo se toman de su registro en ESE cliente.
  const indice = useMemo(()=>indiceDeRegistrados(dir ?? SIN_DIRECTORIO),[dir]);
  const registro_ = (a: Agente) => registradoDe(indice,a.tenant,a.agent_id);
  const nombreAgente = (a: Agente) => nombreDelAgente(a,registro_(a));
  const cliente = lugar.cliente ? filas.find(f=>f.tenant===lugar.cliente) : undefined;
  const agente = cliente && lugar.agente ? cliente.agentes.find(a=>a.agent_id===lugar.agente) : undefined;
  const registrado = lugar.cliente ? registradoDe(indice,lugar.cliente,lugar.agente) : undefined;
  const tituloAgente = agente ? nombreAgente(agente) : registrado?.nombre || "Agente";
  const conNotas = filas.filter(f=>f.evaluadas>0).length, cuantos = (f: typeof filas[number]) => f.agentes.length+f.sinEvaluar.length;
  const nombreCliente = lugar.cliente ? nombreDelCliente(lugar.cliente,nombres) : "";
  const filtros = <div className="filters">
    <label>Período de recepción (UTC)<select value={periodo} onChange={e=>ir({...lugar,periodo:e.target.value})}>{periodos.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
    <label>Origen<select value={origen} onChange={e=>ir({...lugar,origen:e.target.value})}>{origenes.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label></div>;
  const migas = lugar.cliente && <p className="migas"><button className="link" onClick={()=>ir({periodo,origen})}>Clientes</button>
    <span aria-hidden="true">/</span>{lugar.agente ? <button className="link" onClick={()=>ir({cliente:lugar.cliente,periodo,origen})}>{nombreCliente}</button> : <span>{nombreCliente}</span>}
    {lugar.agente && <><span aria-hidden="true">/</span><span>{tituloAgente}</span></>}</p>;
  const estadoDeCarga = <>{error && <p role="alert">{error}</p>}{!agentes && !error && <p role="status">Consultando evaluaciones…</p>}</>;

  if (!lugar.cliente) return <>
    <div className="sectionHead"><div><h1>Calidad por cliente</h1><p>Todos los clientes y sus agentes. Primero los que conviene revisar; al final, los que aún no tienen conversaciones evaluadas en el período.</p></div></div>
    {filtros}{estadoDeCarga}{aviso}
    {agentes && (filas.length ? <section className="panel"><div className="sectionHead"><h2>Clientes</h2>
        <small>{entero(filas.length)} clientes · {entero(filas.reduce((n,f)=>n+cuantos(f),0))} agentes · {entero(filas.reduce((n,f)=>n+f.total,0))} respuestas · {entero(conNotas)} clientes con respuestas evaluadas</small></div>
      <div className="filters buscar"><label>Buscar cliente<input type="search" value={busca} placeholder="Nombre del cliente" onChange={e=>{setBusca(e.target.value);setTope(TANDA);}}/></label>
        <label>Mostrar<select value={mostrar} onChange={e=>setMostrar(e.target.value as typeof mostrar)}><option value="todos">Todos los clientes</option>
          <option value="con">Sólo con respuestas</option><option value="sin">Sólo sin respuestas</option></select></label>
        {visibles.length!==filas.length && <small role="status">Mostrando {entero(visibles.length)} de {entero(filas.length)}</small>}</div>
      {visibles.length===0 && <p>Ningún cliente coincide con la búsqueda.</p>}
      <div className="scroll" hidden={visibles.length===0}><table className="calidad"><thead><tr><th>Cliente</th><th>Agentes</th><th>Respuestas</th>{columnas}<th>Última</th><th>Estado</th></tr></thead>
      <tbody>{visibles.slice(0,tope).map(f=><tr key={f.tenant}><td><button className="link" onClick={()=>ir({cliente:f.tenant,periodo,origen})}>{nombreDelCliente(f.tenant,nombres)}</button></td>
        <td>{cuantos(f)}</td><td>{entero(f.total)}</td>{f.total ? <Celdas c={f}/> : vacias}<td>{fecha(f.ultima)}</td><td>{f.total ? <Semaforo c={f}/> : sinEvaluar}</td></tr>)}</tbody></table></div>
      {visibles.length>tope && <p><button onClick={()=>setTope(tope+TANDA)}>Ver {entero(Math.min(TANDA,visibles.length-tope))} más</button> <small>quedan {entero(visibles.length-tope)}</small></p>}
      <Leyenda/></section>
      : <section className="panel"><p>No hay clientes que mostrar con esta selección. Prueba con un período más largo o con otro origen.</p></section>)}
  </>;

  if (!lugar.agente) return <>
    {migas}<div className="sectionHead"><div><h1>{nombreCliente}</h1><p>Todos sus agentes; al final, los que aún no tienen conversaciones evaluadas en el período.</p></div></div>
    {filtros}{estadoDeCarga}{aviso}
    {agentes && (cliente && cuantos(cliente) ? <section className="panel"><div className="sectionHead"><h2>Agentes</h2>
        <small>{entero(cuantos(cliente))} agentes · {entero(cliente.total)} respuestas</small></div>
      <div className="scroll"><table className="calidad"><thead><tr><th>Agente</th><th>Respuestas</th>{columnas}<th>Tiempo (p95)</th><th>Última</th><th>Estado</th></tr></thead>
      <tbody>{cliente.agentes.map(a=>{ const c = calidadDe([a]); return <tr key={a.agent_id ?? "-"}>
        <td>{a.agent_id ? <button className="link" onClick={()=>ir({cliente:cliente.tenant,agente:a.agent_id!,periodo,origen})}>{nombreAgente(a)}</button> : "Sin identificar"}<Situacion estado={registro_(a)?.estado}/></td>
        <td>{entero(a.total)}</td><Celdas c={c}/><td>{segundos(a.p95_ms)}</td><td>{fecha(a.last_recorded_at)}</td><td><Semaforo c={c}/></td></tr>; })}
        {cliente.sinEvaluar.map(r=><tr key={r.id}><td><button className="link" onClick={()=>ir({cliente:cliente.tenant,agente:r.id,periodo,origen})}>{r.nombre || "Agente "+r.id.slice(0,8)}</button><Situacion estado={r.estado}/></td>
          <td>0</td>{vacias}<td>—</td><td>—</td><td>{sinEvaluar}</td></tr>)}</tbody></table></div>
      <Leyenda/></section>
      : <section className="panel"><p>Este cliente todavía no tiene agentes ni respuestas evaluadas con esta selección.</p></section>)}
  </>;

  const c = agente ? calidadDe([agente]) : null;
  const aparte = agente ? sinEvidencia([agente]) : [];
  return <>
    {migas}<div className="sectionHead"><div><h1>{tituloAgente}</h1><p>{nombreCliente}<Situacion estado={(agente ? registro_(agente) : registrado)?.estado}/></p></div>
      {agente && c && <Semaforo c={c}/>}</div>
    {filtros}{estadoDeCarga}
    {agentes && !agente && <section className="panel"><p>{registrado ? "Este agente existe en AgentForge, pero no llegó ninguna respuesta suya con el período y el origen elegidos. Prueba con «Todo el período» o con otro origen."
      : "Este agente no tiene respuestas evaluadas con esta selección."}</p></section>}
    {agente && c && <><section className="numbers seis" aria-label="Calidad del agente">
      <div><small>Respuestas</small><b>{entero(agente.total)}</b><small>{entero(agente.evaluated)} evaluadas · última {fecha(agente.last_recorded_at)}</small></div>
      <div><small>Con respaldo</small><b>{pct(c.respaldo)}</b><small>de {entero(c.respaldo.n)} respuestas</small></div>
      <div><small>Se abstuvo</small><b>{pct(c.abstencion)}</b><small>de {entero(c.abstencion.n)} respuestas</small></div>
      <div><small>Error técnico</small><b className={c.errores.valor?"risk":""}>{pct(c.errores)}</b><small>de {entero(c.errores.n)} respuestas</small></div>
      <div><small>Herramientas OK</small><b>{pct(c.herramientas)}</b><small>promedio de {entero(c.herramientas.n)} respuestas</small></div>
      <div><small>Tiempo de respuesta (p95)</small><b>{segundos(agente.p95_ms)}</b><small>mediana {segundos(agente.p50_ms)} · n = {entero(agente.latency_count)}</small></div></section>
    <section className="panel"><Leyenda/>
      {aparte.length>0 && <details className="leyenda"><summary>Comprobaciones sin nota en estas respuestas ({aparte.length})</summary>
        <p>A estas comprobaciones les faltó evidencia en todas las respuestas del período. Lo habitual es que necesiten una respuesta correcta de referencia o una revisión humana, que sólo existen en casos de prueba preparados. Si esperabas nota en alguna, abre una respuesta de abajo y mira el motivo que da su evaluación.</p>
        <ul>{aparte.map(m=><li key={m.metrica}>{comprobaciones[m.metrica] ?? m.metrica} <small>sin evidencia en {entero(m.respuestas)} respuestas</small></li>)}</ul></details>}</section></>}
    {agente?.agent_id && registro(agente.tenant,agente.agent_id,modo,dias)}
  </>;
}
