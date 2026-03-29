from __future__ import annotations

import csv
import json
import os
from collections import defaultdict


# ============================================================
# CONFIGURACION
# ============================================================

INPUT_COMPANY_CANDIDATES_CSV = "output/company_candidates.csv"
INPUT_RELEVANT_ASSETS_CSV = "output/relevant_assets.csv"
INPUT_ANALYZED_ASSETS_CSV = "output/analyzed_assets.csv"
INPUT_CLAIM_CANDIDATES_CSV = "output/claim_candidates.csv"
INPUT_CLAIM_RISK_CSV = "output/claim_risk_scores.csv"
INPUT_COMPANY_RISK_CSV = "output/company_risk_summary.csv"
INPUT_SEMANTIC_CLAIMS_JSON = "output/semantic_claim_reviews.json"
INPUT_SEMANTIC_COMPANIES_JSON = "output/semantic_company_summary.json"

OUTPUT_FINAL_REPORT_CSV = "output/final_report.csv"


# ============================================================
# UTILIDADES
# ============================================================

def normalize_text(text: str) -> str:
    return " ".join((text or "").strip().split())


def load_csv(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_json_list(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
        return data if isinstance(data, list) else []


def safe_int(value, default: int = 0) -> int:
    try:
        return int(float(str(value).strip()))
    except Exception:
        return default


def safe_float(value, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except Exception:
        return default


def unique_preserving_order(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        value = normalize_text(item)
        if not value:
            continue
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def trim_text(text: str, max_chars: int = 220) -> str:
    text = normalize_text(text)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


# ============================================================
# CONCLUSION Y LEYENDAS
# ============================================================

def build_evidence_summary(
    sufficient: int,
    weak: int,
    none_count: int,
) -> str:
    if none_count > 0 and sufficient == 0 and weak == 0:
        return "No se localizaron señales públicas suficientes de respaldo en los assets analizados."
    if sufficient > 0 and none_count == 0:
        return "Se localizaron señales públicas de respaldo en los assets analizados."
    if weak > 0 or (sufficient > 0 and none_count > 0):
        return "Se localizaron algunas señales públicas de respaldo, pero parecen limitadas o incompletas."
    return "Sin información suficiente para resumir el respaldo localizado."


def build_final_conclusion(row: dict) -> str:
    claims = safe_int(row.get("step3_claims_detected"))
    reviewed_claims = safe_int(row.get("step5_reviewed_claims"))
    priority = (row.get("step5_company_semantic_priority") or row.get("step4_company_risk_level") or "").upper()
    evidence_summary = row.get("step5_evidence_summary") or ""
    max_score = safe_int(row.get("step5_max_semantic_risk_score"), default=safe_int(row.get("step4_max_claim_risk_score")))

    if claims == 0:
        return (
            "No se detectaron claims ambientales en los assets analizados. "
            "Prioridad baja de revisión manual en esta ejecución."
        )

    if priority == "HIGH":
        return (
            f"Se detectaron {claims} claims ambientales"
            f"{' revisados semánticamente' if reviewed_claims else ''} y "
            f"{evidence_summary.lower()} "
            f"Resultado: prioridad alta de revisión manual."
        )

    if priority == "MEDIUM":
        return (
            f"Se detectaron {claims} claims ambientales y el respaldo público localizado parece limitado. "
            f"Resultado: prioridad media de revisión manual."
        )

    if max_score >= 1:
        return (
            f"Se detectaron {claims} claims ambientales y se localizaron algunas señales públicas de respaldo. "
            f"Resultado: prioridad baja de revisión manual."
        )

    return "Sin información suficiente para emitir una conclusión final clara."


LEGEND_STEP4_RISK = (
    "Paso 4 (LOW/MEDIUM/HIGH): scoring heurístico preliminar por claim/empresa. "
    "HIGH significa prioridad alta de revisión, no greenwashing probado ni juicio legal."
)

LEGEND_STEP5_PRIORITY = (
    "Paso 5 (LOW/MEDIUM/HIGH): prioridad semántica tras revisar claims y contexto extraído previamente. "
    "HIGH = revisar primero; MEDIUM = revisar si hay capacidad; LOW = menor urgencia."
)

LEGEND_STEP5_SCORE = (
    "semantic_risk_score (0-100): puntuación semántica preliminar de riesgo de claim no suficientemente "
    "respaldado. Una puntuación mayor implica mayor prioridad de revisión manual."
)

LEGEND_EVIDENCE = (
    "localized_evidence_assessment: sufficient = se localizaron señales públicas de respaldo; "
    "weak = señales limitadas o incompletas; none = no se localizaron señales públicas suficientes."
)

LEGEND_NOTICE = (
    "Importante: este reporte no determina si una empresa es sostenible ni prueba greenwashing. "
    "Resume claims detectados, respaldo público localizado y prioridad preliminar de revisión."
)


# ============================================================
# PROCESAMIENTO
# ============================================================

def main() -> None:
    company_candidates = load_csv(INPUT_COMPANY_CANDIDATES_CSV)
    relevant_assets = load_csv(INPUT_RELEVANT_ASSETS_CSV)
    analyzed_assets = load_csv(INPUT_ANALYZED_ASSETS_CSV)
    claim_candidates = load_csv(INPUT_CLAIM_CANDIDATES_CSV)
    claim_risks = load_csv(INPUT_CLAIM_RISK_CSV)
    company_risks = load_csv(INPUT_COMPANY_RISK_CSV)
    semantic_claims = load_json_list(INPUT_SEMANTIC_CLAIMS_JSON)
    semantic_companies = load_json_list(INPUT_SEMANTIC_COMPANIES_JSON)

    all_domains = set()

    for rows in [company_candidates, relevant_assets, analyzed_assets, claim_candidates, claim_risks, company_risks, semantic_claims, semantic_companies]:
        for row in rows:
            domain = normalize_text(row.get("domain", ""))
            if domain:
                all_domains.add(domain)

    base_rows: dict[str, dict] = {}
    for domain in sorted(all_domains):
        base_rows[domain] = {
            "sector": "",
            "location": "",
            "domain": domain,
            "step1_candidate_discovered": "NO",
            "step2_relevant_assets_found": 0,
            "step2_asset_types_found": "",
            "step3_assets_analyzed": 0,
            "step3_claims_detected": 0,
            "step3_evidence_signals_detected": 0,
            "step3_example_claims": "",
            "step4_max_claim_risk_score": 0,
            "step4_avg_claim_risk_score": 0.0,
            "step4_company_risk_level": "",
            "step5_reviewed_claims": 0,
            "step5_max_semantic_risk_score": 0,
            "step5_avg_semantic_risk_score": 0.0,
            "step5_company_semantic_priority": "",
            "step5_evidence_summary": "",
            "step5_top_semantic_explanations": "",
            "final_conclusion": "",
            "important_notice": LEGEND_NOTICE,
            "legend_step4_company_risk_level": LEGEND_STEP4_RISK,
            "legend_step5_company_semantic_priority": LEGEND_STEP5_PRIORITY,
            "legend_step5_semantic_score": LEGEND_STEP5_SCORE,
            "legend_localized_evidence_assessment": LEGEND_EVIDENCE,
        }

    for row in company_candidates:
        domain = normalize_text(row.get("domain", ""))
        if domain not in base_rows:
            continue
        base_rows[domain]["sector"] = row.get("sector", "") or base_rows[domain]["sector"]
        base_rows[domain]["location"] = row.get("location", "") or base_rows[domain]["location"]
        base_rows[domain]["step1_candidate_discovered"] = "YES"

    assets_by_domain: dict[str, list[dict]] = defaultdict(list)
    for row in relevant_assets:
        domain = normalize_text(row.get("domain", ""))
        if domain:
            assets_by_domain[domain].append(row)

    for domain, rows in assets_by_domain.items():
        if domain not in base_rows:
            continue
        asset_types = unique_preserving_order([r.get("asset_type", "") for r in rows])
        base_rows[domain]["sector"] = rows[0].get("sector", "") or base_rows[domain]["sector"]
        base_rows[domain]["location"] = rows[0].get("location", "") or base_rows[domain]["location"]
        base_rows[domain]["step2_relevant_assets_found"] = len(rows)
        base_rows[domain]["step2_asset_types_found"] = " | ".join(asset_types)
        if base_rows[domain]["step1_candidate_discovered"] == "NO":
            base_rows[domain]["step1_candidate_discovered"] = "YES (inferred)"

    analyzed_by_domain: dict[str, list[dict]] = defaultdict(list)
    for row in analyzed_assets:
        domain = normalize_text(row.get("domain", ""))
        if domain:
            analyzed_by_domain[domain].append(row)

    for domain, rows in analyzed_by_domain.items():
        if domain not in base_rows:
            continue
        top_claims = []
        total_claims = 0
        total_evidence = 0

        for r in rows:
            total_claims += safe_int(r.get("claim_count"))
            total_evidence += safe_int(r.get("evidence_signal_count"))
            value = normalize_text(r.get("top_claims", ""))
            if value:
                top_claims.extend([x.strip() for x in value.split(" | ")])

        base_rows[domain]["sector"] = rows[0].get("sector", "") or base_rows[domain]["sector"]
        base_rows[domain]["location"] = rows[0].get("location", "") or base_rows[domain]["location"]
        base_rows[domain]["step3_assets_analyzed"] = len(rows)
        base_rows[domain]["step3_claims_detected"] = total_claims
        base_rows[domain]["step3_evidence_signals_detected"] = total_evidence
        base_rows[domain]["step3_example_claims"] = " | ".join(
            trim_text(x, 140) for x in unique_preserving_order(top_claims)[:2]
        )
        if base_rows[domain]["step1_candidate_discovered"] == "NO":
            base_rows[domain]["step1_candidate_discovered"] = "YES (inferred)"

    company_risk_by_domain = {normalize_text(r.get("domain", "")): r for r in company_risks}
    for domain, r in company_risk_by_domain.items():
        if domain not in base_rows:
            continue
        base_rows[domain]["sector"] = r.get("sector", "") or base_rows[domain]["sector"]
        base_rows[domain]["location"] = r.get("location", "") or base_rows[domain]["location"]
        base_rows[domain]["step4_max_claim_risk_score"] = safe_int(r.get("max_claim_risk_score"))
        base_rows[domain]["step4_avg_claim_risk_score"] = round(safe_float(r.get("avg_claim_risk_score")), 2)
        base_rows[domain]["step4_company_risk_level"] = normalize_text(r.get("company_risk_level", ""))

    semantic_claims_by_domain: dict[str, list[dict]] = defaultdict(list)
    for row in semantic_claims:
        domain = normalize_text(row.get("domain", ""))
        if domain:
            semantic_claims_by_domain[domain].append(row)

    semantic_company_by_domain = {normalize_text(r.get("domain", "")): r for r in semantic_companies}

    for domain, rows in semantic_claims_by_domain.items():
        if domain not in base_rows:
            continue

        explanations = []
        sufficient = 0
        weak = 0
        none_count = 0

        for r in rows:
            explanation = trim_text(r.get("short_explanation", ""), 160)
            if explanation:
                explanations.append(explanation)

            evidence = normalize_text(r.get("localized_evidence_assessment", "")).lower()
            if evidence == "sufficient":
                sufficient += 1
            elif evidence == "weak":
                weak += 1
            elif evidence == "none":
                none_count += 1

        base_rows[domain]["step5_reviewed_claims"] = len(rows)
        base_rows[domain]["step5_evidence_summary"] = build_evidence_summary(sufficient, weak, none_count)
        base_rows[domain]["step5_top_semantic_explanations"] = " | ".join(
            unique_preserving_order(explanations)[:2]
        )

    for domain, r in semantic_company_by_domain.items():
        if domain not in base_rows:
            continue
        base_rows[domain]["step5_max_semantic_risk_score"] = safe_int(r.get("max_semantic_risk_score"))
        base_rows[domain]["step5_avg_semantic_risk_score"] = round(safe_float(r.get("avg_semantic_risk_score")), 2)
        base_rows[domain]["step5_company_semantic_priority"] = normalize_text(r.get("company_semantic_priority", ""))

    final_rows = []
    for domain in sorted(base_rows.keys()):
        row = base_rows[domain]
        row["final_conclusion"] = build_final_conclusion(row)
        final_rows.append(row)

    final_rows.sort(
        key=lambda x: (
            {"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get((x.get("step5_company_semantic_priority") or x.get("step4_company_risk_level") or "LOW").upper(), 3),
            -safe_int(x.get("step5_max_semantic_risk_score"), safe_int(x.get("step4_max_claim_risk_score"))),
            x.get("domain", ""),
        )
    )

    os.makedirs(os.path.dirname(OUTPUT_FINAL_REPORT_CSV), exist_ok=True)
    with open(OUTPUT_FINAL_REPORT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "sector",
                "location",
                "domain",
                "step1_candidate_discovered",
                "step2_relevant_assets_found",
                "step2_asset_types_found",
                "step3_assets_analyzed",
                "step3_claims_detected",
                "step3_evidence_signals_detected",
                "step3_example_claims",
                "step4_max_claim_risk_score",
                "step4_avg_claim_risk_score",
                "step4_company_risk_level",
                "step5_reviewed_claims",
                "step5_max_semantic_risk_score",
                "step5_avg_semantic_risk_score",
                "step5_company_semantic_priority",
                "step5_evidence_summary",
                "step5_top_semantic_explanations",
                "final_conclusion",
                "important_notice",
                "legend_step4_company_risk_level",
                "legend_step5_company_semantic_priority",
                "legend_step5_semantic_score",
                "legend_localized_evidence_assessment",
            ],
        )
        writer.writeheader()
        writer.writerows(final_rows)

    print(f"OK. Archivo generado: {OUTPUT_FINAL_REPORT_CSV}")
    print(f"Empresas resumidas en final_report.csv: {len(final_rows)}")


if __name__ == "__main__":
    main()
