"use client";
import { useEffect, useRef, useState } from "react";
import { api, type Detail, type Page, type Summary } from "../lib/api";
import { ruta } from "../lib/base";

const fmt = (n: number | null, digits = 0) => n == null ? "—" : n.toLocaleString("es-CO", {maximumFractionDigits: digits});
const modeNames = {historical:"Histórico", production:"Producción", regression:"Regresión"};
const states: Record<string,string> = {scored:"Puntuado",missing_evidence:"Falta evidencia",not_applicable:"No aplica",
  evaluation_error:"Error del evaluador",abstained:"Abstención",done:"Completada",queued:"En cola",running:"En curso",error:"Error"};
const metrics: Record<string,string> = {verified_task_completion:"Cumplimiento verificado",id_based_context_precision:"Precisión de recuperación",
  id_based_context_recall:"Cobertura de recuperación", causal_task_path:"Precedencia entre agentes",trajectory_strict_match:"Trayectoria de herramientas",
  permitted_tool_calls:"Política de herramientas",tool_call_success_rate:"Éxito técnico",judged_groundedness:"Respaldo documental"};
const periods = [["","Todo el período"],["7","Últimos 7 días"],["30","Últimos 30 días"],["90","Últimos 90 días"]];
const emptyQuery = () => new URLSearchParams();

function DataView({value}: {value: unknown}) { return <pre>{JSON.stringify(value, null, 2)}</pre>; }

function Trace({data}: {data: Detail}) {
  const e = data.evidence;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(()=>{heading.current?.focus();},[data.run.id]);
  return <section aria-label="Detalle técnico" className="panel">
    <div className="sectionHead"><div><small>Evidencia de ejecución</small><h2 tabIndex={-1} ref={heading}>{data.run.run_id}</h2></div>
    <a href={ruta("/api/evaluations/runs/"+data.run.id+"/evidence")} download>Descargar original</a></div>
    <div className="meta"><span>{modeNames[data.run.mode]}</span><span>{data.run.agent_id ?? "Agente sin identificar"}</span>
    <span>{fmt(data.run.duration_ms,1)} ms</span></div>
    <p className="digest">SHA-256 <code>{data.run.sha256}</code></p>
    <h3>Evaluaciones</h3>
    {data.jobs.length === 0 && <p>Esta ejecución aún no tiene evaluaciones.</p>}
    {data.jobs.map(j => <details key={j.id} open={j.id===data.jobs[0].id}><summary>Evaluación #{j.id} · {states[j.status]}</summary>
      <dl>{j.results.map((r,i)=><div key={i}><dt>{metrics[r.metric] ?? r.metric}</dt><dd>{states[r.state]} · {fmt(r.score,3)}<small>{r.reason} · {r.version}</small></dd></div>)}</dl>
      <details><summary>Perfil y consumo del juez</summary><DataView value={{hash:j.profile_hash,config:j.config,usage:j.evaluator_usage}}/></details>
    </details>)}
    <details><summary>Agentes, herramientas y enlaces causales</summary><DataView value={{spans:e.spans,events:e.events,tool_calls:e.tool_calls}}/></details>
    <details><summary>Consumo por origen</summary><DataView value={data.consumption}/></details>
    <details><summary>Mensajes, documentos y evidencia completa</summary><DataView value={e}/></details>
  </section>;
}

type Usuario = {name?: string; email?: string};
type Acceso = {modo: "local"} | {modo: "oidc"; usuario?: Usuario};
const avisos: Record<string,string> = {caducado:"El intento de inicio de sesión caducó. Vuelve a intentarlo.",
  cancelado:"Se canceló el inicio de sesión.", no_es_plataforma:"Esta consola es sólo para el equipo de plataforma de AgentForge.",
  falta_segundo_factor:"Para entrar necesitas el segundo factor activo en tu cuenta de AgentForge.",
  sesion_vencida:"Tu sesión terminó.", salida:"Cerraste la sesión."};

// Publicada (modo oidc), la consola sólo se ve con una sesión de plataforma; en
// la validación local (modo local) se abre directamente, como siempre.
export default function Consola() {
  const [acceso,setAcceso] = useState<Acceso|null>(null);
  useEffect(()=>{
    fetch(ruta("/api/auth/session"),{cache:"no-store"}).then(async r=>{
      if (r.status===401) { setAcceso({modo:"oidc"}); return; }
      const d = await r.json().catch(()=>({}));
      setAcceso(d?.modo==="oidc" && d.usuario ? {modo:"oidc",usuario:d.usuario} : {modo:"local"});
    }).catch(()=>setAcceso({modo:"local"}));
  },[]);
  if (!acceso) return <div className="shell"><main><p role="status">Comprobando la sesión…</p></main></div>;
  if (acceso.modo==="oidc" && !acceso.usuario) return <Entrada/>;
  return <Dashboard usuario={acceso.modo==="oidc" ? acceso.usuario : undefined}/>;
}

