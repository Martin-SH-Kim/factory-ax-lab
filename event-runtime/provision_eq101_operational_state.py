from __future__ import annotations

import sys
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_provisioning_contracts import (
    ProvisioningStatus,
)
from basyx_http_client import (
    UrllibBaSyxHttpClient,
)
from basyx_operational_state_provisioner import (
    BaSyxOperationalStateProvisioner,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)


# ============================================================================
# Factory AX Lab V2
# Controlled EQ-101 OperationalState Provisioning Runner
#
# Scope
# ----------------------------------------------------------------------------
# Target:
#   Plant     = PLANT-001
#   Equipment = EQ-101
#
# Allowed:
#   - GET EQ-101 OperationalState
#   - POST OperationalState if it does not exist
#   - GET created OperationalState for read-back verification
#
# Not performed:
#   - PUT
#   - DELETE
#   - PATCH
#   - provisioning of any other Equipment
#   - Event Store writes
#   - Consumer Checkpoint writes
#   - Event dispatch
#   - Phase projection
#
# Expected lifecycle:
#
# First run:
#   GET -> 404
#   POST /submodels
#   GET read-back
#   -> CREATED
#
# Second run:
#   GET -> 200
#   structure compatible
#   -> NO_CHANGE
# ============================================================================


BASE_URL = "http://localhost:8082"

PLANT_ID = "PLANT-001"
EQUIPMENT_ID = "EQ-101"

TIMEOUT_SECONDS = 5.0


# ============================================================================
# Safety guard
# ============================================================================


def assert_controlled_scope() -> None:
    """
    Hard guard against accidental broad provisioning.

    This runner is intentionally not a generic provisioning CLI.
    """
    if PLANT_ID != "PLANT-001":
        raise RuntimeError(
            "Safety guard rejected unexpected Plant."
        )

    if EQUIPMENT_ID != "EQ-101":
        raise RuntimeError(
            "Safety guard rejected unexpected Equipment."
        )

    if BASE_URL.rstrip("/") != "http://localhost:8082":
        raise RuntimeError(
            "Safety guard rejected unexpected BaSyx base URL."
        )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Controlled OperationalState Provisioning ==="
    )

    print()
    print(
        "!!! CONTROLLED WRITE TEST !!!"
    )

    print(
        "This runner is restricted to one Equipment."
    )

    print()
    print(
        f"BASE URL  = {BASE_URL}"
    )
    print(
        f"PLANT     = {PLANT_ID}"
    )
    print(
        f"EQUIPMENT = {EQUIPMENT_ID}"
    )

    # ----------------------------------------------------------------------
    # Hard-coded scope safety check.
    # ----------------------------------------------------------------------

    assert_controlled_scope()

    # ----------------------------------------------------------------------
    # Resolve the exact resource identity before performing any HTTP request.
    # ----------------------------------------------------------------------

    identity_resolver = (
        BaSyxPhaseIdentityResolver()
    )

    identity = identity_resolver.resolve(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    print()
    print(
        "Resolved resource:"
    )

    print(
        f"AAS ID      = {identity.aas_id}"
    )

    print(
        "SUBMODEL ID = "
        f"{identity.operational_state_submodel_id}"
    )

    print(
        "idShort     = "
        f"{identity.operational_state_id_short}"
    )

    # ----------------------------------------------------------------------
    # Concrete transport.
    # ----------------------------------------------------------------------

    http_client = (
        UrllibBaSyxHttpClient(
            timeout_seconds=TIMEOUT_SECONDS
        )
    )

    # ----------------------------------------------------------------------
    # Provisioner.
    # ----------------------------------------------------------------------

    provisioner = (
        BaSyxOperationalStateProvisioner(
            base_url=BASE_URL,
            http_client=http_client,
            identity_resolver=(
                identity_resolver
            ),
        )
    )

    print()
    print(
        "Provisioning EQ-101..."
    )

    # Exactly one provisioning call.
    result = provisioner.provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    print()
    print(
        "=== Provisioning Result ==="
    )

    print(
        f"PLANT       = {result.plant_id}"
    )

    print(
        f"EQUIPMENT   = {result.equipment_id}"
    )

    print(
        f"SUBMODEL ID = {result.submodel_id}"
    )

    print(
        f"STATUS      = {result.status.value}"
    )

    print(
        f"DETAIL      = {result.detail}"
    )

    # ----------------------------------------------------------------------
    # Exit classification.
    # ----------------------------------------------------------------------

    if result.status == ProvisioningStatus.CREATED:
        print()
        print(
            "OperationalState was created "
            "and read-back verification passed."
        )

        print(
            "RESULT = PASS"
        )

        return 0

    if result.status == ProvisioningStatus.NO_CHANGE:
        print()
        print(
            "OperationalState already exists "
            "and matches the provisioning contract."
        )

        print(
            "No provisioning write was required."
        )

        print(
            "RESULT = PASS"
        )

        return 0

    if result.status == ProvisioningStatus.CONFLICT:
        print()
        print(
            "Existing OperationalState conflicts "
            "with the provisioning contract."
        )

        print(
            "No automatic repair was attempted."
        )

        print(
            "RESULT = CONFLICT"
        )

        return 2

    if (
        result.status
        == ProvisioningStatus.RETRYABLE_FAILURE
    ):
        print()
        print(
            "Provisioning encountered a retryable failure."
        )

        print(
            "RESULT = RETRYABLE_FAILURE"
        )

        return 3

    print()
    print(
        "Provisioning encountered a permanent failure."
    )

    print(
        "RESULT = PERMANENT_FAILURE"
    )

    return 4


if __name__ == "__main__":
    raise SystemExit(
        main()
    )