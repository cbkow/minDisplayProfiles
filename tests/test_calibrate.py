import unittest

from mindisplayprofiles import calibrate, colour

# A made-up display: off-P3 primaries, DCI white, a different power law per channel.
PRIMARIES = ((0.671, 0.325), (0.267, 0.682), (0.148, 0.060))
WHITE = (0.3175, 0.3514)
GAMMAS = (2.10, 2.16, 2.25)
PEAK = 200.0
MATRIX = colour.rgb_to_xyz_matrix(WHITE, PRIMARIES)


def show(rgb):
    """What a colorimeter would read from the made-up display."""
    X, Y, Z = colour.mul(MATRIX, [v ** g for v, g in zip(rgb, GAMMAS)])
    s = X + Y + Z
    return {"rgb": list(rgb), "Y": PEAK * Y, "x": X / s, "y": Y / s}


def through(curves, rgb):
    """The reading for a signal sent through vcgt curves."""
    n = len(curves[0]) - 1
    out = []
    for curve, v in zip(curves, rgb):
        i = min(int(v * n), n - 1)
        out.append(curve[i] + (curve[i + 1] - curve[i]) * (v * n - i))
    reading = show(out)
    reading["rgb"] = list(rgb)
    return reading


NATIVE = [show(p) for p in calibrate.PATCHES]


class CalibrateTests(unittest.TestCase):
    def test_model_recovers_the_display(self):
        M, levels, responses = calibrate.display_model(NATIVE)
        self.assertEqual(levels[0], 0.0)
        self.assertEqual(levels[-1], 1.0)
        for c in range(3):
            for v, got in zip(levels, responses[c]):
                self.assertAlmostEqual(got, v ** GAMMAS[c], places=9)

    def check_target(self, target_white, tone, eotf):
        curves, info = calibrate.curves_from_measurement(NATIVE, target_white, tone)
        self.assertAlmostEqual(info["native_white"][0], WHITE[0], places=6)
        self.assertAlmostEqual(max(info["gains"]), 1.0)
        white = through(curves, (1, 1, 1))
        self.assertAlmostEqual(white["Y"], PEAK * info["kept"], delta=0.05)
        for v in (0.02, 0.05, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0):
            got = through(curves, (v, v, v))
            self.assertAlmostEqual(got["x"], target_white[0], delta=0.0005, msg=v)
            self.assertAlmostEqual(got["y"], target_white[1], delta=0.0005, msg=v)
            self.assertAlmostEqual(got["Y"] / white["Y"] / eotf(v), 1.0, delta=0.01, msg=v)

    def test_display_p3_target(self):
        self.check_target(colour.D65, "srgb", calibrate.srgb_eotf)

    def test_other_white_and_gamma(self):
        self.check_target((0.3150, 0.3350), "2.4", lambda s: s ** 2.4)

    def test_check_reports_no_error_for_a_perfect_result(self):
        curves, _ = calibrate.curves_from_measurement(NATIVE)
        readings = [through(curves, p) for p in calibrate.PATCHES]
        for level, Y, tone, dx, dy in calibrate.check(readings):
            if level >= 0.05:
                self.assertAlmostEqual(tone, 0.0, delta=1.0, msg=level)
            self.assertAlmostEqual(dx, 0.0, delta=0.0005)
            self.assertAlmostEqual(dy, 0.0, delta=0.0005)

    def test_refine_converges_from_a_rough_start(self):
        # Start from straight-line curves that only fix white, as the first prototype did.
        gains, _ = colour.white_gains(WHITE, primaries=PRIMARIES)
        curves = [[i / 255 * g ** (1 / 2.2) for i in range(256)] for g in gains]
        for _ in range(6):
            readings = [through(curves, p) for p in calibrate.PATCHES]
            curves = calibrate.refine(curves, NATIVE, readings)
        readings = [through(curves, p) for p in calibrate.PATCHES]
        for level, Y, tone, dx, dy in calibrate.check(readings):
            self.assertAlmostEqual(tone, 0.0, delta=1.0, msg=level)
            self.assertAlmostEqual(dx, 0.0, delta=0.0005, msg=level)
            self.assertAlmostEqual(dy, 0.0, delta=0.0005, msg=level)

    def test_retarget_moves_white_and_keeps_tone(self):
        curves, _ = calibrate.curves_from_measurement(NATIVE)
        target = (0.3067, 0.3180)
        moved = calibrate.retarget(curves, NATIVE, colour.D65, target)
        white = through(moved, (1, 1, 1))
        for v in (0.1, 0.3, 0.5, 0.8, 1.0):
            got = through(moved, (v, v, v))
            self.assertAlmostEqual(got["x"], target[0], delta=0.001, msg=v)
            self.assertAlmostEqual(got["y"], target[1], delta=0.001, msg=v)
            self.assertAlmostEqual(got["Y"] / white["Y"] / calibrate.srgb_eotf(v), 1.0, delta=0.01, msg=v)
        for old, new in zip(curves, moved):
            self.assertLessEqual(new[-1], old[-1])

    def test_curves_are_monotonic_and_in_range(self):
        curves, _ = calibrate.curves_from_measurement(NATIVE)
        for curve in curves:
            self.assertEqual(len(curve), 256)
            self.assertEqual(curve[0], 0.0)
            self.assertLessEqual(curve[-1], 1.0)
            self.assertTrue(all(b >= a for a, b in zip(curve, curve[1:])))


if __name__ == "__main__":
    unittest.main()
