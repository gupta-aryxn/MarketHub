"""Provider clients for reverse-shipment integrations."""

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class ShippingProviderError(RuntimeError):
    """A provider operation failed or returned an unusable response."""


class ShiprocketProvider:
    """Minimal Shiprocket reverse-shipment client; credentials stay server-side."""

    def __init__(self) -> None:
        self._email = os.getenv("SHIPROCKET_EMAIL", "").strip()
        self._password = os.getenv("SHIPROCKET_PASSWORD", "")
        self._base_url = os.getenv(
            "SHIPROCKET_API_BASE_URL",
            "https://apiv2.shiprocket.in/v1/external",
        ).rstrip("/")
        self._token: str | None = None
        if not self._email or not self._password:
            raise ShippingProviderError(
                "Shiprocket credentials are not configured; manual pickup remains available."
            )

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        authenticated: bool = True,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        encoded_body = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            encoded_body = json.dumps(body).encode("utf-8")
        if authenticated:
            headers["Authorization"] = f"Bearer {self._get_token()}"

        target_url = f"{self._base_url}/{path.lstrip('/')}"
        if urlparse(target_url).scheme not in ("http", "https"):
            raise ShippingProviderError("Unsupported URL scheme for Shiprocket API")
        request = Request(
            target_url,
            data=encoded_body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=20) as response:
                response_body = response.read()
                decoded = json.loads(response_body) if response_body else {}
        except HTTPError as exc:
            message = self._read_error(exc)
            if authenticated and exc.code == 401:
                self._token = None
            raise ShippingProviderError(
                f"Shiprocket returned HTTP {exc.code}: {message}"
            ) from exc
        except URLError as exc:
            raise ShippingProviderError(
                f"Could not connect to Shiprocket: {exc.reason}"
            ) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ShippingProviderError("Shiprocket returned invalid JSON") from exc

        if not isinstance(decoded, dict):
            raise ShippingProviderError("Shiprocket returned an unexpected response")
        provider_status_code = decoded.get("status_code")
        if provider_status_code is not None:
            try:
                is_error = int(provider_status_code) >= 400
            except (TypeError, ValueError):
                is_error = False
            if is_error:
                raise ShippingProviderError(
                    f"Shiprocket rejected the request: {self._message(decoded)}"
                )
        return decoded

    def _get_token(self) -> str:
        if self._token:
            return self._token
        response = self._request(
            "POST",
            "/auth/login",
            {"email": self._email, "password": self._password},
            authenticated=False,
        )
        token = response.get("token")
        if not isinstance(token, str) or not token:
            raise ShippingProviderError("Shiprocket authentication response did not contain a token")
        self._token = token
        return token

    @staticmethod
    def _message(response: dict[str, Any]) -> str:
        value = response.get("message") or response.get("errors") or response.get("error")
        return str(value)[:1000] if value else "No error details were provided"

    @classmethod
    def _read_error(cls, exc: HTTPError) -> str:
        try:
            response = json.loads(exc.read())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return "Provider did not return valid error details"
        return cls._message(response) if isinstance(response, dict) else "Provider request failed"

    def create_return_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self._request("POST", "/orders/create/return", payload)
        if not response.get("shipment_id") or not response.get("order_id"):
            raise ShippingProviderError(
                "Shiprocket did not return the required order and shipment IDs"
            )
        return response

    def assign_return_awb(
        self,
        shipment_id: int,
        courier_id: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/courier/assign/awb",
            {
                "shipment_id": str(shipment_id),
                "courier_id": courier_id,
                "status": "",
                "is_return": "1",
            },
        )

    def request_pickup(self, shipment_id: int) -> dict[str, Any]:
        return self._request(
            "POST",
            "/courier/generate/pickup",
            {"shipment_id": [shipment_id]},
        )
