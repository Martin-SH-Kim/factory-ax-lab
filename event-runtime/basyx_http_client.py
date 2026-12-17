from __future__ import annotations

import json
import socket
from collections.abc import Mapping
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from basyx_adapter_contracts import (
    BaSyxHttpResponse,
)


# ============================================================================
# Factory AX Lab V2
# Concrete BaSyx HTTP Client
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Perform synchronous HTTP GET / PUT / POST.
# - Encode JSON request bodies as UTF-8.
# - Decode JSON response bodies when possible.
# - Preserve non-JSON response bodies as text.
# - Return HTTP status errors as BaSyxHttpResponse.
# - Let transport failures escape as exceptions.
# - Apply configured timeout to network operations.
#
# This module does NOT:
# - interpret AAS semantics
# - classify 404 / 409 / 5xx as domain outcomes
# - build BaSyx resource URLs
# - serialize AASPhaseProjection
# - create ConsumerResult
# ============================================================================


DEFAULT_TIMEOUT_SECONDS = 5.0

DEFAULT_ACCEPT = "application/json"
DEFAULT_CONTENT_TYPE = "application/json"


# ============================================================================
# Errors
# ============================================================================


class BaSyxHttpClientError(RuntimeError):
    """
    Base error for concrete HTTP transport failures.
    """


class BaSyxHttpClientValidationError(
    BaSyxHttpClientError
):
    """
    Invalid HTTP client construction or request input.
    """


class BaSyxHttpTransportError(
    BaSyxHttpClientError
):
    """
    Network/transport operation failed before a usable HTTP response
    was available.
    """


# ============================================================================
# Validation helpers
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise BaSyxHttpClientValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise BaSyxHttpClientValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


def normalize_headers(
    headers: Mapping[str, str] | None,
) -> dict[str, str]:
    if headers is None:
        return {}

    if not isinstance(
        headers,
        Mapping,
    ):
        raise BaSyxHttpClientValidationError(
            "headers must be a Mapping or None."
        )

    normalized: dict[
        str,
        str,
    ] = {}

    for (
        key,
        value,
    ) in headers.items():
        normalized_key = require_non_empty(
            key,
            "header name",
        )

        if not isinstance(
            value,
            str,
        ):
            raise BaSyxHttpClientValidationError(
                "HTTP header values must be strings."
            )

        normalized[
            normalized_key
        ] = value

    return normalized


# ============================================================================
# Concrete Client
# ============================================================================


