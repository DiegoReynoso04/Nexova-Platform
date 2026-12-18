# Recepción y enrutamiento de RFPs (Hito 9, Parte 1): análisis (Fase 0)

> _English version: [analysis.md](./analysis.md)._

Rama `feature/rfp-intake`, creada desde `main` en `ebbe027` (el merge de la PR #45). Este documento recoge lo comprobado en el código frente a lo supuesto, cómo se aplican las decisiones A–J del encargo, las respuestas a las cinco preguntas de diseño del ticket y los riesgos. Lo que cambie en las fases siguientes se anota en el §8, con fecha.

## 1. Fuentes

| Fuente | Qué aporta |
|---|---|
| El encargo (master prompt del usuario, 2026-12-18) | Decisiones A–J, fases, dependencias autorizadas, pruebas |
| BRIEFING del Hito 9 (`contexts/`, ignorado por git: leído, no copiado) | `department_id`, responsables, entidades, estados, formato de una RFP y resultado esperado de cada PDF de muestra |
| Ticket de la Parte 1 (`contexts/`, ignorado por git) | Alcance, preguntas de diseño y criterios de evaluación |
| `services/api` (inventario, telemetría, agente), `services/task_queue`, `services/agent`, `data/pipelines/knowledge_*.py`, `docker-compose.yml`, `services/Dockerfile` | Los patrones que se reutilizan |

## 2. Comprobado frente a supuesto

**Comprobado (2026-12-18):**

- **Base de datos.** Un motor SQLModel por app (`services/api/app/modules/inventory/database.py:58`), con `NullPool` y contra la `DATABASE_URL` de Supabase, y una sesión por petición con `get_db` (`:146`). Las tablas del inventario las crea `init_db` al arrancar (`:98`); las de telemetría, **un script** que nunca corre solo (`services/api/app/modules/telemetry/migrate.py`, `pending_statements` en `:86`). El encargo pide un script, así que el patrón que se sigue es el segundo.
- **Cola.** `TaskQueueClient.submit(nombre, kwargs, owner_id=…)` (`services/task_queue/client.py:138`) publica solo referencias. `ReliableTask` (`base.py`) reintenta 3 veces lo que `errors.is_retryable` (`errors.py:40`) considera transitorio: hoy, **solo errores de la base**. Límite blando 120 s, duro 150 s, `visibility_timeout` 600 s, 2 procesos hijo. La cuenta atrás va de 2 a 10 s.
- **El worker** (`docker-compose.yml`) tiene lista blanca de entorno (`REDIS_URL`, `DATABASE_URL`, `TZ`), corre como `nexova` (uid 10001) y monta `app/`, `task_queue`, `job_runner` y `telemetry` en solo lectura. `services/telemetry/analysis.py` ya importa un modelo SQLModel de `app` dentro del worker sin cargar FastAPI: es el precedente para que el pipeline use las tablas `rfp_*`.
- **LLM.** `knowledge_index.llm_settings()`, `llm_client()` (sin reintentos del SDK) y `llm_timeout()`; exige las cuatro variables de `LLM_VARIABLES`. El gateway responde 429 con `Retry-After: 60` (`docs/rag/analysis.es.md` §7), que es mucho más que la cuenta atrás actual de la cola.
- **Subidas.** `BodySizeLimitMiddleware` aplica `MAX_UPLOAD_BYTES` (1 MiB por defecto) a todo el body y responde 413. `python-multipart` ya está instalado.
- **`data/raw/`.** `git check-ignore data/raw/rfp/x.pdf` no devolvía nada: **no** estaba ignorado. Se añade `data/raw/rfp/` a `.gitignore`.
- **Auth.** `authenticated = [Depends(get_current_user)]` al incluir cada router (`services/api/app/main.py:103`).
- **Dependencias** (Python 3.14, `uv pip compile --only-binary :all:`): `markitdown[pdf]` 0.1.10 y `py-readability-metrics` 1.4.5 se resuelven con wheels para `manylinux_2_28` y para Windows, incluidas `onnxruntime` 1.32.0, `magika` 1.0.3, `pdfminer-six` y `nltk` 3.10.4. Instaladas en un venv de usar y tirar, los tres PDF de muestra se convierten en 0,2 s o menos (la importación tarda unos 4 s). **Se usa MarkItDown; no hace falta el plan B con pdfminer.**
- **Los datos de NLTK** no vienen con la librería: `Readability(...)` falla con `LookupError: punkt_tab`.
- **La conversión** deja las viñetas como `(cid:127)` y desordena las tablas (primero una columna y luego la otra). Lo primero se normaliza en código; lo segundo no afecta a los campos que se extraen.

**Supuesto (a comprobar después):**

- Que el modelo de generación devuelve JSON válido con los prompts de cada agente (Fases 3 y 4, con el gateway real).
- Que un pipeline completo cabe en el límite blando de 120 s (Fase 7).

## 3. Cómo se aplican las decisiones A–J

- **A.** `memory-bank/progress.md` y `techContext.md` dicen que la Parte 2 del agente está en `main` con la PR #45 (`ebbe027`).
- **B. Datos.** Modelos en `services/api/app/modules/rfp/models.py`. El vocabulario (departamentos con su nombre y su responsable, estados, transiciones, sedes y moneda) vive una sola vez en `packages/shared/nexova_shared/rfp/`, que es donde el repositorio pone lo que comparten la API y los pipelines. Cuatro tablas: las tres del encargo y **`rfp_pipeline_runs`**, con el trace de cada corrida (H). Migración con `python -m app.modules.rfp.migrate`: se niega con una base no local salvo `--allow-demo`.
- **C. Estados.** Un `CHECK` en la base con los tres estados de esta parte y `validate_transition` en `nexova_shared`. El estado técnico es otra columna.
- **D. Subida.** `POST /rfp/tickets` valida, guarda el PDF, crea el ticket, encola y responde 202 con `Location`. Si la cola no está, 503 y se retiran el ticket y el PDF recién creados: no queda un ticket que nadie va a procesar.
- **E. Async.** Tarea `task_queue.rfp_intake`, que recibe solo `ticket_id`. El ticket guarda `pipeline_state`, intentos, `task_id`, `run_id`, inicio y el último error (clase y causa). `run_id` hace de testigo: una corrida solo escribe si el ticket sigue siendo suyo.
- **F. Conversión.** MarkItDown, en el primer nodo. El Markdown se guarda junto al PDF.
- **G. Grafo.** `data/pipelines/rfp_intake/`, con los nodos del encargo más `discard`, que persiste el descarte.
- **H. Trace.** En `rfp_pipeline_runs` (JSON), no en un archivo: el worker no tiene montada la carpeta de la API, y así la API lo lee con la misma sesión.
- **I. Handoff.** `rfp_tickets.handoff_status` y `handoff_payload`, versión 1, con su esquema en `docs/rfp/`.
- **J. UI.** `/rfp` (subida y lista) y `/rfp/[ticketId]` (detalle) en `uis/backoffice`.

## 4. Preguntas de diseño del ticket

1. **¿Y si la RFP menciona un departamento que no existe en el BRIEFING?** El orquestador solo puede devolver los tres `department_id`. Lo que no corresponde a ninguno va a `unmapped_requests`, con el texto de lo que pide el cliente, y Ventas lo ve en el resumen. Si el modelo devuelve un identificador desconocido, el código lo convierte en `unmapped_requests`; nunca se crea un departamento.
2. **¿Qué necesita cada worker? ¿Y si falta una cifra?** Los metadatos compartidos y los fragmentos de su departamento, nada más: `Send` le pasa un estado propio que no contiene el documento. Si falta una cifra requerida se registra una pregunta abierta. Una cifra que el modelo escriba y que no esté en sus fragmentos no se guarda como aspecto clave: pasa a pregunta abierta.
3. **¿Cómo se decide que «no es una RFP»? ¿Y un falso negativo?** El criterio es quién pide qué: un cliente potencial que pide una propuesta de servicios de Nexova, formal o informal. Los dos errores no cuestan lo mismo: un falso positivo son unas llamadas al LLM; un falso negativo, una venta. Por eso solo se descarta con una confianza alta; con dudas, el flujo sigue y deja una pregunta abierta para Ventas. Un descarte no borra nada: el ticket queda con el motivo, la confianza, el PDF y el Markdown, y Ventas lo ve en la lista.
4. **¿Y si dos workers se contradicen?** Cada worker devuelve también los hechos comunes que ha visto (fechas, presupuesto, número de personas) en un campo estructurado. El código los compara entre departamentos y con los metadatos, y lista las diferencias en `conflicts` con quién dijo qué. No se resuelven aquí: eso es el arbitraje de la Parte 3.
5. **¿Dónde corre el trabajo y cómo sigue siendo verdad el ticket?** En el worker de Celery que ya existe. `BackgroundTasks` no vale: la API corre con `--reload` y una tarea en su proceso muere al recargar. El estado de negocio y el técnico son columnas distintas: un fallo a mitad deja `status = analizando` y `pipeline_state = failed` con la clase y la causa, visible en la UI y reprocesable. Un proceso muerto que deje el ticket en `running` se detecta por tiempo y pasa a `failed`.

## 5. Decisiones tomadas sin consultar

1. **Una cuarta tabla, `rfp_pipeline_runs`**, para el trace (ver H).
2. **`rfp_id` es la referencia del propio documento** (p. ej. «RFP Reference No.»), comprobada literalmente; `null` si no la trae. El identificador interno es `ticket_id`.
3. **`original_filename`** en `rfp_tickets`: sin él, Ventas no distingue dos tickets recién subidos.
4. **Los servidores no disponibles (5xx) y los fallos de conexión con el LLM también se reintentan**, además del 429 y el timeout: son igual de transitorios. Una respuesta inválida del modelo, no.
5. **Un segundo intento dentro del mismo nodo** si el modelo devuelve un JSON inválido, con el error de validación. Si vuelve a fallar, el pipeline falla con `invalid_agent_output`.
6. **`client_hq = Miami` cubre cualquier sede en EE. UU.**, como el BRIEFING §5 («Miami/EE. UU.»).
7. **La estimación de coste se da en tokens, no en dinero:** ninguna fuente documenta el precio del gateway.

## 6. Riesgos

| Riesgo | Mitigación |
|---|---|
| 429 del gateway con varias RFP a la vez | El `Retry-After` manda sobre la cuenta atrás de la cola |
| El modelo inventa una cifra | Validación determinista contra los fragmentos; números en cifra y en palabra |
| Prompt injection dentro de un PDF | El documento va delimitado y marcado como datos; la salida se valida contra un esquema cerrado; los agentes no tienen herramientas |
| Legibilidad en español con fórmulas para inglés | Se usa solo como indicador de coste, como pide el ticket; está documentado en la UI y en el diseño |
| PDF escaneado, sin texto | Fallo controlado `empty_document`; no se descarta como «no es RFP» |
| Datos personales de la RFP (contactos) | No se extraen nombres ni correos de personas; el PDF y el Markdown no salen de `data/raw/rfp/` (ignorado) más que hacia el LLM configurado |

## 7. Fuera de alcance

Borradores, evaluaciones, aprobaciones y arbitraje (Partes 2 y 3). Las columnas de `rfp_department_sections` para ellos existen y quedan en `NULL`.

## 8. Cambios durante la implementación

Todos del 2026-12-18.

1. **Límites de la tarea: 240 s de aviso y 300 s de corte**, no los 120/150 s de la cola (§2, segundo supuesto). Una RFP tarda unos 20 s, pero el peor caso, con cada agente repitiendo una salida no válida y 20 s por llamada, no cabía. El worker espera hasta 310 s al pararse.
2. **MarkItDown solo con su conversor de PDF.** Con todos activos, un PDF corrupto caía al de texto plano y sus bytes llegaban a los agentes como si fueran el documento.
3. **El 429 manda sobre la cola:** la espera entre intentos es la mayor entre la de la cola y el `Retry-After` del proveedor.
4. **Segundo testigo de propiedad:** además de `pipeline_run_id`, el mensaje de una tarea repetida sobre un ticket terminado se ignora sin error.
5. **Las preguntas sobre el precio no son un servicio sin cubrir.** En la prueba real, el orquestador puso «cuánto costaría» de `nexova-request-2` en `unmapped_requests` y Ventas habría buscado un responsable que no falta. Se corrigió en su prompt, con un test.
6. **La interfaz admite varios PDF a la vez**, uno tras otro: el rechazo de uno no impide los demás.
7. **Los dos supuestos del §2, comprobados:** los agentes devolvieron JSON válido en todas las corridas reales y el análisis completo de las tres RFP de muestra, subidas a la vez, tardó 28 s.
