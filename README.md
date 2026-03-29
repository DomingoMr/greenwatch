# Greenwatch MVP

MVP para detectar **claims ambientales potencialmente problemáticos** en páginas web de empresas, localizar documentación pública relacionada y generar un **riesgo preliminar** antes de introducir un análisis semántico con IA.

---

## 1. Objetivo del proyecto

El objetivo del proyecto es construir un pipeline que:

1. descubra empresas por **sector** y **localización**,
2. localice en sus webs **páginas y documentos relevantes**,
3. extraiga **claims ambientales** y posibles **señales de evidencia**,
4. calcule un **riesgo preliminar** por claim y por empresa,
5. y, en una fase posterior, use **OpenAI o Gemini** para una evaluación semántica más inteligente.

### Principio clave del producto

El sistema **no decide si una empresa es sostenible o no**.

El sistema detecta algo más defensible:

- claims ambientales visibles,
- ausencia o debilidad de respaldo público localizado,
- y una **prioridad de revisión**.

La formulación correcta del resultado es algo como:

> “Se han detectado claims ambientales con riesgo preliminar de no estar suficientemente respaldados por la evidencia pública localizada en los assets analizados”.

---

## 2. Estado actual del MVP

Actualmente están cerrados y funcionales estos pasos:

- **Paso 1**: descubrimiento de empresas
- **Paso 2**: descubrimiento de assets relevantes
- **Paso 3**: extracción de texto, claims y señales de evidencia
- **Paso 4**: scoring heurístico preliminar de riesgo

Pendiente:

- **Paso 5**: integración de IA (OpenAI o Gemini) para evaluación semántica
- pasos posteriores de reporting, outreach, revisión humana y automatización comercial segura

---

## 3. Stack actual

### Lenguaje
- Python 3.13

### Librerías principales
- `requests`
- `beautifulsoup4`
- `truststore`
- `pypdf`

### Servicio externo
- **Zyte API** como fallback HTTP cuando una petición directa falla o hay bloqueo

### Sistema operativo de desarrollo
- **macOS**

---

## 4. Preparación del entorno en Mac

### Crear entorno virtual

```bash
mkdir greenwatch
cd greenwatch

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

### Instalar dependencias

```bash
python -m pip install requests beautifulsoup4 truststore pypdf
```

### Configurar Zyte API

```bash
export ZYTE_API_KEY='TU_ZYTE_API_KEY'
```

### Nota importante sobre macOS y SSL

En este proyecto fue necesario usar `truststore` para que `requests` funcionara bien con certificados SSL en macOS.

En todos los scripts que usen `requests`, se recomienda incluir **antes de importar `requests`**:

```python
import truststore
truststore.inject_into_ssl()
```

---

## 5. Estructura actual del proyecto

```text
greenwatch/
│
├── discover_companies.py
├── discover_relevant_assets.py
├── analyze_assets.py
├── score_risk.py
│
├── input/
│   └── seeds.csv
│
└── output/
    ├── company_candidates.csv
    ├── relevant_assets.csv
    ├── relevant_assets.json
    ├── analyzed_assets.csv
    ├── analyzed_assets.json
    ├── claim_candidates.csv
    ├── claim_risk_scores.csv
    ├── company_risk_summary.csv
    └── company_risk_summary.json
```

---

## 6. Arquitectura general del pipeline

```text
Paso 1: sector + localización
    ↓
Descubrimiento de empresas candidatas
    ↓
Paso 2: crawling ligero por dominio
    ↓
Descubrimiento de páginas relevantes, contacto y PDFs
    ↓
Paso 3: lectura real de contenido
    ↓
Extracción de claims y señales de evidencia
    ↓
Paso 4: scoring heurístico
    ↓
Riesgo preliminar por claim y empresa
    ↓
