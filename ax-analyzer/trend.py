
def get_current_state_data(history, current_state):
    state_data = []

    for row in reversed(history):
        if row["batch_state"] != current_state:
            break

        state_data.append(row)

    state_data.reverse()

    return state_data


def analyze_trend(history):
    if not history:
        return "NO_DATA", []

    current_state = history[-1]["batch_state"]

    if current_state != "REACTION":
        return "NORMAL", [
            {
                "code": "TREND_NOT_APPLICABLE",
                "detail": (
                    f"Trend analysis is not applied "
                    f"during {current_state}"
                ),
            }
        ]

    reaction_data = get_current_state_data(
        history,
        current_state
    )

    if len(reaction_data) < 5:
        return "INSUFFICIENT_DATA", [
            {
                "code": "INSUFFICIENT_TREND_DATA",
                "detail": (
                    f"REACTION samples available: "
                    f"{len(reaction_data)}, required: 5"
                ),
            }
        ]

    analysis_data = reaction_data[-5:]

    first = analysis_data[0]
    last = analysis_data[-1]

    temperature_change = round(
        last["temperature"] - first["temperature"],
        2
    )

    pressure_change = round(
        last["pressure"] - first["pressure"],
        2
    )

    reasons = []

    if temperature_change >= 1.5:
        reasons.append(
            {
                "code": "RAPID_TEMPERATURE_RISE",
                "detail": (
                    f"Temperature increased by "
                    f"{temperature_change} C over "
                    f"{len(analysis_data)} samples"
                ),
            }
        )

    if pressure_change >= 0.15:
        reasons.append(
            {
                "code": "RAPID_PRESSURE_RISE",
                "detail": (
                    f"Pressure increased by "
                    f"{pressure_change} bar over "
                    f"{len(analysis_data)} samples"
                ),
            }
        )

    if reasons:
        return "ABNORMAL_TREND", reasons

    return "NORMAL", [
        {
            "code": "STABLE_TREND",
            "detail": (
                f"Temperature change={temperature_change} C, "
                f"Pressure change={pressure_change} bar"
            ),
        }
    ]