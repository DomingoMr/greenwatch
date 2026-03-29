from __future__ import annotations

import truststore
truststore.inject_into_ssl()

import base64
import csv
import json
import os
import random
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


# ============================================================
# CONFIGURACION
# ============================================================

INPUT_CSV = "output/company_candidates.csv"
OUTPUT_CSV = "output/relevant_assets.csv"
OUTPUT_JSON = "output/relevant_assets.json"

ZYTE_API_URL = "https://api.zyte.com/v1/extract"
REQUEST_TIMEOUT = 25

TEST_MODE = True
TEST_MAX_DOMAINS = 3              # en test, solo 3 dominios
TEST_MAX_INTERNAL_LINKS = 30      # max links internos analizados por página
TEST_MAX_RELEVANT_PAGES = 5       # max páginas relevantes visitadas por dominio
ENABLE_ZYTE_BROWSER = False       # de momento no
DEBUG_SAVE_HTML = True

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
class DomainRow:
    sector: str
    location: str
    domain: str
    sample_url: str


@dataclass
class Asset:
    sector: str
    location: str
    domain: str
    asset_type: str          # homepage | relevant_page | pdf | contact_page
    url: str
    anchor_text: str
    source_url: str
    relevance_score: int


# ============================================================
# UTILIDADES
# ============================================================

def random_sleep(min_seconds: float = 0.8, max_seconds: float = 1.8) -> None:
    time.sleep(random.uniform(min_seconds, max_seconds))


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def get_root_domain_from_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower().strip()

    if not host:
        return ""

    host = host.split("@")[-1]
    host = host.split(":")[0]

    if host.startswith("www."):
        host = host[4:]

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


def is_same_domain(base_domain: str, url: str) -> bool:
    return get_root_domain_from_url(url) == base_domain


def clean_url(url: str) -> str:
    if not url:
        return ""

    # eliminar fragmentos
    parsed = urlparse(url)
    cleaned = parsed._replace(fragment="").geturl()

    # quitar slash final salvo raíz
    if cleaned.endswith("/") and len(parsed.path) > 1:
        cleaned = cleaned[:-1]

    return cleaned


def safe_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text)[:120]


def score_link(url: str, anchor_text: str) -> tuple[int, str]:
    """
    Puntúa el interés del enlace para el caso de uso.
    Devuelve (score, tipo_sugerido)
    """
    u = (url or "").lower()
    a = (anchor_text or "").lower()

    score = 0
    suggested_type = "relevant_page"

    # PDFs
    if u.endswith(".pdf"):
        score += 25
        suggested_type = "pdf"

    # señales fuertes de sostenibilidad
    strong_terms = [
        "sostenibilidad",
        "sustainability",
        "esg",
        "impacto",
        "impact",
        "medio-ambiente",
        "medio_ambiente",
        "medio ambiente",
        "environment",
        "csr",
        "rsc",
        "responsabilidad-social",
        "responsabilidad social",
    ]

    # señales corporativas útiles
    medium_terms = [
        "about",
        "empresa",
        "company",
        "quienes-somos",
        "quienes somos",
        "sobre-nosotros",
        "sobre nosotros",
        "nosotros",
        "corporate",
    ]

    # contacto
    contact_terms = [
        "contacto",
        "contact",
        "contact-us",
        "contact us",
    ]

    for term in strong_terms:
        if term in u:
            score += 18
        if term in a:
            score += 12

    for term in medium_terms:
        if term in u:
            score += 8
        if term in a:
            score += 5

    for term in contact_terms:
        if term in u:
            score += 14
            suggested_type = "contact_page"
        if term in a:
            score += 10
            suggested_type = "contact_page"

    # nombre de documentos interesantes
    pdf_name_terms = [
        "memoria",
        "report",
        "informe",
        "plan",
        "politica",
        "policy",
        "declaracion",
        "statement",
    ]
    for term in pdf_name_terms:
        if term in u:
            score += 6

    # penalizaciones de ruido
    bad_terms = [
        "login",
        "carrito",
        "cart",
        "wishlist",
        "producto",
        "product",
        "shop",
        "store",
        "categoria",
        "category",
        "blog",
        "noticias",
        "news",
        "faq",
        "privacy",
        "cookies",
        "aviso-legal",
        "legal",
        "terms",
    ]
    for term in bad_terms:
        if term in u:
            score -= 6

    return score, suggested_type


# ============================================================
# ENTRADA
# ============================================================

