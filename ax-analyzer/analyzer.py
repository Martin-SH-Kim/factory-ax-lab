import json
import sys
import time
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent
sys.path.append(str(PROJECT_ROOT))

from rules import evaluate_process, get_recommendations
from trend import analyze_trend
from rtdb.database import get_latest_data, get_recent_data
from aas.adapter import sync_condition_monitoring


EVENT_LOG_FILE = PROJECT_ROOT / "data" / "anomaly_events.jsonl"
INCIDENT_LOG_FILE = PROJECT_ROOT / "data" / "incidents.jsonl"


def write_anomaly_event(reactor, ax_decision, ax_reason):
    event = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "batch_state": reactor["batch_state"],
        "temperature": reactor["temperature"],
        "pressure": reactor["pressure"],
        "agitator_rpm": reactor["agitator_rpm"],
        "feed_flow": reactor["feed_flow"],
        "valve_position": reactor["valve_position"],
        "plc_anomaly": reactor["anomaly_mode"],
        "ax_decision": ax_decision,
        "reasons": ax_reason,
    }

    with open(EVENT_LOG_FILE, "a", encoding="utf-8") as file:
        file.write(
            json.dumps(event, ensure_ascii=False) + "\n"
        )


def calculate_severity(reactor):
    temperature = reactor["temperature"]
    pressure = reactor["pressure"]

    if temperature >= 85.0 or pressure >= 3.4:
        return "CRITICAL"

    return "WARNING"


def start_incident(
    reactor,
    ax_reason,
    trend_status,
    trend_reasons,
):
    reason_codes = {
        reason["code"]
        for reason in ax_reason
        if reason["code"] != "NORMAL"
    }

    if trend_status == "ABNORMAL_TREND":
        reason_codes.update(
            reason["code"]
            for reason in trend_reasons
        )

    return {
        "start_time": datetime.now(),
        "max_temperature": reactor["temperature"],
        "max_pressure": reactor["pressure"],
        "severity": calculate_severity(reactor),
        "reason_codes": reason_codes,
        "plc_mismatch_detected": (
            reactor["anomaly_mode"]
            != "PROCESS_ANOMALY"
        ),
    }


def update_incident(
    incident,
    reactor,
    ax_reason,
    trend_status,
    trend_reasons,
):
    incident["max_temperature"] = max(
        incident["max_temperature"],
        reactor["temperature"],
    )

    incident["max_pressure"] = max(
        incident["max_pressure"],
        reactor["pressure"],
    )

    incident["reason_codes"].update(
        reason["code"]
        for reason in ax_reason
        if reason["code"] != "NORMAL"
    )

    if trend_status == "ABNORMAL_TREND":
        incident["reason_codes"].update(
            reason["code"]
            for reason in trend_reasons
        )

    if reactor["anomaly_mode"] != "PROCESS_ANOMALY":
        incident["plc_mismatch_detected"] = True

    current_severity = calculate_severity(reactor)

    if current_severity == "CRITICAL":
        incident["severity"] = "CRITICAL"


def close_incident(incident):
    end_time = datetime.now()

    recommendations = get_recommendations(
        incident["reason_codes"]
    )

    incident_record = {
        "start_time": incident[
            "start_time"
        ].isoformat(timespec="seconds"),
        "end_time": end_time.isoformat(
            timespec="seconds"
        ),
        "duration_seconds": int(
            (
                end_time
                - incident["start_time"]
            ).total_seconds()
        ),
        "max_temperature": incident[
            "max_temperature"
        ],
        "max_pressure": incident[
            "max_pressure"
        ],
        "reason_codes": sorted(
            incident["reason_codes"]
        ),
        "plc_mismatch_detected": incident[
            "plc_mismatch_detected"
        ],
        "severity": incident["severity"],
        "recommendations": recommendations,
    }

    with open(
        INCIDENT_LOG_FILE,
        "a",
        encoding="utf-8",
    ) as file:
        file.write(
            json.dumps(
                incident_record,
                ensure_ascii=False,
            )
            + "\n"
        )


def main():
    print(
        "=== AX Analyzer Real-Time Monitoring ==="
    )

    active_incident = None

    while True:
        reactor = get_latest_data()

        if reactor is None:
            print("RTDB에 데이터가 없습니다.")
            time.sleep(1)
            continue

        recent_data = get_recent_data(30)

        ax_decision, ax_reason = evaluate_process(
            reactor
        )

        trend_status, trend_reasons = analyze_trend(
            recent_data
        )

        aas_reason_codes = {
            reason["code"]
            for reason in ax_reason
            if reason["code"] != "NORMAL"
        }

        if trend_status == "ABNORMAL_TREND":
            aas_reason_codes.update(
                reason["code"]
                for reason in trend_reasons
            )

        if ax_decision == "PROCESS_ANOMALY":
            current_severity = calculate_severity(
                reactor
            )
        else:
            current_severity = "NORMAL"

        plc_anomaly = (
            reactor["anomaly_mode"]
            == "PROCESS_ANOMALY"
        )

        ax_anomaly = (
            ax_decision == "PROCESS_ANOMALY"
        )

        plc_mismatch = (
            plc_anomaly != ax_anomaly
        )

        sync_condition_monitoring(
            ax_decision=ax_decision,
            trend_status=trend_status,
            reason_codes=aas_reason_codes,
            severity=current_severity,
            plc_mismatch_detected=plc_mismatch,
        )

        print(
            f"STATE={reactor['batch_state']} | "
            f"TEMP={reactor['temperature']} C | "
            f"PRESS={reactor['pressure']} bar | "
            f"PLC={reactor['anomaly_mode']} | "
            f"AX={ax_decision}"
        )

        for reason in ax_reason:
            print(
                f"  Reason: {reason['code']} | "
                f"{reason['detail']}"
            )

        print(
            f"  Trend Status: {trend_status}"
        )

        for trend_reason in trend_reasons:
            print(
                f"  Trend Reason: "
                f"{trend_reason['code']} | "
                f"{trend_reason['detail']}"
            )

        if ax_decision == "PROCESS_ANOMALY":
            write_anomaly_event(
                reactor,
                ax_decision,
                ax_reason,
            )

            if active_incident is None:
                active_incident = start_incident(
                    reactor,
                    ax_reason,
                    trend_status,
                    trend_reasons,
                )

                print(
                    f"  >>> INCIDENT STARTED | "
                    f"SEVERITY="
                    f"{active_incident['severity']}"
                )

            else:
                update_incident(
                    active_incident,
                    reactor,
                    ax_reason,
                    trend_status,
                    trend_reasons,
                )

        elif active_incident is not None:
            close_incident(active_incident)

            print(
                f"  <<< INCIDENT CLOSED | "
                f"SEVERITY="
                f"{active_incident['severity']}"
            )

            active_incident = None

        time.sleep(1)


if __name__ == "__main__":
    main()