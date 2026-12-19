# Pipeline de Greenwatch

Greenwatch es una herramienta CLI para localizar afirmaciones ambientales en contenido público, reunir contexto y priorizar su revisión humana. Combina reglas de extracción, puntuación heurística y evaluación semántica mediante un proveedor LLM. No determina si una empresa incumple la ley ni demuestra que exista greenwashing.

## Flujo y archivos

La entrada es `input/seeds.csv`, con las columnas `sector,location`. Cada etapa consume los resultados anteriores; los siguientes son sus archivos principales bajo `output/`:

| Etapa | Script | Salida principal |
| --- | --- | --- |
| 1. Descubrir empresas | [discover_companies.py](../discover_companies.py) | `company_candidates.csv` |
| 2. Localizar páginas y PDF relevantes | [discover_relevant_assets.py](../discover_relevant_assets.py) | `relevant_assets.csv` y JSON |
| 3. Extraer texto, claims y señales | [analyze_assets.py](../analyze_assets.py) | `analyzed_assets.csv`, `claim_candidates.csv` y contexto en `debug_step3/` |
| 4. Puntuar claims y agrupar por empresa | [score_risk.py](../score_risk.py) | `claim_risk_scores.csv`, `company_risk_summary.csv` y JSON |
| 5. Evaluar semánticamente los claims priorizados | [semantic_evaluate_claims.py](../semantic_evaluate_claims.py) | `semantic_claim_reviews.csv`/JSON, resúmenes por empresa y caché local |
| 6. Combinar el resultado | [build_final_report.py](../build_final_report.py) | `final_report.csv` |

La búsqueda inicial usa consultas por sector y localidad. La selección posterior busca páginas y documentos relacionados con sostenibilidad; la extracción procesa HTML con Beautiful Soup y PDF con pypdf. Requests realiza las peticiones y Zyte puede actuar como alternativa de extracción cuando está configurado.

## Cómo se interpreta el riesgo

El scoring distingue tipos de claim y su contexto: portada u otra página, lenguaje absoluto, expresiones genéricas y señales de precisión. También considera señales de evidencia localizadas en la misma página o en el dominio. Guarda una puntuación, un nivel y motivos legibles, como `strong_or_absolute_language` o `same_asset_no_evidence`.

Los umbrales actuales son `HIGH` desde 28 y `MEDIUM` desde 16; por debajo se asigna `LOW`. Son reglas del prototipo, no probabilidades calibradas. Un número, una certificación mencionada o una coincidencia textual son señales de extracción, no verificación independiente de la afirmación.

La etapa LLM admite OpenAI o Gemini mediante HTTP. Recibe claims y contexto extraído, produce una revisión estructurada y guarda resultados y caché local. Complementa el scoring; sus respuestas pueden contener errores y deben contrastarse con el contenido y las URLs de origen. La ausencia de evidencia en las páginas seleccionadas no prueba que esa evidencia no exista.

## Entorno y ejecución

La versión de referencia documentada es Python 3.13. No hay manifiesto de dependencias ni lock que fije un entorno reproducible. Las bibliotecas importadas son `requests`, `beautifulsoup4`, `truststore`, `pypdf` y `python-dotenv`; los comandos de preparación están en el [README](../README.md#prepare-a-local-run).

El runner existente es:

```sh
bash run_greenwatch_with_report.sh
```

Carga `.env`, utiliza `.venv/bin/python` y ejecuta las seis etapas en orden. `LLM_PROVIDER` selecciona OpenAI o Gemini; hacen falta las credenciales del proveedor elegido y, si se utiliza esa alternativa, `ZYTE_API_KEY`. Los modelos se configuran mediante `OPENAI_MODEL` o `GEMINI_MODEL`; su disponibilidad depende del proveedor.

`input/`, `output/`, `.env` y `.venv` están ignorados por Git. No se incluyen semillas, resultados operativos ni una demostración offline. La ejecución hace peticiones de red y puede consumir cuota de los servicios.

## Límites

- La cobertura depende del buscador, la selección de URLs, el contenido accesible y la calidad de extracción. El análisis no es exhaustivo.
- pypdf extrae texto; no hay OCR. Un PDF escaneado puede no producir texto útil.
- Los límites están en constantes de cada módulo. En la configuración revisada, el extractor limita el número de páginas PDF y caracteres por recurso; `TEST_MODE` reduce el volumen, pero no evita las peticiones de red.
- No existe una suite de regresión ni CI. `test_fetch.py` es un diagnóstico manual que realiza peticiones, no una prueba offline.
- El resultado final requiere revisión humana antes de tomar decisiones sobre las empresas analizadas.