function Entrada() {
  const [aviso,setAviso] = useState("");
  useEffect(()=>{
    const motivo = new URLSearchParams(window.location.search).get("acceso");
    if (motivo) setAviso(avisos[motivo] ?? "No se pudo iniciar sesión. Inténtalo de nuevo.");
  },[]);
  return <div className="shell"><header><div className="brand">Bitlink <span>/</span> <strong>Evaluaciones</strong></div></header>
    <main><section className="panel"><h1>Calidad de los agentes</h1>
      <p>Consola del equipo de plataforma: la calidad de los agentes de todas las organizaciones, sólo lectura.</p>
      {aviso && <p role="status">{aviso}</p>}
      <p><a className="button" href={ruta("/api/auth/login")}>Entrar con mi cuenta de AgentForge</a></p>
      <small>Te pedirá la contraseña y el segundo factor, aunque ya tengas el panel abierto.</small></section></main></div>;
}

function Dashboard({usuario}: {usuario?: Usuario}) {
  const [mode,setMode] = useState(""), [period,setPeriod] = useState(""), [version,setVersion] = useState("");
  const [agent,setAgent] = useState("");
  const [focus,setFocus] = useState(""), [dark,setDark] = useState(false), [epoch,refresh] = useState(0);
  const [pageCursors,setPageCursors] = useState<number[]>([]), [selected,setSelected] = useState<number|null>(null);
  const [data,setData] = useState<{s:Summary,p:Page}|null>(null), [detail,setDetail] = useState<Detail|null>(null);
  const [error,setError] = useState(""), [detailError,setDetailError] = useState("");
  const cursor = pageCursors.at(-1);
  useEffect(()=>{setDark(localStorage.getItem("bitlink-theme")==="dark");},[]);
  useEffect(()=>{
    const ac = new AbortController(), q = emptyQuery();
    if (mode) q.set("mode",mode);
    if (version.trim()) q.set("version",version.trim());
    if (agent.trim()) q.set("agent",agent.trim());
    if (focus) q.set("focus",focus);
    if (period) {
      const d = new Date(); d.setUTCDate(d.getUTCDate()-Number(period)+1); q.set("since",d.toISOString().slice(0,10));
    }
    const list = new URLSearchParams(q); list.set("limit","20"); if(cursor) list.set("cursor",String(cursor));
    setData(null); setError("");
    Promise.all([api<Summary>("summary",q,ac.signal),api<Page>("runs",list,ac.signal)])
      .then(([s,p])=>{if(!ac.signal.aborted)setData({s,p});})
      .catch((e:Error)=>{if(!ac.signal.aborted)setError(e.message);});
    return ()=>ac.abort();
  },[mode,version,agent,period,focus,epoch,cursor]);
  useEffect(()=>{
    setDetail(null); setDetailError("");
    if (selected==null) return;
    const ac=new AbortController();
    api<Detail>("runs/"+selected,emptyQuery(),ac.signal).then(d=>{if(!ac.signal.aborted)setDetail(d);})
      .catch((e:Error)=>{if(!ac.signal.aborted)setDetailError(e.message);});
    return ()=>ac.abort();
  },[selected,epoch]);
  function reset(){ setPageCursors([]); setSelected(null); }
  function applyFocus(value:string){reset();setFocus(value);}
  const s = data?.s;
  return <div className={dark?"shell dark":"shell"}>
    <header><div className="brand">Bitlink <span>/</span> <strong>Evaluaciones</strong></div>
      <div className="cuenta">{usuario && <><span>{usuario.name || usuario.email}</span>
        <form method="post" action={ruta("/api/auth/logout")}><button type="submit">Salir</button></form></>}
      <button onClick={()=>{setDark(!dark);localStorage.setItem("bitlink-theme",dark?"light":"dark");}}>Tema {dark?"claro":"oscuro"}</button></div></header>
    <main><nav aria-label="Vistas"><button className={selected===null?"active":""} onClick={()=>setSelected(null)}>Resumen operativo</button>
      <a href="#registro">Registro de ejecuciones</a><a href={ruta("/observabilidad")}>Observabilidad (demo)</a></nav>
    <div className="sectionHead"><div><h1>Calidad de los agentes</h1><p>Resultados y cobertura de las ejecuciones recibidas.</p></div>
      <button onClick={()=>refresh(n=>n+1)}>Actualizar</button></div>
    <div className="filters">
      <label>Período de recepción (UTC)<select value={period} onChange={e=>{reset();setPeriod(e.target.value);}}>{periods.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
      <label>Origen<select value={mode} onChange={e=>{reset();setMode(e.target.value);}}><option value="">Todos</option>{Object.entries(modeNames).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <label>Versión de aplicación<input placeholder="Todas" value={version} onChange={e=>{reset();setVersion(e.target.value);}}/></label>
      <label>Agente<input placeholder="Todos" value={agent} onChange={e=>{reset();setAgent(e.target.value);}}/></label>
      <label>Casos<select value={focus} onChange={e=>applyFocus(e.target.value)}><option value="">Todos</option><option value="resolved">Resueltos</option><option value="critical">Incidentes críticos</option><option value="unverified">Sin resultado verificado</option></select></label>
    </div>
    {error && <p role="alert">{error}</p>}{!data && !error && <p role="status">Consultando ejecuciones…</p>}
    {s && <><section className="numbers" aria-label="Indicadores"><div><small>Tareas resueltas</small><b>{fmt(s.verified?s.resolved:null)}</b><button onClick={()=>applyFocus("resolved")}>Ver casos · {s.verified} verificados</button></div>
      <div><small>Incidentes críticos</small><b className={s.critical?"risk":""}>{fmt(s.safety_reviewed?s.critical:null)}</b><button onClick={()=>applyFocus("critical")}>Ver casos · {s.safety_reviewed} revisados</button></div>
      <div><small>Costo por tarea resuelta</small><b>{fmt(s.cost_per_resolved_usd,5)}</b><small>USD · costo conocido en {s.cost_known}/{s.total}</small></div>
      <div><small>Latencia p95</small><b>{fmt(s.p95_ms,1)} <i>ms</i></b><small>p50 {fmt(s.p50_ms,1)} ms · n = {s.latency_count}</small></div></section>
    <section className="panel coverage"><div><h2>Cobertura de evaluación</h2><p><strong>{s.evaluated} de {s.total}</strong> ejecuciones con puntuación en su evaluación más reciente.</p>
      <progress max={s.total || 1} value={s.evaluated} aria-label="Ejecuciones puntuadas"/><small>{s.total-s.evaluated} sin puntuación · {s.estimated_cost_runs} con costo estimado</small></div>
      <div><h3>Veredictos por estado</h3>{Object.keys(s.verdict_states).length ? <dl>{Object.entries(s.verdict_states).map(([k,v])=><div key={k}><dt>{states[k]??k}</dt><dd>{v}</dd></div>)}</dl>:<p>Aún no hay veredictos.</p>}</div></section></>}
    {s && s.by_version.length>0 && <section className="panel"><h2>Comparación por versión</h2><div className="scroll">
    <table><thead><tr><th>Versión</th><th>Ejecuciones</th><th>Resueltas / verificadas</th><th>Incidentes críticos / revisados</th></tr></thead>
    <tbody>{s.by_version.map(v=><tr key={JSON.stringify(v.version)}><td>{v.version ? <button className="link" onClick={()=>{reset();setVersion(v.version!);}}>{v.version}</button> : "Sin versión"}</td>
    <td>{v.total}</td><td>{v.verified ? v.resolved+" / "+v.verified : "Sin verificar"}</td><td>{v.safety_reviewed ? v.critical+" / "+v.safety_reviewed : "Sin revisar"}</td></tr>)}</tbody></table></div></section>}
    <section id="registro" className="panel"><div className="sectionHead"><h2>Registro de ejecuciones</h2><small>{s?fmt(s.total)+" en la selección":"…"}</small></div>
    {data?.p.items.length ? <div className="scroll"><table><thead><tr><th>Ejecución</th><th>Agente</th><th>Origen</th><th>Versión</th><th>Resultado</th><th>Duración</th></tr></thead>
      <tbody>{data.p.items.map(r=><tr key={r.id}><td><button className="link" onClick={()=>setSelected(r.id)}>{r.run_id}</button></td><td>{r.agent_id??"—"}</td><td>{modeNames[r.mode]}</td>
        <td>{r.application_version??"—"}</td><td>{r.task_verified==null?"Sin verificar":r.task_verified?"Resuelta":"Fallida"}</td><td>{fmt(r.duration_ms,1)} ms</td></tr>)}</tbody></table></div>
      : data && <p>No hay ejecuciones para esta selección. Puedes importar un histórico desde la CLI.</p>}
      <div className="pager">{pageCursors.length>0 && <button onClick={()=>{setSelected(null);setPageCursors(pageCursors.slice(0,-1));}}>Anterior</button>}
      {data?.p.next_cursor && <button onClick={()=>{setSelected(null);setPageCursors([...pageCursors,data.p.next_cursor!]);}}>Siguiente</button>}</div></section>
    {selected!=null && (detail?<Trace data={detail}/>:<p role="status">{detailError||"Cargando evidencia…"}</p>)}
    </main></div>;
}
