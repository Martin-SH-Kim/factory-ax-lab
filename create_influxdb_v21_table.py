import json
import os
import urllib.error
import urllib.request

HOST = os.getenv("INFLUX_HOST", "http://127.0.0.1:8181").rstrip("/")
DATABASE = os.getenv("INFLUX_DATABASE_V2", "factory_ax_v2")
TOKEN = os.getenv("INFLUXDB3_AUTH_TOKEN")
TABLE = "tag_telemetry_v21"

TAGS = [
    "plant_id",
    "tag_id",
    "plc_id",
    "process_id",
    "equipment_id",
    "measurement_type",
    "batch_id",
]

FIELDS = [
    {"name": "observation_id", "type": "utf8"},
    {"name": "telemetry_schema_version", "type": "utf8"},
    {"name": "observation_identity_mode", "type": "utf8"},
    {"name": "value_numeric", "type": "float64"},
    {"name": "value_text", "type": "utf8"},
    {"name": "opcua_good", "type": "bool"},
    {"name": "status_code_value", "type": "int64"},
    {"name": "quality_status", "type": "utf8"},
]


def request(method, path, body=None):
    data = None
    headers = {"Authorization": f"Bearer {TOKEN}"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        f"{HOST}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read().decode("utf-8")
        return response.status, json.loads(raw) if raw else None


def query_sql(sql):
    encoded = urllib.parse.urlencode({
        "db": DATABASE,
        "q": sql,
        "format": "json",
    })
    return request("GET", f"/api/v3/query_sql?{encoded}")


def main():
    print("=== Factory AX Lab V2 InfluxDB v2.1 Table Creator ===")
    print("HOST =", HOST)
    print("DATABASE =", DATABASE)
    print("TABLE =", TABLE)
    print("TOKEN =", "SET" if TOKEN else "NOT_FOUND")

    if not TOKEN:
        raise SystemExit("INFLUXDB3_AUTH_TOKEN is not set.")

    # Read first: refuse to overwrite/redefine an existing table.
    import urllib.parse
    status, table_result = query_sql("SHOW TABLES")
    text = json.dumps(table_result, ensure_ascii=False)
    if f'"{TABLE}"' in text:
        raise SystemExit(
            f"Table already exists: {TABLE}. "
            "No changes were made. Audit the existing schema instead."
        )

    body = {
        "db": DATABASE,
        "table": TABLE,
        "tags": TAGS,
        "fields": FIELDS,
    }

    try:
        create_status, create_result = request(
            "POST",
            "/api/v3/configure/table",
            body,
        )
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise SystemExit(
            f"InfluxDB table creation failed: HTTP {error.code}: {detail}"
        ) from error

    print("CREATE_HTTP_STATUS =", create_status)
    if create_result is not None:
        print("CREATE_RESPONSE =", create_result)

    _, verify_tables = query_sql("SHOW TABLES")
    verify_text = json.dumps(verify_tables, ensure_ascii=False)
    table_found = f'"{TABLE}"' in verify_text

    _, columns = query_sql(
        "SELECT column_name, data_type, ordinal_position "
        "FROM information_schema.columns "
        "WHERE table_schema = 'iox' "
        f"AND table_name = '{TABLE}' "
        "ORDER BY ordinal_position"
    )

    print("TABLE_FOUND =", table_found)
    print("TAGS =", TAGS)
    print("FIELDS =", FIELDS)
    print("COLUMNS_RESPONSE =", columns)
    print("TABLE_CREATED =", table_found)
    print("DATA_WRITTEN = False")

    if not table_found:
        raise SystemExit("Table creation could not be verified.")


if __name__ == "__main__":
    main()
