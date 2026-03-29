from __future__ import annotations

import truststore
truststore.inject_into_ssl()

from dotenv import load_dotenv
load_dotenv()

import csv
import json
import os
import random
import re
import time
from dataclasses import dataclass, asdict
from statistics import mean
from typing import Any
from urllib.parse import urlparse

import requests


# ============================================================
# CONFIGURACION
# ============================================================

INPUT_ANALYZED_ASSETS_CSV = "output/analyzed_assets.csv"
INPUT_CLAIM_RISK_CSV = "output/claim_risk_scores.csv"
INPUT_COMPANY_RISK_CSV = "output/company_risk_summary.csv"
INPUT_DEBUG_TEXT_DIR = "output/debug_step3"

OUTPUT_SEMANTIC_CLAIMS_CSV = "output/semantic_claim_reviews.csv"
OUTPUT_SEMANTIC_CLAIMS_JSON = "output/semantic_claim_reviews.json"
OUTPUT_SEMANTIC_COMPANIES_CSV = "output/semantic_company_summary.csv"
OUTPUT_SEMANTIC_COMPANIES_JSON = "output/semantic_company_summary.json"
OUTPUT_STEP5_CACHE_JSON = "output/semantic_step5_cache.json"

REQUEST_TIMEOUT = 90
TEST_MODE = True
TEST_MAX_CLAIMS = 5
MIN_HEURISTIC_RISK_SCORE = 24
MAX_CLAIMS_PER_DOMAIN = 3
MAX_CONTEXT_CHARS = 1800
MAX_DOMAIN_EVIDENCE_SNIPPETS = 6
MAX_MISSING_ELEMENTS = 5
MAX_RATIONALE_TAGS = 6
RETRY_ATTEMPTS = 2

SEMANTIC_VERSION = "v2"

ASPIRATIONAL_COMMITMENT_PATTERNS = [
    r"\bnos comprometemos\b",
    r"\bcompromiso\b",
    r"\bavanzar hacia\b",
    r"\bseguimos avanzando\b",
    r"\bqueremos\b",
    r"\baspiramos\b",
    r"\bobjetivo\b",
    r"\bmeta\b",
    r"\bfuturo\b",
]

STRONG_PERFORMANCE_PATTERNS = [
    r"\b100%\b",
    r"\btotalmente\b",
    r"\bcompletamente\b",
    r"\beco[\-\s]?amigable[s]?\b",
    r"\beco[\-\s]?friendly\b",
    r"\bsin dañar el planeta\b",
    r"\bcarbon neutral\b",
    r"\bneutr[oa] en carbono\b",
    r"\bcero emisiones\b",
    r"\bnet zero\b",
]

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview").strip()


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


@dataclass
class SemanticClaimReviewRow:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    claim_text: str
    heuristic_claim_type: str
    heuristic_risk_score: int
    heuristic_risk_level: str
    asset_evidence_signal_count: int
    domain_evidence_signal_count: int
    same_asset_top_evidence_signals: str
    domain_top_evidence_signals: str
    asset_context_excerpt: str
    llm_provider: str
    llm_model: str
    semantic_claim_type: str
    claim_strength: str
    claim_specificity: str
    localized_evidence_assessment: str
    preliminary_support_risk: str
    semantic_risk_score: int
    confidence: str
    short_explanation: str
    key_missing_elements: str
    supporting_rationale_tags: str
    evaluation_status: str
    error_message: str


@dataclass
class SemanticCompanySummaryRow:
    sector: str
    location: str
    domain: str
    reviewed_claims: int
    max_semantic_risk_score: int
    avg_semantic_risk_score: float
    high_risk_claims: int
    medium_risk_claims: int
    low_risk_claims: int
    sufficient_evidence_claims: int
    weak_evidence_claims: int
    no_evidence_claims: int
    company_semantic_priority: str
    summary_explanation: str


# ============================================================
# UTILIDADES
# ============================================================

def random_sleep(min_seconds: float = 0.8, max_seconds: float = 1.6) -> None:
    time.sleep(random.uniform(min_seconds, max_seconds))


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def clean_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    return parsed._replace(fragment="").geturl().strip()


def safe_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text)[:120]


def split_pipe_values(text: str) -> list[str]:
    if not text:
        return []
    return [normalize_text(x) for x in text.split(" | ") if normalize_text(x)]


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def claim_cache_key(provider: str, model: str, claim: ClaimRiskRow) -> str:
    raw = "||".join([
        SEMANTIC_VERSION,
        provider,
        model,
        claim.domain,
        claim.asset_type,
        clean_url(claim.url),
        normalize_text(claim.claim_text),
        str(claim.risk_score),
    ])
    return raw


# ============================================================
# ESQUEMA JSON COMPATIBLE CON OPENAI Y GEMINI
# ============================================================

