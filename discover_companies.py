from __future__ import annotations

import truststore
truststore.inject_into_ssl()

import base64
import csv
import os
import random
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup


# ============================================================
# CONFIGURACION
# ============================================================

SEARCH_ENGINE_URL = "https://duckduckgo.com/html/"
ZYTE_API_URL = "https://api.zyte.com/v1/extract"
REQUEST_TIMEOUT = 25

TEST_MODE = True
TEST_MAX_QUERIES = 2
TEST_MAX_RESULTS_PER_QUERY = 5
ENRICH_HOMEPAGE = False
ENABLE_ZYTE_BROWSER = False
DEBUG_SEARCH_HTML = True

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}

BLOCKED_DOMAINS = {
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "x.com",
    "twitter.com",
    "youtube.com",
    "tiktok.com",
    "wikipedia.org",
    "elpais.com",
    "elmundo.es",
    "expansion.com",
    "europa.eu",
    "boe.es",
    "google.com",
    "bing.com",
    "duckduckgo.com",
    "yelp.com",
    "tripadvisor.com",
    "amazon.es",
    "amazon.com",
    "pinterest.com",
    "indeed.com",
    "infojobs.net",
    "europages.es",
    "europages.com",
    "kompass.com",
    "einforma.com",
    "axesor.es",

    # nuevos bloqueos observados en tu test
    "paginasamarillas.es",
    "infoisinfo.es",
    "cylex.es",
    "informa.es",
    "eleconomista.es",
    "murcia10.es",
    "repuebla.me",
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

COMMON_SECOND_LEVEL_SUFFIXES = {
    "co.uk",
    "org.uk",
    "gov.uk",
    "ac.uk",
    "com.es",
    "org.es",
    "gob.es",
}


# ============================================================
# MODELO
# ============================================================

@dataclass
class Candidate:
    sector: str
    location: str
    domain: str
    sample_url: str
    sample_title: str
    query_hits: int = 0
    best_rank: int = 999
    matched_queries: set[str] = field(default_factory=set)
    homepage_title: str = ""


# ============================================================
# UTILIDADES
# ============================================================

def random_sleep(min_seconds: float = 1.0, max_seconds: float = 2.0) -> None:
    time.sleep(random.uniform(min_seconds, max_seconds))


def read_seeds(csv_path: str) -> list[dict]:
    rows = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sector = (row.get("sector") or "").strip()
            location = (row.get("location") or "").strip()
            if sector and location:
                rows.append({"sector": sector, "location": location})
    return rows


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def extract_actual_url(url: str) -> str:
    if not url:
        return ""

    parsed = urlparse(url)
    query_params = parse_qs(parsed.query)

    if "uddg" in query_params:
        return unquote(query_params["uddg"][0])

    return url


def get_root_domain(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower().strip()

    if not host:
        return ""

    host = host.split("@")[-1]
    host = host.split(":")[0]

    if host.startswith("www."):
        host = host[4:]

    for suffix in COMMON_SECOND_LEVEL_SUFFIXES:
        if host.endswith("." + suffix):
            parts = host.split(".")
            if len(parts) >= 3:
                return ".".join(parts[-3:])

    parts = host.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])

    return host


def is_probably_pdf(url: str) -> bool:
    return url.lower().endswith(".pdf")


def is_blocked_html(text: str, status_code: int) -> bool:
    if status_code in {403, 429, 503}:
        return True

    lowered = (text or "").lower()
    return any(pattern in lowered for pattern in BLOCK_PATTERNS)


def is_good_candidate_domain(domain: str) -> bool:
    if not domain:
        return False

    if domain in BLOCKED_DOMAINS:
        return False

    blocked_suffixes = (".gov", ".gob.es", ".edu", ".ac.uk")
    if domain.endswith(blocked_suffixes):
        return False

        
    return True

def is_low_quality_result(url: str, title: str) -> bool:
    """
    Detecta resultados que suelen ser directorios, listicles o páginas agregadoras.
    """
    u = (url or "").lower()
    t = (title or "").lower()

    bad_url_patterns = [
        "/busqueda/",
        "/directorio/",
        "/directory/",
        "/post/",
        "/tag/",
        "/category/",
        "/tiendas-",
        "/mejores-",
    ]

    bad_title_patterns = [
        "las 10 mejores",
        "los 10 mejores",
        "las mejores",
        "los mejores",
        "páginas amarillas",
        "paginas amarillas",
        "guía de",
        "guia de",
        "directorio",
        "busqueda",
    ]

    if any(p in u for p in bad_url_patterns):
        return True

    if any(p in t for p in bad_title_patterns):
        return True

    return False

