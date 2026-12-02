"""Comprueba requisitos de precedencia en una proyección de eventos de una ejecución."""
from graphlib import CycleError, TopologicalSorter
from .evidence import State, Verdict


def score_causal_path(row: dict) -> Verdict:
    name = "causal_task_path"
    version = "1"
    if row.get("causal_graph_complete") is not True:
        return Verdict(name, version, State.MISSING, None, "Falta confirmación de captura completa")
    if row.get("events") is None or row.get("valid_paths") is None:
        return Verdict(name, version, State.MISSING, None, "Se requieren events y valid_paths")
    try:
        events = row["events"]
        if not isinstance(events, list):
            raise ValueError("events debe ser una lista")
        parents = {}
        for event in events:
            event_id = event["id"]
            previous = event["after"]
            if not isinstance(event_id, str) or not event_id or event_id in parents:
                raise ValueError("ID de evento duplicado o inválido")
            if not isinstance(previous, list) or any(not isinstance(p, str) for p in previous):
                raise ValueError("after debe contener IDs de predecesores")
            parents[event_id] = set(previous)
        if any(previous - parents.keys() for previous in parents.values()):
            return Verdict(name, version, State.MISSING, None, "Predecesor sin evidencia")
        ancestors = {}
        for event_id in TopologicalSorter(parents).static_order():
            prior = parents[event_id]
            ancestors[event_id] = prior.union(*(ancestors[p] for p in prior))
        paths = row["valid_paths"]
        if not isinstance(paths, list) or not paths:
            raise ValueError("Se requiere al menos una alternativa")
        passing = []
        for index, path in enumerate(paths):
            required = path["required"]
            edges = path["before"]
            if not isinstance(required, list) or not required or any(not isinstance(n, str) or not n for n in required):
                raise ValueError("required debe enumerar IDs lógicos")
            if not isinstance(edges, list):
                raise ValueError("before debe enumerar pares de IDs lógicos")
            expected = {n: set() for n in required}
            for edge in edges:
                if not isinstance(edge, list) or len(edge) != 2 or any(n not in expected for n in edge):
                    raise ValueError("Arista de referencia inválida")
                start, end = edge
                expected[end].add(start)
            # Un ciclo en la referencia es un error del evaluador, incluso si otra alternativa pasa.
            tuple(TopologicalSorter(expected).static_order())
            if expected.keys() <= parents.keys() and all(expected[n] <= ancestors[n] for n in expected):
                passing.append(str(index + 1))
    except (CycleError, KeyError, TypeError, ValueError) as exc:
        return Verdict(name, version, State.ERROR, None, f"Grafo o referencia inválida ({type(exc).__name__})")
    reason = "Alternativas satisfechas: " + ", ".join(passing) if passing else "Ninguna alternativa satisfecha"
    return Verdict(name, version, State.SCORED, float(bool(passing)), reason)
