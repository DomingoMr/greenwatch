from __future__ import annotations

import truststore
truststore.inject_into_ssl()

import base64
import csv
import io
import json
import os
import random
import re
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader


# ============================================================
# CONFIGURACION
# ============================================================

INPUT_CSV = "output/relevant_assets.csv"
OUTPUT_ASSETS_CSV = "output/analyzed_assets.csv"
OUTPUT_CLAIMS_CSV = "output/claim_candidates.csv"
OUTPUT_ASSETS_JSON = "output/analyzed_assets.json"

ZYTE_API_URL = "https://api.zyte.com/v1/extract"
REQUEST_TIMEOUT = 30

TEST_MODE = True
TEST_MAX_DOMAINS = 3
TEST_MAX_PAGES_PER_DOMAIN = 4
TEST_MAX_PDFS_PER_DOMAIN = 2
MAX_TEXT_CHARS_PER_ASSET = 20000
MAX_PDF_PAGES = 8
DEBUG_SAVE_TEXT = True

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}

BLOCK_PATTERNS = [
    "access denied",
    "forbidden",
    "temporarily unavailable",
    "verify you are human",
    "captcha",
    "bot detection",
    "blocked",
]


# ============================================================
# MODELOS
# ============================================================

@dataclass
class AssetRow:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    anchor_text: str
    source_url: str
    relevance_score: int


@dataclass
class AnalyzedAsset:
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
class ClaimCandidate:
    sector: str
    location: str
    domain: str
    asset_type: str
    url: str
    claim_type: str
    claim_text: str


# ============================================================
# UTILIDADES
# ============================================================

def random_sleep(min_seconds: float = 0.6, max_seconds: float = 1.5) -> None:
    time.sleep(random.uniform(min_seconds, max_seconds))


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def clean_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    cleaned = parsed._replace(fragment="").geturl()
    return cleaned.strip()
    
def canonical_url_for_dedup(url: str) -> str:
    """
    Normalización simple para evitar analizar dos veces http/https del mismo path.
    """
    parsed = urlparse(url)
    netloc = parsed.netloc.lower().replace("www.", "")
    path = parsed.path.rstrip("/")
    query = parsed.query

    base = f"{netloc}{path}"
    if query:
        base += f"?{query}"
    return base

def is_excluded_analysis_url(url: str, anchor_text: str = "") -> bool:
    u = (url or "").lower()
    a = (anchor_text or "").lower()

    excluded_patterns = [
        "politica-de-privacidad",
        "privacy-policy",
        "privacy",
        "cookies",
        "cookie-policy",
        "aviso-legal",
        "legal-notice",
        "legal",
        "terminos-y-condiciones",
        "terminos-condiciones",
        "terms-and-conditions",
        "terms",
        "condiciones-de-uso",
        "condiciones",
        "return-policy",
        "refund",
        "devoluciones",
        "faq",
        "preguntas-frecuentes",
        "wishlist",
        "carrito",
        "cart",
        "checkout",
        "login",
        "register",
        "mi-cuenta",
        "my-account",
    ]

    return any(p in u or p in a for p in excluded_patterns)


def safe_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text)[:120]


def is_probably_pdf(url: str) -> bool:
    return url.lower().endswith(".pdf")


def is_blocked_html(text: str, status_code: int) -> bool:
    if status_code in {403, 429, 503}:
        return True

    lowered = (text or "").lower()
    return any(pattern in lowered for pattern in BLOCK_PATTERNS)


# ============================================================
# ENTRADA
# ============================================================

def read_assets(csv_path: str) -> list[AssetRow]:
    rows = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                AssetRow(
                    sector=(row.get("sector") or "").strip(),
                    location=(row.get("location") or "").strip(),
                    domain=(row.get("domain") or "").strip(),
                    asset_type=(row.get("asset_type") or "").strip(),
                    url=clean_url((row.get("url") or "").strip()),
                    anchor_text=(row.get("anchor_text") or "").strip(),
                    source_url=(row.get("source_url") or "").strip(),
                    relevance_score=int((row.get("relevance_score") or "0").strip()),
                )
            )
    return rows


