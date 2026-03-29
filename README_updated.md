# Greenwatch MVP

MVP para detectar **claims ambientales potencialmente problemáticos** en páginas web de empresas, localizar documentación pública relacionada, generar un **riesgo preliminar** y producir un **reporte final entendible** para revisión manual.

---

## 1. Objetivo del proyecto

El objetivo del proyecto es construir un pipeline que:

1. descubra empresas por **sector** y **localización**,
2. localice en sus webs **páginas y documentos relevantes**,
3. extraiga **claims ambientales** y posibles **señales de evidencia**,
4. calcule un **riesgo preliminar** por claim y por empresa,
5. reevalúe semánticamente los claims priorizados con IA,
6. y genere un **reporte final resumido** para revisión humana.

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
- **Paso 5**: evaluación semántica de claims priorizados con OpenAI o Gemini
- **Capa final**: generación de `final_report.csv` como salida resumen entendible

No se ha activado automatización de contacto comercial. La revisión y eventual contacto con empresas se realiza **manualmente**.

---

## 3. Stack actual

### Lenguaje
- Python 3.13

### Librerías principales
- `requests`
- `beautifulsoup4`
- `truststore`
- `pypdf`
- `python-dotenv`

### Servicio externo
- **Zyte API** como fallback HTTP cuando una petición directa falla o hay bloqueo

### IA
- **OpenAI** o **Gemini** para la reevaluación semántica del Paso 5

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
python -m pip install requests beautifulsoup4 truststore pypdf python-dotenv
```

### Configurar variables de entorno con `.env`

Crear un archivo `.env` en la raíz del proyecto:

```env
ZYTE_API_KEY=TU_ZYTE_API_KEY
LLM_PROVIDER=openai
OPENAI_API_KEY=TU_OPENAI_API_KEY
OPENAI_MODEL=gpt-4o-mini
```

Si se quiere dejar Gemini preparado:

```env
ZYTE_API_KEY=TU_ZYTE_API_KEY
LLM_PROVIDER=gemini
GEMINI_API_KEY=TU_GEMINI_API_KEY
GEMINI_MODEL=gemini-3-flash-preview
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
├── semantic_evaluate_claims.py
├── build_final_report.py
├── run_greenwatch.sh
├── run_greenwatch_with_report.sh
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
    ├── company_risk_summary.json
    ├── semantic_claim_reviews.csv
    ├── semantic_claim_reviews.json
    ├── semantic_company_summary.csv
    ├── semantic_company_summary.json
    ├── semantic_step5_cache.json
    └── final_report.csv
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
Paso 5: IA semántica sobre claims priorizados
    ↓
Salida final: final_report.csv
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

## Decisiones importantes
- búsqueda por **sector + localización**,
- filtrado anti-directorio y anti-ruido,
- el objetivo es discovery de empresas, no detectar greenwashing todavía.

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

## Outputs
- `output/relevant_assets.csv`
- `output/relevant_assets.json`

## Qué hace
1. lee dominios candidatos,
2. entra en la homepage,
3. extrae enlaces internos,
4. puntúa enlaces con una heurística de interés,
5. visita páginas prometedoras,
6. guarda assets relevantes.

## Tipos de asset
- `homepage`
- `relevant_page`
- `pdf`
- `contact_page`

## Qué significa `relevance_score`
`relevance_score` **no mide greenwashing**.

Solo responde a algo como:

> “¿Este enlace parece suficientemente prometedor como para analizarlo después?”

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
- `output/debug_step3/*.txt` (texto debug por asset legible)

## Qué hace
1. selecciona assets a analizar,
2. analiza siempre la homepage,
3. analiza páginas relevantes y PDFs priorizados,
4. extrae texto visible,
5. detecta claims ambientales,
6. detecta señales de evidencia,
7. guarda texto debug reutilizable por el Paso 5.

## Decisiones importantes
- la homepage siempre se analiza,
- no se analizan páginas irrelevantes como privacidad, cookies, legal, carrito, login o FAQ,
- el detector de evidencia es **estricto** para evitar contar ruido como evidencia.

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
2. calcula score por claim,
3. agrega a nivel empresa,
4. asigna `LOW`, `MEDIUM` o `HIGH`.

## Interpretación correcta
`HIGH` **no significa**:
- greenwashing probado,
- culpabilidad,
- incumplimiento legal.

