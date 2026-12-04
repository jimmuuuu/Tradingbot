"""Daily indicators and price-pattern detection without look-ahead."""
from math import log, sqrt
from statistics import fmean, stdev


def smoothed(values, length, alpha=None):
    result = [None] * len(values)
    available = [i for i, value in enumerate(values) if value is not None]
    if len(available) < length:
        return result
    seed = available[length - 1]
    result[seed] = fmean(values[i] for i in available[:length])
    weight = alpha if alpha is not None else 2 / (length + 1)
    prior = result[seed]
    for index in available[length:]:
        prior = weight * values[index] + (1 - weight) * prior
        result[index] = prior
    return result


def moving_average(values, length):
    return [
        fmean(values[i + 1 - length:i + 1]) if i + 1 >= length else None
        for i in range(len(values))
    ]


def structure_at(bars, index, window=50):
    # A two-bar pivot becomes visible only after both bars to its right close.
    highs, lows = [], []
    for pivot in range(max(2, index - window + 1), index - 1):
        hi, lo = bars[pivot].high, bars[pivot].low
        neighbors = bars[pivot - 2:pivot] + bars[pivot + 1:pivot + 3]
        if hi > max(bar.high for bar in neighbors):
            highs.append(hi)
        if lo < min(bar.low for bar in neighbors):
            lows.append(lo)
    if len(highs) < 2 or len(lows) < 2:
        return "Unclear structure"
    if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
        return "Higher highs & higher lows"
    if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
        return "Lower highs & lower lows"
    return "Mixed swing structure"


def indicators(bars):
    close = [bar.close for bar in bars]
    changes = [None] + [later - earlier for earlier, later in zip(close, close[1:])]
    gains = smoothed([None if change is None else max(change, 0) for change in changes],
                     14, 1 / 14)
    losses = smoothed([None if change is None else max(-change, 0) for change in changes],
                      14, 1 / 14)
    rsi = []
    for gain, loss in zip(gains, losses):
        if loss is None:
            rsi.append(None)
        elif loss == 0:
            rsi.append(100.0 if gain else 50.0)
        else:
            rsi.append(100 - 100 / (1 + gain / loss))
    fast, slow = smoothed(close, 12), smoothed(close, 26)
    macd = [None if right is None else left - right for left, right in zip(fast, slow)]
    signal = smoothed(macd, 9)
    ranges = [
        max(bar.high - bar.low, abs(bar.high - close[i - 1]), abs(bar.low - close[i - 1]))
        if i else bar.high - bar.low for i, bar in enumerate(bars)
    ]
    atr = smoothed(ranges, 14, 1 / 14)
    ema9, ema20 = smoothed(close, 9), smoothed(close, 20)
    sma50, sma200 = moving_average(close, 50), moving_average(close, 200)
    returns = [log(right / left) for left, right in zip(close, close[1:])]
    result = []
    for i, bar in enumerate(bars):
        prior = bars[max(0, i - 20):i]
        average_volume = fmean(item.volume for item in prior) if len(prior) == 20 else None
        result.append({
            "date": bar.date, "close": bar.close, "ema9": ema9[i], "ema20": ema20[i],
            "sma50": sma50[i], "sma200": sma200[i], "rsi": rsi[i],
            "macd": macd[i], "macd_signal": signal[i],
            "macd_hist": None if signal[i] is None else macd[i] - signal[i],
            "atr": atr[i], "atr_pct": atr[i] / bar.close * 100 if atr[i] is not None else None,
            "volatility": stdev(returns[i - 20:i]) * sqrt(252) * 100 if i >= 20 else None,
            "volume": bar.volume, "volume_avg": average_volume,
            "relative_volume": bar.volume / average_volume if average_volume else None,
            "support": min(item.low for item in prior) if len(prior) == 20 else None,
            "resistance": max(item.high for item in prior) if len(prior) == 20 else None,
            "structure": structure_at(bars, i),
            "return_5": close[i] / close[i - 5] - 1 if i >= 5 else None,
            "return_20": close[i] / close[i - 20] - 1 if i >= 20 else None,
        })
    return result


def detect_pattern(bar, current, prior):
    if not prior or prior["resistance"] is None or current["sma50"] is None:
        return None
    if bar.close > current["resistance"] and prior["close"] <= prior["resistance"]:
        return "Range breakout", 1, current["resistance"]
    if bar.close < current["support"] and prior["close"] >= prior["support"]:
        return "Range breakdown", -1, current["support"]
    rising = current["ema20"] > current["sma50"] and current["ema9"] > current["ema20"]
    falling = current["ema20"] < current["sma50"] and current["ema9"] < current["ema20"]
    if rising and bar.low <= current["ema20"] < bar.close and bar.close > current["ema9"]:
        if prior["close"] <= prior["ema9"]:
            return "Uptrend pullback", 1, current["ema20"]
    if falling and bar.high >= current["ema20"] > bar.close and bar.close < current["ema9"]:
        if prior["close"] >= prior["ema9"]:
            return "Downtrend pullback", -1, current["ema20"]
    return None