def select_assets_for_analysis(rows: list[AssetRow]) -> list[AssetRow]:
    """
    Regla importante:
    - homepage siempre
    - páginas relevantes limitadas por score
    - PDFs limitados por score
    - contact_page no es prioridad para claims, aunque puede quedar fuera
    """
    by_domain: dict[str, list[AssetRow]] = {}
    for row in rows:
        by_domain.setdefault(row.domain, []).append(row)

    selected = []

    domain_names = sorted(by_domain.keys())
    if TEST_MODE:
        domain_names = domain_names[:TEST_MAX_DOMAINS]

    for domain in domain_names:
        domain_rows = [
            r for r in by_domain[domain]
            if not is_excluded_analysis_url(r.url, r.anchor_text)
            or r.asset_type == "homepage"
        ]

        homepages = [r for r in domain_rows if r.asset_type == "homepage"]
        relevant_pages = [r for r in domain_rows if r.asset_type == "relevant_page"]
        pdfs = [r for r in domain_rows if r.asset_type == "pdf"]

        relevant_pages.sort(key=lambda x: (-x.relevance_score, x.url))
        pdfs.sort(key=lambda x: (-x.relevance_score, x.url))

        selected.extend(homepages[:1])

        if TEST_MODE:
            selected.extend(relevant_pages[:TEST_MAX_PAGES_PER_DOMAIN])
            selected.extend(pdfs[:TEST_MAX_PDFS_PER_DOMAIN])
        else:
            selected.extend(relevant_pages[:8])
            selected.extend(pdfs[:4])

    # deduplicar por URL
    unique = {}
    for row in selected:
        key = canonical_url_for_dedup(row.url)
        if key not in unique:
            unique[key] = row

    return list(unique.values())


# ============================================================
# PETICIONES HTTP / ZYTE
# ============================================================

def fetch_html_direct(url: str) -> tuple[str, int]:
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=REQUEST_TIMEOUT,
        allow_redirects=True,
    )
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    return response.text, response.status_code


def fetch_binary_direct(url: str) -> tuple[bytes, int]:
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=REQUEST_TIMEOUT,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.content, response.status_code


