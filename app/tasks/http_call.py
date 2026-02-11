"""
http_call_task — makes an HTTP request (tests external failure + retries).
payload: {"url": "https://httpbin.org/get", "method": "GET", "timeout": 10}
"""

import httpx


def execute(payload: dict) -> dict:
    """Perform an HTTP request and return status + truncated body."""
    url = payload.get("url")
    if not url:
        raise ValueError("payload must include 'url'")

    method = payload.get("method", "GET").upper()
    timeout = payload.get("timeout", 10)
    headers = payload.get("headers", {})
    body = payload.get("body", None)

    with httpx.Client(timeout=timeout) as client:
        response = client.request(method, url, headers=headers, json=body)
        response.raise_for_status()

    return {
        "status_code": response.status_code,
        "body_preview": response.text[:500],
    }
