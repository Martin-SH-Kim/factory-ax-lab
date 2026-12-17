from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable


# ============================================================================
# Factory AX Lab V2
# BaSyx Adapter Boundary Contracts
#
# Responsibilities
# ----------------------------------------------------------------------------
# EquipmentIdentityContextResolver:
#   - resolves current Plant Registry identity context
#   - maps (plant_id, equipment_id) -> process_id
#
# BaSyxHttpClient:
#   - performs transport-level HTTP operations
#   - returns transport-neutral response data
#   - does not understand AASPhaseProjection
#
# These contracts do NOT:
#   - project Events
#   - serialize EquipmentPhase data
#   - resolve BaSyx resource identifiers
#   - update Consumer checkpoints
#   - classify ConsumerStatus
# ============================================================================


# ============================================================================
# Errors
# ============================================================================


class BaSyxAdapterContractError(ValueError):
    """
    Base validation error for BaSyx Adapter boundary contracts.
    """


class EquipmentIdentityResolutionError(
    BaSyxAdapterContractError
):
    """
    Raised when current Equipment identity cannot be resolved reliably.
    """


# ============================================================================
# Validation
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise BaSyxAdapterContractError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise BaSyxAdapterContractError(
            f"{field_name} must not be empty."
        )

    return normalized


# ============================================================================
# Equipment Identity Context
# ============================================================================


@dataclass(frozen=True, slots=True)
class EquipmentIdentityContext:
    """
    Current canonical identity context required to reconstruct an
    AASPhaseProjection from AAS values.

    Historical identity remains represented by durable Events.
    This model represents current reference-model identity.
    """

    plant_id: str
    process_id: str
    equipment_id: str

    def __post_init__(
        self,
    ) -> None:
        for field_name in (
            "plant_id",
            "process_id",
            "equipment_id",
        ):
            object.__setattr__(
                self,
                field_name,
                require_non_empty(
                    getattr(
                        self,
                        field_name,
                    ),
                    field_name,
                ),
            )

    @property
    def identity_key(
        self,
    ) -> tuple[str, str]:
        return (
            self.plant_id,
            self.equipment_id,
        )


# ============================================================================
# Equipment Identity Context Resolver
# ============================================================================


@runtime_checkable
class EquipmentIdentityContextResolver(
    Protocol
):
    """
    Boundary to the current Plant Registry identity model.

    The implementation must resolve identity deterministically.

    It must not:
      - fuzzy-match Equipment
      - derive Process identity from display names
      - silently remap Equipment to another Process
    """

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        """
        Resolve current canonical identity.

        Raises EquipmentIdentityResolutionError if identity cannot be
        resolved unambiguously.
        """
        ...


# ============================================================================
# HTTP Response
# ============================================================================


@dataclass(frozen=True, slots=True)
class BaSyxHttpResponse:
    """
    Transport-neutral HTTP response.

    The HTTP client returns transport facts only.
    Interpretation of BaSyx/AAS semantics belongs to the Adapter.
    """

    status_code: int
    body: Any = None
    headers: Mapping[str, str] | None = None

    def __post_init__(
        self,
    ) -> None:
        if (
            not isinstance(
                self.status_code,
                int,
            )
            or isinstance(
                self.status_code,
                bool,
            )
            or not (
                100
                <= self.status_code
                <= 599
            )
        ):
            raise BaSyxAdapterContractError(
                "status_code must be an integer "
                "between 100 and 599."
            )

        if self.headers is not None:
            if not isinstance(
                self.headers,
                Mapping,
            ):
                raise BaSyxAdapterContractError(
                    "headers must be a Mapping or None."
                )

            normalized_headers: dict[
                str,
                str,
            ] = {}

            for (
                name,
                value,
            ) in self.headers.items():
                normalized_name = (
                    require_non_empty(
                        name,
                        "header name",
                    )
                )

                if not isinstance(
                    value,
                    str,
                ):
                    raise BaSyxAdapterContractError(
                        "HTTP header values must be strings."
                    )

                normalized_headers[
                    normalized_name
                ] = value

            object.__setattr__(
                self,
                "headers",
                normalized_headers,
            )

    @property
    def is_success(
        self,
    ) -> bool:
        return (
            200
            <= self.status_code
            < 300
        )


# ============================================================================
# BaSyx HTTP Client
# ============================================================================


@runtime_checkable
class BaSyxHttpClient(Protocol):
    """
    Minimal synchronous HTTP boundary required by the V1 BaSyx Adapter.

    URL construction and AAS semantics remain Adapter responsibilities.
    Network implementation remains HTTP-client responsibility.

    Optional request headers allow transport concerns such as:
      - Accept
      - Content-Type
      - Authorization
      - correlation / tracing headers

    The HTTP client must not interpret AAS domain semantics from headers
    or status codes.
    """

    def get(
        self,
        *,
        url: str,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        """
        Perform an HTTP GET.
        """
        ...

    def put(
        self,
        *,
        url: str,
        json_body: Any,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        """
        Perform an HTTP PUT with a JSON-compatible request body.
        """
        ...

    def post(
        self,
        *,
        url: str,
        json_body: Any,
        headers: Mapping[str, str] | None = None,
    ) -> BaSyxHttpResponse:
        """
        Perform an HTTP POST with a JSON-compatible request body.
        """
        ...