def fetch_binary_via_zyte_http(url: str) -> tuple[bytes, int]:
    api_key = os.environ.get("ZYTE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("No existe ZYTE_API_KEY.")

    payload = {
        "url": url,
        "httpResponseBody": True,
        "httpResponseHeaders": True,
    }

    response = requests.post(
        ZYTE_API_URL,
        auth=(api_key, ""),
        json=payload,
        timeout=60,
    )
    response.raise_for_status()
    data = response.json()

    body_b64 = data.get("httpResponseBody", "")
    body = base64.b64decode(body_b64)
    status_code = data.get("statusCode", 200)
    return body, status_code


def fetch_html_with_fallback(url: str) -> tuple[str, int, str]:
    try:
        html, status = fetch_html_direct(url)
        if html and not is_blocked_html(html, status):
            return html, status, "direct"
    except Exception:
        pass

    try:
        binary, status = fetch_binary_via_zyte_http(url)
        html = binary.decode("utf-8", errors="replace")
        if html and not is_blocked_html(html, status):
            return html, status, "zyte_http"
    except Exception:
        pass

    return "", 0, "failed"


def fetch_pdf_with_fallback(url: str) -> tuple[bytes, int, str]:
    try:
        content, status = fetch_binary_direct(url)
        if content:
            return content, status, "direct"
    except Exception:
        pass

    try:
        content, status = fetch_binary_via_zyte_http(url)
        if content:
            return content, status, "zyte_http"
    except Exception:
        pass

    return b"", 0, "failed"


# ============================================================
# EXTRACCION DE TEXTO
# ============================================================

def extract_visible_text_from_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    # eliminar ruido típico
    for tag in soup(["script", "style", "noscript", "svg", "form", "nav", "footer", "header"]):
        tag.decompose()

    text = soup.get_text(separator=" ")
    text = normalize_text(text)
    return text[:MAX_TEXT_CHARS_PER_ASSET]

def extract_text_from_pdf_bytes(content: bytes) -> tuple[str, bool]:
    try:
        reader = PdfReader(io.BytesIO(content))
        pages_text = []

        total_pages = min(len(reader.pages), MAX_PDF_PAGES)
        for i in range(total_pages):
            page_text = reader.pages[i].extract_text() or ""
            if page_text:
                pages_text.append(page_text)

        full_text = normalize_text(" ".join(pages_text))
        full_text = full_text[:MAX_TEXT_CHARS_PER_ASSET]

        readable = len(full_text) > 50
        return full_text, readable
    except Exception:
        return "", False


def save_debug_text(domain: str, asset_type: str, url: str, text: str) -> None:
    if not DEBUG_SAVE_TEXT:
        return

    os.makedirs("output/debug_step3", exist_ok=True)
    filename = f"{safe_filename(domain)}__{safe_filename(asset_type)}__{safe_filename(url)}.txt"
    path = os.path.join("output/debug_step3", filename)

    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ============================================================
# ANALISIS DE TEXTO
# ============================================================

CLAIM_CUE_PATTERNS = [
    r"\bsostenible[s]?\b",
    r"\bsustainab(le|ility)\b",
    r"\becol[oó]gic[ao]s?\b",
    r"\beco[\-\s]?friendly\b",
    r"\bverde[s]?\b",
    r"\brespetuos[oa] con el medio ambiente\b",
    r"\bmedio ambiente\b",
    r"\bresponsabilidad social\b",
    r"\brsc\b",
    r"\bcsr\b",
    r"\bimpacto positivo\b",
    r"\bneutr[oa] en carbono\b",
    r"\bcarbon neutral\b",
    r"\bhuella de carbono\b",
    r"\bemisiones\b",
    r"\bnet zero\b",
    r"\bcero emisiones\b",
]

STRONG_EVIDENCE_PATTERNS = [
    r"\biso\s*14001\b",
    r"\bemas\b",
    r"\bcertificad[oa]s?\b",
    r"\bcertification\b",
    r"\bauditor[ií]a\b",
    r"\baudit\b",
    r"\bmetodolog[ií]a\b",
    r"\bmethodology\b",
    r"\balcance\s*1\b",
    r"\balcance\s*2\b",
    r"\balcance\s*3\b",
    r"\bscope\s*1\b",
    r"\bscope\s*2\b",
    r"\bscope\s*3\b",
    r"\bdeclaraci[oó]n ambiental\b",
    r"\bpol[ií]tica ambiental\b",
]

METRIC_EVIDENCE_PATTERNS = [
    r"\bco2\b",
    r"\bghg\b",
    r"\bemisiones\b",
    r"\bhuella de carbono\b",
    r"\btoneladas?\b",
    r"\bkg\b",
    r"\bconsumo energ[eé]tico\b",
    r"\benerg[ií]a renovable\b",
    r"\b%\b",
]

DOCUMENT_EVIDENCE_PATTERNS = [
    r"\bmemoria\b",
    r"\binforme\b",
    r"\breport\b",
    r"\bdeclaraci[oó]n\b",
]

BULLET_SPLIT_PATTERN = r"\s*[•·▪◦●]+\s*"

def split_into_sentences(text: str) -> list[str]:
    # Segmentación simple y suficientemente buena para MVP
    raw_sentences = re.split(r"(?<=[\.\!\?\:;])\s+|\n+", text)
    sentences = [normalize_text(s) for s in raw_sentences]
    return [s for s in sentences if len(s) >= 20]


def clean_claim_candidate_text(text: str) -> str:
    text = normalize_text(text)
    text = re.sub(r"^[\-\–\—\:\;\,\.\s]+", "", text)
    text = re.sub(r"[\-\–\—\:\;\,\.\s]+$", "", text)
    return normalize_text(text)


def split_claim_candidate_fragments(sentence: str) -> list[str]:
    s = normalize_text(sentence)
    if not s:
        return []

    if re.search(BULLET_SPLIT_PATTERN, s):
        raw_parts = re.split(BULLET_SPLIT_PATTERN, s)
    else:
        raw_parts = [s]

    fragments = []
    for part in raw_parts:
        part = clean_claim_candidate_text(part)
        if len(part) < 20:
            continue
        if is_footer_or_navigation_sentence(part):
            continue
        fragments.append(part)

    return fragments or [clean_claim_candidate_text(s)]

def is_footer_or_navigation_sentence(sentence: str) -> bool:
    s = sentence.lower()

    footer_patterns = [
        "copyright",
        "©",
        "política de privacidad",
        "politica de privacidad",
        "política de cookies",
        "politica de cookies",
        "aviso legal",
        "inicio nosotros marcas contacto",
        "inicio",
        "contacto",
        "blog",
        "cookies",
        "privacidad",
        "avda",
        "avenida",
        "@",
    ]

    # si contiene varias señales de navegación/footer, fuera
    hits = sum(1 for p in footer_patterns if p in s)
    if hits >= 2:
        return True

    # teléfonos típicos
    if re.search(r"\b\d{3}[\s\-]?\d{2,3}[\s\-]?\d{2,3}\b", s):
        return True

    return False


def has_strong_evidence_signal(sentence: str) -> bool:
    return any(re.search(p, sentence, flags=re.IGNORECASE) for p in STRONG_EVIDENCE_PATTERNS)


def has_metric_evidence_signal(sentence: str) -> bool:
    return any(re.search(p, sentence, flags=re.IGNORECASE) for p in METRIC_EVIDENCE_PATTERNS)


def has_document_evidence_signal(sentence: str) -> bool:
    return any(re.search(p, sentence, flags=re.IGNORECASE) for p in DOCUMENT_EVIDENCE_PATTERNS)


def has_year(sentence: str) -> bool:
    return bool(re.search(r"\b20(1[8-9]|2[0-9]|3[0-5])\b", sentence))


def looks_like_generic_goal_sentence(sentence: str) -> bool:
    s = sentence.lower()

    generic_patterns = [
        "nuestro objetivo",
        "nuestros objetivos",
        "forma parte de nuestros objetivos",
        "alcanzar sus objetivos",
        "reto del siglo",
        "maximizar sus ventas",
        "alcanzar el éxito",
    ]

    return any(p in s for p in generic_patterns)


def classify_claim(sentence: str) -> str:
    s = sentence.lower()

    if "carbon" in s or "carbono" in s or "emisiones" in s or "net zero" in s:
        return "climate_claim"

    if "%" in s or re.search(r"\b\d+\b", s):
        return "specific_environmental_claim"

    if "sostenible" in s or "ecológico" in s or "eco" in s or "verde" in s:
        return "generic_environmental_claim"

    return "other_environmental_claim"


def extract_claims(text: str) -> list[ClaimCandidate]:
    sentences = split_into_sentences(text)
    found = []

    for sentence in sentences:
        fragments = split_claim_candidate_fragments(sentence)

        for fragment in fragments:
            lowered = fragment.lower()

            if any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in CLAIM_CUE_PATTERNS):
                found.append(fragment)

    # deduplicación simple
    unique = []
    seen = set()
    for s in found:
        key = s.lower()
        if key not in seen:
            seen.add(key)
            unique.append(s)

    return unique[:20]


