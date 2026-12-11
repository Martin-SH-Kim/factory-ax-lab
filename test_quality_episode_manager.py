import sys
from pathlib import Path


ROOT = Path.cwd()
EVENTS_DIR = ROOT / "events"

if str(EVENTS_DIR) not in sys.path:
    sys.path.insert(0, str(EVENTS_DIR))

from quality_episode_manager import DataQualityEpisodeManager


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"  {name} = {status}")

    if not condition and details:
        print(f"    {details}")

    return bool(condition)


def main():
    print(
        "=== Factory AX Lab V2 "
        "Data Quality Episode Manager Self-Test ==="
    )

    manager = DataQualityEpisodeManager()
    results = []

    #
    # Scenario 1
    #
    # GOOD
    #   -> STALE   DETECTED
    #   -> STALE   NONE
    #   -> BAD     CHANGED
    #   -> BAD     NONE
    #   -> GOOD    CLEARED
    #
    sequence = [
        (
            "GOOD",
            "2026-12-11T06:31:00.000000Z",
        ),
        (
            "STALE",
            "2026-12-11T06:31:05.000000Z",
        ),
        (
            "STALE",
            "2026-12-11T06:31:07.000000Z",
        ),
        (
            "BAD",
            "2026-12-11T06:31:09.000000Z",
        ),
        (
            "BAD",
            "2026-12-11T06:31:11.000000Z",
        ),
        (
            "GOOD",
            "2026-12-11T06:31:13.000000Z",
        ),
    ]

    transitions = []

    detected_event_id = (
        "ab31cdc9-5cb0-5311-bc4c-9a33be36e36c"
    )

    for status, timestamp in sequence:
        transition = manager.observe(
            tag_id="TAG-00001",
            current_status=status,
            timestamp=timestamp,
        )

        transitions.append(transition)

        if transition.action == "DETECTED":
            manager.register_detected_event(
                "TAG-00001",
                detected_event_id,
            )

    actions = [
        transition.action
        for transition in transitions
    ]

    meaningful = [
        transition
        for transition in transitions
        if transition.action != "NONE"
    ]

    print()
    print("SCENARIO_1_ACTIONS =", actions)

    expected_actions = [
        "NONE",
        "DETECTED",
        "NONE",
        "CHANGED",
        "NONE",
        "CLEARED",
    ]

    results.append(
        check(
            "transition_actions",
            actions == expected_actions,
            str(actions),
        )
    )

    results.append(
        check(
            "meaningful_transition_count_3",
            len(meaningful) == 3,
            str(len(meaningful)),
        )
    )

    detected = transitions[1]
    changed = transitions[3]
    cleared = transitions[5]

    same_episode = (
        detected.correlation_id
        == changed.correlation_id
        == cleared.correlation_id
        and detected.correlation_id is not None
    )

    results.append(
        check(
            "same_episode_correlation",
            same_episode,
        )
    )

    results.append(
        check(
            "detected_sequence_1",
            detected.sequence_number == 1,
        )
    )

    results.append(
        check(
            "changed_sequence_2",
            changed.sequence_number == 2,
        )
    )

    results.append(
        check(
            "cleared_sequence_3",
            cleared.sequence_number == 3,
        )
    )

    results.append(
        check(
            "cleared_causation",
            cleared.causation_id
            == detected_event_id,
        )
    )

    results.append(
        check(
            "episode_closed",
            manager.active_episode(
                "TAG-00001"
            )
            is None,
        )
    )

    results.append(
        check(
            "active_episode_count_zero",
            manager.active_episode_count() == 0,
        )
    )

    #
    # Scenario 2
    #
    # 같은 Tag에서 새로운 STALE이 발생하면
    # 이전 Episode를 재사용하면 안 된다.
    #
    second_detected = manager.observe(
        tag_id="TAG-00001",
        current_status="STALE",
        timestamp=(
            "2026-12-11T06:32:00.000000Z"
        ),
    )

    second_episode = manager.active_episode(
        "TAG-00001"
    )

    results.append(
        check(
            "second_episode_detected",
            second_detected.action
            == "DETECTED",
        )
    )

    results.append(
        check(
            "second_episode_created",
            second_episode is not None,
        )
    )

    results.append(
        check(
            "second_episode_new_correlation",
            (
                second_episode is not None
                and second_episode.correlation_id
                != detected.correlation_id
            ),
        )
    )

    #
    # Scenario 3
    #
    # 여러 Tag Episode는 서로 독립적이어야 한다.
    #
    tag2_initial = manager.observe(
        tag_id="TAG-00002",
        current_status="GOOD",
        timestamp=(
            "2026-12-11T06:32:01.000000Z"
        ),
    )

    tag2_detected = manager.observe(
        tag_id="TAG-00002",
        current_status="BAD",
        timestamp=(
            "2026-12-11T06:32:02.000000Z"
        ),
    )

    tag1_episode = manager.active_episode(
        "TAG-00001"
    )

    tag2_episode = manager.active_episode(
        "TAG-00002"
    )

    results.append(
        check(
            "tag2_initialization_none",
            tag2_initial.action == "NONE",
        )
    )

    results.append(
        check(
            "tag2_detected",
            tag2_detected.action
            == "DETECTED",
        )
    )

    results.append(
        check(
            "tag_episodes_isolated",
            (
                tag1_episode is not None
                and tag2_episode is not None
                and tag1_episode.correlation_id
                != tag2_episode.correlation_id
            ),
        )
    )

    results.append(
        check(
            "active_episode_count_two",
            manager.active_episode_count()
            == 2,
        )
    )

    #
    # Scenario 4
    #
    # BAD -> BAD는 변화가 아니므로 Event 후보가 아니다.
    #
    repeated_bad = manager.observe(
        tag_id="TAG-00002",
        current_status="BAD",
        timestamp=(
            "2026-12-11T06:32:03.000000Z"
        ),
    )

    results.append(
        check(
            "repeated_bad_suppressed",
            repeated_bad.action == "NONE",
        )
    )

    total = len(results)
    passed = sum(results)

    print()
    print("TESTS =", total)
    print("PASSED =", passed)
    print("FAILED =", total - passed)
    print(
        "EPISODE_MANAGER_VALID =",
        passed == total,
    )

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())