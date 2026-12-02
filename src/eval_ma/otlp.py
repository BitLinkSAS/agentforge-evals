"""Proyección de un snapshot OTLP/HTTP JSON de una única traza ya ensamblada."""
from graphlib import TopologicalSorter
TOKEN_KEYS = {"input_tokens":("gen_ai.usage.input_tokens","llm.token_count.prompt"),
              "output_tokens":("gen_ai.usage.output_tokens","llm.token_count.completion"),
              "cached_input_tokens":("gen_ai.usage.cache_read.input_tokens","llm.token_count.prompt_details.cache_read"),
              "reasoning_tokens":("gen_ai.usage.reasoning.output_tokens","llm.token_count.completion_details.reasoning")}


def unpack(value):
    for key in ("stringValue","boolValue","doubleValue","intValue"):
        if key in value:
            return int(value[key]) if key=="intValue" else value[key]
    if "arrayValue" in value:
        return [unpack(item) for item in value["arrayValue"].get("values",[])]
    return value


def project(row):
    if row.get("otlp") is None:
        return row
    try:
        spans, usage, bounds, tools, seen = [], [], [], [], set()
        trace = row.get("trace_id")
        if "spans" in row or "usage" in row:
            raise ValueError("Se requiere una sola representación de spans y consumo")
        for group in row["otlp"]["resourceSpans"]:
            for scope in group["scopeSpans"]:
                for item in scope["spans"]:
                    tid, sid = item["traceId"], item["spanId"]
                    trace = trace or tid
                    if trace!=tid or sid in seen:
                        raise ValueError("La captura debe contener una traza y spans únicos")
                    seen.add(sid)
                    attr = {a["key"]:unpack(a["value"]) for a in item.get("attributes",[])}
                    kind = attr.get("openinference.span.kind","UNKNOWN")
                    start,end = int(item["startTimeUnixNano"]),int(item["endTimeUnixNano"])
                    if end < start:
                        raise ValueError("Intervalo de span inválido")
                    bounds.append((start,end))
                    code = item.get("status",{}).get("code",0)
                    status = {1:"ok",2:"error","STATUS_CODE_OK":"ok","STATUS_CODE_ERROR":"error"}.get(code,"unknown")
                    span = {"span_id":sid,"trace_id":tid,"parent_span_id":item.get("parentSpanId") or None,
                            "agent_id":attr.get("agent.id"), "kind":kind,"name":item.get("name"),
                            "duration_ms":(end-start)/1e6,"status":status,"attributes":attr,
                            "links":[{"trace_id":link["traceId"],"span_id":link["spanId"]} for link in item.get("links",[])]}
                    spans.append(span)
                    if kind=="TOOL":
                        tools.append({"name":attr.get("tool.name",item.get("name")),
                                      "success":None if status=="unknown" else status=="ok"})
                    if kind=="LLM":
                        counts = {name:next((attr[k] for k in keys if k in attr),None) for name,keys in TOKEN_KEYS.items()}
                        usage.append({"call_id":tid+"/"+sid,"origin":attr.get("bitlink.usage.origin","application"),**counts})
        if not spans:
            raise ValueError("Faltan spans")
        # Los instrumentadores pueden envolver un LLM en otro span LLM agregado.
        # Los enlaces causales entre procesos nunca se tratan como hijos de consumo.
        parents = {s["span_id"]:s["parent_span_id"] for s in spans}
        graph = {s:[p] if p in parents else [] for s,p in parents.items()}
        llms = {s["span_id"] for s in spans if s["kind"]=="LLM"}
        contains_llm = llms.copy()
        aggregates = set()
        for sid in reversed(tuple(TopologicalSorter(graph).static_order())):
            parent = parents[sid]
            if sid in contains_llm and parent in parents:
                contains_llm.add(parent)
                if parent in llms:
                    aggregates.add(trace+"/"+parent)
        for call in usage:
            if call["call_id"] in aggregates:
                call["kind"] = "aggregate"
        result = {**row,"trace_id":trace,"spans":spans,"usage":usage}
        if "tool_calls" not in result:
            result["tool_calls"] = tools
        if row.get("trace_complete") is True:
            result.setdefault("duration_ms",(max(t[1] for t in bounds)-min(t[0] for t in bounds))/1e6)
        return result
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Snapshot OTLP JSON inválido") from exc