def extract_evidence_signals(text: str) -> list[str]:
    sentences = split_into_sentences(text)
    found = []

    for sentence in sentences:
        s = sentence.strip()
        lowered = s.lower()

        # excluir footer, navegación y texto claramente inútil
        if is_footer_or_navigation_sentence(s):
            continue

        # excluir frases genéricas de objetivos si no tienen soporte técnico
        if looks_like_generic_goal_sentence(s) and not has_strong_evidence_signal(s):
            continue

        strong = has_strong_evidence_signal(s)
        metric = has_metric_evidence_signal(s)
        document = has_document_evidence_signal(s)
        year = has_year(s)

        # reglas de aceptación
        accepted = False

        if strong:
            accepted = True
        elif metric and year:
            accepted = True
        elif document and (metric or year):
            accepted = True

        if accepted:
            found.append(s)

    unique = []
    seen = set()
    for s in found:
        key = s.lower()
        if key not in seen:
            seen.add(key)
            unique.append(s)

    return unique[:20]
# ============================================================
# PROCESAMIENTO PRINCIPAL
# ============================================================

def analyze_asset(asset: AssetRow) -> tuple[AnalyzedAsset, list[ClaimCandidate]]:
    print(f"[INFO] Analizando {asset.asset_type} -> {asset.url}")

    text = ""
    readable = False
    extraction_method = "failed"

    if asset.asset_type == "pdf" or is_probably_pdf(asset.url):
        content, status, source = fetch_pdf_with_fallback(asset.url)
        if content:
            text, readable = extract_text_from_pdf_bytes(content)
            extraction_method = f"pdf_{source}"
    else:
        html, status, source = fetch_html_with_fallback(asset.url)
        if html:
            text = extract_visible_text_from_html(html)
            readable = len(text) > 50
            extraction_method = f"html_{source}"

    if readable:
        save_debug_text(asset.domain, asset.asset_type, asset.url, text)

    claims_text = extract_claims(text) if readable else []
    evidence_text = extract_evidence_signals(text) if readable else []

    analyzed = AnalyzedAsset(
        sector=asset.sector,
        location=asset.location,
        domain=asset.domain,
        asset_type=asset.asset_type,
        url=asset.url,
        readable=readable,
        extraction_method=extraction_method,
        text_length=len(text),
        claim_count=len(claims_text),
        evidence_signal_count=len(evidence_text),
        top_claims=" | ".join(claims_text[:5]),
        top_evidence_signals=" | ".join(evidence_text[:5]),
    )

    claim_candidates = []
    for claim in claims_text:
        claim_candidates.append(
            ClaimCandidate(
                sector=asset.sector,
                location=asset.location,
                domain=asset.domain,
                asset_type=asset.asset_type,
                url=asset.url,
                claim_type=classify_claim(claim),
                claim_text=claim,
            )
        )

    return analyzed, claim_candidates