Paso 5 (pendiente): IA semántica
```

---

# 7. Paso 1 — Descubrimiento de empresas

## Objetivo
Encontrar una lista inicial de empresas candidatas por **sector** y **localización**.

## Script
`discover_companies.py`

## Input
`input/seeds.csv`

Ejemplo:

```csv
sector,location
cosmética,Murcia
```

## Output
`output/company_candidates.csv`

## Qué hace
1. lee el CSV de semillas,
2. genera queries de búsqueda,
3. descarga la SERP,
4. extrae resultados orgánicos,
5. filtra anuncios, directorios y ruido,
6. deduplica dominios,
7. guarda una lista de empresas candidatas.

## Funciones esenciales

### `read_seeds(csv_path)`
Lee el CSV de entrada con `sector` y `location`.

**Input**
- ruta al CSV

**Output**
- lista de diccionarios con `{sector, location}`

---

### `build_queries(sector, location)`
Genera varias búsquedas para descubrir empresas del sector/localización.

**Input**
- `sector`
- `location`

**Output**
- lista de queries

Ejemplos de queries usadas:
- `cosmética Murcia`
- `cosmética empresas Murcia`
- `cosmética fabricantes Murcia`
- `site:.es cosmética Murcia`

---

### `fetch_direct(url)`
Hace una petición HTTP directa con `requests`.

**Input**
- URL

**Output**
- HTML
- status code

---

### `fetch_via_zyte_http(url)`
Hace petición HTTP vía Zyte API.

**Input**
- URL

**Output**
- cuerpo HTML
- status code

---

### `fetch_html_with_fallback(url)`
Estrategia de fetch:
1. petición directa
2. Zyte HTTP
3. opcionalmente browser rendering (desactivado en MVP)

**Input**
- URL

**Output**
- HTML
- status
- fuente (`direct`, `zyte_http`, `failed`)

---

### `parse_search_results(html)`
Parsea la SERP por bloques de resultado y filtra:
- anuncios,
- directorios,
- listicles,
- dominios bloqueados.

**Input**
- HTML de la SERP

**Output**
- lista de resultados candidatos

---

### `is_good_candidate_domain(domain)`
Bloquea dominios no deseados:
- redes sociales,
- directorios,
- prensa,
- agregadores.

**Input**
- dominio

**Output**
- `True/False`

---

### `is_low_quality_result(url, title)`
Descarta páginas de baja calidad:
- listicles,
- guías,
- categorías,
- búsquedas,
- directorios.

**Input**
- URL
- título del resultado

**Output**
- `True/False`

---

## Decisiones importantes del paso 1
- Se decidió usar **sector + localización**.
- Se descartó búsqueda global por internet por ser demasiado costosa y ruidosa.
- Se usa un enfoque incremental: una línea de `seeds.csv` por campaña si se desea.
- El objetivo del paso 1 **no es la perfección**, sino una lista razonable de dominios.

## Limitaciones actuales
- Dependencia de la SERP.
- Puede seguir colándose alguna página no corporativa.
- El filtrado depende de listas heurísticas.

---

# 8. Paso 2 — Descubrimiento de assets relevantes

## Objetivo
Entrar en cada dominio y localizar:
- homepage,
- páginas relevantes,
- PDFs,
- páginas de contacto.

## Script
`discover_relevant_assets.py`

## Input
`output/company_candidates.csv`

## Output
- `output/relevant_assets.csv`
- `output/relevant_assets.json`

## Qué hace
1. lee los dominios candidatos,
2. entra en la homepage,
3. extrae enlaces internos,
4. puntúa los enlaces con una heurística,
5. visita solo páginas prometedoras,
6. guarda assets relevantes.

## Tipos de asset
- `homepage`
- `relevant_page`
- `pdf`
- `contact_page`

## Funciones esenciales

### `read_company_candidates(csv_path)`
Lee los dominios generados en el paso 1.

**Input**
- CSV con dominios

**Output**
- lista de `DomainRow`

---

### `score_link(url, anchor_text)`
Puntúa enlaces según señales como:
- sostenibilidad,
- ESG,
- impacto,
- empresa/nosotros,
- contacto,
- PDF.

**Input**
- URL
- texto del enlace

**Output**
- `score`
- `suggested_type`

---

### `extract_internal_links(base_domain, source_url, html)`
Extrae enlaces internos de un dominio y les asigna score.

**Input**
- dominio base
- URL fuente
- HTML

**Output**
- lista de enlaces con metadata y score

---

### `process_domain(row)`
Procesa un dominio completo:
- homepage,
- páginas relevantes,
- PDFs enlazados.

**Input**
- `DomainRow`

**Output**
- lista de `Asset`

---

## Qué significa `relevance_score`
`relevance_score` es una **heurística de priorización**.

No mide greenwashing ni sostenibilidad real.

Solo responde:

> “¿Este enlace parece suficientemente prometedor como para analizarlo después?”

Se calcula usando:
- la URL,
- el anchor text,
- señales como `sostenibilidad`, `esg`, `impacto`, `contacto`, `.pdf`, etc.

## Decisiones importantes del paso 2
- La **homepage siempre se guarda**.
- El score se usa para priorizar páginas internas y PDFs.
- Se entendió explícitamente que un negocio con una sola landing page puede tener claims relevantes aunque la URL no lo sugiera.

## Limitaciones actuales
- El score es heurístico.
- No interpreta el contenido real todavía.
- Puede no descubrir todos los PDFs si la web los oculta mucho.

---

# 9. Paso 3 — Extracción de texto, claims y señales de evidencia

## Objetivo
Leer contenido real de:
- homepage,
- páginas relevantes,
- PDFs,

y extraer:
- claims ambientales,
- señales de evidencia.

## Script
`analyze_assets.py`

## Input
`output/relevant_assets.csv`

## Outputs
- `output/analyzed_assets.csv`
- `output/analyzed_assets.json`
- `output/claim_candidates.csv`

## Qué hace
1. selecciona assets para analizar,
2. analiza siempre la homepage,
3. analiza páginas relevantes,
4. analiza PDFs seleccionados,
5. extrae texto visible,
6. detecta claims ambientales,
7. detecta señales de evidencia.

## Funciones esenciales

### `select_assets_for_analysis(rows)`
Selecciona assets a analizar.

Regla importante:
- la homepage siempre entra,
- las páginas relevantes y PDFs se limitan por score.

**Input**
- lista de assets

**Output**
- lista de assets seleccionados

---

### `extract_visible_text_from_html(html)`
Extrae texto visible y elimina ruido:
- scripts
- estilos
- formularios
- header/nav/footer (tras refinado)

**Input**
- HTML

**Output**
- texto limpio

---

### `extract_text_from_pdf_bytes(content)`
Intenta extraer texto de PDFs con `pypdf`.

**Input**
- bytes del PDF

**Output**
- texto extraído
- `readable=True/False`

---

### `split_into_sentences(text)`
Divide el texto en frases.

**Input**
- texto completo

**Output**
- lista de frases

---

### `extract_claims(text)`
Busca frases con cues ambientales:
- sostenible
- ecológico
- eco-friendly
- medio ambiente
- neutral en carbono
- emisiones
- huella de carbono

**Input**
- texto

**Output**
- lista de claims candidatos

---

### `classify_claim(sentence)`
Clasifica el claim como:
- `generic_environmental_claim`
- `specific_environmental_claim`
- `climate_claim`
- `other_environmental_claim`

**Input**
- frase claim

**Output**
- tipo de claim

---

### `extract_evidence_signals(text)`
Versión refinada del detector de evidencia.

Ahora solo cuenta como evidencia frases con señales más fuertes o técnicas:
- ISO 14001
- EMAS
- certificación
- auditoría
- metodología
- alcance/scope 1/2/3
- CO2
- emisiones
- toneladas
- informe/memoria con contexto
- año + dato/métrica

Además filtra:
- copyright
- cookies
- privacidad
- footer
- navegación
- objetivos comerciales genéricos

**Input**
- texto

**Output**
- lista de frases con evidencia potencial

---

### `is_excluded_analysis_url(url, anchor_text)`
Excluye páginas irrelevantes del análisis:
- privacidad
- cookies
- legal
- terms
- carrito
- login
- FAQ
- devoluciones

**Input**
- URL
- anchor text

**Output**
- `True/False`

---

### `canonical_url_for_dedup(url)`
Evita duplicados tipo:
- `http://empresa.com/nosotros`
- `https://empresa.com/nosotros`

