from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from basyx_http_client import (
    BaSyxHttpTransportError,
    UrllibBaSyxHttpClient,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)


# ============================================================================
# Factory AX Lab V2
# Read-Only BaSyx Phase Integration Probe
#
# SAFETY
# ----------------------------------------------------------------------------
# This program performs HTTP GET requests only.
#
# It never:
#   - POSTs
#   - PUTs
#   - PATCHes
#   - DELETEs
#   - modifies AAS data
#   - modifies Consumer Checkpoints
#   - modifies the Event Store
#
# Purpose:
#   1. Confirm actual BaSyx base URL.
#   2. Confirm OperationalState Submodel identity/addressing.
#   3. Compare identifier encoding candidates.
#   4. Probe EquipmentPhase read endpoint.
#   5. Inspect actual response shape.
# ============================================================================


DEFAULT_BASE_URL = "http://localhost:8081"

DEFAULT_PLANT_ID = "PLANT-001"
DEFAULT_EQUIPMENT_ID = "EQ-101"

EQUIPMENT_PHASE_ID_SHORT = "EquipmentPhase"


# ============================================================================
# Helpers
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise ValueError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise ValueError(
            f"{field_name} must not be empty."
        )

    return normalized


def normalize_base_url(
    value: str,
) -> str:
    return require_non_empty(
        value,
        "base_url",
    ).rstrip("/")


def encode_percent(
    identifier: str,
) -> str:
    """
    Existing Factory AX Adapter candidate:
    percent-encoded single path segment.
    """
    return quote(
        identifier,
        safe="",
    )


def encode_base64url(
    identifier: str,
) -> str:
    """
    Unpadded RFC 4648 URL-safe Base64 candidate.
    """
    encoded = base64.urlsafe_b64encode(
        identifier.encode(
            "utf-8"
        )
    ).decode(
        "ascii"
    )

    return encoded.rstrip(
        "="
    )


def body_type(
    body: Any,
) -> str:
    if body is None:
        return "None"

    return type(
        body
    ).__name__


def pretty_body(
    body: Any,
    *,
    limit: int = 4000,
) -> str:
    if body is None:
        return "<empty>"

    if isinstance(
        body,
        (
            dict,
            list,
        ),
    ):
        text = json.dumps(
            body,
            indent=2,
            ensure_ascii=False,
        )

    else:
        text = str(
            body
        )

    if len(text) <= limit:
        return text

    return (
        text[:limit]
        + "\n... <truncated> ..."
    )


def summarize_shape(
    body: Any,
) -> None:
    print(
        f"BODY TYPE = {body_type(body)}"
    )

    if isinstance(
        body,
        dict,
    ):
        print(
            "TOP-LEVEL KEYS = "
            f"{sorted(body.keys())}"
        )

        id_short = body.get(
            "idShort"
        )

        if id_short is not None:
            print(
                f"idShort = {id_short}"
            )

        model_type = body.get(
            "modelType"
        )

        if model_type is not None:
            print(
                f"modelType = {model_type}"
            )

        for candidate_key in (
            "properties",
            "value",
            "submodelElements",
        ):
            candidate = body.get(
                candidate_key
            )

            if isinstance(
                candidate,
                list,
            ):
                print(
                    f"{candidate_key} COUNT = "
                    f"{len(candidate)}"
                )

    elif isinstance(
        body,
        list,
    ):
        print(
            f"LIST COUNT = {len(body)}"
        )


# ============================================================================
# Probe
# ============================================================================