def run_analysis(rows: list[AssetRow]) -> tuple[list[AnalyzedAsset], list[ClaimCandidate]]:
    analyzed_assets = []
    claim_candidates = []

    for asset in rows:
        random_sleep()
        analyzed, claims = analyze_asset(asset)
        analyzed_assets.append(analyzed)
        claim_candidates.extend(claims)

    return analyzed_assets, claim_candidates


# ============================================================
# SALIDA
# ============================================================

def save_analyzed_assets_csv(rows: list[AnalyzedAsset], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "asset_type",
            "url",
            "readable",
            "extraction_method",
            "text_length",
            "claim_count",
            "evidence_signal_count",
            "top_claims",
            "top_evidence_signals",
        ])

        for r in rows:
            writer.writerow([
                r.sector,
                r.location,
                r.domain,
                r.asset_type,
                r.url,
                r.readable,
                r.extraction_method,
                r.text_length,
                r.claim_count,
                r.evidence_signal_count,
                r.top_claims,
                r.top_evidence_signals,
            ])


def save_claim_candidates_csv(rows: list[ClaimCandidate], path: str) -> None:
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
            ])


def save_analyzed_assets_json(rows: list[AnalyzedAsset], path: str) -> None:
    data = [
        {
            "sector": r.sector,
            "location": r.location,
            "domain": r.domain,
            "asset_type": r.asset_type,
            "url": r.url,
            "readable": r.readable,
            "extraction_method": r.extraction_method,
            "text_length": r.text_length,
            "claim_count": r.claim_count,
            "evidence_signal_count": r.evidence_signal_count,
            "top_claims": r.top_claims,
            "top_evidence_signals": r.top_evidence_signals,
        }
        for r in rows
    ]

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================
# MAIN
# ============================================================

def main():
    if not os.path.exists(INPUT_CSV):
        raise FileNotFoundError(f"No existe el archivo: {INPUT_CSV}")

    all_assets = read_assets(INPUT_CSV)
    selected_assets = select_assets_for_analysis(all_assets)

    print(f"[INFO] Assets seleccionados para análisis: {len(selected_assets)}")

    analyzed_assets, claim_candidates = run_analysis(selected_assets)

    save_analyzed_assets_csv(analyzed_assets, OUTPUT_ASSETS_CSV)
    save_claim_candidates_csv(claim_candidates, OUTPUT_CLAIMS_CSV)
    save_analyzed_assets_json(analyzed_assets, OUTPUT_ASSETS_JSON)

    print(f"\nOK. Archivo generado: {OUTPUT_ASSETS_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_CLAIMS_CSV}")
    print(f"OK. Archivo generado: {OUTPUT_ASSETS_JSON}")
    print(f"Assets analizados: {len(analyzed_assets)}")
    print(f"Claims detectados: {len(claim_candidates)}")


if __name__ == "__main__":
    main()