SEMANTIC_REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "semantic_claim_type": {
            "type": "string",
            "enum": [
                "generic_environmental_claim",
                "specific_environmental_claim",
                "climate_claim",
                "aspirational_commitment_claim",
                "other_environmental_claim",
            ],
        },
        "claim_strength": {
            "type": "string",
            "enum": ["low", "medium", "high"],
        },
        "claim_specificity": {
            "type": "string",
            "enum": ["generic", "mixed", "specific"],
        },
        "localized_evidence_assessment": {
            "type": "string",
            "enum": ["sufficient", "weak", "none"],
        },
        "preliminary_support_risk": {
            "type": "string",
            "enum": ["LOW", "MEDIUM", "HIGH"],
        },
        "semantic_risk_score": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100,
        },
        "confidence": {
            "type": "string",
            "enum": ["low", "medium", "high"],
        },
        "short_explanation": {
            "type": "string",
        },
        "key_missing_elements": {
            "type": "array",
            "items": {"type": "string"},
        },
        "supporting_rationale_tags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": [
        "semantic_claim_type",
        "claim_strength",
        "claim_specificity",
        "localized_evidence_assessment",
        "preliminary_support_risk",
        "semantic_risk_score",
        "confidence",
        "short_explanation",
        "key_missing_elements",
        "supporting_rationale_tags",
    ],
}


# ============================================================
# LECTURA
# ============================================================

def read_analyzed_assets(path: str) -> list[AnalyzedAssetRow]:
    rows: list[AnalyzedAssetRow] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                AnalyzedAssetRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    asset_type=(row.get("asset_type") or "").strip(),
                    url=clean_url((row.get("url") or "").strip()),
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


def read_claim_risks(path: str) -> list[ClaimRiskRow]:
    rows: list[ClaimRiskRow] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                ClaimRiskRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    asset_type=(row.get("asset_type") or "").strip(),
                    url=clean_url((row.get("url") or "").strip()),
                    claim_type=(row.get("claim_type") or "").strip(),
                    claim_text=(row.get("claim_text") or "").strip(),
                    asset_evidence_signal_count=int((row.get("asset_evidence_signal_count") or "0").strip()),
                    domain_evidence_signal_count=int((row.get("domain_evidence_signal_count") or "0").strip()),
                    risk_score=int((row.get("risk_score") or "0").strip()),
                    risk_level=(row.get("risk_level") or "").strip(),
                    reasons=(row.get("reasons") or "").strip(),
                )
            )
    return rows


def read_company_risks(path: str) -> list[CompanyRiskRow]:
    if not os.path.exists(path):
        return []

    rows: list[CompanyRiskRow] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                CompanyRiskRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    total_assets_analyzed=int((row.get("total_assets_analyzed") or "0").strip()),
                    total_claims=int((row.get("total_claims") or "0").strip()),
                    total_evidence_signals=int((row.get("total_evidence_signals") or "0").strip()),
                    max_claim_risk_score=int((row.get("max_claim_risk_score") or "0").strip()),
                    avg_claim_risk_score=float((row.get("avg_claim_risk_score") or "0").strip()),
                    company_risk_level=(row.get("company_risk_level") or "").strip(),
                    summary_reasons=(row.get("summary_reasons") or "").strip(),
                )
            )
    return rows


# ============================================================
# CARGA DE CONTEXTO DESDE output/debug_step3
# ============================================================

def build_debug_text_path(domain: str, asset_type: str, url: str) -> str:
    filename = f"{safe_filename(domain)}__{safe_filename(asset_type)}__{safe_filename(url)}.txt"
    return os.path.join(INPUT_DEBUG_TEXT_DIR, filename)


def load_debug_text(domain: str, asset_type: str, url: str) -> str:
    path = build_debug_text_path(domain, asset_type, url)
    if not os.path.exists(path):
        return ""

    try:
        with open(path, "r", encoding="utf-8") as f:
            return normalize_text(f.read())
    except Exception:
        return ""


