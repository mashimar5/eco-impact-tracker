"""HTTP client for the PLM service. The only way the tracker reads PLM data."""

from __future__ import annotations

from urllib.parse import quote

import httpx


class PLMError(RuntimeError):
    """PLM answered with an error."""


class PLMNotFound(PLMError):
    """PLM has no such ECO or part."""


class PLMUnavailable(PLMError):
    """PLM could not be reached."""


class PLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        http: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        if http is None:
            if not base_url:
                raise ValueError("base_url or http is required")
            # retries= covers connection failures only; HTTP errors are not retried.
            http = httpx.Client(base_url=base_url, timeout=timeout, transport=httpx.HTTPTransport(retries=2))
        self._http = http
        self._headers = {"X-API-Key": api_key} if api_key else {}

    def _get(self, path: str, params: dict | None = None):
        try:
            response = self._http.get(path, params=params, headers=self._headers)
        except httpx.HTTPError as exc:
            raise PLMUnavailable(f"PLM API unreachable: {exc}") from exc
        if response.status_code == 404:
            raise PLMNotFound(_detail(response))
        if response.status_code >= 400:
            raise PLMError(f"PLM API returned {response.status_code} for {path}: {_detail(response)}")
        return response.json()

    def list_ecos(self, statuses: list[str] | None = None) -> list[dict]:
        return self._get("/ecos", {"status": statuses} if statuses else None)

    def get_eco(self, eco_number: str) -> dict:
        """ECO header plus affected items."""
        return self._get(f"/ecos/{quote(eco_number, safe='')}")

    def where_used(self, part_number: str) -> list[dict]:
        """Every assembly that consumes the part, at any level, with extended qty-per."""
        return self._get(f"/parts/{quote(part_number, safe='')}/where-used")["assemblies"]

    def close(self) -> None:
        self._http.close()


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text[:200]