**Input**
- URL

**Output**
- clave canónica de deduplicación

---

## Resultado final del paso 3
Tras el refinado, el paso 3 quedó “limpio”:
- claims detectados correctamente,
- evidencia mucho más estricta,
- `evidence_signal_count` ya no se inflaba con texto basura.

## Decisiones importantes del paso 3
- La homepage se analiza siempre.
- Se descartó usar IA todavía.
- Se decidió hacer una capa heurística previa barata y trazable antes de usar OpenAI/Gemini.

## Limitaciones actuales
- `pypdf` no lee bien PDFs escaneados.
- Los claims se detectan por patrones, no por comprensión profunda.
- Las señales de evidencia son heurísticas, no razonamiento jurídico.

---

# 10. Paso 4 — Scoring heurístico preliminar de riesgo

## Objetivo
Calcular un riesgo preliminar:
- por claim,
- por empresa.

## Script
`score_risk.py`

## Inputs
- `output/analyzed_assets.csv`
- `output/claim_candidates.csv`

## Outputs
- `output/claim_risk_scores.csv`
- `output/company_risk_summary.csv`
- `output/company_risk_summary.json`

## Qué hace
1. cruza claims con la evidencia de su asset,
2. calcula un score de riesgo por claim,
3. agrega a nivel empresa,
4. asigna `LOW`, `MEDIUM` o `HIGH`.

