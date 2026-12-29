import json
import os
import urllib.error
import urllib.request
from typing import Iterable

_CLIENT_CACHE: dict[str, str] = {}


def _deterministic_normalize(client: str) -> str:
    low = client.strip().lower()
    if "hutchison" in low or low == "hph":
        return "Hutchison Ports"
    if "watson" in low or low == "asw":
        return "A.S. WATSON"
    if "dfi" in low:
        return "DFI Retail Group"
    if "wipro" in low:
        return "WIPRO"
    return client.strip()


def normalize_clients_with_groq(clients: Iterable[str]) -> dict[str, str]:
    """Normalize raw client names using Groq Cloud API when GROQ_API_KEY is set, with deterministic fallback."""
    unique_raw = sorted({c.strip() for c in clients if c and c.strip()})
    result: dict[str, str] = {}
    uncached: list[str] = []

    for c in unique_raw:
        if c in _CLIENT_CACHE:
            result[c] = _CLIENT_CACHE[c]
        else:
            uncached.append(c)

    if not uncached:
        return result

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        for c in uncached:
            norm = _deterministic_normalize(c)
            _CLIENT_CACHE[c] = norm
            result[c] = norm
        return result

    model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
    prompt = (
        "Normalize these client names into canonical company names by merging plural/singular or "
        "minor spelling variants (e.g. 'Hutchison Port' and 'Hutchison Ports' -> 'Hutchison Ports'). "
        "Return ONLY a JSON object mapping each input string to its canonical name.\n"
        f"Inputs: {json.dumps(uncached)}"
    )
    payload = json.dumps({
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        mapping = json.loads(content)
        for c in uncached:
            norm = str(mapping.get(c) or _deterministic_normalize(c)).strip()
            _CLIENT_CACHE[c] = norm
            result[c] = norm
    except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
        for c in uncached:
            norm = _deterministic_normalize(c)
            _CLIENT_CACHE[c] = norm
            result[c] = norm

    return result
