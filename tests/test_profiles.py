import hashlib
import unittest

from mindisplayprofiles import colour, icc

# The four profiles the first prototype script wrote: name, assumed native white,
# signal % at full white (R, G, B), peak brightness kept %, SHA-1 of the file.
PROTOTYPES = [
    ("AW P3 DCI", (0.3140, 0.3510), (97.7, 92.0, 100.0), 86.9, "3dc9fc8cb2201c9ebfa8ce54abeca0aa175cdb45"),
    ("AW P3 D60", (0.32168, 0.33767), (94.8, 96.6, 100.0), 92.3, "1a5a5c4f0367d9af8baccfdf6684f7c688bb3a87"),
    ("AW P3 D60 g25", (0.31976, 0.34100), (95.5, 95.4, 100.0), 90.9, "62fefb4b13df1e70ac8050474810a676daeea022"),
    ("AW P3 D60 g50", (0.31784, 0.34434), (96.2, 94.3, 100.0), 89.6, "7602c23371e3a34f3884b740c031324c878347b4"),
]


def build(name, white):
    gains, _ = colour.white_gains(white)
    return icc.build_profile(name, icc.scale_curves(colour.signal_scales(gains)))


class GainTests(unittest.TestCase):
    def test_kickstart_table(self):
        for name, white, signal, kept, _ in PROTOTYPES:
            gains, Y = colour.white_gains(white)
            for got, want in zip(colour.signal_scales(gains), signal):
                self.assertAlmostEqual(100 * got, want, delta=0.05, msg=name)
            self.assertAlmostEqual(100 * Y, kept, delta=0.05, msg=name)

    def test_d65_needs_no_correction(self):
        gains, Y = colour.white_gains(colour.D65)
        for g in gains:
            self.assertAlmostEqual(g, 1.0)
        self.assertAlmostEqual(Y, 1.0)

    def test_gains_land_on_target(self):
        white = (0.318, 0.344)
        gains, _ = colour.white_gains(white)
        X, Y, Z = colour.mul(colour.rgb_to_xyz_matrix(white), gains)
        self.assertAlmostEqual(X / (X + Y + Z), colour.D65[0])
        self.assertAlmostEqual(Y / (X + Y + Z), colour.D65[1])


class ProfileTests(unittest.TestCase):
    def test_matches_prototype_profiles(self):
        for name, white, _, _, digest in PROTOTYPES:
            self.assertEqual(hashlib.sha1(build(name, white)).hexdigest(), digest, name)

    def test_round_trip(self):
        data = build("Round trip", (0.318, 0.344))
        with open(icc.DISPLAY_P3, "rb") as f:
            base = f.read()
        tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
        self.assertEqual(len(data) % 4, 0)
        self.assertEqual(int.from_bytes(data[:4], "big"), len(data))
        self.assertEqual(icc.read_mluc(tags[b"desc"]), "Round trip")
        for sig, off, size in icc.read_tags(base):
            if sig != b"desc":
                self.assertEqual(tags[sig], base[off:off + size], sig)
        red, green, blue = icc.read_vcgt(tags[b"vcgt"])
        self.assertEqual(len(blue), 256)
        self.assertEqual(blue, [i * 257 for i in range(256)])
        self.assertEqual(red[0], 0)
        self.assertLess(red[-1], 65535)

    def test_extra_tags_are_added_once_and_curves_survive(self):
        gains, _ = colour.white_gains((0.318, 0.344))
        curves = icc.scale_curves(colour.signal_scales(gains))
        plain = icc.build_profile("Tagged", curves)
        identity = {b"mmod": b"mmod" + bytes(36)}
        tagged = icc.build_profile("Tagged", curves, base=plain, extra=identity)
        again = icc.build_profile("Tagged", curves, base=tagged, extra=identity)
        self.assertEqual(tagged, again)
        names = [sig for sig, _, _ in icc.read_tags(tagged)]
        self.assertEqual(names.count(b"mmod"), 1)
        self.assertEqual(names.count(b"vcgt"), 1)
        before = {sig: plain[off:off + size] for sig, off, size in icc.read_tags(plain)}
        after = {sig: tagged[off:off + size] for sig, off, size in icc.read_tags(tagged)}
        for sig in before:
            self.assertEqual(before[sig], after[sig], sig)

    def test_version_2_base_gets_a_version_2_name(self):
        gains, _ = colour.white_gains((0.318, 0.344))
        curves = icc.scale_curves(colour.signal_scales(gains))
        v4 = icc.build_profile("Old style", curves)
        v2_base = v4[:8] + bytes([2, 0x10, 0, 0]) + v4[12:]
        built = icc.build_profile("Old style", curves, base=v2_base)
        tags = {sig: built[off:off + size] for sig, off, size in icc.read_tags(built)}
        self.assertEqual(tags[b"desc"][:4], b"desc")
        self.assertEqual(icc.read_name(tags[b"desc"]), "Old style")
        v4_tags = {sig: v4[off:off + size] for sig, off, size in icc.read_tags(v4)}
        self.assertEqual(icc.read_name(v4_tags[b"desc"]), "Old style")

    def test_apple_localised_name_is_renamed_too(self):
        gains, _ = colour.white_gains((0.318, 0.344))
        curves = icc.scale_curves(colour.signal_scales(gains))
        base = icc.build_profile("Factory name", curves, extra={b"dscm": icc.mluc("Factory name")})
        built = icc.build_profile("New name", curves, base=base)
        tags = {sig: built[off:off + size] for sig, off, size in icc.read_tags(built)}
        self.assertEqual(icc.read_mluc(tags[b"dscm"]), "New name")
        self.assertEqual(icc.read_name(tags[b"desc"]), "New name")

    def test_rebuilding_replaces_vcgt(self):
        once = build("Twice", (0.318, 0.344))
        gains, _ = colour.white_gains((0.318, 0.344))
        curves = icc.scale_curves(colour.signal_scales(gains))
        self.assertEqual(icc.build_profile("Twice", curves, base=once), once)


class ColorantTests(unittest.TestCase):
    def test_nominal_p3_reproduces_apples_display_p3(self):
        with open(icc.DISPLAY_P3, "rb") as f:
            data = f.read()
        tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
        colorants, chad = colour.profile_colorants(colour.D65, colour.P3_PRIMARIES)
        for sig, got in zip((b"rXYZ", b"gXYZ", b"bXYZ"), colorants):
            for a, b in zip(got, icc.read_fixed(tags[sig])):
                self.assertAlmostEqual(a, b, delta=0.0003, msg=sig)
        for a, b in zip([v for row in chad for v in row], icc.read_fixed(tags[b"chad"])):
            self.assertAlmostEqual(a, b, delta=0.0003)

    def test_colorants_add_up_to_d50_and_tags_round_trip(self):
        colorants, chad = colour.profile_colorants((0.3120, 0.3215), ((0.677, 0.312), (0.271, 0.682), (0.148, 0.051)))
        for k in range(3):
            self.assertAlmostEqual(sum(c[k] for c in colorants), colour.D50_XYZ[k], places=6)
        out = icc.build_profile("x", icc.scale_curves((1, 1, 1)), extra={b"rXYZ": icc.xyz_tag(colorants[0]), b"chad": icc.matrix_tag(chad)})
        tags = {sig: out[off:off + size] for sig, off, size in icc.read_tags(out)}
        self.assertEqual(len(icc.read_tags(out)), 11)
        for a, b in zip(icc.read_fixed(tags[b"rXYZ"]), colorants[0]):
            self.assertAlmostEqual(a, b, delta=0.00002)


if __name__ == "__main__":
    unittest.main()
