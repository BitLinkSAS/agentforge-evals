"""Carpetas de agente y de equipo exportadas por AgentForge (contracts/01-carpeta-del-agente.md).

La carpeta es una proyección de Django: evals la lee y nunca la edita. Por eso
toda discrepancia —lock que no casa, secreto en claro, carpeta de otra
organización, clave fuera del contrato— rechaza la carpeta entera. Evaluar una
versión distinta de la que se cree evaluar produce números que nadie puede
interpretar.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
import hashlib
import json
import math
from pathlib import Path
import re

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMAS = Path(__file__).resolve().parents[2] / "contracts" / "schemas"
LOCK = "manifest.lock.json"
CARD = "agent-card.json"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)

# Prefijos y formas de credenciales conocidas. El mensaje de error nombra el
# archivo y el tipo, nunca el valor: el error termina en logs.
SECRET_PATTERNS = {
    "clave de proveedor de modelos": re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"),
    "token de GitHub": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "API key de AgentForge": re.compile(r"\baf_(?:live|sandbox)_[A-Za-z0-9]{8,}"),
    "token de Slack": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "clave de AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "clave privada": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "URL con credenciales": re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:[^/\s@'\"]+@", re.I),
    # El detector de entropía mira el valor entero: una clave en la query de una
    # URL larga pasaba (`…/geocode?key=AIza…`).
    "credencial en la query de una URL": re.compile(
        r"[?&](?:key|api[_-]?key|apikey|token|access[_-]?token|auth|secret|client[_-]?secret|password|sig|signature)"
        r"=[^&\s'\"#]{8,}", re.I),
    "token de bot de Telegram": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
    "cabecera Bearer": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*"),
}
_TOKENISH = re.compile(r"^[A-Za-z0-9+/_=-]{32,}$")


class BundleError(ValueError):
    """La carpeta no cumple el contrato. El mensaje nombra archivo y motivo."""


# -- huella -------------------------------------------------------------------

def canonical(value) -> bytes:
    """JSON canónico (subconjunto de RFC 8785): claves ordenadas, sin espacios, UTF-8.

    Los números deben ser finitos; los enteros caben en 2^53. Es el algoritmo
    que la API reproduce: contracts/vectores/config_hash.json los ata.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def canonical_hash(material) -> str:
    return "sha256:" + hashlib.sha256(canonical(material)).hexdigest()


def file_hash(path: Path) -> str:
    # Los finales de línea no cambian lo que el agente responde.
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _versioned_files(root: Path, manifest_name: str) -> dict[str, str]:
    skip = {manifest_name, LOCK, CARD}
    files = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if rel in skip or rel.startswith("evals/"):
            continue
        files[rel] = file_hash(path)
    return files


def _without_provenance(manifest: dict) -> dict:
    return {k: v for k, v in manifest.items() if k != "generated_from"}


# -- validación ---------------------------------------------------------------

@cache
def _registry() -> Registry:
    resources = []
    for path in SCHEMAS.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


@cache
def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=_registry(), format_checker=Draft202012Validator.FORMAT_CHECKER)


def _read(path: Path, schema: str | None = None):
    if not path.is_file():
        raise BundleError(f"{path.name}: falta el archivo")
    text = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text) if path.suffix in (".yaml", ".yml") else json.loads(text)
    except (yaml.YAMLError, json.JSONDecodeError) as exc:
        raise BundleError(f"{path.name}: no se puede leer ({type(exc).__name__})") from None
    if schema:
        errors = sorted(_validator(schema).iter_errors(data), key=lambda e: list(e.absolute_path))
        if errors:
            first = errors[0]
            where = "/".join(str(p) for p in first.absolute_path) or "(raíz)"
            raise BundleError(f"{path.name}: fuera del contrato en {where}: {first.message}")
    return data