class UrllibBaSyxHttpClient:
    """
    Standard-library implementation of BaSyxHttpClient.

    HTTP application errors such as 404/400/500 are returned as
    BaSyxHttpResponse so BaSyxPhaseProjectionAdapter can classify them.

    Network/transport failures are raised as BaSyxHttpTransportError.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        default_headers: Mapping[str, str] | None = None,
    ) -> None:
        if (
            not isinstance(
                timeout_seconds,
                (int, float),
            )
            or isinstance(
                timeout_seconds,
                bool,
            )
            or timeout_seconds <= 0
        ):
            raise BaSyxHttpClientValidationError(
                "timeout_seconds must be a number > 0."
            )

        self._timeout_seconds = float(
            timeout_seconds
        )

        configured_headers = (
            normalize_headers(
                default_headers
            )
        )

        # Defaults may be overridden by explicit request headers.
        self._default_headers: dict[
            str,
            str,
        ] = {
            "Accept": DEFAULT_ACCEPT,
            **configured_headers,
        }

    @property
    def timeout_seconds(
        self,
    ) -> float:
        return self._timeout_seconds

    @property
    def default_headers(
        self,
    ) -> dict[str, str]:
        """
        Return a copy so caller mutation cannot change Client configuration.
        """
        return dict(
            self._default_headers
        )

    # ======================================================================
    # Protocol methods
    # ======================================================================

    def get(
        self,
        *,
        url: str,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        return self._request(
            method="GET",
            url=url,
            json_body=None,
            headers=headers,
        )

    def put(
        self,
        *,
        url: str,
        json_body: Any,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        return self._request(
            method="PUT",
            url=url,
            json_body=json_body,
            headers=headers,
        )

    def post(
        self,
        *,
        url: str,
        json_body: Any,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        return self._request(
            method="POST",
            url=url,
            json_body=json_body,
            headers=headers,
        )

    # ======================================================================
    # Request implementation
    # ======================================================================

    def _request(
        self,
        *,
        method: str,
        url: str,
        json_body: Any,
        headers: Mapping[str, str] | None,
    ) -> BaSyxHttpResponse:
        normalized_url = require_non_empty(
            url,
            "url",
        )

        request_headers = (
            self._merge_headers(
                headers
            )
        )

        data: bytes | None = None

        if method in {
            "PUT",
            "POST",
        }:
            try:
                serialized = json.dumps(
                    json_body,
                    ensure_ascii=False,
                    separators=(
                        ",",
                        ":",
                    ),
                )

            except (
                TypeError,
                ValueError,
            ) as error:
                raise BaSyxHttpClientValidationError(
                    "json_body must be JSON serializable."
                ) from error

            data = serialized.encode(
                "utf-8"
            )

            if not self._contains_header(
                request_headers,
                "Content-Type",
            ):
                request_headers[
                    "Content-Type"
                ] = DEFAULT_CONTENT_TYPE

        try:
            request = Request(
                url=normalized_url,
                data=data,
                headers=request_headers,
                method=method,
            )

        except (
            TypeError,
            ValueError,
        ) as error:
            raise BaSyxHttpClientValidationError(
                f"Invalid HTTP request: {error}"
            ) from error

        try:
            with urlopen(
                request,
                timeout=self._timeout_seconds,
            ) as response:
                raw_body = response.read()

                return BaSyxHttpResponse(
                    status_code=int(
                        response.status
                    ),
                    body=self._decode_body(
                        raw_body=raw_body,
                        headers=response.headers,
                    ),
                    headers=self._response_headers(
                        response.headers
                    ),
                )

        except HTTPError as error:
            # HTTPError still represents a usable HTTP response.
            # Do NOT convert 404/4xx/5xx into transport failure.
            raw_body = self._read_http_error_body(
                error
            )

            return BaSyxHttpResponse(
                status_code=int(
                    error.code
                ),
                body=self._decode_body(
                    raw_body=raw_body,
                    headers=error.headers,
                ),
                headers=self._response_headers(
                    error.headers
                ),
            )

        except (
            URLError,
            TimeoutError,
            socket.timeout,
            ConnectionError,
            OSError,
        ) as error:
            raise BaSyxHttpTransportError(
                f"{method} {normalized_url} failed: "
                f"{type(error).__name__}: {error}"
            ) from error

    # ======================================================================
    # Header handling
    # ======================================================================

    def _merge_headers(
        self,
        request_headers: Mapping[str, str] | None,
    ) -> dict[str, str]:
        merged = dict(
            self._default_headers
        )

        supplied = normalize_headers(
            request_headers
        )

        for (
            name,
            value,
        ) in supplied.items():
            existing_key = (
                self._find_header_key(
                    merged,
                    name,
                )
            )

            if existing_key is not None:
                del merged[
                    existing_key
                ]

            merged[
                name
            ] = value

        return merged

    @staticmethod
    def _find_header_key(
        headers: Mapping[str, str],
        name: str,
    ) -> str | None:
        lower_name = name.lower()

        for existing_name in headers:
            if (
                existing_name.lower()
                == lower_name
            ):
                return existing_name

        return None

    @classmethod
    def _contains_header(
        cls,
        headers: Mapping[str, str],
        name: str,
    ) -> bool:
        return (
            cls._find_header_key(
                headers,
                name,
            )
            is not None
        )

    # ======================================================================
    # Response handling
    # ======================================================================

    @staticmethod
    def _response_headers(
        headers: Any,
    ) -> dict[str, str]:
        if headers is None:
            return {}

        result: dict[
            str,
            str,
        ] = {}

        try:
            items = headers.items()

        except AttributeError:
            return {}

        for (
            name,
            value,
        ) in items:
            result[
                str(name)
            ] = str(value)

        return result

    @staticmethod
    def _read_http_error_body(
        error: HTTPError,
    ) -> bytes:
        try:
            payload = error.read()

        except Exception:
            return b""

        if isinstance(
            payload,
            bytes,
        ):
            return payload

        return b""

    @classmethod
    def _decode_body(
        cls,
        *,
        raw_body: bytes,
        headers: Any,
    ) -> Any:
        if not raw_body:
            return None

        charset = cls._get_charset(
            headers
        )

        try:
            text = raw_body.decode(
                charset
            )

        except (
            LookupError,
            UnicodeDecodeError,
        ):
            text = raw_body.decode(
                "utf-8",
                errors="replace",
            )

        if not text:
            return None

        content_type = (
            cls._get_content_type(
                headers
            )
        )

        # Parse declared JSON responses.
        if cls._is_json_content_type(
            content_type
        ):
            try:
                return json.loads(
                    text
                )

            except json.JSONDecodeError:
                # Preserve malformed payload as text.
                # The Adapter decides whether that response is valid
                # for the requested BaSyx operation.
                return text

        # Also accept JSON from minimal servers that omit Content-Type.
        stripped = text.lstrip()

        if (
            not content_type
            and stripped
            and stripped[0] in {
                "{",
                "[",
            }
        ):
            try:
                return json.loads(
                    text
                )

            except json.JSONDecodeError:
                return text

        return text

    @staticmethod
    def _get_content_type(
        headers: Any,
    ) -> str:
        if headers is None:
            return ""

        try:
            value = headers.get(
                "Content-Type",
                "",
            )

        except AttributeError:
            return ""

        if value is None:
            return ""

        return str(
            value
        ).lower()

    @staticmethod
    def _get_charset(
        headers: Any,
    ) -> str:
        if headers is None:
            return "utf-8"

        try:
            get_content_charset = (
                headers.get_content_charset
            )

        except AttributeError:
            return "utf-8"

        try:
            charset = (
                get_content_charset()
            )

        except Exception:
            return "utf-8"

        return (
            charset
            if charset
            else "utf-8"
        )

    @staticmethod
    def _is_json_content_type(
        content_type: str,
    ) -> bool:
        media_type = (
            content_type
            .split(
                ";",
                1,
            )[0]
            .strip()
            .lower()
        )

        return (
            media_type
            == "application/json"
            or media_type.endswith(
                "+json"
            )
        )


# ============================================================================
# Standalone inspection
# ============================================================================


def main() -> int:
    client = UrllibBaSyxHttpClient()

    print(
        "=== Factory AX Lab V2 "
        "BaSyx HTTP Client ==="
    )

    print(
        f"TIMEOUT = {client.timeout_seconds}"
    )

    print(
        f"DEFAULT HEADERS = {client.default_headers}"
    )

    print()
    print(
        "No network request was performed."
    )

    print(
        "RESULT = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )