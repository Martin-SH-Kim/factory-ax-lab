RECOMMENDATIONS = {
    "HIGH_TEMPERATURE": [
        "Verify reactor temperature sensor",
        "Check cooling system status",
        "Review recent reactor temperature trend",
        "Operator review required before control action",
    ],
    "HIGH_PRESSURE": [
        "Verify reactor pressure sensor",
        "Check reactor pressure condition",
        "Review recent reactor pressure trend",
        "Operator review required before control action",
    ],
    "RAPID_TEMPERATURE_RISE": [
    "Review recent reactor temperature trend",
    "Check cooling system status",
    "Operator review required before control action",
    ],

"RAPID_PRESSURE_RISE": [
    "Review recent reactor pressure trend",
    "Check reactor pressure condition",
    "Operator review required before control action",
    ],
}

def get_recommendations(reason_codes):
    recommendations = []

    for code in reason_codes:
        for recommendation in RECOMMENDATIONS.get(code, []):
            if recommendation not in recommendations:
                recommendations.append(recommendation)

    return recommendations

def evaluate_process(data):
    state = data["batch_state"]
    temperature = data["temperature"]
    pressure = data["pressure"]

    reasons = []

    if state == "REACTION":
        if temperature > 82.0:
            reasons.append({
                "code": "HIGH_TEMPERATURE",
                "detail": f"Temperature high ({temperature} > 82.0)"
            })

        if pressure > 3.2:
            reasons.append({
                "code": "HIGH_PRESSURE",
                "detail": f"Pressure high ({pressure} > 3.2)"
            })

    if reasons:
        return "PROCESS_ANOMALY", reasons

    return "NORMAL", [{
        "code": "NORMAL",
        "detail": "Process conditions within normal range"
    }]