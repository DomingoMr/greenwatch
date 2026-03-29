import os
import base64
import requests

ZYTE_API_URL = "https://api.zyte.com/v1/extract"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}

TEST_URLS = [
    "https://duckduckgo.com/?q=cosmetica+Murcia&kl=es-es",
    "https://duckduckgo.com/?q=cosmetica+empresas+Murcia&kl=es-es",
    "https://example.com",
]


def test_direct(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=25, allow_redirects=True)
        print(f"[DIRECT] url={url}")
        print(f"  status={r.status_code}")
        print(f"  final_url={r.url}")
        print(f"  len={len(r.text)}")
        print(f"  first_300={r.text[:300]!r}")
    except Exception as e:
        print(f"[DIRECT] url={url}")
        print(f"  ERROR={repr(e)}")


def test_zyte_http(url: str):
    api_key = os.environ.get("ZYTE_API_KEY", "").strip()
    if not api_key:
        print("[ZYTE_HTTP] No existe ZYTE_API_KEY")
        return

    payload = {
        "url": url,
        "httpResponseBody": True,
        "httpResponseHeaders": True,
    }

    try:
        r = requests.post(
            ZYTE_API_URL,
            auth=(api_key, ""),
            json=payload,
            timeout=60,
        )
        print(f"[ZYTE_HTTP] url={url}")
        print(f"  api_status={r.status_code}")
        print(f"  body_first_500={r.text[:500]!r}")

        r.raise_for_status()
        data = r.json()

        body = base64.b64decode(data.get("httpResponseBody", "")).decode("utf-8", errors="replace")
        print(f"  target_status={data.get('statusCode')}")
        print(f"  len={len(body)}")
        print(f"  first_300={body[:300]!r}")
    except Exception as e:
        print(f"[ZYTE_HTTP] url={url}")
        print(f"  ERROR={repr(e)}")


if __name__ == "__main__":
    for url in TEST_URLS:
        print("\n" + "=" * 80)
        test_direct(url)
        print("-" * 80)
        test_zyte_http(url)