def _entropy(value: str) -> float:
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _strings(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key != "secret_ref":
                yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node


def scan_secrets(root: Path) -> None:
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for kind, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                raise BundleError(f"{rel}: contiene un posible secreto ({kind}); use secret_ref")
        if path.suffix in (".yaml", ".yml", ".json"):
            try:
                data = yaml.safe_load(text) if path.suffix != ".json" else json.loads(text)
            except (yaml.YAMLError, json.JSONDecodeError):
                continue
            for value in _strings(data):
                if (_TOKENISH.match(value) and not value.startswith("sha256:")
                        and re.search(r"[A-Za-z]", value) and re.search(r"\d", value) and _entropy(value) >= 4.3):
                    raise BundleError(f"{rel}: contiene una cadena de alta entropía; use secret_ref")


# -- agente -------------------------------------------------------------------

def _frontmatter(text: str) -> tuple[dict, str]:
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    return yaml.safe_load(head) or {}, body.lstrip("\n")


def _dataset_version(path: Path, data: dict) -> str:
    return data.get("dataset_version") or file_hash(path)


def _cases(root: Path) -> tuple[list[dict], dict | None]:
    cases = []
    for path in sorted((root / "evals").glob("*.evalset.json")):
        data = _read(path, "evalset")
        version = _dataset_version(path, data)
        for index, case in enumerate(data["casos"], start=1):
            cases.append({**case, "id": case.get("id") or f"{path.stem}-{index}",
                          "dataset": path.name, "dataset_version": version})
    config = root / "evals" / "eval_config.yaml"
    return cases, (_read(config, "eval-config") if config.is_file() else None)


@dataclass(frozen=True)
class Agent:
    path: Path
    manifest: dict
    instructions: str
    config_hash: str
    cases: list[dict] = field(default_factory=list)
    eval_config: dict | None = None

    id = property(lambda self: self.manifest["id"])
    slug = property(lambda self: self.manifest["slug"])
    organization_id = property(lambda self: self.manifest["organization_id"])
    tools = property(lambda self: self.manifest["tools"])
    evalsets = property(lambda self: sorted({c["dataset"] for c in self.cases}))


def _check_location(root: Path, manifest: dict, kind: str) -> None:
    org_dir = root.parent.parent
    if root.parent.name != kind or org_dir.parent.name != "tenants":
        raise BundleError(f"{root.name}: la carpeta debe estar en tenants/<organización>/{kind}/<slug>")
    if manifest["organization_id"] != org_dir.name:
        raise BundleError(f"{root.name}: la organización del manifiesto no es la de la carpeta")
    if manifest["slug"] != root.name:
        raise BundleError(f"{root.name}: el slug del manifiesto no coincide con el nombre de la carpeta")


def _agent_material(root: Path) -> tuple[dict, dict, dict]:
    manifest = _read(root / "agent.yaml", "agent")
    files = _versioned_files(root, "agent.yaml")
    return manifest, files, {"kind": "agent", "manifest": _without_provenance(manifest), "files": files}


def load_agent(root: Path | str) -> Agent:
    root = Path(root).resolve()
    scan_secrets(root)
    manifest, files, material = _agent_material(root)
    _check_location(root, manifest, "agents")
    for item in manifest["tools"] + manifest["knowledge"] + manifest.get("skills", []):
        if "ref" in item and not (root / item["ref"]).is_file():
            raise BundleError(f"agent.yaml: {item['ref']} no existe")
    for tool in (root / "tools" / "http").glob("*.yaml"):
        _read(tool, "tool-http")
    if (root / "tools" / "mcp.yaml").is_file():
        _read(root / "tools" / "mcp.yaml", "tool-mcp")
    for kb in (root / "knowledge").glob("*.yaml"):
        _read(kb, "knowledge")
    card_text = (root / CARD).read_text(encoding="utf-8") if (root / CARD).is_file() else ""
    _read(root / CARD, "agent-card")
    if UUID.search(card_text):
        raise BundleError(f"{CARD}: la tarjeta pública contiene identificadores internos")
    front, body = _frontmatter((root / "AGENTS.md").read_text(encoding="utf-8"))
    if front.get("name") != manifest["slug"]:
        raise BundleError("AGENTS.md: el name del frontmatter debe ser el slug del agente")
    config_hash = canonical_hash(material)
    lock = _read(root / LOCK, "lock")
    if lock["kind"] != "agent" or lock["config_hash"] != config_hash or lock["files"] != files:
        raise BundleError(f"{LOCK}: no corresponde al contenido de la carpeta (vuelva a exportar)")
    cases, config = _cases(root)
    return Agent(root, manifest, body, config_hash, cases, config)


# -- equipo -------------------------------------------------------------------

@dataclass(frozen=True)
class Team:
    path: Path
    manifest: dict
    supervisor: Agent
    members: list[Agent]
    edges: list[tuple[str, str]]
    config_hash: str
    cases: list[dict] = field(default_factory=list)
    eval_config: dict | None = None

    id = property(lambda self: self.manifest["id"])
    slug = property(lambda self: self.manifest["slug"])
    organization_id = property(lambda self: self.manifest["organization_id"])

    def references_for(self, case: dict) -> dict:
        """Referencias de perfil para la métrica `handoffs` de un caso del equipo."""
        agents = [self.supervisor, *self.members]
        references = {"handoff_edges": [list(e) for e in self.edges],
                      "agent_slugs": {a.id: a.slug for a in agents},
                      "max_handoffs": self.manifest["max_handoffs_per_conversation"]}
        if case.get("expected_path"):
            references["expected_path"] = list(case["expected_path"])
        return references


def _member(team_root: Path, entry: dict, org: str) -> Agent:
    target = (team_root / entry["config_path"]).resolve()
    if target.parent.parent != team_root.parent.parent or target.parent.name != "agents":
        raise BundleError(f"team.yaml: {entry['slug']} apunta fuera de la organización del equipo")
    try:
        agent = load_agent(target)
    except BundleError as exc:
        raise BundleError(f"team.yaml: el miembro {entry['slug']} no carga: {exc}") from None
    if agent.organization_id != org:
        raise BundleError(f"team.yaml: {entry['slug']} es de otra organización")
    if agent.id != entry["agent_id"] or agent.slug != entry["slug"]:
        raise BundleError(f"team.yaml: {entry['slug']} no coincide con la carpeta referenciada")
    return agent


def _team_parts(root: Path):
    manifest = _read(root / "team.yaml", "team")
    _check_location(root, manifest, "teams")
    org = manifest["organization_id"]
    supervisor = _member(root, manifest["supervisor"], org)
    members = [_member(root, m, org) for m in manifest["members"]]
    return manifest, supervisor, members


def load_team(root: Path | str) -> Team:
    root = Path(root).resolve()
    scan_secrets(root)
    manifest, supervisor, members = _team_parts(root)
    for entry, agent in zip([manifest["supervisor"], *manifest["members"]], [supervisor, *members]):
        if entry["config_hash"] != agent.config_hash:
            raise BundleError(f"team.yaml: el equipo fijó otra versión de {entry['slug']} (vuelva a exportar)")
    handoffs = _read(root / "handoffs.yaml", "handoffs")
    slugs = {supervisor.slug, *(m.slug for m in members)}
    edges = []
    for edge in handoffs["edges"]:
        for end in (edge["from"], edge["to"]):
            if end not in slugs:
                raise BundleError(f"handoffs.yaml: {end} no es miembro del equipo")
        edges.append((edge["from"], edge["to"]))
    files = _versioned_files(root, "team.yaml")
    config_hash = canonical_hash({"kind": "team", "manifest": _without_provenance(manifest), "files": files})
    lock = _read(root / LOCK, "lock")
    expected_members = {a.id: a.config_hash for a in (supervisor, *members)}
    if lock["kind"] != "team" or lock["config_hash"] != config_hash or lock["files"] != files \
            or lock.get("members") != expected_members:
        raise BundleError(f"{LOCK}: no corresponde al contenido del equipo (vuelva a exportar)")
    if (root / CARD).is_file():
        _read(root / CARD, "agent-card")
        if UUID.search((root / CARD).read_text(encoding="utf-8")):
            raise BundleError(f"{CARD}: la tarjeta pública contiene identificadores internos")
    cases, config = _cases(root)
    return Team(root, manifest, supervisor, members, edges, config_hash, cases, config)


# -- regeneración del lock ----------------------------------------------------

def refresh_lock(root: Path | str, check_secrets: bool = True) -> str:
    """Recalcula manifest.lock.json (y re-fija miembros en team.yaml).

    Es lo que hace el exportador de la API al final; aquí existe para los
    ejemplos y las pruebas. Con check_secrets=False sólo sirve para fabricar
    una carpeta inválida a propósito.
    """
    root = Path(root).resolve()
    if check_secrets:
        scan_secrets(root)
    if (root / "team.yaml").is_file():
        manifest = _read(root / "team.yaml", "team")
        org = manifest["organization_id"]
        agents = []
        for entry in [manifest["supervisor"], *manifest["members"]]:
            agent = _member(root, entry, org)
            entry["config_hash"] = agent.config_hash
            agents.append(agent)
        (root / "team.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
        files = _versioned_files(root, "team.yaml")
        lock = {"spec_version": "agentforge.lock/v1", "kind": "team",
                "config_hash": canonical_hash({"kind": "team", "manifest": _without_provenance(manifest), "files": files}),
                "files": files, "members": {a.id: a.config_hash for a in agents}}
    else:
        manifest, files, material = _agent_material(root)
        previous = root / LOCK
        snapshot = json.loads(previous.read_text(encoding="utf-8")).get("model_snapshot") if previous.is_file() else None
        lock = {"spec_version": "agentforge.lock/v1", "kind": "agent", "config_hash": canonical_hash(material),
                "files": files, "model_snapshot": snapshot}
    (root / LOCK).write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return lock["config_hash"]
