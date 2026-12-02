"""Comparación estructural de mensajes históricos basada en AgentEvals (MIT)."""
from collections import Counter
import json

from .evidence import Record, State, Verdict, parse_json

VERSION = "agentevals-0.0.9+evalma.1"
ARCHIVE_VERSION = "agentevals-0.0.9+archivo.1"


def _step(message: dict) -> tuple[str, Counter | None]:
    calls = message.get("tool_calls")
    if calls is None:
        return message["role"], None
    if not isinstance(calls, list):
        raise ValueError("tool_calls debe ser una lista")
    keys = Counter()
    for call in calls:
        function = call["function"]
        name = function["name"]
        arguments = function["arguments"]
        if arguments is None or name is None:
            raise KeyError("name/arguments")
        if not isinstance(name, str) or not name or not isinstance(arguments, str):
            raise ValueError("Nombre o argumentos inválidos")
        decoded = parse_json(arguments)
        if not isinstance(decoded, dict):
            raise ValueError("Se requiere un objeto JSON de argumentos")
        keys[name, json.dumps(decoded, sort_keys=True, allow_nan=False)] += 1
    return message["role"], keys


def score_tool_sequence(record: Record) -> Verdict:
    """Evalúa una secuencia especificada como lineal, con argumentos exactos."""
    name = "trajectory_strict_match"
    row = record.fields()
    fields = ("messages", "reference_messages")
    missing = [key for key in fields if row.get(key) is None]
    if missing:
        return Verdict(name, VERSION, State.MISSING, None, ", ".join(missing))
    if row.get("trajectory_capture_complete") is False:
        return Verdict(name, ARCHIVE_VERSION, State.MISSING, None, "La captura de mensajes está incompleta")
    if row.get("trajectory_order") != "linear":
        return Verdict(name, VERSION, State.INAPPLICABLE, None, "Se requiere una referencia de orden lineal")
    if any(not isinstance(row[key], list) or not row[key] for key in fields):
        return Verdict(name, VERSION, State.ERROR, None, "Se requieren dos listas de mensajes no vacías")
    # Los mensajes canónicos ya están normalizados. Mantener la multiplicidad
    # y el orden de turnos, permitiendo llamadas paralelas en el mismo turno.
    if all(isinstance(m, dict) and isinstance(m.get("role"), str)
           and m["role"] in ("user", "assistant", "system", "tool", "developer")
           and not any(k in m for k in ("additional_kwargs", "function_call"))
           for key in fields for m in row[key]):
        try:
            actual, expected = ([_step(m) for m in row[key]] for key in fields)
        except KeyError:
            return Verdict(name, ARCHIVE_VERSION, State.MISSING, None, "Falta evidencia de una llamada")
        except (ValueError, TypeError, RecursionError, OverflowError):
            return Verdict(name, ARCHIVE_VERSION, State.ERROR, None, "Llamada o argumentos JSON inválidos")
        return Verdict(name, ARCHIVE_VERSION, State.SCORED, float(actual == expected),
                       "Comparación de roles, nombres, argumentos y multiplicidad por turno")
    try:
        from agentevals.trajectory.match import create_trajectory_match_evaluator

        match = create_trajectory_match_evaluator(trajectory_match_mode="strict", tool_args_match_mode="exact")
        result = match(outputs=row["messages"], reference_outputs=row["reference_messages"])
        score = result["score"]
        if type(score) not in (float, int, bool) or score not in (0, 1):
            return Verdict(name, VERSION, State.ERROR, None, "Respuesta del evaluador fuera de contrato")
        return Verdict(name, VERSION, State.SCORED, float(score), "Comparación estructural con referencia")
    except Exception as exc:
        # Frontera con el SDK. Evitar volcar prompts o argumentos en logs de errores.
        return Verdict(name, VERSION, State.ERROR, None, type(exc).__name__)
