"""Evidence-based assessment with a chronological, local statistical model."""
from math import isfinite
import numpy as np

HORIZON = 5
MINIMUM_MOVE = 0.01
MODEL_MINIMUM = 85
MODEL_NAME = "Regularized logistic regression"
VERSION = "1.0"


def feature_vector(row):
    if row["sma200"] is None or row["macd_hist"] is None or row["rsi"] is None:
        return None
    price = row["close"]
    return (
        (row["ema9"] - row["ema20"]) / price,
        (price - row["sma50"]) / price,
        (row["sma50"] - row["sma200"]) / price,
        (row["rsi"] - 50) / 50,
        row["macd_hist"] / price,
        (row["relative_volume"] if row["relative_volume"] is not None else 1) - 1,
        row["return_5"], row["return_20"],
        row["atr_pct"] / 100,
    )


def model_probability(bars, rows, index, vectors=None):
    """Fit only targets observable by index, using next-open/fifth-close returns."""
    vectors = vectors if vectors is not None else [feature_vector(row) for row in rows]
    current = vectors[index]
    if current is None:
        return None, 0
    samples, labels = [], []
    for i in range(max(0, index - 650), index - HORIZON + 1):
        if vectors[i] is None:
            continue
        outcome = bars[i + HORIZON].close / bars[i + 1].open - 1
        if abs(outcome) >= MINIMUM_MOVE:
            samples.append(vectors[i])
            labels.append(1 if outcome > 0 else 0)
    if len(labels) < MODEL_MINIMUM or min(sum(labels), len(labels) - sum(labels)) < 12:
        return None, len(labels)

    x = np.asarray(samples, dtype=float)
    y = np.asarray(labels, dtype=float)
    center, scale = x.mean(axis=0), x.std(axis=0)
    scale = np.where(scale > 1e-8, scale, 1)
    x = np.clip((x - center) / scale, -5, 5)
    x = np.column_stack([x, np.ones(len(x))])
    weights = np.zeros(x.shape[1])
    for _ in range(160):
        guess = 1 / (1 + np.exp(-np.clip(x @ weights, -20, 20)))
        penalty = weights.copy()
        penalty[-1] = 0
        gradient = (x.T @ (guess - y)) / len(y) + .18 * penalty
        weights -= .18 * gradient

    point = np.append(np.clip((current - center) / scale, -5, 5), 1)
    value = float(1 / (1 + np.exp(-np.clip(point @ weights, -20, 20))))
    return round(value, 4), len(labels)


def evidence(text, weight, kind, url=None):
    return {"text": text, "weight": weight, "kind": kind, "url": url}


def signs(row):
    p = row["close"]
    above = row["ema20"] is not None and p > row["ema9"] > row["ema20"]
    below = row["ema20"] is not None and p < row["ema9"] < row["ema20"]
    short = 1 if above else -1 if below else 0
    long = 0
    if row["sma200"] is not None:
        long = 1 if p > row["sma50"] > row["sma200"] else (
            -1 if p < row["sma50"] < row["sma200"] else 0)
    momentum = 0
    if row["macd_hist"] is not None and row["rsi"] is not None:
        momentum = 1 if row["macd_hist"] > 0 and 52 <= row["rsi"] < 77 else (
            -1 if row["macd_hist"] < 0 and 23 < row["rsi"] <= 48 else 0)
    structure = 1 if row["structure"].startswith("Higher") else (
        -1 if row["structure"].startswith("Lower") else 0)
    # Correlated moving averages count as one group for confirmation.
    trend = short if short == long else (0 if short and long else short or long)
    return short, long, momentum, structure, trend