def read_company_candidates(csv_path: str) -> list[DomainRow]:
    rows = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sector = (row.get("sector") or "").strip()
            location = (row.get("location") or "").strip()
            domain = (row.get("domain") or "").strip()
            sample_url = (row.get("sample_url") or "").strip()

            if sector and location and domain:
                if not sample_url:
                    sample_url = f"https://{domain}"
                rows.append(DomainRow(
                    sector=sector,
                    location=location,
                    domain=domain,
                    sample_url=sample_url,
                ))
    return rows


# ============================================================
# PETICIONES
# ============================================================

def fetch_direct(url: str) -> tuple[str, int, str]:
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=REQUEST_TIMEOUT,
        allow_redirects=True,
    )
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    return response.text, response.status_code, str(response.url)


def fetch_via_zyte_http(url: str) -> tuple[str, int, str]:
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
    body = base64.b64decode(body_b64).decode("utf-8", errors="replace")
    status_code = data.get("statusCode", 200)
    final_url = data.get("url", url)
    return body, status_code, final_url


def fetch_via_zyte_browser(url: str) -> tuple[str, int, str]:
    api_key = os.environ.get("ZYTE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("No existe ZYTE_API_KEY.")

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
    final_url = data.get("url", url)
    return html, status_code, final_url


def fetch_html_with_fallback(url: str) -> tuple[str, int, str, str]:
    """
    Devuelve: html, status_code, final_url, source
    """
    try:
        html, status, final_url = fetch_direct(url)
        if html and not is_blocked_html(html, status):
            return html, status, final_url, "direct"
    except Exception:
        pass

    try:
        html, status, final_url = fetch_via_zyte_http(url)
        if html and not is_blocked_html(html, status):
            return html, status, final_url, "zyte_http"
    except Exception:
        pass

    if ENABLE_ZYTE_BROWSER:
        try:
            html, status, final_url = fetch_via_zyte_browser(url)
            if html:
                return html, status, final_url, "zyte_browser"
        except Exception:
            pass

    return "", 0, url, "failed"


# ============================================================
# EXTRACCION DE ENLACES
# ============================================================

def extract_internal_links(base_domain: str, source_url: str, html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    links = []
    seen = set()

    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        anchor_text = normalize_text(a.get_text(" ", strip=True))

        if not href:
            continue

        absolute_url = urljoin(source_url, href)
        absolute_url = clean_url(absolute_url)

        if not absolute_url.startswith("http"):
            continue

        if not is_same_domain(base_domain, absolute_url):
            continue

        if absolute_url in seen:
            continue

        seen.add(absolute_url)

        score, suggested_type = score_link(absolute_url, anchor_text)

        links.append({
            "url": absolute_url,
            "anchor_text": anchor_text,
            "score": score,
            "suggested_type": suggested_type,
            "source_url": source_url,
        })

    # ordenar por score descendente
    links.sort(key=lambda x: (-x["score"], x["url"]))

    if TEST_MODE:
        return links[:TEST_MAX_INTERNAL_LINKS]
    return links


def save_debug_html(domain: str, label: str, html: str) -> None:
    if not DEBUG_SAVE_HTML:
        return

    os.makedirs("output/debug_step2", exist_ok=True)
    filename = f"{safe_filename(domain)}__{safe_filename(label)}.html"
    path = os.path.join("output/debug_step2", filename)

    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


# ============================================================
# PROCESAMIENTO POR DOMINIO
# ============================================================

def process_domain(row: DomainRow) -> list[Asset]:
    assets: list[Asset] = []
    base_url = row.sample_url or f"https://{row.domain}"
    base_domain = row.domain

    print(f"\n=== Procesando dominio: {row.domain} ===")

    homepage_html, homepage_status, homepage_final_url, homepage_source = fetch_html_with_fallback(base_url)
    print(f"[INFO] homepage source={homepage_source} status={homepage_status} final_url={homepage_final_url}")

    if not homepage_html:
        print(f"[WARN] No se pudo descargar homepage de {row.domain}")
        return assets

    save_debug_html(row.domain, "homepage", homepage_html)

    # Registrar homepage
    assets.append(Asset(
        sector=row.sector,
        location=row.location,
        domain=row.domain,
        asset_type="homepage",
        url=homepage_final_url,
        anchor_text="homepage",
        source_url=homepage_final_url,
        relevance_score=0,
    ))

    homepage_links = extract_internal_links(base_domain, homepage_final_url, homepage_html)

    # Guardar PDFs y páginas relevantes de homepage
    relevant_pages_to_visit = []
    seen_asset_urls = {homepage_final_url}

    for link in homepage_links:
        if link["score"] <= 0:
            continue

        asset_type = link["suggested_type"]

        if is_probably_pdf(link["url"]):
            asset_type = "pdf"

        if link["url"] not in seen_asset_urls:
            seen_asset_urls.add(link["url"])
            assets.append(Asset(
                sector=row.sector,
                location=row.location,
                domain=row.domain,
                asset_type=asset_type,
                url=link["url"],
                anchor_text=link["anchor_text"],
                source_url=link["source_url"],
                relevance_score=link["score"],
            ))

        if asset_type in {"relevant_page", "contact_page"} and link["score"] >= 8:
            relevant_pages_to_visit.append(link)

    # Visitar solo las mejores páginas relevantes
    relevant_pages_to_visit.sort(key=lambda x: (-x["score"], x["url"]))
    relevant_pages_to_visit = relevant_pages_to_visit[:TEST_MAX_RELEVANT_PAGES if TEST_MODE else 8]

    visited_pages = set()

    for page in relevant_pages_to_visit:
        if page["url"] in visited_pages:
            continue

        visited_pages.add(page["url"])
        random_sleep()

        html, status, final_url, source = fetch_html_with_fallback(page["url"])
        print(f"[INFO] page source={source} status={status} url={page['url']}")

        if not html:
            continue

        save_debug_html(row.domain, page["url"], html)

        sub_links = extract_internal_links(base_domain, final_url, html)

        for link in sub_links:
            if link["score"] <= 0:
                continue

            asset_type = link["suggested_type"]
            if is_probably_pdf(link["url"]):
                asset_type = "pdf"

            if link["url"] in seen_asset_urls:
                continue

            seen_asset_urls.add(link["url"])
            assets.append(Asset(
                sector=row.sector,
                location=row.location,
                domain=row.domain,
                asset_type=asset_type,
                url=link["url"],
                anchor_text=link["anchor_text"],
                source_url=link["source_url"],
                relevance_score=link["score"],
            ))

    # deduplicación final
    unique = {}
    for asset in assets:
        key = (asset.domain, asset.asset_type, asset.url)
        if key not in unique:
            unique[key] = asset
        else:
            # nos quedamos con el score más alto
            if asset.relevance_score > unique[key].relevance_score:
                unique[key] = asset

    result = list(unique.values())
    result.sort(key=lambda x: (x.domain, -x.relevance_score, x.asset_type, x.url))
    return result


# ============================================================
# SALIDA
# ============================================================

def save_assets_csv(assets: list[Asset], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sector",
            "location",
            "domain",
            "asset_type",
            "url",
            "anchor_text",
            "source_url",
            "relevance_score",
        ])

        for a in assets:
            writer.writerow([
                a.sector,
                a.location,
                a.domain,
                a.asset_type,
                a.url,
                a.anchor_text,
                a.source_url,
                a.relevance_score,
            ])


def save_assets_json(assets: list[Asset], path: str) -> None:
    data = [
        {
            "sector": a.sector,
            "location": a.location,
            "domain": a.domain,
            "asset_type": a.asset_type,
            "url": a.url,
            "anchor_text": a.anchor_text,
            "source_url": a.source_url,
            "relevance_score": a.relevance_score,
        }
        for a in assets
    ]

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================
# MAIN
# ============================================================

def main():
    if not os.path.exists(INPUT_CSV):
        raise FileNotFoundError(f"No existe el archivo: {INPUT_CSV}")

    rows = read_company_candidates(INPUT_CSV)
    if not rows:
        raise ValueError("No hay dominios válidos en el CSV de entrada.")

    if TEST_MODE:
        rows = rows[:TEST_MAX_DOMAINS]

    all_assets: list[Asset] = []

    for row in rows:
        random_sleep()
        assets = process_domain(row)
        all_assets.extend(assets)

    save_assets_csv(all_assets, OUTPUT_CSV)
    save_assets_json(all_assets, OUTPUT_JSON)

    print(f"\nOK. Archivo CSV generado: {OUTPUT_CSV}")
    print(f"OK. Archivo JSON generado: {OUTPUT_JSON}")
    print(f"Assets totales: {len(all_assets)}")


if __name__ == "__main__":
    main()