def probe_get(
    *,
    client: UrllibBaSyxHttpClient,
    name: str,
    url: str,
    show_body: bool = False,
):
    print()
    print(
        "=" * 72
    )
    print(
        name
    )
    print(
        "=" * 72
    )

    print(
        f"GET {url}"
    )

    try:
        response = client.get(
            url=url
        )

    except BaSyxHttpTransportError as error:
        print(
            "TRANSPORT = FAIL"
        )
        print(
            f"ERROR     = {error}"
        )

        return None

    print(
        f"HTTP STATUS = {response.status_code}"
    )

    print(
        f"SUCCESS     = {response.is_success}"
    )

    summarize_shape(
        response.body
    )

    if show_body:
        print()
        print(
            "BODY:"
        )
        print(
            pretty_body(
                response.body
            )
        )

    return response


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Factory AX Lab V2 "
            "read-only BaSyx integration probe."
        )
    )

    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=(
            "BaSyx Submodel Repository base URL. "
            "GET requests only."
        ),
    )

    parser.add_argument(
        "--plant-id",
        default=DEFAULT_PLANT_ID,
    )

    parser.add_argument(
        "--equipment-id",
        default=DEFAULT_EQUIPMENT_ID,
    )

    parser.add_argument(
        "--show-body",
        action="store_true",
        help=(
            "Print response body, truncated to a safe console size."
        ),
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=3.0,
    )

    args = parser.parse_args()

    base_url = normalize_base_url(
        args.base_url
    )

    plant_id = require_non_empty(
        args.plant_id,
        "plant_id",
    )

    equipment_id = require_non_empty(
        args.equipment_id,
        "equipment_id",
    )

    print(
        "=== Factory AX Lab V2 "
        "BaSyx Read-Only Phase Probe ==="
    )

    print()
    print(
        "SAFETY = GET ONLY"
    )

    print(
        f"BASE URL     = {base_url}"
    )

    print(
        f"PLANT        = {plant_id}"
    )

    print(
        f"EQUIPMENT    = {equipment_id}"
    )

    resolver = (
        BaSyxPhaseIdentityResolver()
    )

    identity = resolver.resolve(
        plant_id=plant_id,
        equipment_id=equipment_id,
    )

    print()
    print(
        "Resolved Factory AX identity:"
    )

    print(
        f"AAS ID       = {identity.aas_id}"
    )

    print(
        "SUBMODEL ID  = "
        f"{identity.operational_state_submodel_id}"
    )

    print(
        "SUBMODEL     = "
        f"{identity.operational_state_id_short}"
    )

    print(
        "PHASE PATH   = "
        f"{identity.equipment_phase_id_short}"
    )

    client = UrllibBaSyxHttpClient(
        timeout_seconds=args.timeout
    )

    # ----------------------------------------------------------------------
    # Probe 0
    # Repository root-ish visibility.
    #
    # No assumptions are made about whether this deployment exposes
    # /description or whether the supplied base URL already contains
    # its API prefix.
    # ----------------------------------------------------------------------

    description_response = probe_get(
        client=client,
        name="PROBE 0A - Service Description",
        url=(
            f"{base_url}"
            "/description"
        ),
        show_body=args.show_body,
    )

    submodels_response = probe_get(
        client=client,
        name="PROBE 0B - Submodel Repository",
        url=(
            f"{base_url}"
            "/submodels"
        ),
        show_body=args.show_body,
    )

    # ----------------------------------------------------------------------
    # Identifier candidates.
    # ----------------------------------------------------------------------

    identifier = (
        identity.operational_state_submodel_id
    )

    candidates = [
        (
            "percent",
            encode_percent(
                identifier
            ),
        ),
        (
            "base64url",
            encode_base64url(
                identifier
            ),
        ),
    ]

    successful_candidates: list[
        tuple[
            str,
            str,
            Any,
        ]
    ] = []

    for (
        encoding_name,
        encoded_identifier,
    ) in candidates:
        submodel_url = (
            f"{base_url}"
            f"/submodels/"
            f"{encoded_identifier}"
        )

        response = probe_get(
            client=client,
            name=(
                "PROBE 1 - OperationalState Submodel "
                f"[{encoding_name}]"
            ),
            url=submodel_url,
            show_body=args.show_body,
        )

        if (
            response is not None
            and response.is_success
        ):
            successful_candidates.append(
                (
                    encoding_name,
                    encoded_identifier,
                    response,
                )
            )

    print()
    print(
        "=" * 72
    )
    print(
        "SUBMODEL IDENTIFIER RESULT"
    )
    print(
        "=" * 72
    )

    if not successful_candidates:
        print(
            "No tested identifier candidate returned 2xx."
        )

        print()
        print(
            "No write test should be attempted yet."
        )

        print(
            "RESULT = INCONCLUSIVE"
        )

        return 2

    for (
        encoding_name,
        encoded_identifier,
        _response,
    ) in successful_candidates:
        print(
            f"SUCCESS: {encoding_name}"
        )

        print(
            "  encoded identifier = "
            f"{encoded_identifier}"
        )

    # ----------------------------------------------------------------------
    # Use each successful candidate for EquipmentPhase GET.
    # ----------------------------------------------------------------------

    phase_successes = []

    for (
        encoding_name,
        encoded_identifier,
        _submodel_response,
    ) in successful_candidates:
        phase_url = (
            f"{base_url}"
            f"/submodels/"
            f"{encoded_identifier}"
            "/submodel-elements/"
            f"{quote(EQUIPMENT_PHASE_ID_SHORT, safe='')}"
        )

        response = probe_get(
            client=client,
            name=(
                "PROBE 2 - EquipmentPhase "
                f"[{encoding_name}]"
            ),
            url=phase_url,
            show_body=True,
        )

        if response is None:
            continue

        if response.is_success:
            phase_successes.append(
                (
                    encoding_name,
                    phase_url,
                    response,
                )
            )

        elif response.status_code == 404:
            print()
            print(
                "Interpretation: Submodel addressing worked, "
                "but EquipmentPhase may not exist yet."
            )

    # ----------------------------------------------------------------------
    # Final report.
    # ----------------------------------------------------------------------

    print()
    print(
        "=" * 72
    )
    print(
        "READ-ONLY PROBE SUMMARY"
    )
    print(
        "=" * 72
    )

    print(
        "HTTP METHOD USED = GET ONLY"
    )

    if (
        description_response is not None
    ):
        print(
            "DESCRIPTION STATUS = "
            f"{description_response.status_code}"
        )

    if (
        submodels_response is not None
    ):
        print(
            "SUBMODELS STATUS   = "
            f"{submodels_response.status_code}"
        )

    print(
        "SUBMODEL CANDIDATES = "
        f"{len(successful_candidates)} successful"
    )

    print(
        "PHASE ENDPOINTS     = "
        f"{len(phase_successes)} successful"
    )

    if phase_successes:
        print()
        print(
            "At least one complete EquipmentPhase GET "
            "endpoint was reachable."
        )

        print(
            "RESULT = PASS"
        )

        return 0

    print()
    print(
        "OperationalState was reachable, but no "
        "EquipmentPhase GET returned 2xx."
    )

    print(
        "This is still a valid read-only discovery result."
    )

    print(
        "RESULT = PARTIAL"
    )

    return 1


if __name__ == "__main__":
    raise SystemExit(
        main()
    )