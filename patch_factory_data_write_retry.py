from pathlib import Path
import shutil

TARGET = Path("plc-simulator/simulator.py")
BACKUP = Path("plc-simulator/simulator.before_factory_data_write_retry.py")

if not TARGET.exists():
    raise SystemExit(f"File not found: {TARGET.resolve()}")

text = TARGET.read_text(encoding="utf-8")
original = text

# Add os for Windows-safe replacement support.
old_imports = "import json\nimport math\nimport random\nimport time\n"
new_imports = "import json\nimport math\nimport os\nimport random\nimport time\n"

if old_imports in text:
    text = text.replace(old_imports, new_imports, 1)
elif "import os\n" not in text:
    raise SystemExit("Import block not found.")

# Add retry policy constants.
constant_marker = "SIMULATION_INTERVAL_SEC = 1\n"
constant_replacement = '''SIMULATION_INTERVAL_SEC = 1\nFACTORY_DATA_WRITE_RETRY_COUNT = 20\nFACTORY_DATA_WRITE_RETRY_DELAY_SEC = 0.05\n'''

if "FACTORY_DATA_WRITE_RETRY_COUNT" not in text:
    if constant_marker not in text:
        raise SystemExit("Simulation interval constant not found.")
    text = text.replace(
        constant_marker,
        constant_replacement,
        1,
    )

# Replace only write_factory_data() with retrying atomic write.
start = text.find("def write_factory_data(")
end = text.find("\ndef print_factory_status(", start)

if start < 0 or end < 0:
    raise SystemExit("write_factory_data function block not found.")

new_function = r'''def write_factory_data(
    factory: FactoryState,
) -> None:
    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_file = OUTPUT_FILE.with_suffix(
        ".tmp"
    )

    factory_data = build_factory_data(
        factory
    )

    with open(
        temporary_file,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            factory_data,
            file,
            indent=4,
            ensure_ascii=False,
        )
        file.flush()
        os.fsync(file.fileno())

    last_error = None

    for attempt in range(
        1,
        FACTORY_DATA_WRITE_RETRY_COUNT + 1,
    ):
        try:
            os.replace(
                temporary_file,
                OUTPUT_FILE,
            )
            return

        except PermissionError as error:
            last_error = error

            if (
                attempt
                >= FACTORY_DATA_WRITE_RETRY_COUNT
            ):
                break

            time.sleep(
                FACTORY_DATA_WRITE_RETRY_DELAY_SEC
            )

    raise PermissionError(
        "Could not replace factory_data.json after "
        f"{FACTORY_DATA_WRITE_RETRY_COUNT} attempts. "
        "Close programs that keep the file open and retry."
    ) from last_error
'''

text = text[:start] + new_function + text[end:]

if text == original:
    raise SystemExit("No changes were made.")

compile(text, str(TARGET), "exec")

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding="utf-8")

print("UPDATED =", TARGET)
print("BACKUP =", BACKUP)
print("ATOMIC_REPLACE_RETRY = 20")
print("RETRY_DELAY_SEC = 0.05")
print("PY_COMPILE = OK")
