"""Turn a native measurement into vcgt curves, and check a result against the target."""

import math

from . import colour

# Sixteenths, with extra steps in the shadows where displays track worst.
GREY_LEVELS = sorted([i / 16 for i in range(1, 17)] + [1 / 32, 3 / 64, 3 / 32, 5 / 32, 7 / 32])
PRIMARIES = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
# White first and last, to show drift over the run.
PATCHES = [[1, 1, 1]] + PRIMARIES + [[v, v, v] for v in GREY_LEVELS[:-1]] + [[1, 1, 1]]


def srgb_eotf(s):
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def tone_function(tone):
    """'srgb', or a number for a pure power law."""
    if tone == "srgb":
        return srgb_eotf
    gamma = float(tone)
    return lambda s: s ** gamma


def XYZ(reading):
    Y, x, y = reading["Y"], reading["x"], reading["y"]
    return [x * Y / y, Y, (1 - x - y) * Y / y]


def _find(readings, rgb):
    """Average of the readings for one patch."""
    hits = [XYZ(r) for r in readings if all(abs(a - b) < 1e-6 for a, b in zip(r["rgb"], rgb))]
    if not hits:
        raise ValueError("measurement has no patch %s" % (rgb,))
    return [sum(h[k] for h in hits) / len(hits) for k in range(3)]


def display_model(readings):
    """Describe a display from readings of white, the primaries and a grey ramp.

    Returns (matrix, levels, responses): the matrix takes linear channel
    amounts (1.0 = channel fully on) to absolute XYZ, and responses[c][i] is
    channel c's linear output at signal levels[i]. The grey ramp is split into
    channels with the matrix, which relies on the display being additive.
    """
    white = _find(readings, [1, 1, 1])
    P = [_find(readings, p) for p in PRIMARIES]
    M = [[P[c][r] for c in range(3)] for r in range(3)]
    # Scale each primary so the three add up to the measured white exactly.
    k = colour.mul(colour.inv(M), white)
    M = [[M[r][c] * k[c] for c in range(3)] for r in range(3)]
    Minv = colour.inv(M)

    greys = sorted({r["rgb"][0] for r in readings if r["rgb"][0] == r["rgb"][1] == r["rgb"][2] and r["rgb"][0] > 0})
    levels = [0.0]
    responses = [[0.0], [0.0], [0.0]]
    for v in greys:
        lin = colour.mul(Minv, _find(readings, [v, v, v]))
        levels.append(v)
        for c in range(3):
            responses[c].append(max(lin[c], responses[c][-1]))  # keep it monotonic
    if levels[-1] != 1.0:
        raise ValueError("measurement has no full white")
    return M, levels, responses


def _signal_for(levels, response, want):
    """The signal level at which a channel puts out the wanted linear amount.

    Interpolates between measured points as a power law (straight in log-log),
    and carries the lowest segment's power law down to black, where a
    colorimeter cannot read.
    """
    if want <= 0:
        return 0.0
    points = [(v, r) for v, r in zip(levels, response) if r > 0]
    for i in range(1, len(points)):
        if want <= points[i][1] or i == len(points) - 1:
            (v0, r0), (v1, r1) = points[i - 1], points[i]
            if i == 1:
                # Readings near black are noisy; keep the slope plausible.
                slope = min(3.0, max(1.5, math.log(r1 / r0) / math.log(v1 / v0))) if r1 > r0 else 2.2
                return min(1.0, v1 * (want / r1) ** (1 / slope))
            if r1 <= r0:
                return v1
            t = math.log(want / r0) / math.log(r1 / r0)
            return min(1.0, v0 * (v1 / v0) ** t)
    return 1.0


