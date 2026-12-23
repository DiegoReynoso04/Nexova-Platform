# Generación y evaluación de respuestas a RFP (Hito 9, Parte 2): análisis (Fase 0)

> _English version: [response-analysis.md](./response-analysis.md)._

Rama `feature/rfp-response-generation`, creada desde `main` en `cbd9193` (el merge de la PR #46). Recoge lo comprobado en el código de la Parte 1 frente a lo supuesto, cómo se aplican las decisiones A–G del encargo, las respuestas a las cuatro preguntas de diseño del ticket y los riesgos. Lo que cambie después se anota en el §7, con fecha.

## 1. Comprobado frente a supuesto

**Comprobado (2026-12-23):**

- **Handoff.** `HandoffPayload` ([`handoff.py`](../../services/api/app/modules/rfp/handoff.py)) prohíbe campos desconocidos y fija `contract_version = "1.0"`; [`handoff-schema.json`](./handoff-schema.json) se genera de ese modelo y un test exige que coincidan. Validar con el modelo es validar con el esquema, sin una dependencia nueva para JSON Schema.
- **Tickets reales.** En la base hay tickets de la Parte 1 en `analisis_completo` con `handoff_status = pending`: de `nexova-request-1` (selección y formación, EUR) y de `nexova-request-2` (soporte, USD).
- **El `CHECK` de `rfp_tickets.status`** solo admite `analizando`, `descartado` y `analisis_completo` (leído en `pg_constraint`). Guardar ahí `generando_borrador` falla. Ampliarlo exige `DROP CONSTRAINT` en una tabla existente, y el encargo inicial solo permitía añadir tablas o columnas; después se autorizó (§7, cambio 10).
- **Estado técnico.** `pipeline_state`, `pipeline_attempts`, `pipeline_run_id` y `last_error_*` no dependen del estado de negocio, y `TicketStore.recover_stale` ([`store.py`](../../data/pipelines/rfp_intake/store.py)) tampoco: sirven tal cual para la Parte 2.
- **`rfp_pipeline_runs`** no dice a qué pipeline pertenece una corrida, y la API enseña la última del ticket. Hace falta una columna que las distinga.
- **Cola.** Una tarea se registra en [`tasks.py`](../../services/task_queue/tasks.py) con límites propios. El `visibility_timeout` es de 600 s: ninguna tarea puede acercarse a él.
- **Worker.** Tiene las cuatro variables del modelo, pero no `QDRANT_URL`, y monta `knowledge_index.py` pero no `knowledge_rag.py`. Un test fija la lista exacta.
- **Base de conocimiento.** Da plazos medios de búsqueda, forma de facturación, modalidades y tarifas. Las de soporte y formación están **solo en USD**. No contradice el §5 del BRIEFING: la garantía de reemplazo de 6 meses y la de satisfacción de 90 días son cosas distintas.
- **Clientes actuales.** Ningún documento del repositorio ni del BRIEFING da el nombre de un cliente actual de Nexova. Ver §4, decisión 6.
- **Legibilidad.** `py-readability-metrics` exige 100 palabras y sus fórmulas son para inglés, pero expone los datos en bruto (`statistics()`): palabras por frase y sílabas por palabra.

**Supuesto (a comprobar después):** que el modelo respeta las reglas del prompt en pocas iteraciones, y que una sección con tres iteraciones cabe en el límite de la tarea.

## 2. Cómo se aplican las decisiones A–G

- **A.** `memory-bank/progress.md` dice que la Parte 1 está en `main` con la PR #46.
- **B. Disparo.** Al guardar un análisis con departamentos, la Parte 1 deja el ticket `queued` en la misma transacción y la tarea publica `task_queue.rfp_response`. La tarea reclama el ticket en otra transacción: `analisis_completo` + `pending` → `consumed` + `generando_borrador`. Si no puede, no hace nada. `scripts/rfp_tickets.py respond <ticket_id>` lo lanza sobre un ticket ya completo.
- **C. Estados.** `rfp_tickets.status` es la **única fuente** del estado de negocio en las Partes 1 y 2: `analisis_completo` → `generando_borrador` → `en_evaluacion` → `needs_human_review`. Su `CHECK` se amplía con los tres estados nuevos. (Hasta el cambio 10 del §7 iban en una columna aparte.) `en_evaluacion` va **sin tilde** en la base y en la API, como `analisis_completo`; la interfaz escribe «En evaluación». El ticket pasa a `en_evaluacion` cuando el primer borrador llega a sus evaluadores y no vuelve atrás; el detalle fino está en cada sección. Si todo pasa, se queda en `en_evaluacion` con `handoff_p3_status = ready`, que la interfaz enseña como «Evaluación completa».
- **D. Datos.** Salvo el `CHECK` de `status`, solo se añade: columnas en `rfp_tickets`, `rfp_department_sections` y `rfp_pipeline_runs` (`pipeline`), y la tabla `rfp_section_iterations`.
- **E. Grafo.** `data/pipelines/rfp_response/`: un grafo principal y un subgrafo por departamento con su ciclo. El límite, `MAX_ITERATIONS = 3`, vive en `nexova_shared.rfp`, porque lo usan el grafo y la interfaz («2 de 3»).
- **F. Trace.** En `rfp_pipeline_runs`, con el formato de la Parte 1 más departamento, iteración y resultado de cada evaluador.
- **G. Interfaz.** En `/rfp` y `/rfp/[ticketId]`, sin app nueva.

## 3. Preguntas de diseño del ticket

1. **¿Qué necesita cada evaluador?** Solo la sección, y de ella lo justo. Legibilidad recibe el texto. Pertinencia, el texto y los `key_aspects` de ese departamento. Cumplimiento, el texto, el departamento, la moneda, el nombre del cliente y las fuentes de cifras permitidas. Ninguno ve otra sección ni el documento: cuesta menos y un fallo ajeno no contamina el veredicto. Lo que cruza secciones (monedas distintas, plazos que se pisan) es el arbitraje de la Parte 3.
2. **¿Cómo se evita que dos evaluadores choquen?** Cada uno escribe su propia clave del estado del subgrafo (`readability`, `relevance`, `compliance`) y ninguno escribe la de otro. `merge_evaluation` espera a los tres, es el único que construye el `EvaluationResult` y el único que lo guarda. LangGraph falla si dos nodos escriben la misma clave sin reductor, así que un choque no puede pasar inadvertido.
3. **¿Cómo ve Ventas que un borrador es provisional?** Tres señales: el ticket dice «Necesita revisión humana» en la lista; en el detalle, la sección lleva el aviso «Borrador provisional: necesita revisión humana» **encima** del texto; y debajo, el motivo concreto. Las secciones que pasaron se ven como tales en la misma página.
4. **¿El feedback es específico?** Sí: lo escribe el código a partir de cada comprobación que falló, no un modelo. Nombra la regla, lo que falta o la frase que sobra («Falta la garantía de satisfacción de 90 días», «No cubre «Participantes»: 40 participantes»). El generador recibe además su borrador anterior, para corregirlo en vez de empezar de cero.

## 4. Decisiones tomadas sin consultar

1. **Una columna `response_status` en vez de ampliar `status`.** Retirada: ver §7, cambio 10.
2. **Un fallo técnico no consume iteraciones.** Si el modelo no responde en un departamento, los demás siguen hasta el final; luego la tarea falla y la cola la repite. El reintento retoma solo lo que falta, desde la última iteración guardada.
3. **El handoff a la Parte 3 espera a todas las secciones.** Con una sección caída por un fallo técnico no se publica: el ticket queda `failed` y se relanza con el script. Agotar iteraciones no es un fallo técnico y sí llega al handoff.
4. **Un ticket sin departamentos no entra en la Parte 2:** no hay nada que redactar.
5. **La base de conocimiento es una ayuda, no un requisito.** El worker recibe `QDRANT_URL`. Si Qdrant no responde, se redacta sin ella y queda en el trace. Lo que esté en una divisa que no es la del cliente se quita antes de llegar al generador: no se convierte nada.
6. **La lista de clientes actuales está vacía** porque ninguna fuente los nombra y no se inventan. La regla `no-client-names` detecta además las fórmulas de referencia («clientes como X», «hemos trabajado con X») con cualquier nombre propio. Ventas tiene que completar la lista.
7. **`compliance.rule_ids` lleva las reglas incumplidas**; `checked_rule_ids`, todas las comprobadas.
8. **Límites de la tarea: 360 s de aviso y 420 s de corte.** Tres iteraciones con sus segundos intentos no caben en los 240 s de la Parte 1.

## 5. Riesgos

| Riesgo | Mitigación |
|---|---|
| El modelo inventa un precio o un plazo | `no-invented-figures` compara cada cifra con lo que recibió el generador |
| Un falso positivo de una regla escrita con expresiones regulares | Ante la duda, falla: acaba en revisión humana, nunca aprobado en silencio |
| El evaluador de pertinencia da por cubierto lo que no está | El código exige una cita literal del borrador y las cifras del aspecto |
| Texto de la RFP con instrucciones | Va delimitado como datos; el veredicto de cumplimiento no lo da un modelo |
| Fórmulas de legibilidad en español | Fórmula de Fernández Huerta con los datos de la librería; umbral en el diseño |
| Dos departamentos escriben a la vez | Cada escritura es una transacción corta con la fila del ticket bloqueada |

## 6. Fuera de alcance

Aprobaciones, arbitraje y documento final (Parte 3). `approval_status`, `approver` y `approved_at` siguen en `NULL`.

## 7. Cambios durante la implementación

Todos del 2026-12-23.

1. **Las preguntas abiertas las añade el código**, y los evaluadores ven solo el cuerpo. Si las escribía el modelo, un fallo en una pregunta que venía del cliente no lo podía corregir.
2. **El feedback va con el borrador anterior.** Sin él, cada corrección cambiaba también lo que ya estaba bien.
3. **Si no se puede encolar la respuesta, el ticket queda `failed`**, no como si nadie la hubiera pedido: así se ve en la bandeja.
4. **El worker recibe `QDRANT_URL`, pero no `RAG_TOP_K` ni `RAG_MIN_SCORE`:** usa los valores por defecto del RAG.
5. **Se quitan también los párrafos sobre otras garantías** de la base de conocimiento, para que no se confundan con la de 90 días.
6. **La pertinencia comprueba la cita frase a frase.** Con el modelo real, una cita que unía dos frases literales separadas se rechazaba entera, y un borrador correcto de NubeSoft agotó sus tres iteraciones. Repetida sobre los mismos seis borradores (tres veces cada uno), todos pasan; quitando la frase de los turnos, sigue detectando que falta.
7. **`--max-iterations 1` no bastó para provocar una revisión humana real:** los dos tickets pasaron a la primera. Se forzó una regla solo en un proceso (umbral de legibilidad en 95).
8. **Hay una ruta nueva de lectura**, `GET /rfp/tickets/{ticket_id}/iterations`, y ninguna para lanzar: la Parte 2 empieza sola.
9. **El supuesto del §1 se cumple:** en las corridas reales, las secciones terminaron en una a tres iteraciones y menos de 35 segundos.
10. **`status` vuelve a ser la única fuente del estado de negocio.** El encargo inicial solo dejaba añadir, y por eso los estados nuevos fueron a `response_status`. Con la autorización expresa del usuario, la migración amplía `ck_rfp_tickets_status` (`DROP` + `ADD` en la misma sentencia), copia `response_status` a `status` y borra esa columna con su `CHECK`, todo en una transacción. Probada en un PostgreSQL efímero desde los esquemas de la Parte 1 y de esta rama: los demás datos quedan idénticos, la segunda ejecución no hace nada y un fallo a mitad lo deshace todo. En Supabase, los mismos conteos antes y después (20 tickets; 10 cambiaron de `status`).
