"""Colour maths: chromaticities, RGB-to-XYZ matrices, white-point gains."""

P3_PRIMARIES = ((0.680, 0.320), (0.265, 0.690), (0.150, 0.060))
D65 = (0.3127, 0.3290)

# Where D65 sits under each observer ArgyllCMS offers (computed with spec2cie
# from the D65 spectrum). Readings taken with an observer must be aimed at
# that observer's D65, not at the 1931 numbers.
D65_BY_OBSERVER = {
    "1931_2": D65,
    "2015_2": (0.31345, 0.33080),
    "1964_10": (0.31382, 0.33100),
    "2015_10": (0.31379, 0.33127),
}

# The white used for QD-OLED panels, in 2015_2 numbers. It was picked by eye
# on two Dell QD-OLEDs: D65 under 2015_2 still looked green-teal in dark
# greys, and this white (0.0046 higher in x, 0.0012 higher in y) did not.
QD_OLED_WHITE = (0.3180, 0.3320)
QD_OLED_OBSERVER = "2015_2"


def inv(m):
    a, b, c, d, e, f, g, h, i = [x for r in m for x in r]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    return [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]


def mul(m, v):
    return [sum(m[r][k] * v[k] for k in range(3)) for r in range(3)]


def xy_to_XYZ(x, y):
    """Chromaticity to XYZ with Y = 1."""
    return [x / y, 1.0, (1 - x - y) / y]


def rgb_to_xyz_matrix(white, primaries=P3_PRIMARIES):
    """Matrix taking linear RGB to XYZ for the given primaries and white (xy)."""
    P = [xy_to_XYZ(*p) for p in primaries]
    M = [[P[c][r] for c in range(3)] for r in range(3)]
    S = mul(inv(M), xy_to_XYZ(*white))
    return [[M[r][c] * S[c] for c in range(3)] for r in range(3)]


def white_gains(native_white, target_white=D65, primaries=P3_PRIMARIES):
    """Linear per-channel gains that move a display's white to the target.

    Returns (gains, Y): gains are normalised so the largest is 1.0, and Y is
    the fraction of peak luminance left after applying them.
    """
    m = rgb_to_xyz_matrix(native_white, primaries)
    g = mul(inv(m), xy_to_XYZ(*target_white))
    top = max(g)
    g = [x / top for x in g]
    Y = sum(m[1][c] * g[c] for c in range(3))
    return g, Y


def signal_scales(gains, gamma=2.2):
    """Linear gains expressed as signal-domain scales for a power-law display."""
    return [g ** (1 / gamma) for g in gains]


# The ICC profile connection white (D50) and the Bradford cone matrix that
# profiles use to adapt a display's white to it.
D50_XYZ = [0.9642, 1.0, 0.8249]
BRADFORD = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]]


def matmul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3)] for r in range(3)]


def adaptation_to_d50(white):
    """The Bradford matrix taking XYZ under the given white (xy) to XYZ under D50."""
    src = mul(BRADFORD, xy_to_XYZ(*white))
    dst = mul(BRADFORD, D50_XYZ)
    scale = [[dst[r] / src[r] if r == c else 0.0 for c in range(3)] for r in range(3)]
    return matmul(inv(BRADFORD), matmul(scale, BRADFORD))


def profile_colorants(white, primaries):
    """What an ICC matrix profile stores for a display with this white and these primaries (xy).

    Returns (colorants, chad): the red, green and blue XYZ adapted to D50, which
    add up to D50, and the adaptation matrix itself.
    """
    chad = adaptation_to_d50(white)
    m = matmul(chad, rgb_to_xyz_matrix(white, primaries))
    return [[m[r][c] for r in range(3)] for c in range(3)], chad
