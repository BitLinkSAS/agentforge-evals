"""Ruta de un equipo multiagente: por qué agentes pasó el caso y si cada salto era legal.

La ruta se reconstruye de los spans `kind="agent"` (uno por salto, como los
emite ChannelRouter._run_with_handoffs con el mismo trace_id). Cada turno de
usuario vuelve a entrar por el supervisor: esa entrada no la decide ningún
agente, así que sólo se juzgan los saltos dentro de un mismo turno
(`agentforge.turn`), aunque la ruta esperada los incluya todos. Sin traza
completa no se puntúa: un salto perdido convertiría una ruta correcta en un
cero falso, y un cero falso es peor que no tener número.
"""
from .evidence import State, Verdict

# 2: la vuelta al supervisor entre turnos ya no cuenta como traspaso.
VERSION = "2"


def observed_hops(row: dict) -> list[tuple[str, object]] | None:
    """(agente, turno) por salto, en orden."""
    spans = [s for s in (row.get("spans") or []) if isinstance(s, dict) and s.get("kind") == "agent"]
    if not spans:
        return None
    if all(isinstance((s.get("attributes") or {}).get("agentforge.hop"), int) for s in spans):
        spans = sorted(spans, key=lambda s: s["attributes"]["agentforge.hop"])
    return [(s.get("agent_id"), (s.get("attributes") or {}).get("agentforge.turn", 0)) for s in spans]


def _slugs(path, names):
    known = set(names.values())
    result = []
    for agent in path:
        if agent in names:
            result.append(names[agent])
        elif agent in known:
            result.append(agent)
        else:
            return None
    return result


def score_handoffs(row: dict) -> list[Verdict]:
    match, valid = "handoff_path_match", "handoff_edges_valid"
    expected = row.get("expected_path")
    edges = row.get("handoff_edges")
    if expected is None and edges is None:
        reason = "El perfil no trae referencias de equipo"
        return [Verdict(match, VERSION, State.INAPPLICABLE, None, reason),
                Verdict(valid, VERSION, State.INAPPLICABLE, None, reason)]
    if row.get("trace_complete") is not True:
        reason = "Falta confirmación de traza completa"
        return [Verdict(match, VERSION, State.MISSING, None, reason), Verdict(valid, VERSION, State.MISSING, None, reason)]
    hops = observed_hops(row)
    raw = [agent for agent, _ in hops] if hops else None
    path = _slugs(raw, row.get("agent_slugs") or {}) if raw else None
    if not path:
        reason = "La traza no tiene saltos de agente identificables" if not raw else "Agente de la traza fuera del equipo"
        return [Verdict(match, VERSION, State.MISSING, None, reason), Verdict(valid, VERSION, State.MISSING, None, reason)]
    shown = " → ".join(path)
    results = []
    if expected is None:
        results.append(Verdict(match, VERSION, State.INAPPLICABLE, None, "El caso no declara expected_path"))
    else:
        ok = list(expected) == path
        results.append(Verdict(match, VERSION, State.SCORED, float(ok),
                               f"Ruta observada: {shown}" + ("" if ok else f"; esperada: {' → '.join(expected)}")))
    if edges is None:
        results.append(Verdict(valid, VERSION, State.INAPPLICABLE, None, "El equipo no declara traspasos"))
        return results
    allowed = {tuple(edge) for edge in edges}
    turns = [turn for _, turn in hops]
    transitions = [(path[i], path[i + 1]) for i in range(len(path) - 1) if turns[i] == turns[i + 1]]
    illegal = [f"{a} → {b}" for a, b in transitions if (a, b) not in allowed]
    limit = row.get("max_handoffs")
    problems = []
    if illegal:
        problems.append("Traspasos no declarados: " + ", ".join(illegal))
    if isinstance(limit, int) and len(transitions) > limit:
        problems.append(f"{len(transitions)} traspasos superan el máximo de {limit}")
    results.append(Verdict(valid, VERSION, State.SCORED, float(not problems),
                           "; ".join(problems) if problems else f"{len(transitions)} traspasos declarados"))
    return results
