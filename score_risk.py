from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass
from statistics import mean


# ============================================================
# CONFIGURACION
# ============================================================

INPUT_ANALYZED_ASSETS_CSV = "output/analyzed_assets.csv"
INPUT_CLAIMS_CSV = "output/claim_candidates.csv"

OUTPUT_CLAIM_RISK_CSV = "output/claim_risk_scores.csv"
OUTPUT_COMPANY_RISK_CSV = "output/company_risk_summary.csv"
OUTPUT_COMPANY_RISK_JSON = "output/company_risk_summary.json"


# ============================================================
# MODELOS
# ============================================================

@dataclass
class AnalyzedAssetRow:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    readable: bool
    extraction_method: str
    text_length: int
    claim_count: int
    evidence_signal_count: int
    top_claims: str
    top_evidence_signals: str


@dataclass
class ClaimRow:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    claim_type: str
    claim_text: str


@dataclass
class ClaimRiskRow:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    claim_type: str
    claim_text: str
    asset_evidence_signal_count: int
    domain_evidence_signal_count: int
    risk_score: int
    risk_level: str
    reasons: str


@dataclass
class CompanyRiskRow:
    sector: str
    location: str
    domain: str
    total_assets_analyzed: int
    total_claims: int
    total_evidence_signals: int
    max_claim_risk_score: int
    avg_claim_risk_score: float
    company_risk_level: str
    summary_reasons: str


# ============================================================
# LECTURA
# ============================================================

def read_analyzed_assets(path: str) -> list[AnalyzedAssetRow]:
    rows = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                AnalyzedAssetRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    asset_type=(row.get("asset_type") or "").strip(),
                    url=(row.get("url") or "").strip(),
                    readable=((row.get("readable") or "").strip().lower() == "true"),
                    extraction_method=(row.get("extraction_method") or "").strip(),
                    text_length=int((row.get("text_length") or "0").strip()),
                    claim_count=int((row.get("claim_count") or "0").strip()),
                    evidence_signal_count=int((row.get("evidence_signal_count") or "0").strip()),
                    top_claims=(row.get("top_claims") or "").strip(),
                    top_evidence_signals=(row.get("top_evidence_signals") or "").strip(),
                )
            )
    return rows


def read_claims(path: str) -> list[ClaimRow]:
    rows = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                ClaimRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    asset_type=(row.get("asset_type") or "").strip(),
                    url=(row.get("url") or "").strip(),
                    claim_type=(row.get("claim_type") or "").strip(),
                    claim_text=(row.get("claim_text") or "").strip(),
                )
            )
    return rows


# ============================================================
# LOGICA DE RIESGO
# ============================================================

ABSOLUTE_OR_STRONG_CLAIM_PATTERNS = [
    r"\b100%\b",
    r"\btotalmente\b",
    r"\bcompletamente\b",
    r"\beco[\-\s]?amigable[s]?\b",
    r"\beco[\-\s]?friendly\b",
    r"\bsin dañar el planeta\b",
    r"\bverde[s]?\b",
    r"\brespetuoso[s]?\s+con\s+el\s+medio\s+ambiente\b",
    r"\bneutr[oa]\s+en\s+carbono\b",
    r"\bcarbon neutral\b",
    r"\bcero emisiones\b",
    r"\bnet zero\b",
]

GENERIC_CLAIM_PATTERNS = [
    r"\bsostenible[s]?\b",
    r"\bsostenibilidad\b",
    r"\becol[oó]gic[oa]s?\b",
    r"\beco[\-\s]?friendly\b",
    r"\bmedio ambiente\b",
    r"\bresponsabilidad social\b",
]

SPECIFICITY_PATTERNS = [
    r"\b\d+\s*%\b",
    r"\b\d+\b",
    r"\bco2\b",
    r"\bemisiones\b",
    r"\bhuella de carbono\b",
]

def classify_risk_level(score: int) -> str:
    if score >= 28:
        return "HIGH"
    if score >= 16:
        return "MEDIUM"
    return "LOW"


def contains_pattern(text: str, patterns: list[str]) -> bool:
    t = (text or "").lower()
    return any(re.search(p, t, flags=re.IGNORECASE) for p in patterns)


def get_base_score_for_claim_type(claim_type: str) -> int:
    mapping = {
        "climate_claim": 24,
        "generic_environmental_claim": 18,
        "specific_environmental_claim": 14,
        "other_environmental_claim": 12,
    }
    return mapping.get(claim_type, 10)


