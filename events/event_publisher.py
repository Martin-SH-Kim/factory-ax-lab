import json
from pathlib import Path
from typing import Iterable

from jsonschema import Draft202012Validator, FormatChecker


class EventValidationError(ValueError):
    pass


class EventPublisher:
    """Validate and append Canonical Event V2 records to a JSONL Event Store.

    The publisher does not build event identity, manage episodes, or infer context.
    It accepts already-built Canonical Events and persists each event_id at most once.
    """

    def __init__(
        self,
        *,
        schema_path: str | Path,
        event_store_path: str | Path,
    ):
        self.schema_path = Path(schema_path)
        self.event_store_path = Path(event_store_path)
        self._validator = self._load_validator()
        self._known_event_ids = self._load_existing_event_ids()

    def _load_validator(self):
        with self.schema_path.open("r", encoding="utf-8") as file:
            schema = json.load(file)

        Draft202012Validator.check_schema(schema)
        return Draft202012Validator(
            schema,
            format_checker=FormatChecker(),
        )

    def _load_existing_event_ids(self) -> set[str]:
        ids: set[str] = set()

        if not self.event_store_path.exists():
            return ids

        with self.event_store_path.open("r", encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                stripped = line.strip()
                if not stripped:
                    continue

                try:
                    event = json.loads(stripped)
                except json.JSONDecodeError as error:
                    raise EventValidationError(
                        f"Invalid JSONL at line {line_number}: {error}"
                    ) from error

                event_id = event.get("event_id")
                if event_id:
                    ids.add(event_id)

        return ids

    @staticmethod
    def _semantic_errors(event: dict) -> list[str]:
        errors: list[str] = []

        if (
            event.get("causation_id") is not None
            and event.get("causation_id") == event.get("event_id")
        ):
            errors.append("causation_id must not equal event_id")

        context_map = {
            "PLANT": "plant_id",
            "PROCESS": "process_id",
            "EQUIPMENT": "equipment_id",
            "TAG": "tag_id",
            "BATCH": "batch_id",
        }

        subject_type = event.get("subject_type")
        context_field = context_map.get(subject_type)
        if (
            context_field
            and event.get(context_field) != event.get("subject_id")
        ):
            errors.append(
                f"subject_id must equal {context_field} "
                f"for subject_type={subject_type}"
            )

        if event.get("event_category") == "PROCESS_LIFECYCLE":
            if event.get("correlation_id") != event.get("batch_id"):
                errors.append(
                    "PROCESS_LIFECYCLE correlation_id must equal batch_id"
                )

        return errors

    def validate(self, event: dict) -> None:
        schema_errors = sorted(
            self._validator.iter_errors(event),
            key=lambda error: [
                str(item) for item in error.absolute_path
            ],
        )

        messages = [
            f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: "
            f"{error.message}"
            for error in schema_errors
        ]
        messages.extend(self._semantic_errors(event))

        if messages:
            raise EventValidationError("; ".join(messages))

    def publish(self, event: dict) -> bool:
        """Publish one event.

        Returns True if appended, False if event_id already exists.
        """
        self.validate(event)
        event_id = event["event_id"]

        if event_id in self._known_event_ids:
            return False

        self.event_store_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        serialized = json.dumps(
            event,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

        with self.event_store_path.open(
            "a",
            encoding="utf-8",
            newline="\n",
        ) as file:
            file.write(serialized)
            file.write("\n")
            file.flush()

        self._known_event_ids.add(event_id)
        return True

    def publish_batch(self, events: Iterable[dict]) -> dict:
        appended = 0
        duplicates = 0

        for event in events:
            if self.publish(event):
                appended += 1
            else:
                duplicates += 1

        return {
            "appended": appended,
            "duplicates": duplicates,
        }

    def contains(self, event_id: str) -> bool:
        return event_id in self._known_event_ids

    def known_event_count(self) -> int:
        return len(self._known_event_ids)