def build_queries(sector: str, location: str) -> list[str]:
    queries = [
        f"{sector} {location}",
        f"{sector} empresas {location}",
        f"{sector} fabricantes {location}",
        f"site:.es {sector} {location}",
        f"{sector} marca {location}",
    ]

    seen = set()
    result = []
    for q in queries:
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            result.append(q)
    return result


# ============================================================
# PETICIONES
# ============================================================

def fetch_direct(url: str) -> tuple[str, int]:
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=REQUEST_TIMEOUT,
        allow_redirects=True,
    )
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    return response.text, response.status_code


def fetch_via_zyte_http(url: str) -> tuple[str, int]:
    api_key = os.environ.get("ZYTE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("No existe ZYTE_API_KEY en las variables de entorno.")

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
    body = base64.b64decode(body_b64).decode("utf-8", errors="replace")
    status_code = data.get("statusCode", 200)
    return body, status_code


def fetch_via_zyte_browser(url: str) -> tuple[str, int]:
    api_key = os.environ.get("ZYTE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("No existe ZYTE_API_KEY en las variables de entorno.")

    payload = {
        "url": url,
        "browserHtml": True,
    }

    response = requests.post(
        ZYTE_API_URL,
        auth=(api_key, ""),
        json=payload,
        timeout=90,
    )
    response.raise_for_status()
    data = response.json()

    html = data.get("browserHtml", "")
    status_code = data.get("statusCode", 200)
    return html, status_code


def fetch_html_with_fallback(url: str) -> tuple[str, int, str]:
    try:
        html, status = fetch_direct(url)
        print(f"[DEBUG] direct OK url={url} status={status} html_len={len(html)}")
        if html and not is_blocked_html(html, status):
            return html, status, "direct"
        print(f"[DEBUG] direct BLOCKED/EMPTY url={url} status={status}")
    except Exception as e:
        print(f"[DEBUG] direct ERROR url={url} error={repr(e)}")

    try:
        html, status = fetch_via_zyte_http(url)
        print(f"[DEBUG] zyte_http OK url={url} status={status} html_len={len(html)}")
        if html and not is_blocked_html(html, status):
            return html, status, "zyte_http"
        print(f"[DEBUG] zyte_http BLOCKED/EMPTY url={url} status={status}")
    except Exception as e:
        print(f"[DEBUG] zyte_http ERROR url={url} error={repr(e)}")

    if ENABLE_ZYTE_BROWSER:
        try:
            html, status = fetch_via_zyte_browser(url)
            print(f"[DEBUG] zyte_browser OK url={url} status={status} html_len={len(html)}")
            if html:
                return html, status, "zyte_browser"
            print(f"[DEBUG] zyte_browser EMPTY url={url} status={status}")
        except Exception as e:
            print(f"[DEBUG] zyte_browser ERROR url={url} error={repr(e)}")

    return "", 0, "failed"


# ============================================================
# PARSEO DE RESULTADOS
# ============================================================

def parse_search_results(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    filtered = []
    seen_domains = set()

    result_blocks = soup.select("div.result")
    print(f"[DEBUG] bloques de resultado encontrados: {len(result_blocks)}")

    for block in result_blocks:
        classes = block.get("class", [])

        # Saltar anuncios
        if any("result--ad" == c for c in classes):
            continue

        a = block.select_one("a.result__a")
        if not a:
            continue

        href = a.get("href", "").strip()
        title = normalize_text(a.get_text(" ", strip=True))

        if not href:
            continue

        actual_url = extract_actual_url(href)

        if actual_url.startswith("//"):
            actual_url = "https:" + actual_url

        if not actual_url.startswith("http"):
            continue

        if is_probably_pdf(actual_url):
            continue

        domain = get_root_domain(actual_url)
        if not is_good_candidate_domain(domain):
            continue

        if is_low_quality_result(actual_url, title):
            continue

        if domain in seen_domains:
            continue

        seen_domains.add(domain)

        filtered.append({
            "url": actual_url,
            "title": title,
            "domain": domain,
        })

    print(f"[DEBUG] candidatos válidos: {len(filtered)}")

    limit = TEST_MAX_RESULTS_PER_QUERY if TEST_MODE else 10
    return filtered[:limit]

def search_query(query: str) -> list[dict]:
    params = {
        "q": query,
        "kl": "es-es",
    }
    url = f"{SEARCH_ENGINE_URL}?{urlencode(params)}"

    html, status, source = fetch_html_with_fallback(url)

    if not html:
        print(f"[WARN] No se pudo descargar la búsqueda: {query}")
        return []

    if DEBUG_SEARCH_HTML:
        os.makedirs("output/debug", exist_ok=True)
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", query)[:80]
        debug_path = f"output/debug/search_{safe_name}.html"
        with open(debug_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"[DEBUG] HTML guardado en: {debug_path}")

    results = parse_search_results(html)

    print(f"[INFO] query={query!r} source={source} status={status} results={len(results)}")
    for idx, item in enumerate(results[:5], start=1):
        print(f"  [{idx}] {item['domain']} -> {item['url']}")

    return results


# ============================================================
# HOMEPAGE
# ============================================================

def extract_html_title(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return normalize_text(title)


def fetch_homepage_title(domain: str) -> str:
    if not domain:
        return ""

    for scheme in ("https", "http"):
        url = f"{scheme}://{domain}"
        html, status, source = fetch_html_with_fallback(url)
        if html:
            title = extract_html_title(html)
            if title:
                print(f"[INFO] homepage {domain} via={source} status={status}")
                return title
    return ""


# ============================================================
# PIPELINE
# ============================================================

def discover_companies(seeds: list[dict]) -> list[Candidate]:
    by_key: dict[tuple[str, str, str], Candidate] = {}

    for seed in seeds:
        sector = seed["sector"]
        location = seed["location"]

        print(f"\n=== Descubriendo empresas para sector={sector} | location={location} ===")

        queries = build_queries(sector, location)
        if TEST_MODE:
            queries = queries[:TEST_MAX_QUERIES]

        for query in queries:
            random_sleep()

            try:
                results = search_query(query)
            except Exception as e:
                print(f"[ERROR] Falló la query {query!r}: {e}")
                continue

            for rank, item in enumerate(results, start=1):
                domain = item["domain"]
                key = (sector, location, domain)

                if key not in by_key:
                    by_key[key] = Candidate(
                        sector=sector,
                        location=location,
                        domain=domain,
                        sample_url=item["url"],
                        sample_title=item["title"],
                        query_hits=0,
                        best_rank=rank,
                    )

                candidate = by_key[key]
                candidate.query_hits += 1
                candidate.best_rank = min(candidate.best_rank, rank)
                candidate.matched_queries.add(query)

    if ENRICH_HOMEPAGE:
        print("\n=== Enriqueciendo candidatos con título de homepage ===")
        for candidate in by_key.values():
            random_sleep()
            candidate.homepage_title = fetch_homepage_title(candidate.domain)

    candidates = list(by_key.values())
    candidates.sort(key=lambda x: (-x.query_hits, x.best_rank, x.domain))
    return candidates


def save_candidates(candidates: list[Candidate], output_csv: str) -> None:
    os.makedirs(os.path.dirname(output_csv), exist_ok=True)

    with open(output_csv, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "sample_url",
            "sample_title",
            "query_hits",
            "best_rank",
            "matched_queries",
            "homepage_title",
        ])

        for c in candidates:
            writer.writerow([
                c.sector,
                c.location,
                c.domain,
                c.sample_url,
                c.sample_title,
                c.query_hits,
                c.best_rank,
                " | ".join(sorted(c.matched_queries)),
                c.homepage_title,
            ])


def main():
    input_csv = "input/seeds.csv"
    output_csv = "output/company_candidates.csv"

    if not os.path.exists(input_csv):
        raise FileNotFoundError(f"No existe el archivo de entrada: {input_csv}")

    seeds = read_seeds(input_csv)
    if not seeds:
        raise ValueError("No hay filas válidas en input/seeds.csv")

    candidates = discover_companies(seeds)
    save_candidates(candidates, output_csv)

    print(f"\nOK. Archivo generado: {output_csv}")
    print(f"Candidatos totales: {len(candidates)}")


if __name__ == "__main__":
    main()