def score_single_claim(
    claim: ClaimRow,
    asset_evidence_signal_count: int,
    domain_evidence_signal_count: int,
) -> tuple[int, list[str]]:
    score = get_base_score_for_claim_type(claim.claim_type)
    reasons = [f"base:{claim.claim_type}"]

    text = claim.claim_text or ""

    # asset_type importa
    if claim.asset_type == "homepage":
        score += 4
        reasons.append("homepage_claim")
    elif claim.asset_type == "relevant_page":
        score += 2
        reasons.append("relevant_page_claim")

    # lenguaje más agresivo o absoluto
    if contains_pattern(text, ABSOLUTE_OR_STRONG_CLAIM_PATTERNS):
        score += 8
        reasons.append("strong_or_absolute_language")

    # claim genérico sin métricas
    if contains_pattern(text, GENERIC_CLAIM_PATTERNS) and not contains_pattern(text, SPECIFICITY_PATTERNS):
        score += 4
        reasons.append("generic_non_specific_claim")

    # claim climático suele ser más sensible
    if claim.claim_type == "climate_claim":
        score += 6
        reasons.append("climate_claim_bonus")

    # si en el mismo asset sí hay evidencia, reducimos riesgo
    if asset_evidence_signal_count >= 3:
        score -= 12
        reasons.append("same_asset_evidence_strong")
    elif asset_evidence_signal_count >= 1:
        score -= 7
        reasons.append("same_asset_evidence_present")
    else:
        score += 4
        reasons.append("same_asset_no_evidence")

    # si en el dominio hay algo de evidencia total, pequeña reducción
    if domain_evidence_signal_count >= 3:
        score -= 4
        reasons.append("domain_evidence_present")
    elif domain_evidence_signal_count == 0:
        score += 3
        reasons.append("domain_no_evidence")

    # acotar a rango razonable
    score = max(0, min(score, 50))
    return score, reasons


def build_company_summary_reasons(
    total_claims: int,
    total_evidence_signals: int,
    max_claim_risk_score: int,
    avg_claim_risk_score: float,
) -> str:
    reasons = []

    if total_claims == 0:
        reasons.append("no_claims_detected")
    else:
        reasons.append(f"claims_detected:{total_claims}")

    if total_evidence_signals == 0:
        reasons.append("no_evidence_signals_detected")
    else:
        reasons.append(f"evidence_signals:{total_evidence_signals}")

    if max_claim_risk_score >= 28:
        reasons.append("at_least_one_high_risk_claim")
    elif max_claim_risk_score >= 16:
        reasons.append("at_least_one_medium_risk_claim")

    if avg_claim_risk_score >= 24:
        reasons.append("high_average_claim_risk")
    elif avg_claim_risk_score >= 16:
        reasons.append("medium_average_claim_risk")

    return " | ".join(reasons)


def classify_company_risk(total_claims: int, total_evidence_signals: int, max_score: int, avg_score: float) -> str:
    if total_claims == 0:
        return "LOW"

    if max_score >= 28 and total_evidence_signals == 0:
        return "HIGH"

    if total_claims >= 2 and avg_score >= 20 and total_evidence_signals == 0:
        return "HIGH"

    if max_score >= 28:
        return "HIGH"

    if max_score >= 16 or avg_score >= 16:
        return "MEDIUM"

    return "LOW"


# ============================================================
# PROCESAMIENTO
# ============================================================

def compute_claim_risks(
    analyzed_assets: list[AnalyzedAssetRow],
    claims: list[ClaimRow],
) -> list[ClaimRiskRow]:
    asset_evidence_map = {}
    domain_evidence_map = {}

    for asset in analyzed_assets:
        asset_evidence_map[(asset.domain, asset.url)] = asset.evidence_signal_count
        domain_evidence_map.setdefault(asset.domain, 0)
        domain_evidence_map[asset.domain] += asset.evidence_signal_count

    result = []

    for claim in claims:
        asset_evidence = asset_evidence_map.get((claim.domain, claim.url), 0)
        domain_evidence = domain_evidence_map.get(claim.domain, 0)

        score, reasons = score_single_claim(
            claim=claim,
            asset_evidence_signal_count=asset_evidence,
            domain_evidence_signal_count=domain_evidence,
        )

        result.append(
            ClaimRiskRow(
                sector=claim.sector,
                location=claim.location,
                domain=claim.domain,
                asset_type=claim.asset_type,
                url=claim.url,
                claim_type=claim.claim_type,
                claim_text=claim.claim_text,
                asset_evidence_signal_count=asset_evidence,
                domain_evidence_signal_count=domain_evidence,
                risk_score=score,
                risk_level=classify_risk_level(score),
                reasons=" | ".join(reasons),
            )
        )

    result.sort(key=lambda x: (x.domain, -x.risk_score, x.url))
    return result