def curves_from_measurement(readings, target_white=colour.D65, tone="srgb", entries=256):
    """vcgt curves that bring the measured display to the target white and tone curve.

    Returns (curves, info). info holds the measured white, the linear channel
    gains at full white, and the fraction of peak luminance kept.
    """
    M, levels, responses = display_model(readings)
    eotf = tone_function(tone)
    gains = colour.mul(colour.inv(M), colour.xy_to_XYZ(*target_white))
    top = max(gains)
    gains = [g / top for g in gains]
    curves = []
    for c in range(3):
        curve = []
        for i in range(entries):
            curve.append(_signal_for(levels, responses[c], gains[c] * eotf(i / (entries - 1))))
        curves.append(curve)
    X, Y, Z = colour.mul(M, [1, 1, 1])
    kept = sum(M[1][c] * gains[c] for c in range(3)) / Y
    info = {"native_white": (X / (X + Y + Z), Y / (X + Y + Z)), "native_peak": Y, "gains": gains, "kept": kept}
    return curves, info


def refine(curves, native, through, target_white=colour.D65, tone="srgb"):
    """Correct curves using grey readings taken through them.

    At each measured grey the channel amounts actually produced are compared
    with the amounts wanted, and the curve is nudged by that ratio. The white
    reading's luminance is kept, so only white's colour and the ramp change.
    """
    M, _, _ = display_model(native)
    Minv = colour.inv(M)
    eotf = tone_function(tone)
    peak = _find(through, [1, 1, 1])[1]
    full = colour.mul(Minv, [peak * v for v in colour.xy_to_XYZ(*target_white)])
    levels = sorted({r["rgb"][0] for r in through if r["rgb"][0] == r["rgb"][1] == r["rgb"][2] and r["rgb"][0] > 0})
    factors = [[], [], []]
    for v in levels:
        got = colour.mul(Minv, _find(through, [v, v, v]))
        for c in range(3):
            ratio = full[c] * eotf(v) / got[c] if got[c] > 0 else 1.0
            factors[c].append(math.log(min(1.25, max(0.8, ratio ** (1 / 2.2)))))
    out = []
    for c in range(3):
        n = len(curves[c]) - 1
        new = []
        for i, value in enumerate(curves[c]):
            s = i / n
            if s <= levels[0]:
                f = factors[c][0]
            else:
                k = next(j for j in range(1, len(levels)) if s <= levels[j])
                t = (s - levels[k - 1]) / (levels[k] - levels[k - 1])
                f = factors[c][k - 1] + (factors[c][k] - factors[c][k - 1]) * t
            value = min(1.0, value * math.exp(f))
            new.append(max(value, new[-1]) if new else value)
        out.append(new)
    return out


def retarget(curves, native, old_white, new_white, gamma=2.2):
    """Move finished curves from one target white to another without re-measuring.

    Each channel is scaled by the change in its linear gain, treating the
    display as a power law. Good for small moves; refine afterwards for accuracy.
    """
    M, _, _ = display_model(native)
    Minv = colour.inv(M)
    old = colour.mul(Minv, colour.xy_to_XYZ(*old_white))
    new = colour.mul(Minv, colour.xy_to_XYZ(*new_white))
    ratio = [n / o for n, o in zip(new, old)]
    # Only ever turn channels down, so nothing is pushed past its present peak.
    scale = [(r / max(ratio)) ** (1 / gamma) for r in ratio]
    return [[v * k for v in curve] for curve, k in zip(curves, scale)]


def check(readings, target_white=colour.D65, tone="srgb"):
    """Compare grey readings taken through a profile with the target.

    Returns rows of (level, Y, tone error %, dx, dy) relative to the white reading.
    """
    eotf = tone_function(tone)
    white = _find(readings, [1, 1, 1])
    rows = []
    for v in sorted({r["rgb"][0] for r in readings if r["rgb"][0] == r["rgb"][1] == r["rgb"][2] and r["rgb"][0] > 0}):
        X, Y, Z = _find(readings, [v, v, v])
        s = X + Y + Z
        rows.append((v, Y, 100 * (Y / white[1] / eotf(v) - 1), X / s - target_white[0], Y / s - target_white[1]))
    return rows
