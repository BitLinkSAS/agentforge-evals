"""Respaldo, abstención y error técnico de un turno de AgentForge.

Sale de la extensión `agentforge` de la Evidence (contrato 02): lo que la
plataforma sabe de cada turno real sin juez ni etiqueta humana. Un dato
desconocido nunca se convierte en cero: queda `not_applicable` o
`missing_evidence`, y el promedio sólo cuenta lo puntuado.
"""
from .evidence import State, Verdict

VERSION = "1"
NOMBRES = ("grounded_response", "abstention", "technical_error")


def score_grounding(row) -> list:
    extension = row.get("agentforge")
    if not isinstance(extension, dict):
        return [Verdict(name, VERSION, State.MISSING, None, "Sin la extensión agentforge") for name in NOMBRES]
    abstained = extension.get("abstained") is True
    error = bool(extension.get("error_code")) or row.get("trace_complete") is False
    grounded = extension.get("is_grounded")
    technical = Verdict("technical_error", VERSION, State.SCORED, float(error),
                        "Error técnico en el turno" if error else "Sin error técnico")
    abstention = Verdict("abstention", VERSION, State.SCORED, float(abstained),
                         "El agente se abstuvo" if abstained else "El agente respondió")
    if error or abstained:
        response = Verdict("grounded_response", VERSION, State.INAPPLICABLE, None,
                           "Sin respuesta que juzgar: " + ("error técnico" if error else "abstención"))
    elif type(grounded) is not bool:
        response = Verdict("grounded_response", VERSION, State.INAPPLICABLE, None,
                           "La respuesta no declara si tuvo respaldo")
    else:
        response = Verdict("grounded_response", VERSION, State.SCORED, float(grounded),
                           "Respuesta con respaldo" if grounded else "Respuesta sin respaldo")
    return [response, abstention, technical]
