#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -x "$PROJECT_DIR/.venv/bin/python" ]; then
  echo "ERROR: No se ha encontrado el intérprete en .venv/bin/python"
  echo "Crea primero el entorno virtual en la raíz del proyecto."
  exit 1
fi

if [ -f "$PROJECT_DIR/.env" ]; then
  set -a
  . "$PROJECT_DIR/.env"
  set +a
fi

PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"

echo "============================================================"
echo "Greenwatch MVP - ejecución completa con reporte final"
echo "Proyecto: $PROJECT_DIR"
echo "Python:   $PYTHON_BIN"
echo "============================================================"

run_step() {
  local script_name="$1"
  echo ""
  echo ">>> Ejecutando: $script_name"
  "$PYTHON_BIN" "$PROJECT_DIR/$script_name"
}

run_step "discover_companies.py"
run_step "discover_relevant_assets.py"
run_step "analyze_assets.py"
run_step "score_risk.py"
run_step "semantic_evaluate_claims.py"
run_step "build_final_report.py"

echo ""
echo "============================================================"
echo "Pipeline completado correctamente."
echo "Revisa output/final_report.csv y el resto de archivos en output/."
echo "============================================================"
