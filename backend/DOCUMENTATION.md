# Documentación Técnica – Backend CV Analyzer

> **Última actualización:** Marzo 2026  
> **Versión:** 1.0.0  
> **Entorno:** Python 3.11 · Miniconda · FastAPI · LangGraph

---

## Tabla de Contenidos

1. [Visión General](#1-visión-general)
2. [Flujo de Datos](#2-flujo-de-datos)
3. [Estructura de Carpetas](#3-estructura-de-carpetas)
4. [Carpeta `agents/`](#4-carpeta-agents)
5. [Carpeta `core/`](#5-carpeta-core)
6. [Carpeta `api/`](#6-carpeta-api)
7. [Carpeta `services/`](#7-carpeta-services)
8. [Carpeta `prompts/`](#8-carpeta-prompts)
9. [Carpeta `schemas/`](#9-carpeta-schemas)
10. [Carpeta `config/`](#10-carpeta-config)
11. [Carpeta `db/`](#11-carpeta-db)
12. [Carpeta `utils/`](#12-carpeta-utils)
13. [Archivos Raíz](#13-archivos-raíz)
14. [Herramientas y Librerías](#14-herramientas-y-librerías)
15. [Variables de Entorno](#15-variables-de-entorno)
16. [Endpoints de la API](#16-endpoints-de-la-api)

---

## 1. Visión General

El backend es una **plataforma multi-agente** que analiza CVs en formato PDF y genera
un learning path de aprendizaje personalizado. El sistema coordina cuatro agentes de IA
especializados usando **LangGraph** como orquestador, expone los resultados a través de
una **API REST con FastAPI**, persiste datos en **Firebase Realtime Database** y usa
**FAISS** para búsqueda semántica de cursos.

```
Usuario sube PDF
       │
       ▼
  FastAPI (POST /upload-cv)
       │
       ▼
  LangGraph Pipeline
  ┌────────────────────────────────────────────┐
  │                                            │
  │  [Agent 1]        [Agent 2]                │
  │  PDF Parser  ──►  Skill Extractor (LLM)    │
  │                        │                  │
  │  [Agent 3]        [Agent 4]                │
  │  Course Matcher ◄──────┘                   │
  │  (FAISS)               │                  │
  │                   [Agent 4]               │
  │             Learning Path Gen (LLM)        │
  └────────────────────────────────────────────┘
       │
       ▼
  Firebase (guardar)
       │
       ▼
  GET /learning-path/{session_id}
```

---

## 2. Flujo de Datos

El objeto central que viaja por todo el sistema es el `AgentState` (TypedDict). Cada
agente lee lo que necesita y escribe su output en ese mismo objeto.

```
Estado inicial:
  { session_id, pdf_path, errors: [] }
         │
         ▼ Agent 1 (PDF Parser)
  + cv_text
         │
         ▼ Agent 2 (Skill Extractor)
  + current_skills, suggested_skills, seniority_level,
    candidate_name, years_total_experience, profile_summary
         │
         ▼ Agent 3 (Course Matcher)
  + matched_courses
         │
         ▼ Agent 4 (Learning Path Generator)
  + learning_path
         │
         ▼
  Respuesta final al cliente
```

Si cualquiera de los dos primeros agentes falla, un **edge condicional** en LangGraph
detiene el pipeline y retorna los errores acumulados.

---

## 3. Estructura de Carpetas

```
backend/
├── agents/          # Los 4 agentes del pipeline (nodos LangGraph)
├── api/             # FastAPI – entrypoint y rutas HTTP
│   └── routes/      # Handlers de cada grupo de endpoints
├── config/          # Configuración centralizada (settings.py)
├── core/            # Corazón del sistema: estado y grafo LangGraph
├── db/              # Scripts de base de datos (seed)
├── prompts/         # Plantillas de prompts para los LLMs
├── schemas/         # Modelos Pydantic (contratos de datos)
├── services/        # Servicios reutilizables (PDF, LLM, Firebase, FAISS)
├── utils/           # Utilidades transversales (logger)
├── uploads/         # PDFs subidos temporalmente (auto-generada)
├── .env             # Variables de entorno reales (NO subir a git)
├── .env.example     # Plantilla de variables de entorno
├── .gitignore       # Archivos excluidos de git
├── DOCUMENTATION.md # Este archivo
└── test_firebase.py # Script temporal para probar conexión Firebase
```

---

## 4. Carpeta `agents/`

Contiene los **cuatro agentes** del sistema. Cada agente es una función Python pura que:
- Recibe el `AgentState` completo como diccionario
- Realiza su trabajo específico
- Retorna un diccionario **parcial** con solo los campos que modifica

Esto permite que LangGraph combine los resultados de forma inmutable y trazable.

---

### `agents/pdf_parser_agent.py`

**Propósito:** Agente 1 — Convierte un archivo PDF a texto plano limpio.

**Función principal:** `pdf_parser_node(state)`

| Concepto | Detalle |
|----------|---------|
| **Input del estado** | `state["pdf_path"]` — ruta absoluta al archivo PDF |
| **Output al estado** | `state["cv_text"]` — texto extraído y limpiado |
| **Delegación** | Llama a `services/pdf_service.py` para la extracción real |
| **Manejo de errores** | Si no hay `pdf_path` o la extracción falla, agrega el error a `state["errors"]` y retorna `cv_text = ""` |
| **Efecto en pipeline** | Si hay error → el edge condicional en `graph.py` detiene el pipeline |

**Lógica:**
```
1. Verifica que pdf_path exista en el estado
2. Llama a extract_text_from_pdf(pdf_path)
3. Registra cantidad de caracteres extraídos
4. Retorna { cv_text, errors, current_step }
```

---

### `agents/skill_extraction_agent.py`

**Propósito:** Agente 2 — Usa un LLM para analizar el texto del CV y extraer habilidades estructuradas.

**Función principal:** `skill_extraction_node(state)`

| Concepto | Detalle |
|----------|---------|
| **Input del estado** | `state["cv_text"]` — texto plano del CV |
| **Output al estado** | `current_skills`, `suggested_skills`, `seniority_level`, `candidate_name`, `years_total_experience`, `profile_summary` |
| **LLM usado** | El configurado en `.env` (OpenAI GPT o AWS Bedrock Claude) |
| **Reintentos** | Hasta 3 intentos con backoff exponencial (via `tenacity`) |
| **Parsing** | La respuesta del LLM es JSON puro; se extrae con regex y se parsea |

**Funciones internas:**

- `_parse_llm_json(raw)` — Limpia markdown fences (` ```json `) y extrae el objeto JSON de la respuesta
- `_call_llm(cv_text)` — Construye los mensajes `SystemMessage` + `HumanMessage`, invoca el LLM y parsea el resultado. Decorado con `@retry`

**Lógica:**
```
1. Valida que cv_text no esté vacío
2. Construye prompt con SKILL_EXTRACTION_SYSTEM + SKILL_EXTRACTION_HUMAN
3. Invoca el LLM (con hasta 3 reintentos)
4. Parsea el JSON retornado por el LLM
5. Retorna los campos de skills al estado
```

---

### `agents/course_matching_agent.py`

**Propósito:** Agente 3 — Encuentra cursos relevantes usando búsqueda semántica en el índice vectorial FAISS.

**Función principal:** `course_matching_node(state)`

| Concepto | Detalle |
|----------|---------|
| **Input del estado** | `current_skills`, `suggested_skills`, `seniority_level` |
| **Output al estado** | `matched_courses` — lista de hasta 15 cursos relevantes |
| **Herramienta** | `VectorStoreService.multi_query_search()` (FAISS) |
| **Máx cursos** | 15 resultados finales deduplicados |
| **Queries por búsqueda** | Hasta 12 queries, 4 resultados cada una |

**Funciones internas:**

- `_build_queries(current_skills, suggested_skills, seniority_level)` — Construye hasta 12 consultas en lenguaje natural combinando skills de alta prioridad, skills actuales no dominadas, y nivel de seniority. Deduplica y retorna hasta 12.
- `_already_mastered_skill_names(current_skills)` — Retorna el set de nombres de skills que ya están en nivel `advanced` o `expert`, para filtrar cursos innecesarios.

**Estrategia de queries:**
```
1. Skills sugeridas de ALTA prioridad   → "course to learn {skill} from scratch"
                                         "{skill} {seniority} developer course"
2. Skills actuales no dominadas         → "intermediate to advanced {skill} course"
3. Skills sugeridas de MEDIA prioridad  → "learn {skill} course"
4. Query genérica                       → "software development {seniority} career path course"
```

---

### `agents/learning_path_agent.py`

**Propósito:** Agente 4 — Genera el roadmap de aprendizaje ordenado usando un LLM.

**Función principal:** `learning_path_node(state)`

| Concepto | Detalle |
|----------|---------|
| **Input del estado** | `matched_courses`, `current_skills`, `suggested_skills`, `seniority_level`, `profile_summary` |
| **Output al estado** | `learning_path` — diccionario completo con pasos, horas, semanas, resumen |
| **LLM usado** | El configurado en `.env` (OpenAI GPT o AWS Bedrock Claude) |
| **Reintentos** | Hasta 3 con backoff exponencial |
| **Persistencia** | Guarda el resultado en Firebase Realtime Database (no-crítico) |

**Funciones internas:**

- `_format_skills_list(skills)` — Formatea las skills actuales como lista para el prompt (máx 20)
- `_format_suggested_list(skills)` — Formatea solo las skills de alta prioridad para el prompt (máx 10)
- `_call_llm(prompt_kwargs)` — Invoca el LLM con el prompt de learning path
- `_build_learning_path_result(session_id, state, llm_output, courses_by_id)` — Combina el output del LLM con los datos reales de los cursos, calcula horas y semanas totales

**Resultado generado:**
```json
{
  "session_id": "uuid",
  "candidate_name": "...",
  "seniority_level": "mid",
  "total_duration_hours": 120.0,
  "total_estimated_weeks": 24.0,
  "executive_summary": "...",
  "steps": [
    {
      "step": 1,
      "phase": "Foundations",
      "course": { ...datos del curso... },
      "rationale": "por qué este curso aquí",
      "estimated_weeks": 4.0
    }
  ],
  "current_skills": [...],
  "suggested_skills": [...]
}
```

---

## 5. Carpeta `core/`

Contiene el **cerebro del sistema**: la definición del estado compartido y el grafo de orquestación.

---

### `core/state.py`

**Propósito:** Define `AgentState`, el objeto de datos compartido que fluye por todo el pipeline LangGraph.

**Clase:** `AgentState(TypedDict, total=False)`

Es un `TypedDict` con `total=False`, lo que significa que **ningún campo es obligatorio** al crearlo. Cada agente solo escribe los campos que le corresponden.

| Grupo | Campos | Quién los escribe |
|-------|--------|------------------|
| Session | `session_id`, `pdf_path` | API (input inicial) |
| PDF Parser | `cv_text` | Agent 1 |
| Skill Extractor | `candidate_name`, `seniority_level`, `years_total_experience`, `current_skills`, `suggested_skills`, `profile_summary` | Agent 2 |
| Course Matcher | `matched_courses` | Agent 3 |
| Learning Path | `learning_path` | Agent 4 |
| Control | `errors`, `current_step` | Todos los agentes |

---

### `core/graph.py`

**Propósito:** Define y compila el grafo de orquestación LangGraph que conecta los 4 agentes.

**Función:** `build_graph() → CompiledGraph`

**Singleton:** `cv_analysis_graph = build_graph()` — instancia única usada por la API.

**Estructura del grafo:**

```
ENTRADA
   │
   ▼
[pdf_parser] ──► _should_stop_on_error ──► "end" → END
                                      └──► "continue"
                                               │
                                               ▼
                                      [skill_extractor] ──► _should_stop_on_error ──► "end" → END
                                                                                  └──► "continue"
                                                                                           │
                                                                                           ▼
                                                                                   [course_matcher]
                                                                                           │
                                                                                           ▼
                                                                              [learning_path_generator]
                                                                                           │
                                                                                           ▼
                                                                                          END
```

**Función `_should_stop_on_error(state)`:** Edge condicional que revisa si el agente
actual (`pdf_parser` o `skill_extractor`) dejó errores. Si hay errores, retorna `"end"`
para abortar el pipeline. Si no hay errores, retorna `"continue"` para seguir al
siguiente nodo.

**¿Por qué solo los primeros 2 agentes tienen borde condicional?**  
Los agentes 3 y 4 pueden funcionar con datos parciales. Si no hay cursos, el Agent 4
simplemente retorna un learning path vacío. Pero si no hay texto del CV o no hay
habilidades, no tiene sentido continuar.

---

## 6. Carpeta `api/`

Contiene la aplicación **FastAPI** — el punto de entrada HTTP del sistema.

---

### `api/main.py`

**Propósito:** Crea y configura la aplicación FastAPI principal.

**Instancia:** `app = FastAPI(...)`

**Configuraciones aplicadas:**

| Configuración | Valor |
|--------------|-------|
| **CORS** | Permite `localhost:5173` (Vite) y `localhost:3000` (CRA) |
| **Docs** | Swagger UI en `/docs`, ReDoc en `/redoc` |
| **Lifespan** | Logs de startup/shutdown con info del provider LLM |
| **Prefijo de rutas** | `/api/v1` para todos los endpoints |

**Grupos de rutas registrados:**
- `cv_router` — Tag: `CV Upload`
- `lp_router` — Tag: `Learning Path`

**Endpoint propio:**
- `GET /health` → `{ "status": "ok", "version": "1.0.0" }`

---

### `api/routes/cv.py`

**Propósito:** Maneja la recepción del CV y el inicio del pipeline de análisis.

**Almacenamiento de estado:** `_job_status: dict[str, dict]` — diccionario en memoria que guarda el estado de cada job por `session_id`. (**Nota:** En producción se reemplazaría por Redis.)

**Endpoints:**

#### `POST /api/v1/upload-cv`
- **Recibe:** Archivo PDF via `multipart/form-data` (campo `file`)
- **Validaciones:**
  - Extensión `.pdf` obligatoria (HTTP 415 si no)
  - Tamaño máximo configurable vía `MAX_FILE_SIZE_MB` (HTTP 413 si supera)
- **Proceso:**
  1. Lee el contenido del archivo
  2. Genera un `session_id` (UUID v4)
  3. Guarda el PDF en `uploads/{session_id}.pdf` de forma asíncrona (`aiofiles`)
  4. Lanza el pipeline LangGraph como **background task** (no bloquea la respuesta)
  5. Retorna inmediatamente con HTTP 202
- **Retorna:** `CVUploadResponse` con `session_id`, `filename`, `status: "processing"`

#### `GET /api/v1/job-status/{session_id}`
- Consulta el estado del job en `_job_status`
- **Posibles estados:** `"processing"` · `"completed"` · `"failed"`
- HTTP 404 si el `session_id` no existe

**Función interna `_run_pipeline(session_id, pdf_path)`:**
Task asíncrona que invoca `cv_analysis_graph.ainvoke(initial_state)` y actualiza
`_job_status[session_id]` con el resultado o el error.

---

### `api/routes/learning_path.py`

**Propósito:** Sirve el learning path generado y permite re-indexar cursos.

**Endpoints:**

#### `GET /api/v1/learning-path/{session_id}`
- **Busca en orden:**
  1. Cache en memoria `_job_status` (importado de `cv.py`)
  2. Si no está o el servidor fue reiniciado → consulta Firebase Realtime Database
- **Respuestas:**
  - `202` — Aún procesando
  - `200` — Retorna el learning path completo
  - `500` — Pipeline falló (incluye lista de errores)
  - `404` — Sesión no encontrada en ningún almacén

#### `POST /api/v1/index-courses`
- Lanza como background task la re-indexación de todos los cursos de Firebase → FAISS
- **Cuándo usarlo:** Cuando se agregan cursos nuevos a Firebase y se quiere actualizar el índice vectorial sin reiniciar el servidor
- Retorna HTTP 202 inmediatamente

---

## 7. Carpeta `services/`

Servicios reutilizables e independientes que los agentes y rutas consumen. Ningún
servicio conoce a los agentes — son capas de infraestructura puras.

---

### `services/pdf_service.py`

**Propósito:** Extrae texto limpio de un archivo PDF usando múltiples parsers en cascada.

**Función pública:** `extract_text_from_pdf(pdf_path: str) → str`

**Estrategia de fallback (orden de prioridad):**

| # | Parser | Librería | Cuándo se usa |
|---|--------|----------|--------------|
| 1 | `_extract_with_pdfplumber` | `pdfplumber` | Primera opción — rápido, alta fidelidad para PDFs con texto |
| 2 | `_extract_with_pymupdf` | `PyMuPDF (fitz)` | Si pdfplumber falla o retorna texto vacío |
| 3 | `_extract_with_unstructured` | `unstructured` | Último recurso — maneja PDFs escaneados / con OCR |

**Post-procesamiento `_clean_text(text)`:**
- Colapsa 3+ saltos de línea consecutivos → doble salto (párrafo)
- Elimina caracteres no imprimibles
- Colapsa espacios múltiples

**Criterio de éxito:** El texto extraído debe tener más de 50 caracteres para considerarse válido.

**Errores lanzados:**
- `ValueError` si el archivo no existe
- `ValueError` si no es `.pdf`
- `ValueError` si todos los parsers fallan o el resultado es insuficiente

---

### `services/llm_service.py`

**Propósito:** Factory que retorna el modelo de lenguaje (LLM) y el modelo de embeddings configurados.

**Patrón:** Singleton con `@lru_cache(maxsize=1)` — el LLM y embeddings se instancian una sola vez y se reutilizan en todo el proceso.

**Función `get_llm() → BaseChatModel`:**
- Lee `LLM_PROVIDER` del `.env`
- Si es `"openai"` → instancia `ChatOpenAI` (langchain-openai)
- Si es `"bedrock"` → instancia `ChatBedrock` (langchain-aws) via cliente boto3
- Temperatura: `0.2` (respuestas consistentes, poco creativas) en ambos casos

**Función `get_embeddings() → OpenAIEmbeddings`:**
- Siempre usa OpenAI Embeddings (`text-embedding-3-small` por defecto)
- Incluso cuando el LLM es Bedrock, los embeddings siguen siendo OpenAI para consistencia
- Dimensión: 1536 vectores

**Parámetros de los LLMs:**

| Parámetro | OpenAI | Bedrock |
|-----------|--------|---------|
| `temperature` | 0.2 | 0.2 |
| `max_retries` | 3 | N/A |
| `max_tokens` | N/A | 4096 |

---

### `services/firebase_service.py`

**Propósito:** Capa de acceso a Firebase Realtime Database usando la **API REST HTTP** directamente (sin SDK Admin).

**Tecnología:** `httpx` para peticiones HTTP síncronas. No requiere Service Account ni `firebase-admin`.

**Función `test_connection() → bool`:**
- Hace `GET /.json?shallow=true` para verificar conectividad
- Reporta errores específicos por código HTTP:
  - `401` → reglas de DB no permiten lectura
  - `403` → acceso denegado
  - `ConnectError` → URL incorrecta o sin internet

**Funciones HTTP internas:**

| Función | Método | Uso |
|---------|--------|-----|
| `_get(path)` | `GET /{path}.json` | Leer un nodo de la DB |
| `_put(path, data)` | `PUT /{path}.json` | Escribir/reemplazar un nodo |
| `_patch(path, data)` | `PATCH /{path}.json` | Actualizar campos sin borrar el resto |

**Funciones públicas:**

| Función | Descripción |
|---------|-------------|
| `get_all_courses()` | Lee `/courses` y retorna lista de dicts. Agrega `"id"` a cada curso |
| `get_course_by_id(id)` | Lee `/courses/{id}` |
| `upsert_course(id, data)` | Escribe en `/courses/{id}`. Retorna `bool` (no lanza excepción) |
| `save_learning_path(session_id, data)` | Escribe en `/learning_paths/{session_id}` |
| `get_learning_path(session_id)` | Lee `/learning_paths/{session_id}` |

**Requisito Firebase:** Las reglas de la DB deben permitir lectura/escritura:
```json
{ "rules": { ".read": true, ".write": true } }
```

---

### `services/vector_store_service.py`

**Propósito:** Abstracción sobre la base de datos vectorial (FAISS o Chroma) para indexar y buscar cursos por similitud semántica.

**Clase:** `VectorStoreService` (Singleton: `vector_store_service`)

**Cómo funciona la búsqueda semántica:**
1. Cada curso se convierte en un `Document` con su título, descripción, nivel, categoría y skills como texto
2. Se genera un embedding (vector numérico de 1536 dimensiones) para cada documento via OpenAI
3. Los vectores se indexan en FAISS (o Chroma)
4. Al buscar, la query se convierte también en vector y se compara por distancia coseno

**Método `build_index(courses)`:**
- Convierte los cursos a `Document` con `courses_to_documents()`
- Construye el índice FAISS o Chroma
- Persiste en disco (`db/faiss_index/` o `db/chroma/`)
- Actualiza `self._store`

**Método `similarity_search(query, k=5)`:**
- Carga el índice si no está en memoria
- Ejecuta `similarity_search_with_relevance_scores(query, k)`
- Retorna lista de dicts con metadata del curso + `relevance_score` (0–1)

**Método `multi_query_search(queries, k_per_query=3)`:**
- Ejecuta múltiples queries contra el índice
- **Deduplica** resultados por `id` de curso
- **Ordena** por `relevance_score` descendente
- Ideal para el Agent 3 que genera 12 queries diversas

**Función `courses_to_documents(courses)`:**
Convierte cada curso dict en un `Document` de LangChain:
```
Contenido (para embedding):
  Title: {title}
  Description: {description}
  Level: {level}
  Category: {category}
  Skills: {skills_covered joined}

Metadata (para filtros y respuesta):
  id, title, provider, level, category,
  duration_hours, url, rating, skills_covered
```

**Soporte de backends:**

| Backend | Config | Archivo índice |
|---------|--------|---------------|
| FAISS | `VECTOR_STORE_TYPE=faiss` | `db/faiss_index/` |
| Chroma | `VECTOR_STORE_TYPE=chroma` | `db/chroma/` |

---

## 8. Carpeta `prompts/`

Contiene las **plantillas de prompts** que se inyectan a los LLMs. Separar los prompts
del código de los agentes permite modificarlos sin tocar la lógica.

---

### `prompts/skill_extraction.py`

**Propósito:** Prompt para el Agente 2 (Skill Extractor).

**Constantes:**

**`SKILL_EXTRACTION_SYSTEM`** — System prompt que instruye al LLM a actuar como
"reclutador técnico senior con 15+ años de experiencia". Define:
- Qué analizar: lenguajes, frameworks, tools, cloud, metodologías
- Cómo estimar el nivel de cada skill (basándose en contexto del CV)
- Los 5 niveles de seniority posibles: `junior`, `mid`, `senior`, `lead`, `principal`
- Los 4 niveles de skill: `beginner`, `intermediate`, `advanced`, `expert`
- Las 11 categorías de skill posibles
- Las 3 prioridades para skills sugeridas: `high`, `medium`, `low`
- Restricción: retornar **solo JSON válido**

**`SKILL_EXTRACTION_HUMAN`** — Human prompt con el esquema JSON esperado y el texto
del CV interpolado con `{cv_text}`. Usa `{{}}` para escapar llaves literales en el
esquema JSON.

---

### `prompts/learning_path.py`

**Propósito:** Prompt para el Agente 4 (Learning Path Generator).

**Constantes:**

**`LEARNING_PATH_SYSTEM`** — System prompt que instruye al LLM a actuar como
"arquitecto de L&D". Reglas que aplica:
- Ordenar de fundacional → avanzado
- Agrupar en 4 fases: `Foundations`, `Core Skills`, `Specialisation`, `Advanced`
- Excluir cursos que el candidato ya domina (nivel `advanced`/`expert`)
- Priorizar gaps de alta prioridad
- Máximo 10 pasos
- Estimar semanas asumiendo 5 horas/semana de estudio

**`LEARNING_PATH_HUMAN`** — Human prompt con 7 variables interpoladas:
`candidate_name`, `seniority_level`, `years_experience`, `profile_summary`,
`current_skills_list`, `suggested_skills_list`, `courses_json`

---

## 9. Carpeta `schemas/`

Modelos **Pydantic v2** que definen los contratos de datos entre capas. Sirven para
validación, serialización y documentación automática en Swagger.

---

### `schemas/cv.py`

**Clase `CVUploadResponse`**
Respuesta del endpoint `POST /upload-cv`.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `session_id` | `str` | UUID único de la sesión de análisis |
| `filename` | `str` | Nombre original del archivo subido |
| `status` | `str` | Estado inicial: `"processing"` |
| `message` | `str` | Mensaje informativo para el cliente |

---

### `schemas/skills.py`

**Clase `Skill`**
Representa una habilidad detectada en el CV.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `name` | `str` | Nombre de la habilidad |
| `category` | `str` | Categoría (Programming Language, Framework, etc.) |
| `level` | `str` | `beginner` · `intermediate` · `advanced` · `expert` |
| `years_experience` | `float?` | Años de experiencia (si se puede inferir) |

**Clase `SuggestedSkill`**
Habilidad recomendada para desarrollar.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `name` | `str` | Nombre de la habilidad |
| `reason` | `str` | Por qué es recomendada para este perfil |
| `priority` | `str` | `high` · `medium` · `low` |

**Clase `SkillExtractionResult`**
Resultado completo del Agente 2.

| Campo | Descripción |
|-------|-------------|
| `candidate_name` | Nombre del candidato (puede ser null) |
| `seniority_level` | Nivel general estimado |
| `years_total_experience` | Años totales de experiencia |
| `current_skills` | Lista de `Skill` |
| `suggested_skills` | Lista de `SuggestedSkill` |
| `summary` | Párrafo resumen del perfil profesional |

---

### `schemas/course.py`

**Clase `Course`**
Representa un curso del catálogo.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `id` | `str` | Identificador único (ej: `"py-001"`) |
| `title` | `str` | Título del curso |
| `provider` | `str` | Plataforma (Udemy, Coursera, Platzi…) |
| `url` | `str?` | URL directa al curso |
| `description` | `str` | Descripción completa |
| `skills_covered` | `List[str]` | Habilidades que enseña el curso |
| `level` | `str` | `beginner` · `intermediate` · `advanced` |
| `duration_hours` | `float?` | Duración estimada en horas |
| `category` | `str` | Categoría del curso |
| `language` | `str` | Idioma (default `"es"`) |
| `rating` | `float?` | Calificación (0–5) |
| `relevance_score` | `float?` | Score de similitud semántica (0–1), calculado en runtime |

---

### `schemas/learning_path.py`

**Clase `LearningPathStep`**
Un paso individual del roadmap.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `step` | `int` | Número de orden (1, 2, 3…) |
| `phase` | `str` | Fase de aprendizaje (`Foundations`, `Core Skills`, etc.) |
| `course` | `Course` | Objeto completo del curso |
| `rationale` | `str` | Explicación de por qué este curso en este punto |
| `estimated_weeks` | `float?` | Semanas estimadas para completar el curso |

**Clase `LearningPathResult`**
El resultado completo del pipeline.

| Campo | Descripción |
|-------|-------------|
| `session_id` | ID de la sesión |
| `candidate_name` | Nombre del candidato |
| `seniority_level` | Nivel detectado |
| `total_duration_hours` | Suma de horas de todos los cursos |
| `total_estimated_weeks` | Suma de semanas estimadas |
| `steps` | Lista ordenada de `LearningPathStep` |
| `executive_summary` | Párrafo motivacional generado por el LLM |
| `current_skills` | Skills actuales (para mostrar en frontend) |
| `suggested_skills` | Skills recomendadas (para mostrar en frontend) |

---

## 10. Carpeta `config/`

---

### `config/settings.py`

**Propósito:** Configuración centralizada y tipada usando **pydantic-settings**. Lee variables del archivo `.env` automáticamente.

**Clase `Settings(BaseSettings)`**

| Grupo | Variables | Descripción |
|-------|-----------|-------------|
| **LLM** | `llm_provider`, `openai_api_key`, `openai_model` | Configuración del modelo de lenguaje OpenAI |
| **AWS Bedrock** | `aws_access_key_id`, `aws_secret_access_key`, `aws_region`, `bedrock_model_id` | Credenciales y modelo de AWS Bedrock |
| **Embeddings** | `embedding_model`, `embedding_dimension` | Modelo de embeddings para vectorización |
| **Firebase** | `firebase_credentials_path`, `firebase_database_url` | Conexión a Firebase |
| **Vector Store** | `vector_store_type`, `faiss_index_path`, `chroma_persist_dir` | Configuración del índice vectorial |
| **API** | `api_host`, `api_port`, `debug`, `secret_key` | Configuración del servidor |
| **Upload** | `upload_dir`, `max_file_size_mb` | Directorio y límite de archivos subidos |
| **Logging** | `log_level` | Nivel de logs (`DEBUG`, `INFO`, `WARNING`, etc.) |

**Patrón Singleton:** `settings = get_settings()` — instancia única cacheada con `@lru_cache`.

**Validador `ensure_upload_dir`:** Crea automáticamente el directorio de uploads si no existe.

**Propiedad `max_file_size_bytes`:** Convierte `MAX_FILE_SIZE_MB` a bytes para comparación directa.

---

### `config/firebase_credentials.json`

**Propósito:** Configuración de la aplicación web de Firebase.

> **Importante:** Este archivo contiene la config **pública** del Web SDK (no el Service Account). La librería `httpx` usa solo el `databaseURL` del `.env`; este archivo es referencia de configuración y puede usarse si se integra el SDK web en el futuro.

**Campos:**
- `apiKey` — Clave pública de la API de Firebase
- `projectId` — ID del proyecto (`mentor-ai-aa58f`)
- `databaseURL` — URL de la Realtime Database
- `authDomain`, `storageBucket`, `messagingSenderId`, `appId`, `measurementId`

---

## 11. Carpeta `db/`

---

### `db/seed_courses.py`

**Propósito:** Script de inicialización que carga el catálogo de cursos en Firebase y construye el índice vectorial FAISS.

**Uso:**
```bash
cd backend
python db/seed_courses.py
```

**Proceso en orden:**

```
1. Carga .env desde backend/.env (ruta explícita)
2. Verifica conexión a Firebase (test_connection())
   ├── Si falla → muestra instrucciones y continúa al paso 3
   └── Si OK    → sube cada curso con upsert_course()
3. Construye el índice FAISS con build_index(COURSE_CATALOG)
   ├── Si falla → muestra error y sale con código 1
   └── Si OK    → mensaje de éxito
```

**Catálogo incluido (20 cursos):**

| Categoría | IDs | Cantidad |
|-----------|-----|----------|
| Python | `py-001`, `py-002` | 2 |
| Machine Learning | `ml-001`, `ml-002`, `ml-003` | 3 |
| Cloud / AWS | `aws-001`, `aws-002`, `aws-003` | 3 |
| Data Engineering | `de-001`, `de-002` | 2 |
| Backend / APIs | `be-001`, `be-002` | 2 |
| LangChain / AI Agents | `ai-001`, `ai-002`, `ai-003` | 3 |
| Frontend | `fe-001` | 1 |
| Bases de Datos | `db-001`, `db-002` | 2 |
| DevOps | `do-001` | 1 |
| Arquitectura | `arch-001` | 1 |

**Estructura de cada curso en `COURSE_CATALOG`:**
```python
{
    "id": "py-001",
    "title": "...",
    "provider": "Udemy",
    "url": "https://...",
    "description": "...",
    "skills_covered": ["Python", "OOP", ...],
    "level": "beginner",          # beginner | intermediate | advanced
    "duration_hours": 22.0,
    "category": "Programming Language",
    "language": "es",
    "rating": 4.7,
}
```

---

## 12. Carpeta `utils/`

---

### `utils/logger.py`

**Propósito:** Configura y exporta el logger global usando **loguru**.

**Función `configure_logger()`:**
Se ejecuta automáticamente al importar el módulo. Configura dos handlers:

| Handler | Destino | Nivel | Rotación |
|---------|---------|-------|----------|
| Consola | `stdout` | Según `LOG_LEVEL` en `.env` | N/A |
| Archivo | `logs/app.log` | `DEBUG` (siempre) | 10 MB, 7 días, comprimido |

**Formato de consola:**
```
2026-03-20 00:03:05 | INFO     | services.firebase_service:test_connection:43 – mensaje
```

**Uso en cualquier archivo:**
```python
from utils.logger import logger
logger.info(f"Mensaje con f-string: {variable}")
logger.error(f"Error: {exc}")
```

> **Importante:** Usar siempre **f-strings** para interpolar variables. Loguru usa `{}`
> style, **no** `%s` como el logging estándar de Python.

---

## 13. Archivos Raíz

### `.env`
Variables de entorno reales del proyecto. **Nunca subir a git.**

### `.env.example`
Plantilla con todas las variables disponibles y sus valores por defecto. Se usa como documentación de qué configurar.

### `.gitignore`
Excluye de git: `.env`, `__pycache__`, `uploads/`, `db/faiss_index/`, `db/chroma/`, `config/firebase_credentials.json`, `logs/`.

### `test_firebase.py`
Script temporal de diagnóstico para probar la conexión Firebase. Muestra la URL usada, hace un GET a `/.json?shallow=true` y reporta el resultado con instrucciones de solución si falla.

---

## 14. Herramientas y Librerías

### Orquestación

| Librería | Versión | Rol |
|----------|---------|-----|
| `langgraph` | 0.1.19 | Motor de orquestación multi-agente. Define el grafo de nodos (agentes) y edges (transiciones) |
| `langchain-core` | 0.2.25 | Interfaces base: `BaseChatModel`, `Document`, `HumanMessage`, `SystemMessage` |
| `langchain-community` | 0.2.10 | Implementaciones: `FAISS`, `Chroma` vectorstores |

### LLMs

| Librería | Versión | Rol |
|----------|---------|-----|
| `langchain-openai` | 0.1.17 | Wrapper para GPT-4o / GPT-4o-mini vía API de OpenAI |
| `langchain-aws` | 0.1.9 | Wrapper para Claude (Anthropic) vía AWS Bedrock |
| `openai` | 1.35.3 | SDK base de OpenAI (usado internamente por langchain-openai) |
| `boto3` | 1.34.131 | SDK de AWS (autenticación y cliente Bedrock) |
| `tiktoken` | 0.7.0 | Tokenizador de OpenAI (conteo de tokens) |

### Parsing de PDF

| Librería | Versión | Rol |
|----------|---------|-----|
| `pdfplumber` | 0.11.0 | Parser principal. Alta fidelidad para PDFs con texto |
| `pymupdf` | 1.24.5 | Parser secundario (fallback). Alias `fitz` en el código |
| `unstructured[pdf]` | 0.14.6 | Parser de último recurso. Maneja PDFs escaneados con OCR |

### Búsqueda Vectorial

| Librería | Versión | Rol |
|----------|---------|-----|
| `faiss-cpu` | 1.8.0 | Índice vectorial de Facebook (FAISS). Búsqueda por similitud coseno en memoria |
| `chromadb` | 0.5.3 | Base de datos vectorial alternativa con persistencia |

### API y HTTP

| Librería | Versión | Rol |
|----------|---------|-----|
| `fastapi` | 0.111.0 | Framework web asíncrono. Genera documentación Swagger automáticamente |
| `uvicorn[standard]` | 0.30.1 | Servidor ASGI para ejecutar FastAPI |
| `python-multipart` | 0.0.9 | Soporte para `multipart/form-data` (upload de archivos) |
| `httpx` | 0.27.0 | Cliente HTTP asíncrono/síncrono. Usado para llamadas a Firebase REST API |
| `aiofiles` | 23.2.1 | Escritura asíncrona de archivos (guardar PDFs sin bloquear el servidor) |

### Base de Datos

| Librería | Versión | Rol |
|----------|---------|-----|
| `httpx` | 0.27.0 | Cliente HTTP para Firebase REST API (reemplaza firebase-admin) |

### Validación y Configuración

| Librería | Versión | Rol |
|----------|---------|-----|
| `pydantic` | 2.7.4 | Validación de datos, serialización y modelos tipados |
| `pydantic-settings` | 2.3.4 | Carga variables de entorno en objetos `Settings` tipados |
| `python-dotenv` | 1.0.1 | Lee el archivo `.env` y lo carga en variables de entorno |

### Utilidades

| Librería | Versión | Rol |
|----------|---------|-----|
| `loguru` | 0.7.2 | Logger con formato enriquecido, rotación automática y colores |
| `tenacity` | 8.4.2 | Decorador `@retry` con backoff exponencial para llamadas LLM |
| `numpy` | 1.26.4 | Operaciones numéricas (requerido por FAISS y embeddings) |
| `pandas` | 2.2.2 | Manipulación de datos tabular (disponible para extensiones futuras) |

---

## 15. Variables de Entorno

Todas se definen en `backend/.env`. Ver `backend/.env.example` para la plantilla completa.

| Variable | Obligatoria | Descripción |
|----------|------------|-------------|
| `LLM_PROVIDER` | Sí | `openai` o `bedrock` |
| `OPENAI_API_KEY` | Si `openai` | Clave API de OpenAI |
| `OPENAI_MODEL` | No | Default: `gpt-4o-mini` |
| `AWS_ACCESS_KEY_ID` | Si `bedrock` | Credencial AWS |
| `AWS_SECRET_ACCESS_KEY` | Si `bedrock` | Credencial AWS |
| `AWS_REGION` | Si `bedrock` | Default: `us-east-1` |
| `BEDROCK_MODEL_ID` | Si `bedrock` | ID del modelo en Bedrock |
| `FIREBASE_DATABASE_URL` | Sí | URL de la Realtime Database |
| `VECTOR_STORE_TYPE` | No | `faiss` (default) o `chroma` |
| `FAISS_INDEX_PATH` | No | Default: `./db/faiss_index` |
| `UPLOAD_DIR` | No | Default: `./uploads` |
| `MAX_FILE_SIZE_MB` | No | Default: `10` |
| `LOG_LEVEL` | No | Default: `INFO` |

---

## 16. Endpoints de la API

| Método | Ruta | Descripción | Respuesta |
|--------|------|-------------|-----------|
| `GET` | `/health` | Health check del servidor | `200 { status, version }` |
| `POST` | `/api/v1/upload-cv` | Sube PDF e inicia análisis | `202 { session_id, filename, status }` |
| `GET` | `/api/v1/job-status/{id}` | Consulta estado del job | `200 { status, learning_path? }` |
| `GET` | `/api/v1/learning-path/{id}` | Obtiene el learning path | `200` learning path · `202` procesando · `404` no encontrado |
| `POST` | `/api/v1/index-courses` | Re-indexa cursos Firebase→FAISS | `202 { message }` |
| `GET` | `/docs` | Documentación interactiva (Swagger UI) | HTML |
| `GET` | `/redoc` | Documentación alternativa (ReDoc) | HTML |