def assess(row, probability, samples, context=None, replay=False):
    context = context or {}
    short, long, momentum, structure, trend = signs(row)
    items = []
    if short:
        side = "above" if short > 0 else "below"
        items.append(evidence(f"Close is {side} the 9-day and 20-day EMAs, which agree.", short * .8, "Trend"))
    if long:
        side = "above" if long > 0 else "below"
        items.append(evidence(f"Close is {side} the 50-day and 200-day averages, which agree.", long * .8, "Trend"))
    if momentum:
        items.append(evidence(f"MACD and RSI ({row['rsi']:.1f}) agree on momentum.", momentum, "Momentum"))
    if structure:
        items.append(evidence(f"Confirmed swing pivots form {row['structure'].lower()}.", structure, "Structure"))

    market = context.get("market") or []
    moves = [item["return_20"] for item in market if item.get("return_20") is not None]
    market_weight = 0
    if moves and all(move > .01 for move in moves):
        market_weight = .45
    if moves and all(move < -.01 for move in moves):
        market_weight = -.45
    if market_weight:
        lead = ", ".join(item["symbol"] for item in market)
        items.append(evidence(f"{lead} benchmark momentum is {'positive' if market_weight > 0 else 'negative'}.",
                              market_weight, "Market"))

    if probability is not None and abs(probability - .5) >= .07:
        weight = max(-.6, min(.6, (probability - .5) * 2))
        items.append(evidence(f"The local model leans {'positive' if weight > 0 else 'negative'} "
                              f"across {samples} historical examples.", weight, "Model"))
    for item in context.get("facts_for_model", []):
        items.append(evidence(item["text"], item["weight"], item["kind"], item.get("url")))

    score = sum(item["weight"] for item in items)
    if open_event_risk(context):
        score *= .80
    bias = ("Bullish" if score >= 2.65 else "Cautiously bullish" if score >= .75 else
            "Bearish" if score <= -2.65 else "Cautiously bearish" if score <= -.75 else "Neutral")
    direction = 1 if score > 0 else -1
    supporting = [item for item in items if item["weight"] * direction > 0]
    conflicting = [item for item in items if item["weight"] * direction < 0]
    if not supporting:
        supporting.append(evidence("The available indicators show limited directional agreement.", 0, "Coverage"))
    if not conflicting:
        conflicting.append(evidence("The evaluated groups show no direct directional conflict.", 0, "Coverage"))

    risks = []
    if row["atr_pct"] is not None and row["atr_pct"] >= 3:
        risks.append(f"Daily ATR is {row['atr_pct']:.1f}% of price. Large daily moves can overwhelm a pattern.")
    if row["rsi"] is not None and (row["rsi"] >= 70 or row["rsi"] <= 30):
        risks.append(f"RSI is {row['rsi']:.1f}, an extreme reading that can persist or reverse.")
    if row["relative_volume"] is not None and row["relative_volume"] < .8:
        risks.append("Volume is below 80% of its prior 20-session average.")
    if open_event_risk(context):
        risks.append("An earnings release or major economic report is scheduled within two calendar days.")
    if row["sma200"] is None:
        risks.append("Fewer than 200 observed sessions are available for the long-term trend.")
    if not risks:
        risks.append("New information, overnight gaps, and execution costs can change a paper outcome.")

    limitations = []
    if replay:
        limitations.append("Historical replay uses price and benchmark data available for that session.")
    elif not context.get("filings"):
        limitations.append("Issuer filing coverage is limited.")
    elif not context.get("facts_for_model"):
        limitations.append("The current research sources contribute no comparable directional surprise.")
    if probability is None:
        limitations.append("The model needs more examples with observed outcomes.")
    elif abs(probability - .5) < .10:
        limitations.append("The model has a weak directional lean.")
    if not market:
        limitations.append("A same-session benchmark was unavailable.")
    if conflicting[0]["weight"] != 0:
        limitations.append("Some evidence points in the opposite direction.")
    uncertainty = "High" if (len(limitations) >= 2 or bias == "Neutral" or open_event_risk(context)) else "Moderate"

    return {
        "bias": bias, "score": round(score, 2), "supporting": supporting,
        "conflicting": conflicting, "risks": risks, "uncertainty": uncertainty,
        "limitations": limitations, "probability_up": probability, "samples": samples,
        "model": MODEL_NAME, "version": VERSION,
        "groups": {"trend": trend, "momentum": momentum, "structure": structure, "market": market_weight},
    }


def open_event_risk(context):
    return bool(context.get("event_risk"))


def classify_pattern(pattern, assessment, row, context):
    _, direction, _ = pattern
    groups = assessment["groups"]
    agreements = sum(groups[name] == direction for name in ("trend", "momentum", "structure"))
    volume = row["relative_volume"]
    minimum_volume = 1.2 if pattern[0].startswith("Range") else 1.0
    confirmed = (agreements >= 2 and volume is not None and volume >= minimum_volume
                 and assessment["score"] * direction >= .75
                 and groups["market"] * direction >= 0 and not open_event_risk(context))
    explanations = [
        f"{agreements} of 3 indicator groups agree with the pattern.",
        f"Relative volume is {volume:.2f}×. Confirmation requires {minimum_volume:.2f}×."
        if volume is not None else "Relative volume is unavailable.",
    ]
    if groups["market"] * direction < 0:
        explanations.append("The broad-market benchmark points the other way.")
    if open_event_risk(context):
        explanations.append("The upcoming event keeps the pattern unconfirmed.")
    return confirmed, explanations


def finite_number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return value
    return None
