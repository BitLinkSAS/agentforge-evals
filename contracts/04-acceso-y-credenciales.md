# 04 · Acceso y credenciales

Hay dos públicos y una regla. **El cliente ve sólo las evaluaciones de su
organización. El administrador de plataforma ve todas y nunca escribe en las
de un cliente.** La organización sale siempre de la credencial, nunca de un
cuerpo ni de un parámetro que el cliente elija (I-2).

Django sigue siendo la identidad, como con Sentinel: evals no tiene usuarios,
contraseñas ni sesiones propias.

## Tres principales

| Principal | Credencial | Organización | Puede |
|---|---|---|---|
| **service** | `afe1.ingest.<org>.<mac>` (o `EVAL_KEYS` en la demo local) | La del token | Ingerir, encolar evaluaciones y leer todo lo de su organización |
| **customer** | JWT de Django con `org` | La del claim | Leer su organización. Con `evals:evidence` también el original |
| **platform** | JWT de Django con `platform: true` | Todas; `?org=` acota | Leer todo y operar la cola. Nunca escribir |

### Token de servicio

```
token = "afe1." + propósito + "." + org + "." + base64url_sin_relleno(
          HKDF-SHA256(ikm = EVALS_TOKEN_SEED, salt = "agentforge-evals", info = propósito + ":" + org, L = 32))
propósito ∈ {ingest, run}
```

- **`ingest`** lo usa la API para enviar a evals: producción, y los recibos de
  regresión que evals escribe en su propio nombre.
- **`run`** lo usa evals para pedir a la API que ejecute un caso.
- **Un propósito no sirve para el otro.** El propósito va dentro del material
  derivado, así que aunque se compartan semilla y organización, un token `run`
  no ingiere.
- **No hace falta un registro de organizaciones.** Quien verifica rederiva el
  token para la organización que trae y compara en tiempo constante. Es el
  mismo patrón que la telemetría de Sentinel
  (`users/telemetria_sentinel.py`), con otra sal para que las dos familias
  nunca coincidan.
- **Vectores:** `vectores/service_token.json`, calculados con la HKDF de
  `cryptography`. El generador de Django tiene que reproducirlos.
- **Rotar la semilla** invalida todos los tokens a la vez. Se hace en las dos
  partes en el mismo despliegue.

### Token de lectura (JWT)

Esquema de claims: `schemas/token-claims.schema.json`.

```json
{"iss": "<OIDC_ISSUER>", "aud": "agentforge-evals", "sub": "<user.id>", "iat": 0, "exp": 300, "jti": "…",
 "org": "<organization.id>", "role": "admin", "scope": ["evals:read", "evals:evidence"], "amr": ["pwd", "otp"]}
```

- **Firma RS256** con la clave del proveedor OIDC de Django
  (`OIDC_RSA_PRIVATE_KEY`). evals la verifica con el JWKS publicado en
  `<OIDC_ISSUER>/.well-known/jwks.json` (`EVALS_JWKS_URL`) o con un JWKS en
  línea (`EVALS_JWKS`).
- **Vida máxima de 900 s**, y 300 s por defecto. evals rechaza cualquier token
  más largo, aunque la firma sea válida.
- **Rechazos:** `aud` distinto de `agentforge-evals`, `iss` distinto de
  `EVALS_JWT_ISSUER`, `kid` desconocido, `org` y `platform` juntos o
  ausentes, `evals:admin` en un token de cliente y `platform_admin` como rol
  de cliente.

**Quién lo emite (agentforge-api):**

| Endpoint | Quién | Requisitos |
|---|---|---|
| `POST /api/evals/token/` | Usuario del panel, con cookie JWT | Cuerpo opcional `{"organization": "<uuid>"}`: la API no tiene una organización activa central, así que quien pide el token dice cuál. Django comprueba la membresía (una ajena es `404`). Sin cuerpo, la primera membresía del usuario. Un superusuario recibe 403 `cuenta_de_plataforma`, como en el resto de rutas de cliente |
| `POST /api/platform/evals/token/` | Superusuario | Ruta en la lista permitida de `users/acceso_de_plataforma.py`, con segundo factor (`mfa` en la sesión) |

**Rol de la membresía → alcance:**

| `OrganizationMembership.role` | `scope` |
|---|---|
| `owner`, `admin` | `evals:read`, `evals:evidence` |
| `member`, `support`, `viewer` | `evals:read` |
| superusuario (plataforma) | `evals:read`, `evals:evidence`, `evals:admin`, con `role: platform_admin` |

## Qué exige evals en cada endpoint

| Endpoint | service | customer | platform |
|---|---|---|---|
| `POST /v1/runs` | su organización | 403 | 403 |
| `POST /v1/runs/{id}/evaluations` | su organización | 403 | 403 |
| `GET /v1/runs`, `/v1/summary`, `/v1/operations` | su organización | su organización; `?org=` ajeno → 403 | todas, o la de `?org=` |
| `GET /v1/runs/{id}` (proyección con mensajes) | su organización | requiere `evals:evidence`; ajena → 404 | requiere `evals:evidence` |
| `GET /v1/runs/{id}/evidence` (bytes originales) | su organización | requiere `evals:evidence`; ajena → 404 | requiere `evals:evidence` |
| `GET …/annotations` | su organización | requiere `evals:evidence` | requiere `evals:evidence` |

- **Sin credencial válida, `401`.**
- **Una ejecución de otra organización responde `404`, nunca `403`**, para no
  confirmar que existe.
- **Los agregados no exponen contenido.** Listado, resumen, cola y versiones
  son métricas y denominadores. Por eso bastan con `evals:read`.
- Cada fila del listado incluye `tenant`, para que la plataforma distinga las
  organizaciones.

## Frontal: pendiente, y el contrato sirve para los tres

La decisión se toma después de integrar. El token es el mismo en los tres
casos.

| Opción | Cómo obtiene el token | Encaja con |
|---|---|---|
| **A · Pestaña en el dashboard** | El BFF de Next pide `POST /api/evals/token/` con la cookie del usuario y llama a evals desde el servidor. El navegador nunca ve el token | La consola de Sentinel en modo local (`src/lib/sentinel/bff.ts`): el cliente la ve en cada agente y la plataforma en el grupo de plataforma |
| **B · Consola propia con SSO** | El panel de evals (puerto 3017) es cliente OIDC de Django (`registrar_cliente_oidc --nombre evals`), cambia el código por la sesión y pide el token a `…/platform/evals/token/` o `…/evals/token/` | Sentinel en modo enterprise, con subdominio propio |
| **C · Ambos** | A para clientes, B para el equipo de plataforma | Clientes en un solo sitio y operación con herramienta propia |

El ADR con la comparación está en
`agentforge-docs/docs/00-overview/` como «frontal de evaluaciones», en estado
*pendiente*.