def build_context_excerpt(full_text: str, claim_text: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    text = normalize_text(full_text)
    claim = normalize_text(claim_text)

    if not text:
        return ""

    if not claim:
        return text[:max_chars]

    lowered_text = text.lower()
    lowered_claim = claim.lower()
    idx = lowered_text.find(lowered_claim)

    if idx == -1:
        snippet = text[:max_chars]
        return snippet

    start = max(0, idx - (max_chars // 2))
    end = min(len(text), idx + len(claim) + (max_chars // 2))
    snippet = text[start:end]

    if start > 0:
        snippet = "... " + snippet
    if end < len(text):
        snippet = snippet + " ..."

    return normalize_text(snippet)[:max_chars]


# ============================================================
# MAPAS Y SELECCION DE CLAIMS PRIORIZADOS
# ============================================================

def build_asset_map(rows: list[AnalyzedAssetRow]) -> dict[tuple[str, str], AnalyzedAssetRow]:
    result: dict[tuple[str, str], AnalyzedAssetRow] = {}
    for row in rows:
        result[(row.domain, clean_url(row.url))] = row
    return result


def build_domain_evidence_map(rows: list[AnalyzedAssetRow]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for row in rows:
        signals = split_pipe_values(row.top_evidence_signals)
        if not signals:
            continue

        bucket = result.setdefault(row.domain, [])
        for signal in signals:
            if signal not in bucket:
                bucket.append(signal)

    for domain in list(result.keys()):
        result[domain] = result[domain][:MAX_DOMAIN_EVIDENCE_SNIPPETS]

    return result


def build_company_risk_map(rows: list[CompanyRiskRow]) -> dict[str, CompanyRiskRow]:
    return {row.domain: row for row in rows}


def select_claims_for_semantic_review(
    claim_risks: list[ClaimRiskRow],
    company_risks: dict[str, CompanyRiskRow],
) -> list[ClaimRiskRow]:
    prioritized: list[ClaimRiskRow] = []
    per_domain_counts: dict[str, int] = {}

    ordered = sorted(
        claim_risks,
        key=lambda x: (-x.risk_score, x.domain, x.url, x.claim_text),
    )

    for claim in ordered:
        company = company_risks.get(claim.domain)
        company_high = bool(company and company.company_risk_level == "HIGH")

        if claim.risk_score < MIN_HEURISTIC_RISK_SCORE and not company_high:
            continue

        current = per_domain_counts.get(claim.domain, 0)
        if current >= MAX_CLAIMS_PER_DOMAIN:
            continue

        prioritized.append(claim)
        per_domain_counts[claim.domain] = current + 1

    if TEST_MODE:
        return prioritized[:TEST_MAX_CLAIMS]
    return prioritized


# ============================================================
# PROMPTING
# ============================================================

def build_review_input(
    claim: ClaimRiskRow,
    asset: AnalyzedAssetRow | None,
    domain_evidence_signals: list[str],
) -> dict[str, Any]:
    full_text = load_debug_text(claim.domain, claim.asset_type, claim.url)
    asset_excerpt = build_context_excerpt(full_text, claim.claim_text)

    same_asset_evidence = split_pipe_values(asset.top_evidence_signals) if asset else []
    same_asset_evidence_str = " | ".join(same_asset_evidence[:5])
    domain_evidence_str = " | ".join(domain_evidence_signals[:MAX_DOMAIN_EVIDENCE_SNIPPETS])

    if not asset_excerpt:
        fallback_blocks = [
            f"Claim principal: {claim.claim_text}",
            f"Top claims del asset: {(asset.top_claims if asset else '')}",
            f"Top evidence del asset: {same_asset_evidence_str}",
        ]
        asset_excerpt = normalize_text(" ".join(x for x in fallback_blocks if x))[:MAX_CONTEXT_CHARS]

    return {
        "sector": claim.sector,
        "location": claim.location,
        "domain": claim.domain,
        "asset_type": claim.asset_type,
        "url": claim.url,
        "claim_text": claim.claim_text,
        "heuristic_claim_type": claim.claim_type,
        "heuristic_risk_score": claim.risk_score,
        "heuristic_risk_level": claim.risk_level,
        "heuristic_reasons": claim.reasons,
        "asset_evidence_signal_count": claim.asset_evidence_signal_count,
        "domain_evidence_signal_count": claim.domain_evidence_signal_count,
        "same_asset_top_evidence_signals": same_asset_evidence,
        "domain_top_evidence_signals": domain_evidence_signals[:MAX_DOMAIN_EVIDENCE_SNIPPETS],
        "asset_context_excerpt": asset_excerpt,
    }


def build_system_prompt() -> str:
    return (
        "Eres un analista experto en claims ambientales y revisión preliminar de respaldo público localizado. "
        "No debes concluir greenwashing probado, fraude, incumplimiento legal ni culpabilidad. "
        "Tu tarea es evaluar si el claim parece genérico o específico, cuán fuerte es, y si el respaldo público localizado dentro de los assets analizados parece suficiente, débil o inexistente. "
        "Debes ser conservador, explicar con claridad y tratar como de menor riesgo los compromisos aspiracionales cuando no afirman un desempeño ambiental actual. "
        "La salida debe seguir exactamente el esquema JSON solicitado."
    )


def build_user_prompt(review_input: dict[str, Any]) -> str:
    payload = json.dumps(review_input, ensure_ascii=False, indent=2)
    return (
        "Analiza este caso del pipeline Greenwatch.\n\n"
        "Reglas: \n"
        "1) Evalúa solo con el claim, el contexto del asset y las señales de evidencia localizadas proporcionadas.\n"
        "2) 'localized_evidence_assessment' debe ser 'sufficient', 'weak' o 'none'.\n"
        "3) 'preliminary_support_risk' debe reflejar riesgo preliminar de claim no suficientemente respaldado.\n"
        "4) 'semantic_risk_score' debe ser entero 0-100 y coherente con el riesgo.\n"
        "5) 'short_explanation' en español, 1-3 frases, sin acusar ni dar juicio jurídico.\n"
        "6) 'key_missing_elements' y 'supporting_rationale_tags' deben ser concisos.\n"
        "7) Si el claim es más una aspiración o compromiso futuro que una afirmación concreta de desempeño actual, puedes usar 'aspirational_commitment_claim'.\n8) Un compromiso aspiracional sin evidencia localizada suele seguir siendo relevante, pero normalmente debe quedar por debajo de un claim de desempeño actual tajante si no hay lenguaje absoluto o de resultado probado.\n\n"
        f"Caso:\n{payload}"
    )


# ============================================================
# PROVEEDORES LLM
# ============================================================

class LLMProviderError(RuntimeError):
    pass


class BaseProvider:
    provider_name = "base"

    def get_model_name(self) -> str:
        raise NotImplementedError

    def evaluate(self, review_input: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class OpenAIProvider(BaseProvider):
    provider_name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise LLMProviderError("Falta OPENAI_API_KEY en variables de entorno.")
        self.api_key = api_key
        self.model = model

    def get_model_name(self) -> str:
        return self.model

    def _extract_output_text(self, data: dict[str, Any]) -> str:
        output_text = data.get("output_text")
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()

        output = data.get("output", [])
        if isinstance(output, list):
            for item in output:
                if not isinstance(item, dict):
                    continue
                content = item.get("content", [])
                if not isinstance(content, list):
                    continue
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        return text.strip()

        raise LLMProviderError("No se pudo extraer texto de la respuesta de OpenAI.")

    def evaluate(self, review_input: dict[str, Any]) -> dict[str, Any]:
        url = "https://api.openai.com/v1/responses"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": [
                {
                    "role": "system",
                    "content": [
                        {"type": "input_text", "text": build_system_prompt()}
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": build_user_prompt(review_input)}
                    ],
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "semantic_claim_review",
                    "schema": SEMANTIC_REVIEW_SCHEMA,
                    "strict": True,
                }
            },
            "max_output_tokens": 800,
        }

        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code >= 400:
            raise LLMProviderError(
                f"OpenAI devolvió HTTP {response.status_code}: {response.text[:500]}"
            )

        data = response.json()
        text = self._extract_output_text(data)

        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMProviderError(f"OpenAI devolvió JSON no parseable: {exc}") from exc


class GeminiProvider(BaseProvider):
    provider_name = "gemini"

    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise LLMProviderError("Falta GEMINI_API_KEY en variables de entorno.")
        self.api_key = api_key
        self.model = model

    def get_model_name(self) -> str:
        return self.model

    def evaluate(self, review_input: dict[str, Any]) -> dict[str, Any]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        headers = {
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {
                "parts": [{"text": build_system_prompt()}]
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": build_user_prompt(review_input)}],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 800,
                "responseMimeType": "application/json",
                "responseJsonSchema": SEMANTIC_REVIEW_SCHEMA,
            },
        }

        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code >= 400:
            raise LLMProviderError(
                f"Gemini devolvió HTTP {response.status_code}: {response.text[:500]}"
            )

        data = response.json()
        candidates = data.get("candidates", [])
        if not candidates:
            raise LLMProviderError("Gemini no devolvió candidates.")

        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if not parts:
            raise LLMProviderError("Gemini no devolvió partes de contenido.")

        text = parts[0].get("text", "")
        if not text:
            raise LLMProviderError("Gemini no devolvió texto JSON.")

        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMProviderError(f"Gemini devolvió JSON no parseable: {exc}") from exc



def build_provider() -> BaseProvider:
    if LLM_PROVIDER == "openai":
        return OpenAIProvider(OPENAI_API_KEY, OPENAI_MODEL)
    if LLM_PROVIDER == "gemini":
        return GeminiProvider(GEMINI_API_KEY, GEMINI_MODEL)
    raise ValueError("LLM_PROVIDER debe ser 'openai' o 'gemini'.")


# ============================================================
# VALIDACION Y NORMALIZACION DE RESPUESTA
# ============================================================

def normalize_list_field(value: Any, max_items: int) -> list[str]:
    if not isinstance(value, list):
        return []

    result: list[str] = []
    seen: set[str] = set()

    for item in value:
        text = normalize_text(str(item))
        if not text:
            continue
        if text in seen:
            continue
        seen.add(text)
        result.append(text)
        if len(result) >= max_items:
            break

    return result


def contains_pattern(text: str, patterns: list[str]) -> bool:
    lowered = (text or "").lower()
    return any(re.search(p, lowered, flags=re.IGNORECASE) for p in patterns)


def recalibrate_semantic_result(claim: ClaimRiskRow, normalized_result: dict[str, Any]) -> dict[str, Any]:
    result = dict(normalized_result)
    text = claim.claim_text or ""

    is_aspirational = result["semantic_claim_type"] == "aspirational_commitment_claim"
    has_strong_performance = contains_pattern(text, STRONG_PERFORMANCE_PATTERNS)
    looks_aspirational = contains_pattern(text, ASPIRATIONAL_COMMITMENT_PATTERNS)

    if is_aspirational and looks_aspirational and not has_strong_performance:
        if result["localized_evidence_assessment"] == "none" and result["preliminary_support_risk"] == "HIGH":
            result["preliminary_support_risk"] = "MEDIUM"

        result["semantic_risk_score"] = clamp(result["semantic_risk_score"], 38, 58)

        explanation = result["short_explanation"]
        if "compromiso aspiracional" not in explanation.lower():
            result["short_explanation"] = (
                explanation
                + " Se trata más de un compromiso aspiracional que de una afirmación concreta de desempeño ambiental actual."
            ).strip()

        tags = list(result["supporting_rationale_tags"])
        if "aspirational_commitment" not in tags:
            tags.append("aspirational_commitment")
        result["supporting_rationale_tags"] = tags[:MAX_RATIONALE_TAGS]

    return result


def normalize_semantic_result(claim: ClaimRiskRow, result: dict[str, Any]) -> dict[str, Any]:
    semantic_claim_type = str(result.get("semantic_claim_type", "other_environmental_claim")).strip()
    if semantic_claim_type not in {
        "generic_environmental_claim",
        "specific_environmental_claim",
        "climate_claim",
        "aspirational_commitment_claim",
        "other_environmental_claim",
    }:
        semantic_claim_type = "other_environmental_claim"

    claim_strength = str(result.get("claim_strength", "medium")).strip().lower()
    if claim_strength not in {"low", "medium", "high"}:
        claim_strength = "medium"

    claim_specificity = str(result.get("claim_specificity", "mixed")).strip().lower()
    if claim_specificity not in {"generic", "mixed", "specific"}:
        claim_specificity = "mixed"

    localized_evidence_assessment = str(result.get("localized_evidence_assessment", "weak")).strip().lower()
    if localized_evidence_assessment not in {"sufficient", "weak", "none"}:
        localized_evidence_assessment = "weak"

    preliminary_support_risk = str(result.get("preliminary_support_risk", "MEDIUM")).strip().upper()
    if preliminary_support_risk not in {"LOW", "MEDIUM", "HIGH"}:
        preliminary_support_risk = "MEDIUM"

    confidence = str(result.get("confidence", "medium")).strip().lower()
    if confidence not in {"low", "medium", "high"}:
        confidence = "medium"

    try:
        semantic_risk_score = int(result.get("semantic_risk_score", 50))
    except Exception:
        semantic_risk_score = 50
    semantic_risk_score = clamp(semantic_risk_score, 0, 100)

    short_explanation = normalize_text(str(result.get("short_explanation", "")))
    if not short_explanation:
        short_explanation = "Evaluación semántica sin explicación suficiente devuelta por el modelo."

    key_missing_elements = normalize_list_field(result.get("key_missing_elements", []), MAX_MISSING_ELEMENTS)
    supporting_rationale_tags = normalize_list_field(result.get("supporting_rationale_tags", []), MAX_RATIONALE_TAGS)

    normalized = {
        "semantic_claim_type": semantic_claim_type,
        "claim_strength": claim_strength,
        "claim_specificity": claim_specificity,
        "localized_evidence_assessment": localized_evidence_assessment,
        "preliminary_support_risk": preliminary_support_risk,
        "semantic_risk_score": semantic_risk_score,
        "confidence": confidence,
        "short_explanation": short_explanation,
        "key_missing_elements": key_missing_elements,
        "supporting_rationale_tags": supporting_rationale_tags,
    }
    return recalibrate_semantic_result(claim, normalized)


# ============================================================
# CACHE Y EVALUACION
# ============================================================

def load_cache(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}



def save_cache(cache: dict[str, Any], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)



def evaluate_single_claim(
    claim: ClaimRiskRow,
    asset: AnalyzedAssetRow | None,
    domain_evidence_signals: list[str],
    provider: BaseProvider,
    cache: dict[str, Any],
) -> SemanticClaimReviewRow:
    review_input = build_review_input(claim, asset, domain_evidence_signals)
    cache_key = claim_cache_key(provider.provider_name, provider.get_model_name(), claim)

    same_asset_evidence_signals = split_pipe_values(asset.top_evidence_signals) if asset else []
    same_asset_evidence_str = " | ".join(same_asset_evidence_signals[:5])
    domain_evidence_str = " | ".join(domain_evidence_signals[:MAX_DOMAIN_EVIDENCE_SNIPPETS])

    if cache_key in cache:
        normalized = normalize_semantic_result(claim, cache[cache_key])
        return build_semantic_review_row(
            claim=claim,
            review_input=review_input,
            provider=provider,
            same_asset_evidence_str=same_asset_evidence_str,
            domain_evidence_str=domain_evidence_str,
            normalized_result=normalized,
            evaluation_status="cached",
            error_message="",
        )

    last_error = ""
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            raw_result = provider.evaluate(review_input)
            normalized = normalize_semantic_result(claim, raw_result)
            cache[cache_key] = normalized
            save_cache(cache, OUTPUT_STEP5_CACHE_JSON)
            return build_semantic_review_row(
                claim=claim,
                review_input=review_input,
                provider=provider,
                same_asset_evidence_str=same_asset_evidence_str,
                domain_evidence_str=domain_evidence_str,
                normalized_result=normalized,
                evaluation_status="ok",
                error_message="",
            )
        except Exception as exc:
            last_error = str(exc)
            print(f"[WARN] Claim LLM intento {attempt}/{RETRY_ATTEMPTS} falló para {claim.domain}: {last_error}")
            random_sleep(1.2, 2.4)

    fallback = {
        "semantic_claim_type": claim.claim_type if claim.claim_type else "other_environmental_claim",
        "claim_strength": "medium",
        "claim_specificity": "mixed",
        "localized_evidence_assessment": "none" if claim.asset_evidence_signal_count == 0 else "weak",
        "preliminary_support_risk": claim.risk_level if claim.risk_level in {"LOW", "MEDIUM", "HIGH"} else "MEDIUM",
        "semantic_risk_score": clamp(claim.risk_score * 2, 0, 100),
        "confidence": "low",
        "short_explanation": "No se pudo completar la evaluación semántica con el proveedor configurado; se conserva una aproximación de respaldo basada en la heurística previa.",
        "key_missing_elements": ["llm_evaluation_failed"],
        "supporting_rationale_tags": ["provider_error", "heuristic_fallback"],
    }
    return build_semantic_review_row(
        claim=claim,
        review_input=review_input,
        provider=provider,
        same_asset_evidence_str=same_asset_evidence_str,
        domain_evidence_str=domain_evidence_str,
        normalized_result=fallback,
        evaluation_status="provider_error",
        error_message=last_error[:500],
    )



def build_semantic_review_row(
    claim: ClaimRiskRow,
    review_input: dict[str, Any],
    provider: BaseProvider,
    same_asset_evidence_str: str,
    domain_evidence_str: str,
    normalized_result: dict[str, Any],
    evaluation_status: str,
    error_message: str,
) -> SemanticClaimReviewRow:
    return SemanticClaimReviewRow(
        sector=claim.sector,
        location=claim.location,
        domain=claim.domain,
        asset_type=claim.asset_type,
        url=claim.url,
        claim_text=claim.claim_text,
        heuristic_claim_type=claim.claim_type,
        heuristic_risk_score=claim.risk_score,
        heuristic_risk_level=claim.risk_level,
        asset_evidence_signal_count=claim.asset_evidence_signal_count,
        domain_evidence_signal_count=claim.domain_evidence_signal_count,
        same_asset_top_evidence_signals=same_asset_evidence_str,
        domain_top_evidence_signals=domain_evidence_str,
        asset_context_excerpt=review_input.get("asset_context_excerpt", ""),
        llm_provider=provider.provider_name,
        llm_model=provider.get_model_name(),
        semantic_claim_type=normalized_result["semantic_claim_type"],
        claim_strength=normalized_result["claim_strength"],
        claim_specificity=normalized_result["claim_specificity"],
        localized_evidence_assessment=normalized_result["localized_evidence_assessment"],
        preliminary_support_risk=normalized_result["preliminary_support_risk"],
        semantic_risk_score=normalized_result["semantic_risk_score"],
        confidence=normalized_result["confidence"],
        short_explanation=normalized_result["short_explanation"],
        key_missing_elements=" | ".join(normalized_result["key_missing_elements"]),
        supporting_rationale_tags=" | ".join(normalized_result["supporting_rationale_tags"]),
        evaluation_status=evaluation_status,
        error_message=error_message,
    )


# ============================================================
# AGREGACION EMPRESA
# ============================================================

def classify_company_semantic_priority(rows: list[SemanticClaimReviewRow]) -> str:
    if not rows:
        return "LOW"

    scores = [r.semantic_risk_score for r in rows]
    max_score = max(scores)
    avg_score = mean(scores)
    none_count = sum(1 for r in rows if r.localized_evidence_assessment == "none")
    high_count = sum(1 for r in rows if r.preliminary_support_risk == "HIGH")

    if high_count >= 1 and none_count >= 1:
        return "HIGH"
    if max_score >= 75:
        return "HIGH"
    if high_count >= 2:
        return "HIGH"
    if avg_score >= 55:
        return "MEDIUM"
    if any(r.preliminary_support_risk == "MEDIUM" for r in rows):
        return "MEDIUM"
    return "LOW"



def build_company_summary_explanation(rows: list[SemanticClaimReviewRow]) -> str:
    reviewed_claims = len(rows)
    sufficient_count = sum(1 for r in rows if r.localized_evidence_assessment == "sufficient")
    weak_count = sum(1 for r in rows if r.localized_evidence_assessment == "weak")
    none_count = sum(1 for r in rows if r.localized_evidence_assessment == "none")
    high_count = sum(1 for r in rows if r.preliminary_support_risk == "HIGH")
    medium_count = sum(1 for r in rows if r.preliminary_support_risk == "MEDIUM")

    return (
        f"Claims revisados: {reviewed_claims}. "
        f"Respaldo localizado suficiente: {sufficient_count}; débil: {weak_count}; inexistente: {none_count}. "
        f"Claims con riesgo preliminar HIGH: {high_count}; MEDIUM: {medium_count}."
    )



def compute_company_semantic_summaries(rows: list[SemanticClaimReviewRow]) -> list[SemanticCompanySummaryRow]:
    by_domain: dict[str, list[SemanticClaimReviewRow]] = {}
    for row in rows:
        by_domain.setdefault(row.domain, []).append(row)

    results: list[SemanticCompanySummaryRow] = []
    for domain, items in by_domain.items():
        items_sorted = sorted(items, key=lambda x: (-x.semantic_risk_score, x.url))
        scores = [r.semantic_risk_score for r in items_sorted]

        results.append(
            SemanticCompanySummaryRow(
                sector=items_sorted[0].sector,
                location=items_sorted[0].location,
                domain=domain,
                reviewed_claims=len(items_sorted),
                max_semantic_risk_score=max(scores),
                avg_semantic_risk_score=round(mean(scores), 2),
                high_risk_claims=sum(1 for r in items_sorted if r.preliminary_support_risk == "HIGH"),
                medium_risk_claims=sum(1 for r in items_sorted if r.preliminary_support_risk == "MEDIUM"),
                low_risk_claims=sum(1 for r in items_sorted if r.preliminary_support_risk == "LOW"),
                sufficient_evidence_claims=sum(1 for r in items_sorted if r.localized_evidence_assessment == "sufficient"),
                weak_evidence_claims=sum(1 for r in items_sorted if r.localized_evidence_assessment == "weak"),
                no_evidence_claims=sum(1 for r in items_sorted if r.localized_evidence_assessment == "none"),
                company_semantic_priority=classify_company_semantic_priority(items_sorted),
                summary_explanation=build_company_summary_explanation(items_sorted),
            )
        )

    results.sort(key=lambda x: (-x.max_semantic_risk_score, -x.avg_semantic_risk_score, x.domain))
    return results


# ============================================================
# SALIDA
# ============================================================

def save_semantic_claims_csv(rows: list[SemanticClaimReviewRow], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "asset_type",
            "url",
            "claim_text",
            "heuristic_claim_type",
            "heuristic_risk_score",
            "heuristic_risk_level",
            "asset_evidence_signal_count",
            "domain_evidence_signal_count",
            "same_asset_top_evidence_signals",
            "domain_top_evidence_signals",
            "asset_context_excerpt",
            "llm_provider",
            "llm_model",
            "semantic_claim_type",
            "claim_strength",
            "claim_specificity",
            "localized_evidence_assessment",
            "preliminary_support_risk",
            "semantic_risk_score",
            "confidence",
            "short_explanation",
            "key_missing_elements",
            "supporting_rationale_tags",
            "evaluation_status",
            "error_message",
        ])

        for r in rows:
            writer.writerow([
                r.sector,
                r.location,
                r.domain,
                r.asset_type,
                r.url,
                r.claim_text,
                r.heuristic_claim_type,
                r.heuristic_risk_score,
                r.heuristic_risk_level,
                r.asset_evidence_signal_count,
                r.domain_evidence_signal_count,
                r.same_asset_top_evidence_signals,
                r.domain_top_evidence_signals,
                r.asset_context_excerpt,
                r.llm_provider,
                r.llm_model,
                r.semantic_claim_type,
                r.claim_strength,
                r.claim_specificity,
                r.localized_evidence_assessment,
                r.preliminary_support_risk,
                r.semantic_risk_score,
                r.confidence,
                r.short_explanation,
                r.key_missing_elements,
                r.supporting_rationale_tags,
                r.evaluation_status,
                r.error_message,
            ])



def save_semantic_claims_json(rows: list[SemanticClaimReviewRow], path: str) -> None:
    data = [asdict(r) for r in rows]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)



def save_semantic_company_summary_csv(rows: list[SemanticCompanySummaryRow], path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "reviewed_claims",
            "max_semantic_risk_score",
            "avg_semantic_risk_score",
            "high_risk_claims",
            "medium_risk_claims",
            "low_risk_claims",
            "sufficient_evidence_claims",
            "weak_evidence_claims",
            "no_evidence_claims",
            "company_semantic_priority",
            "summary_explanation",
        ])
        for r in rows:
            writer.writerow([
                r.sector,
                r.location,
                r.domain,
                r.reviewed_claims,
                r.max_semantic_risk_score,
                r.avg_semantic_risk_score,
                r.high_risk_claims,
                r.medium_risk_claims,
                r.low_risk_claims,
                r.sufficient_evidence_claims,
                r.weak_evidence_claims,
                r.no_evidence_claims,
                r.company_semantic_priority,
                r.summary_explanation,
            ])



def save_semantic_company_summary_json(rows: list[SemanticCompanySummaryRow], path: str) -> None:
    data = [asdict(r) for r in rows]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================
# PIPELINE PASO 5
# ============================================================

def run_semantic_review(
    analyzed_assets: list[AnalyzedAssetRow],
    claim_risks: list[ClaimRiskRow],
    company_risks: list[CompanyRiskRow],
) -> tuple[list[SemanticClaimReviewRow], list[SemanticCompanySummaryRow]]:
    asset_map = build_asset_map(analyzed_assets)
    domain_evidence_map = build_domain_evidence_map(analyzed_assets)
    company_risk_map = build_company_risk_map(company_risks)

    selected_claims = select_claims_for_semantic_review(claim_risks, company_risk_map)
    print(f"[INFO] Claims seleccionados para Paso 5: {len(selected_claims)}")

    provider = build_provider()
    cache = load_cache(OUTPUT_STEP5_CACHE_JSON)

    semantic_rows: list[SemanticClaimReviewRow] = []
    for claim in selected_claims:
        print(f"[INFO] Paso 5 evaluando claim -> {claim.domain} | score={claim.risk_score} | {claim.claim_text[:90]}")
        asset = asset_map.get((claim.domain, clean_url(claim.url)))
        domain_evidence = domain_evidence_map.get(claim.domain, [])
        row = evaluate_single_claim(claim, asset, domain_evidence, provider, cache)
        semantic_rows.append(row)
        random_sleep()

    company_rows = compute_company_semantic_summaries(semantic_rows)
    return semantic_rows, company_rows



def main() -> None:
    if not os.path.exists(INPUT_ANALYZED_ASSETS_CSV):
        raise FileNotFoundError(f"No existe {INPUT_ANALYZED_ASSETS_CSV}")

    if not os.path.exists(INPUT_CLAIM_RISK_CSV):
        raise FileNotFoundError(f"No existe {INPUT_CLAIM_RISK_CSV}")

    analyzed_assets = read_analyzed_assets(INPUT_ANALYZED_ASSETS_CSV)
    claim_risks = read_claim_risks(INPUT_CLAIM_RISK_CSV)
    company_risks = read_company_risks(INPUT_COMPANY_RISK_CSV)

    semantic_claims, semantic_companies = run_semantic_review(
        analyzed_assets=analyzed_assets,
        claim_risks=claim_risks,
        company_risks=company_risks,
    )

    save_semantic_claims_csv(semantic_claims, OUTPUT_SEMANTIC_CLAIMS_CSV)
    save_semantic_claims_json(semantic_claims, OUTPUT_SEMANTIC_CLAIMS_JSON)
    save_semantic_company_summary_csv(semantic_companies, OUTPUT_SEMANTIC_COMPANIES_CSV)
    save_semantic_company_summary_json(semantic_companies, OUTPUT_SEMANTIC_COMPANIES_JSON)

    print(f"OK. Archivo generado: {OUTPUT_SEMANTIC_CLAIMS_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_SEMANTIC_CLAIMS_JSON}")
    print(f"OK. Archivo generado: {OUTPUT_SEMANTIC_COMPANIES_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_SEMANTIC_COMPANIES_JSON}")
    print(f"Claims revisados semánticamente: {len(semantic_claims)}")
    print(f"Empresas resumidas semánticamente: {len(semantic_companies)}")


if __name__ == "__main__":
    main()
