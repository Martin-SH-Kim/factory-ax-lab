from __future__ import annotations

import json
import sys
import threading
from contextlib import contextmanager
from http.server import (
    BaseHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path
from typing import Any, Iterator

import pytest


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from basyx_http_client import (
    BaSyxHttpClientValidationError,
    BaSyxHttpTransportError,
    UrllibBaSyxHttpClient,
)


# ============================================================================
# Local test server state
# ============================================================================


class ServerState:
    def __init__(
        self,
    ) -> None:
        self.requests: list[
            dict[str, Any]
        ] = []

    def record(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        self.requests.append(
            {
                "method": method,
                "path": path,
                "headers": headers,
                "body": body,
            }
        )


# ============================================================================
# Local HTTP handler
# ============================================================================


class LocalTestHandler(
    BaseHTTPRequestHandler
):
    server_version = "FactoryAXTestHTTP/1.0"

    def log_message(
        self,
        format: str,
        *args: Any,
    ) -> None:
        # Keep pytest output clean.
        return None

    @property
    def state(
        self,
    ) -> ServerState:
        return self.server.state

    def _read_body(
        self,
    ) -> bytes:
        content_length = int(
            self.headers.get(
                "Content-Length",
                "0",
            )
        )

        if content_length <= 0:
            return b""

        return self.rfile.read(
            content_length
        )

    def _record_request(
        self,
        body: bytes,
    ) -> None:
        self.state.record(
            method=self.command,
            path=self.path,
            headers={
                key: value
                for (
                    key,
                    value,
                ) in self.headers.items()
            },
            body=body,
        )

    def _send_json(
        self,
        *,
        status: int,
        payload: Any,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode(
            "utf-8"
        )

        self.send_response(
            status
        )

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )

        self.send_header(
            "Content-Length",
            str(
                len(body)
            ),
        )

        for (
            name,
            value,
        ) in (
            headers or {}
        ).items():
            self.send_header(
                name,
                value,
            )

        self.end_headers()

        self.wfile.write(
            body
        )

    def _send_text(
        self,
        *,
        status: int,
        text: str,
    ) -> None:
        body = text.encode(
            "utf-8"
        )

        self.send_response(
            status
        )

        self.send_header(
            "Content-Type",
            "text/plain; charset=utf-8",
        )

        self.send_header(
            "Content-Length",
            str(
                len(body)
            ),
        )

        self.end_headers()

        self.wfile.write(
            body
        )

    def _dispatch(
        self,
    ) -> None:
        body = self._read_body()

        self._record_request(
            body
        )

        # ------------------------------------------------------------
        # GET JSON
        # ------------------------------------------------------------

        if self.path == "/json":
            self._send_json(
                status=200,
                payload={
                    "status": "ok",
                    "message": "factory-ax",
                },
                headers={
                    "X-Test-Response": "present",
                },
            )

            return

        # ------------------------------------------------------------
        # Echo JSON request
        # ------------------------------------------------------------

        if self.path == "/echo":
            decoded_body = (
                json.loads(
                    body.decode(
                        "utf-8"
                    )
                )
                if body
                else None
            )

            self._send_json(
                status=200,
                payload={
                    "method": self.command,
                    "body": decoded_body,
                },
            )

            return

        # ------------------------------------------------------------
        # Return received headers
        # ------------------------------------------------------------

        if self.path == "/headers":
            self._send_json(
                status=200,
                payload={
                    "headers": {
                        key.lower(): value
                        for (
                            key,
                            value,
                        ) in self.headers.items()
                    }
                },
            )

            return

        # ------------------------------------------------------------
        # 204
        # ------------------------------------------------------------

        if self.path == "/no-content":
            self.send_response(
                204
            )
            self.end_headers()

            return

        # ------------------------------------------------------------
        # HTTP error responses
        # ------------------------------------------------------------

        if self.path == "/400":
            self._send_json(
                status=400,
                payload={
                    "error": "bad-request",
                },
            )

            return

        if self.path == "/404":
            self._send_json(
                status=404,
                payload={
                    "error": "not-found",
                },
            )

            return

        if self.path == "/500":
            self._send_json(
                status=500,
                payload={
                    "error": "server-error",
                },
            )

            return

        # ------------------------------------------------------------
        # Non-JSON
        # ------------------------------------------------------------

        if self.path == "/text":
            self._send_text(
                status=200,
                text="plain-response",
            )

            return

        # ------------------------------------------------------------
        # JSON media type missing intentionally
        # ------------------------------------------------------------

        if self.path == "/json-no-content-type":
            payload = (
                b'{"status":"ok","source":"no-content-type"}'
            )

            self.send_response(
                200
            )

            self.send_header(
                "Content-Length",
                str(
                    len(payload)
                ),
            )

            self.end_headers()

            self.wfile.write(
                payload
            )

            return

        self._send_json(
            status=404,
            payload={
                "error": "unknown-path",
            },
        )

    def do_GET(
        self,
    ) -> None:
        self._dispatch()

    def do_PUT(
        self,
    ) -> None:
        self._dispatch()

    def do_POST(
        self,
    ) -> None:
        self._dispatch()


# ============================================================================
# Local server fixture
# ============================================================================


@contextmanager
def local_server() -> Iterator[
    tuple[str, ServerState]
]:
    state = ServerState()

    server = ThreadingHTTPServer(
        (
            "127.0.0.1",
            0,
        ),
        LocalTestHandler,
    )

    server.state = state

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
    )

    thread.start()

    host, port = server.server_address

    base_url = (
        f"http://{host}:{port}"
    )

    try:
        yield (
            base_url,
            state,
        )

    finally:
        server.shutdown()
        server.server_close()
        thread.join(
            timeout=2.0
        )


@pytest.fixture
def server():
    with local_server() as value:
        yield value


@pytest.fixture
def client() -> UrllibBaSyxHttpClient:
    return UrllibBaSyxHttpClient(
        timeout_seconds=2.0
    )


# ============================================================================
# GET
# ============================================================================


def test_get_decodes_json_response(
    server,
    client,
) -> None:
    base_url, state = server

    response = client.get(
        url=f"{base_url}/json"
    )

    assert response.status_code == 200

    assert response.body == {
        "status": "ok",
        "message": "factory-ax",
    }

    assert response.is_success is True

    assert response.headers is not None

    assert (
        response.headers[
            "X-Test-Response"
        ]
        == "present"
    )

    assert len(state.requests) == 1
    assert state.requests[0]["method"] == "GET"


# ============================================================================
# PUT / POST JSON
# ============================================================================


def test_put_encodes_json_body(
    server,
    client,
) -> None:
    base_url, state = server

    payload = {
        "idShort": "EquipmentPhase",
        "value": "발효",
    }

    response = client.put(
        url=f"{base_url}/echo",
        json_body=payload,
    )

    assert response.status_code == 200

    assert response.body == {
        "method": "PUT",
        "body": payload,
    }

    assert len(state.requests) == 1

    recorded = state.requests[0]

    assert recorded["method"] == "PUT"

    assert (
        json.loads(
            recorded["body"].decode(
                "utf-8"
            )
        )
        == payload
    )


def test_post_encodes_json_body(
    server,
    client,
) -> None:
    base_url, state = server

    payload = {
        "idShort": "EquipmentPhase",
        "properties": [
            {
                "idShort": "CurrentPhase",
                "value": "HEATING",
            }
        ],
    }

    response = client.post(
        url=f"{base_url}/echo",
        json_body=payload,
    )

    assert response.status_code == 200

    assert response.body == {
        "method": "POST",
        "body": payload,
    }

    assert state.requests[0][
        "method"
    ] == "POST"


# ============================================================================
# Headers
# ============================================================================


def test_default_headers_are_sent(
    server,
) -> None:
    base_url, _ = server

    client = UrllibBaSyxHttpClient(
        timeout_seconds=2.0,
        default_headers={
            "Authorization": (
                "Bearer test-token"
            ),
            "X-Factory-AX": "default",
        },
    )

    response = client.get(
        url=f"{base_url}/headers"
    )

    headers = response.body[
        "headers"
    ]

    assert (
        headers["accept"]
        == "application/json"
    )

    assert (
        headers["authorization"]
        == "Bearer test-token"
    )

    assert (
        headers["x-factory-ax"]
        == "default"
    )


def test_request_headers_override_defaults_case_insensitively(
    server,
) -> None:
    base_url, _ = server

    client = UrllibBaSyxHttpClient(
        timeout_seconds=2.0,
        default_headers={
            "Authorization": "old-token",
            "X-Mode": "default",
        },
    )

    response = client.get(
        url=f"{base_url}/headers",
        headers={
            "authorization": "new-token",
            "x-mode": "request",
        },
    )

    headers = response.body[
        "headers"
    ]

    assert (
        headers["authorization"]
        == "new-token"
    )

    assert (
        headers["x-mode"]
        == "request"
    )


def test_json_write_sets_content_type(
    server,
    client,
) -> None:
    base_url, _ = server

    response = client.put(
        url=f"{base_url}/headers",
        json_body={
            "value": 1,
        },
    )

    headers = response.body[
        "headers"
    ]

    assert (
        headers["content-type"]
        == "application/json"
    )


def test_request_can_override_content_type(
    server,
    client,
) -> None:
    base_url, _ = server

    response = client.post(
        url=f"{base_url}/headers",
        json_body={
            "value": 1,
        },
        headers={
            "Content-Type": (
                "application/merge-patch+json"
            ),
        },
    )

    headers = response.body[
        "headers"
    ]

    assert (
        headers["content-type"]
        == "application/merge-patch+json"
    )


# ============================================================================
# Response body behavior
# ============================================================================


def test_204_has_none_body(
    server,
    client,
) -> None:
    base_url, _ = server

    response = client.get(
        url=f"{base_url}/no-content"
    )

    assert response.status_code == 204
    assert response.body is None
    assert response.is_success is True


@pytest.mark.parametrize(
    "status_code",
    [
        400,
        404,
        500,
    ],
)
def test_http_error_status_is_returned_not_raised(
    server,
    client,
    status_code: int,
) -> None:
    base_url, _ = server

    response = client.get(
        url=(
            f"{base_url}/"
            f"{status_code}"
        )
    )

    assert (
        response.status_code
        == status_code
    )

    assert response.is_success is False

    assert response.body == {
        "error": {
            400: "bad-request",
            404: "not-found",
            500: "server-error",
        }[status_code]
    }


def test_non_json_response_is_preserved_as_text(
    server,
    client,
) -> None:
    base_url, _ = server

    response = client.get(
        url=f"{base_url}/text"
    )

    assert response.status_code == 200
    assert response.body == "plain-response"


def test_json_without_content_type_is_still_decoded(
    server,
    client,
) -> None:
    base_url, _ = server

    response = client.get(
        url=(
            f"{base_url}"
            "/json-no-content-type"
        )
    )

    assert response.body == {
        "status": "ok",
        "source": "no-content-type",
    }


# ============================================================================
# Validation
# ============================================================================


def test_non_serializable_json_body_is_rejected(
    server,
    client,
) -> None:
    base_url, _ = server

    with pytest.raises(
        BaSyxHttpClientValidationError
    ):
        client.put(
            url=f"{base_url}/echo",
            json_body={
                "invalid": object(),
            },
        )


@pytest.mark.parametrize(
    "timeout",
    [
        0,
        -1,
        True,
    ],
)
def test_invalid_timeout_is_rejected(
    timeout,
) -> None:
    with pytest.raises(
        BaSyxHttpClientValidationError
    ):
        UrllibBaSyxHttpClient(
            timeout_seconds=timeout
        )


def test_invalid_header_value_is_rejected() -> None:
    with pytest.raises(
        BaSyxHttpClientValidationError
    ):
        UrllibBaSyxHttpClient(
            default_headers={
                "X-Test": 123,
            }
        )


# ============================================================================
# Transport failure
# ============================================================================


def test_connection_failure_raises_transport_error() -> None:
    """
    Reserve and close a local port first, then attempt to connect to it.

    There is a tiny inherent race between releasing the port and connecting,
    but on an isolated local test machine this provides a practical
    connection-refused transport test without external network dependency.
    """
    import socket

    probe = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM,
    )

    probe.bind(
        (
            "127.0.0.1",
            0,
        )
    )

    host, port = probe.getsockname()

    probe.close()

    client = UrllibBaSyxHttpClient(
        timeout_seconds=0.5
    )

    with pytest.raises(
        BaSyxHttpTransportError
    ):
        client.get(
            url=f"http://{host}:{port}/unavailable"
        )


# ============================================================================
# Client configuration immutability
# ============================================================================


def test_default_headers_property_returns_copy() -> None:
    client = UrllibBaSyxHttpClient(
        default_headers={
            "Authorization": "original",
        }
    )

    headers = client.default_headers

    headers[
        "Authorization"
    ] = "modified"

    assert (
        client.default_headers[
            "Authorization"
        ]
        == "original"
    )


def test_timeout_property_is_preserved() -> None:
    client = UrllibBaSyxHttpClient(
        timeout_seconds=3.25
    )

    assert (
        client.timeout_seconds
        == 3.25
    )