## Funciones esenciales

### `get_base_score_for_claim_type(claim_type)`
Riesgo base por tipo de claim:
- `climate_claim` → más alto
- `generic_environmental_claim` → alto
- `specific_environmental_claim` → medio-alto
- `other_environmental_claim` → medio

**Input**
- tipo de claim

**Output**
- score base

---

### `score_single_claim(claim, asset_evidence_signal_count, domain_evidence_signal_count)`
Calcula el score de un claim considerando:
- tipo,
- si está en homepage,
- lenguaje fuerte/absoluto,
- si es genérico y poco específico,
- evidencia en el mismo asset,
- evidencia total del dominio.

**Input**
- claim
- señales de evidencia del mismo asset
- señales de evidencia del dominio

**Output**
- score
- razones

---

### `classify_risk_level(score)`
Convierte score a:
- `LOW`
- `MEDIUM`
- `HIGH`

---

### `compute_claim_risks(analyzed_assets, claims)`
Genera el CSV por claim.

---

### `compute_company_risks(analyzed_assets, claim_risks)`
Genera el resumen por empresa.

---

## Interpretación correcta del resultado
`HIGH` **no significa**:
- que la empresa sea culpable,
- que haya greenwashing probado,
- que sea sancionable.

Significa:

> “Hay claims ambientales visibles y no se ha localizado suficiente respaldo público en los assets analizados. Caso de prioridad alta para revisión”.

## Resultado actual obtenido
Ejemplo observado:

- `escobamagica.es` → `HIGH`
- `indicos.es` → `HIGH`

Esto fue coherente porque:
- había claims detectados,
- no había evidencia suficiente localizada,
- y los claims eran genéricos o fuertes.

## Limitaciones actuales
- Es un scoring heurístico.
- No entiende contexto semántico profundo.
- Puede ser deliberadamente conservador.

---

# 11. Estado final del MVP tras el paso 4

Actualmente el pipeline ya permite:

- descubrir empresas candidatas,
- descubrir páginas y PDFs relevantes,
- extraer claims ambientales,
- detectar ausencia de respaldo suficiente,
- priorizar empresas para revisión.

## Qué todavía no hace
- no usa IA semántica real,
- no emite juicio jurídico,
- no redacta informes explicativos de calidad final,
- no automatiza contacto comercial,
- no verifica normativamente un claim con razonamiento experto.

---

# 12. Qué papel tendrá la IA (OpenAI o Gemini)

La IA **no se ha integrado todavía** en los pasos 1 a 4.

Eso fue deliberado.

## Razón
Antes de mandar contenido a OpenAI o Gemini conviene:
- limpiar ruido,
- reducir activos irrelevantes,
- estructurar claims y evidencia,
- bajar coste.

## Integración prevista
La IA entrará en el **Paso 5** para:

- analizar semánticamente el claim,
- entender el contexto de la página,
- valorar si la evidencia parece suficiente o insuficiente,
- detectar contradicciones,
- redactar una explicación más útil y profesional.

## Recomendación de arquitectura
Usar una **arquitectura en dos capas**:

### Capa 1 — barata y estructurada
Lo que ya está construido:
- reglas
- scraping
- extracción
- scoring preliminar

### Capa 2 — IA
Solo sobre assets/claims ya priorizados.

---

# 13. Inputs y outputs resumidos por script

## `discover_companies.py`
### Input
- `input/seeds.csv`

### Output
- `output/company_candidates.csv`

---

## `discover_relevant_assets.py`
### Input
- `output/company_candidates.csv`

### Output
- `output/relevant_assets.csv`
- `output/relevant_assets.json`

---

## `analyze_assets.py`
### Input
- `output/relevant_assets.csv`

### Output
- `output/analyzed_assets.csv`
- `output/analyzed_assets.json`
- `output/claim_candidates.csv`

---

## `score_risk.py`
### Input
- `output/analyzed_assets.csv`
- `output/claim_candidates.csv`

### Output
- `output/claim_risk_scores.csv`
- `output/company_risk_summary.csv`
- `output/company_risk_summary.json`

---

# 14. Cómo ejecutar el pipeline completo

## Paso 1
```bash
python discover_companies.py
```

## Paso 2
```bash
python discover_relevant_assets.py
```

## Paso 3
```bash
python analyze_assets.py
```

## Paso 4
```bash
python score_risk.py
```

---

# 15. Decisiones de diseño importantes tomadas durante el desarrollo

## 1. Sector + localización
La búsqueda se acotó por sector y localización para mejorar precisión y reducir coste.

## 2. Zyte como fallback, no como base
Se usa Zyte cuando falla la petición directa, no para todo.

## 3. Homepage siempre analizada
Porque puede contener claims importantes aunque no haya páginas internas específicas.

## 4. No analizar páginas legales
Se excluyen:
- privacidad
- cookies
- legal
- términos
- FAQ
- carrito/login

## 5. IA se introduce después
Primero se construyó una capa barata y trazable.

---

# 16. Posibles mejoras tras acabar el MVP

## Mejora 1 — Paso 5 con IA
Integrar OpenAI o Gemini para:
- evaluación semántica del claim,
- revisión contextual,
- explicación del riesgo.

## Mejora 2 — OCR para PDFs escaneados
Ahora mismo los PDFs de imagen son un punto débil.

## Mejora 3 — Mejor deduplicación de URLs
Canonicalización más robusta.

## Mejora 4 — Mejor descubrimiento de empresas
- más queries por vertical
- más filtros anti-directorio
- fuentes adicionales

## Mejora 5 — Mejor descubrimiento de PDFs
- leer sitemap
- buscar robots/sitemaps secundarios
- inferir rutas comunes

## Mejora 6 — Base de datos
Pasar de CSV a SQLite/PostgreSQL.

## Mejora 7 — Trazabilidad más fuerte
Guardar:
- snapshots HTML
- capturas
- hashes de documentos
- fecha exacta de captura
- versión del modelo

## Mejora 8 — Revisión humana
Introducir cola de revisión manual antes de cualquier acción comercial.

## Mejora 9 — Clasificación sectorial
Añadir reglas específicas por vertical:
- moda
- cosmética
- turismo
- alimentación
- energía

## Mejora 10 — Detección de claims más sofisticada
No solo por palabras clave, sino por estructuras semánticas y comparación claim/evidencia.

---

# 17. Riesgos y limitaciones del sistema

## 1. No confundir ausencia de evidencia localizada con incumplimiento
“No hemos encontrado respaldo” no significa “la empresa miente”.

## 2. No acusar directamente
La herramienta debe hablar de:
- riesgo,
- falta de respaldo localizado,
- revisión necesaria.

## 3. Cold email automatizado con mucho cuidado
La automatización comercial por email tiene riesgos legales en España.

## 4. El score no es una decisión jurídica
Es una herramienta de priorización interna.

---

# 18. Cómo debería describirse comercialmente el producto

No como:
- detector automático de empresas fraudulentas
- detector automático de greenwashing probado

Sí como:
- plataforma de detección de **claims ambientales de riesgo**
- herramienta de **compliance intelligence**
- sistema de **pre-revisión de respaldo público de claims**

---

# 19. Próximo paso recomendado

## Paso 5 — IA semántica
Objetivo:
- revisar claim + evidencia + contexto,
- producir una evaluación más inteligente,
- y explicar por qué el claim parece fuerte, genérico o insuficientemente respaldado.

Este paso se recomienda implementar usando:
- OpenAI
- o Gemini

solo sobre claims y assets ya priorizados por el pipeline actual.

---

# 20. Resumen ejecutivo

A fecha actual, este proyecto ya dispone de un MVP funcional que:

- descubre empresas candidatas,
- localiza activos relevantes,
- analiza homepages, páginas internas y PDFs,
- detecta claims ambientales,
- detecta señales mínimas de evidencia,
- y asigna un riesgo preliminar por claim y empresa.

Todavía no hay IA integrada ni juicio jurídico final, pero ya existe una base robusta, barata y trazable sobre la que construir la siguiente fase.

---

## Fin del README