def compute_company_risks(
    analyzed_assets: list[AnalyzedAssetRow],
    claim_risks: list[ClaimRiskRow],
) -> list[CompanyRiskRow]:
    assets_by_domain = {}
    for asset in analyzed_assets:
        assets_by_domain.setdefault(asset.domain, []).append(asset)

    claims_by_domain = {}
    for claim in claim_risks:
        claims_by_domain.setdefault(claim.domain, []).append(claim)

    all_domains = sorted(set(list(assets_by_domain.keys()) + list(claims_by_domain.keys())))
    results = []

    for domain in all_domains:
        assets = assets_by_domain.get(domain, [])
        claims = claims_by_domain.get(domain, [])

        sector = assets[0].sector if assets else claims[0].sector
        location = assets[0].location if assets else claims[0].location

        total_assets = len(assets)
        total_claims = len(claims)
        total_evidence = sum(a.evidence_signal_count for a in assets)

        if claims:
            scores = [c.risk_score for c in claims]
            max_score = max(scores)
            avg_score = round(mean(scores), 2)
        else:
            max_score = 0
            avg_score = 0.0

        company_risk = classify_company_risk(
            total_claims=total_claims,
            total_evidence_signals=total_evidence,
            max_score=max_score,
            avg_score=avg_score,
        )

        summary_reasons = build_company_summary_reasons(
            total_claims=total_claims,
            total_evidence_signals=total_evidence,
            max_claim_risk_score=max_score,
            avg_claim_risk_score=avg_score,
        )

        results.append(
            CompanyRiskRow(
                sector=sector,
                location=location,
                domain=domain,
                total_assets_analyzed=total_assets,
                total_claims=total_claims,
                total_evidence_signals=total_evidence,
                max_claim_risk_score=max_score,
                avg_claim_risk_score=avg_score,
                company_risk_level=company_risk,
                summary_reasons=summary_reasons,
            )
        )

    results.sort(key=lambda x: (-x.max_claim_risk_score, -x.avg_claim_risk_score, x.domain))
    return results


# ============================================================
# SALIDA
# ============================================================

def save_claim_risks_csv(rows: list[ClaimRiskRow], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "asset_type",
            "url",
            "claim_type",
            "claim_text",
            "asset_evidence_signal_count",
            "domain_evidence_signal_count",
            "risk_score",
            "risk_level",
            "reasons",
        ])

        for r in rows:
            writer.writerow([
                r.sector,
                r.location,
                r.domain,
                r.asset_type,
                r.url,
                r.claim_type,
                r.claim_text,
                r.asset_evidence_signal_count,
                r.domain_evidence_signal_count,
                r.risk_score,
                r.risk_level,
                r.reasons,
            ])


def save_company_risks_csv(rows: list[CompanyRiskRow], path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "total_assets_analyzed",
            "total_claims",
            "total_evidence_signals",
            "max_claim_risk_score",
            "avg_claim_risk_score",
            "company_risk_level",
            "summary_reasons",
        ])

        for r in rows:
            writer.writerow([
                r.sector,
                r.location,
                r.domain,
                r.total_assets_analyzed,
                r.total_claims,
                r.total_evidence_signals,
                r.max_claim_risk_score,
                r.avg_claim_risk_score,
                r.company_risk_level,
                r.summary_reasons,
            ])


def save_company_risks_json(rows: list[CompanyRiskRow], path: str) -> None:
    data = [
        {
            "sector": r.sector,
            "location": r.location,
            "domain": r.domain,
            "total_assets_analyzed": r.total_assets_analyzed,
            "total_claims": r.total_claims,
            "total_evidence_signals": r.total_evidence_signals,
            "max_claim_risk_score": r.max_claim_risk_score,
            "avg_claim_risk_score": r.avg_claim_risk_score,
            "company_risk_level": r.company_risk_level,
            "summary_reasons": r.summary_reasons,
        }
        for r in rows
    ]

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================
# MAIN
# ============================================================

def main():
    if not os.path.exists(INPUT_ANALYZED_ASSETS_CSV):
        raise FileNotFoundError(f"No existe {INPUT_ANALYZED_ASSETS_CSV}")

    if not os.path.exists(INPUT_CLAIMS_CSV):
        raise FileNotFoundError(f"No existe {INPUT_CLAIMS_CSV}")

    analyzed_assets = read_analyzed_assets(INPUT_ANALYZED_ASSETS_CSV)
    claims = read_claims(INPUT_CLAIMS_CSV)

    claim_risks = compute_claim_risks(analyzed_assets, claims)
    company_risks = compute_company_risks(analyzed_assets, claim_risks)

    save_claim_risks_csv(claim_risks, OUTPUT_CLAIM_RISK_CSV)
    save_company_risks_csv(company_risks, OUTPUT_COMPANY_RISK_CSV)
    save_company_risks_json(company_risks, OUTPUT_COMPANY_RISK_JSON)

    print(f"OK. Archivo generado: {OUTPUT_CLAIM_RISK_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_COMPANY_RISK_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_COMPANY_RISK_JSON}")
    print(f"Claims puntuados: {len(claim_risks)}")
    print(f"Empresas resumidas: {len(company_risks)}")


if __name__ == "__main__":
    main()