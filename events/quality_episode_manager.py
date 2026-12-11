import uuid
from dataclasses import dataclass
from typing import Optional


QUALITY_EPISODE_NAMESPACE = uuid.UUID(
    "2cc8015b-a3b0-58f4-9e2b-3f45f5e8ff4d"
)

NORMAL_STATUS = "GOOD"
ABNORMAL_STATUSES = {"STALE", "BAD"}


@dataclass
class QualityEpisode:
    correlation_id: str
    tag_id: str
    current_status: str
    detected_event_id: Optional[str] = None
    sequence_number: int = 1


@dataclass
class QualityTransition:
    action: str
    previous_status: Optional[str]
    current_status: str
    correlation_id: Optional[str]
    sequence_number: Optional[int]
    causation_id: Optional[str]


class DataQualityEpisodeManager:
    def __init__(self):
        self._last_status: dict[str, str] = {}
        self._episodes: dict[str, QualityEpisode] = {}

    @staticmethod
    def _create_episode_id(
        tag_id: str,
        timestamp: str,
        status: str,
    ) -> str:
        canonical_key = "|".join(
            [
                tag_id,
                timestamp,
                status,
            ]
        )

        episode_uuid = uuid.uuid5(
            QUALITY_EPISODE_NAMESPACE,
            canonical_key,
        )

        return f"QUALITY-EPISODE-{episode_uuid}"

    def observe(
        self,
        *,
        tag_id: str,
        current_status: str,
        timestamp: str,
    ) -> QualityTransition:
        previous_status = self._last_status.get(tag_id)

        # 최초 관측은 현재 상태를 확립할 뿐 Event를 만들지 않는다.
        if previous_status is None:
            self._last_status[tag_id] = current_status

            return QualityTransition(
                action="NONE",
                previous_status=None,
                current_status=current_status,
                correlation_id=None,
                sequence_number=None,
                causation_id=None,
            )

        # 상태 변화가 없으면 Event도 없다.
        if current_status == previous_status:
            episode = self._episodes.get(tag_id)

            return QualityTransition(
                action="NONE",
                previous_status=previous_status,
                current_status=current_status,
                correlation_id=(
                    episode.correlation_id
                    if episode is not None
                    else None
                ),
                sequence_number=None,
                causation_id=None,
            )

        self._last_status[tag_id] = current_status
        episode = self._episodes.get(tag_id)

        # GOOD -> STALE/BAD
        # 새로운 Quality Episode 시작.
        if (
            previous_status == NORMAL_STATUS
            and current_status in ABNORMAL_STATUSES
        ):
            correlation_id = self._create_episode_id(
                tag_id,
                timestamp,
                current_status,
            )

            self._episodes[tag_id] = QualityEpisode(
                correlation_id=correlation_id,
                tag_id=tag_id,
                current_status=current_status,
                detected_event_id=None,
                sequence_number=1,
            )

            return QualityTransition(
                action="DETECTED",
                previous_status=previous_status,
                current_status=current_status,
                correlation_id=correlation_id,
                sequence_number=1,
                causation_id=None,
            )

        # STALE/BAD -> GOOD
        # 기존 Quality Episode 종료.
        if (
            previous_status in ABNORMAL_STATUSES
            and current_status == NORMAL_STATUS
        ):
            if episode is None:
                # 상태는 비정상 -> 정상으로 바뀌었지만
                # Manager에 Opening Episode가 없는 비정상 상황.
                # 가짜 Episode를 만들지 않는다.
                return QualityTransition(
                    action="RECOVERED_WITHOUT_EPISODE",
                    previous_status=previous_status,
                    current_status=current_status,
                    correlation_id=None,
                    sequence_number=None,
                    causation_id=None,
                )

            transition = QualityTransition(
                action="CLEARED",
                previous_status=previous_status,
                current_status=current_status,
                correlation_id=episode.correlation_id,
                sequence_number=episode.sequence_number + 1,
                causation_id=episode.detected_event_id,
            )

            del self._episodes[tag_id]

            return transition

        # STALE <-> BAD
        # 비정상 Episode는 유지하면서 상태 전환만 기록한다.
        if (
            previous_status in ABNORMAL_STATUSES
            and current_status in ABNORMAL_STATUSES
        ):
            if episode is None:
                correlation_id = self._create_episode_id(
                    tag_id,
                    timestamp,
                    current_status,
                )

                episode = QualityEpisode(
                    correlation_id=correlation_id,
                    tag_id=tag_id,
                    current_status=current_status,
                    sequence_number=1,
                )

                self._episodes[tag_id] = episode
                action = "DETECTED"

            else:
                episode.current_status = current_status
                episode.sequence_number += 1
                action = "CHANGED"

            return QualityTransition(
                action=action,
                previous_status=previous_status,
                current_status=current_status,
                correlation_id=episode.correlation_id,
                sequence_number=episode.sequence_number,
                causation_id=episode.detected_event_id,
            )

        # 향후 UNKNOWN 등의 Quality Status가 추가되더라도
        # 임의로 GOOD/STALE/BAD 의미에 끼워 넣지 않는다.
        return QualityTransition(
            action="UNSUPPORTED_TRANSITION",
            previous_status=previous_status,
            current_status=current_status,
            correlation_id=(
                episode.correlation_id
                if episode is not None
                else None
            ),
            sequence_number=None,
            causation_id=None,
        )

    def register_detected_event(
        self,
        tag_id: str,
        event_id: str,
    ) -> None:
        """
        DETECTED Canonical Event 생성 성공 후 호출한다.

        Episode Manager가 Event를 직접 생성하지 않고,
        Builder가 만든 event_id만 전달받아 이후 CLEARED Event의
        causation_id로 사용할 수 있도록 기억한다.
        """
        episode = self._episodes.get(tag_id)

        if episode is None:
            raise ValueError(
                f"No active quality episode for tag: {tag_id}"
            )

        if episode.detected_event_id is None:
            episode.detected_event_id = event_id

    def active_episode(
        self,
        tag_id: str,
    ) -> Optional[QualityEpisode]:
        return self._episodes.get(tag_id)

    def active_episode_count(self) -> int:
        return len(self._episodes)