Significa:

> “Hay claims ambientales visibles y no se ha localizado suficiente respaldo público en los assets analizados. Caso de prioridad alta para revisión”.

---

# 11. Paso 5 — Evaluación semántica con IA

## Objetivo
Reevaluar claims ya priorizados para obtener una valoración semántica más útil, manteniendo costes controlados.

## Script
`semantic_evaluate_claims.py`

## Inputs
- `output/analyzed_assets.csv`
- `output/claim_risk_scores.csv`
- `output/company_risk_summary.csv`
- `output/debug_step3/*.txt` como contexto del asset, cuando exista

## Outputs
- `output/semantic_claim_reviews.csv`
- `output/semantic_claim_reviews.json`
- `output/semantic_company_summary.csv`
- `output/semantic_company_summary.json`
- `output/semantic_step5_cache.json`

## Qué hace
1. selecciona claims priorizados desde el Paso 4,
2. recupera contexto textual del asset ya extraído en el Paso 3,
3. envía al LLM claim + contexto + señales de evidencia,
4. recibe una evaluación estructurada,
5. agrega resultados por empresa.

## Importante
La IA del Paso 5 **no vuelve a scrapear la web**.

Evalúa:
- claims ya detectados,
- contexto extraído previamente,
- señales de evidencia localizadas.

## Qué devuelve por claim
- tipo semántico de claim,
- fuerza del claim,
- especificidad,
- valoración del respaldo localizado (`sufficient`, `weak`, `none`),
- riesgo preliminar (`LOW`, `MEDIUM`, `HIGH`),
- `semantic_risk_score` 0–100,
- explicación breve,
- elementos que faltan.

## Qué devuelve por empresa
- claims revisados,
- máximo y media de riesgo semántico,
- número de claims con evidencia suficiente, débil o inexistente,
- `company_semantic_priority`.

## Principio de diseño
El Paso 5 **no emite juicio jurídico**. Reevalúa semánticamente claims ya priorizados para ayudar a una revisión manual posterior.

---

# 12. Reporte final — `final_report.csv`

## Objetivo
Reducir la confusión de múltiples outputs intermedios y ofrecer una **salida única de lectura rápida** por empresa.

## Script
`build_final_report.py`

## Inputs
- `output/company_candidates.csv`
- `output/relevant_assets.csv`
- `output/analyzed_assets.csv`
- `output/claim_candidates.csv`
- `output/claim_risk_scores.csv`
- `output/company_risk_summary.csv`
- `output/semantic_claim_reviews.json`
- `output/semantic_company_summary.json`

## Output
- `output/final_report.csv`

## Qué contiene
Una fila por empresa con:
- estado del **Paso 1**,
- número y tipos de assets del **Paso 2**,
- claims y evidencia del **Paso 3**,
- score y nivel del **Paso 4**,
- score y prioridad del **Paso 5**,
- una **conclusión final clara y concisa**,
- y varias **leyendas explicativas** para interpretar los campos.

## Objetivo de negocio
`final_report.csv` es la salida pensada para una persona no técnica que necesita entender:
- qué se detectó,
- si parece haber respaldo público localizado,
- y qué casos conviene revisar primero.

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
- `output/debug_step3/*.txt`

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

## `semantic_evaluate_claims.py`
### Input
- `output/analyzed_assets.csv`
- `output/claim_risk_scores.csv`
- `output/company_risk_summary.csv`
- `output/debug_step3/*.txt`

### Output
- `output/semantic_claim_reviews.csv`
- `output/semantic_claim_reviews.json`
- `output/semantic_company_summary.csv`
- `output/semantic_company_summary.json`
- `output/semantic_step5_cache.json`

---

## `build_final_report.py`
### Input
- outputs de los pasos 1 a 5

### Output
- `output/final_report.csv`

---

# 14. Cómo ejecutar el pipeline completo

## Opción secuencial manual

```bash
python discover_companies.py
python discover_relevant_assets.py
python analyze_assets.py
python score_risk.py
python semantic_evaluate_claims.py
python build_final_report.py
```

## Opción automática con script lanzador

Si existe un launcher shell en la raíz del proyecto, puede ejecutarse directamente sin activar manualmente el venv si usa `./.venv/bin/python` internamente.

Ejemplo:

```bash
chmod +x run_greenwatch_with_report.sh
./run_greenwatch_with_report.sh
```

---

# 15. Decisiones de diseño importantes tomadas durante el desarrollo

## 1. Sector + localización
La búsqueda se acotó por sector y localización para mejorar precisión y reducir coste.

## 2. Zyte como fallback, no como base
Se usa Zyte cuando falla la petición directa, no para todo.

## 3. Homepage siempre analizada
Porque puede contener claims importantes aunque no haya páginas internas específicas.

## 4. No analizar páginas legales o irrelevantes
Se excluyen:
- privacidad,
- cookies,
- legal,
- términos,
- FAQ,
- carrito,
- login,
- wishlist,
- checkout,
- devoluciones.

## 5. IA se introduce después
Primero se construyó una capa barata y trazable.

## 6. Paso 5 trabaja sobre claims ya extraídos
La IA no analiza la web en vivo; reevalúa claims priorizados usando contexto ya extraído para controlar coste y mantener trazabilidad.

## 7. La acción comercial no se automatiza en este MVP
El pipeline termina en detección, priorización y reporte. El contacto con empresas se realiza manualmente.

---

# 16. Qué papel tiene la IA (OpenAI o Gemini)

La IA **no participa** en los pasos 1 a 4.

Eso fue deliberado.

## Razón
Antes de mandar contenido a un LLM conviene:
- limpiar ruido,
- reducir assets irrelevantes,
- estructurar claims y evidencia,
- bajar coste,
- y mantener trazabilidad.

## Papel actual de la IA
La IA entra en el **Paso 5** para:
- analizar semánticamente el claim,
- usar el contexto ya extraído del asset,
- valorar si el respaldo localizado parece suficiente, débil o inexistente,
- y redactar una explicación más útil.

## Arquitectura resultante
### Capa 1 — barata y estructurada
- reglas
- scraping
- extracción
- scoring preliminar

### Capa 2 — IA
- solo sobre claims priorizados
- con contexto textual extraído previamente

---

# 17. Resultado actual del MVP

Actualmente el pipeline ya permite:

- descubrir empresas candidatas,
- localizar assets relevantes,
- analizar homepages, páginas internas y PDFs,
- detectar claims ambientales,
- detectar ausencia o debilidad de respaldo localizado,
- priorizar claims y empresas,
- revaluar semánticamente claims priorizados,
- y producir un reporte final claro para revisión manual.

## Qué todavía no hace
- no prueba greenwashing,
- no emite juicio jurídico,
- no verifica cumplimiento normativo con razonamiento experto,
- no automatiza el contacto comercial,
- no sustituye la revisión humana en casos críticos.

---

# 18. Riesgos y limitaciones del sistema

## 1. No confundir ausencia de evidencia localizada con incumplimiento
“No hemos encontrado respaldo” no significa “la empresa miente”.

## 2. No acusar directamente
La herramienta debe hablar de:
- riesgo,
- falta de respaldo localizado,
- revisión necesaria.

## 3. El score no es una decisión jurídica
Es una herramienta de priorización interna.

## 4. PDFs escaneados siguen siendo un punto débil
`pypdf` no resuelve bien documentos puramente escaneados.

## 5. El resultado final sigue requiriendo revisión humana
Especialmente en los casos con prioridad alta.

---

# 19. Cómo debería describirse comercialmente el producto

No como:
- detector automático de empresas fraudulentas,
- detector automático de greenwashing probado.

Sí como:
- plataforma de detección de **claims ambientales de riesgo**,
- herramienta de **compliance intelligence**,
- sistema de **pre-revisión de respaldo público de claims**,
- priorizador de casos para revisión manual.

---

# 20. Cierre de esta fase del MVP

A fecha actual, este proyecto ya dispone de un MVP funcional que:

- descubre empresas candidatas,
- localiza activos relevantes,
- analiza contenido público,
- detecta claims ambientales,
- estima ausencia o debilidad de respaldo localizado,
- asigna riesgo preliminar,
- añade una capa semántica con IA,
- y consolida todo en un `final_report.csv` entendible.

La fase actual del MVP se considera cerrada en modo test. El uso previsto inmediato es **revisión manual de resultados** y **contacto manual con las empresas cuando proceda**.

---

## Fin del README
