"""Command line: python3 -m mindisplayprofiles <command> ..."""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

from . import calibrate, colour, icc

HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "measure.swift")
INSTALL_DIR = os.path.expanduser("~/Library/ColorSync/Profiles")
SYSTEM_DIR = "/Library/ColorSync/Profiles/Displays"


def list_displays():
    out = subprocess.run(["swift", HELPER, "list"], check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def reset_profile_list():
    """Make macOS rebuild its list of installed profiles.

    The per-user ColorSync agent holds the list and does not notice new files.
    Removing its cache file is not enough on its own: the agent has to be
    killed (launchd starts it again on demand) before it rescans the folders.
    Apps that are already open still need to be quit and reopened.
    """
    cache_dir = subprocess.run(["getconf", "DARWIN_USER_CACHE_DIR"], stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
    cache = os.path.join(cache_dir, "com.apple.colorsync.profiles.%d" % os.getuid())
    if cache_dir and os.path.exists(cache):
        os.remove(cache)
    subprocess.run(["killall", "-KILL", "colorsync.useragent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def displays(args):
    for d in list_displays():
        print("%3d  %-28s serial %-11d %s%s" % (d["id"], d["name"], d["serial"], d["profile"] or "(factory profile)",
                                               "  [main]" if d["main"] else ""))


def install(args):
    name = os.path.basename(args.profile)
    if os.path.exists(os.path.join(SYSTEM_DIR, name)):
        sys.exit("%s is already in %s; remove that copy first or it will be listed twice" % (name, SYSTEM_DIR))
    os.makedirs(INSTALL_DIR, exist_ok=True)
    target = os.path.join(INSTALL_DIR, name)
    if os.path.abspath(args.profile) != target:
        shutil.copyfile(args.profile, target)
    reset_profile_list()
    print("installed %s (quit and reopen System Settings and other apps to see it listed)" % target)
    if args.display is not None:
        subprocess.run(["swift", HELPER, str(args.display), "--assign", target], check=True)


def assign(args):
    """Switch a display to an installed profile, leaving the profile list alone."""
    name = args.name if args.name.endswith(".icc") else args.name + ".icc"
    target = os.path.join(INSTALL_DIR, os.path.basename(name))
    if not os.path.exists(target):
        sys.exit("not installed: %s" % target)
    subprocess.run(["swift", HELPER, str(args.display), "--assign", target], check=True)


def uninstall(args):
    name = args.name if args.name.endswith(".icc") else args.name + ".icc"
    target = os.path.join(INSTALL_DIR, os.path.basename(name))
    if not os.path.exists(target):
        sys.exit("not installed: %s" % target)
    users = [d for d in list_displays() if d["profile"] and os.path.realpath(d["profile"]) == os.path.realpath(target)]
    if users:
        sys.exit("%s is in use by %s; assign another profile first" % (os.path.basename(target), ", ".join(d["name"] for d in users)))
    os.remove(target)
    reset_profile_list()
    print("removed", target)


def write_profile(path, name, curves, base=None):
    """Write a profile; base is the profile whose description to keep (default Display P3)."""
    with open(path, "wb") as f:
        f.write(icc.build_profile(name, curves, base=base))


def build(args):
    primaries = colour.P3_PRIMARIES
    if args.primaries:
        primaries = tuple(zip(args.primaries[0::2], args.primaries[1::2]))
    gains, Y = colour.white_gains(tuple(args.white), primaries=primaries)
    scales = colour.signal_scales(gains, args.gamma)
    out = args.output or args.name + ".icc"
    write_profile(out, args.name, icc.scale_curves(scales))
    print("%s | linear gains R %.4f G %.4f B %.4f | signal R %.1f%% G %.1f%% B %.1f%% | peak brightness kept %.1f%%"
          % (out, gains[0], gains[1], gains[2], *[100 * s for s in scales], 100 * Y))


def measure(args):
    # caffeinate keeps the display awake: a run is long enough for it to dim or sleep.
    command = ["caffeinate", "-d", "swift", HELPER, str(args.display)]
    if args.profile:
        command += ["--profile", args.profile]
    elif not args.installed:
        command += ["--native"]
    if args.ccss:
        command += ["--ccss", args.ccss]
    if args.observer != "1931_2":
        if not args.ccss:
            sys.exit("--observer needs --ccss: a colorimeter can only change observer with spectral data for the display")
        command += ["--observer", args.observer]
    command += ["--surround", str(args.surround), "--size", str(args.size)]
    patches = calibrate.PATCHES
    if args.between:
        # Greys halfway between the usual steps, to check what the usual steps cannot see.
        g = calibrate.GREY_LEVELS
        patches = [[1, 1, 1]] + [[(a + b) / 2] * 3 for a, b in zip(g, g[1:])] + [[1, 1, 1]]
    command += [",".join("%.6f" % v for v in p) for p in patches]

    result = {
        "date": datetime.date.today().isoformat(),
        "profile": os.path.basename(args.profile) if args.profile else ("installed" if args.installed else "native"),
        "ccss": os.path.basename(args.ccss) if args.ccss else None,
        "observer": args.observer,
        "instrument": "ArgyllCMS spotread -y n",
        "surround": args.surround,
        "patch_size": args.size,
        "readings": [],
    }
    if args.note:
        result["note"] = args.note
    process = subprocess.Popen(command, stdout=subprocess.PIPE, universal_newlines=True)
    for line in process.stdout:
        item = json.loads(line)
        if "display" in item:
            result["display"] = item["display"]
        elif "error" in item:
            print("no reading for %s" % item["rgb"], file=sys.stderr)
        else:
            result["readings"].append(item)
            print("%2d/%d  rgb %-27s Y %9.4f  x %.4f  y %.4f"
                  % (len(result["readings"]), len(patches), item["rgb"], item["Y"], item["x"], item["y"]))
    if process.wait() != 0:
        sys.exit("measurement failed; nothing written")
    greys = sorted((r["rgb"][0], r["Y"]) for r in result["readings"] if r["rgb"][0] == r["rgb"][1] == r["rgb"][2])
    if any(b[1] <= a[1] for a, b in zip(greys, greys[1:]) if b[0] > a[0]):
        sys.exit("grey readings do not rise with level, so something interrupted the run; nothing written")
    with open(args.output, "w") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    print("wrote", args.output)


def load(path):
    with open(path) as f:
        return json.load(f)


def target_of(args, measurement):
    """The target white: as given, or D65 under the observer the readings were taken with."""
    observer = measurement.get("observer", "1931_2")
    if args.qd_oled:
        if args.target_white:
            sys.exit("give --qd-oled or --target-white, not both")
        if observer != colour.QD_OLED_OBSERVER:
            sys.exit("--qd-oled needs readings taken with --observer %s (these used %s)" % (colour.QD_OLED_OBSERVER, observer))
        return colour.QD_OLED_WHITE
    if args.target_white:
        return tuple(args.target_white)
    return colour.D65_BY_OBSERVER[observer]


def calibrate_command(args):
    measurement = load(args.measurement)
    curves, info = calibrate.curves_from_measurement(measurement["readings"], target_of(args, measurement), args.tone)
    out = args.output or args.name + ".icc"
    base = None
    if args.base:
        with open(args.base, "rb") as f:
            base = f.read()
    write_profile(out, args.name, curves, base)
    print("%s | native white x %.4f y %.4f at %.1f cd/m2 | linear gains R %.4f G %.4f B %.4f | peak brightness kept %.1f%%"
          % (out, info["native_white"][0], info["native_white"][1], info["native_peak"], *info["gains"], 100 * info["kept"]))


def refine(args):
    native = load(args.native)
    through = load(args.through)
    if native.get("observer", "1931_2") != through.get("observer", "1931_2"):
        sys.exit("the two measurements were taken with different observers")
    with open(args.profile, "rb") as f:
        data = f.read()
    tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
    curves = [[v / 65535 for v in channel] for channel in icc.read_vcgt(tags[b"vcgt"])]
    name = args.name or icc.read_name(tags[b"desc"])
    out = args.output or args.profile
    write_profile(out, name, calibrate.refine(curves, native["readings"], through["readings"], target_of(args, through), args.tone), base=data)
    print("wrote", out)


def retarget(args):
    with open(args.native) as f:
        native = json.load(f)["readings"]
    with open(args.profile, "rb") as f:
        data = f.read()
    tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
    curves = [[v / 65535 for v in channel] for channel in icc.read_vcgt(tags[b"vcgt"])]
    old = tuple(args.from_white) if args.from_white else colour.D65
    out = args.output or args.name + ".icc"
    write_profile(out, args.name, calibrate.retarget(curves, native, old, tuple(args.to_white)), base=data)
    print("wrote", out)


def primaries(args):
    """Describe the display's own primaries in a profile, in place of the base's nominal ones."""
    measurement = load(args.measurement)
    if measurement.get("observer", "1931_2") != "1931_2":
        sys.exit("profiles are defined in CIE 1931 terms; measure with --observer 1931_2 (this file used %s)" % measurement["observer"])
    if measurement.get("profile") == "native":
        sys.exit("measure through the finished profile (--profile or --installed), so white is the calibrated white")
    readings = measurement["readings"]

    def xy(rgb):
        found = [r for r in readings if list(r["rgb"]) == rgb]
        if not found:
            sys.exit("no reading for %s in %s" % (rgb, args.measurement))
        return (sum(r["x"] for r in found) / len(found), sum(r["y"] for r in found) / len(found))

    white = xy([1.0, 1.0, 1.0])
    prims = [xy(p) for p in ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0])]
    colorants, chad = colour.profile_colorants(white, prims)
    with open(args.profile, "rb") as f:
        data = f.read()
    tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
    if data[8] < 4 or not {b"rXYZ", b"gXYZ", b"bXYZ", b"chad"} <= set(tags):
        sys.exit("%s is not a version 4 matrix profile with a chad tag" % args.profile)
    curves = [[v / 65535 for v in channel] for channel in icc.read_vcgt(tags[b"vcgt"])]
    extra = {b"rXYZ": icc.xyz_tag(colorants[0]), b"gXYZ": icc.xyz_tag(colorants[1]),
             b"bXYZ": icc.xyz_tag(colorants[2]), b"chad": icc.matrix_tag(chad)}
    out = args.output or args.name + ".icc"
    with open(out, "wb") as f:
        f.write(icc.build_profile(args.name, curves, base=data, extra=extra))
    print("%s | white x %.4f y %.4f | R %.4f %.4f  G %.4f %.4f  B %.4f %.4f"
          % ((out,) + white + prims[0] + prims[1] + prims[2]))


def tag(args):
    """Copy the display-identity tag from a display's factory profile."""
    with open(args.like, "rb") as f:
        factory = f.read()
    identity = {sig: factory[off:off + size] for sig, off, size in icc.read_tags(factory) if sig == b"mmod"}
    if not identity:
        sys.exit("%s has no display identity (mmod) tag" % args.like)
    for path in args.profiles:
        with open(path, "rb") as f:
            data = f.read()
        tags = {sig: data[off:off + size] for sig, off, size in icc.read_tags(data)}
        curves = [[v / 65535 for v in channel] for channel in icc.read_vcgt(tags[b"vcgt"])]
        with open(path, "wb") as f:
            f.write(icc.build_profile(icc.read_name(tags[b"desc"]), curves, base=data, extra=identity))
        print("tagged", path)


def verify(args):
    measurement = load(args.measurement)
    target = target_of(args, measurement)
    print("observer %s, target white x %.4f y %.4f" % (measurement.get("observer", "1931_2"), target[0], target[1]))
    print("level   cd/m2     tone error   dx       dy")
    for level, Y, tone, dx, dy in calibrate.check(measurement["readings"], target, args.tone):
        print("%.4f  %8.3f  %+8.1f%%   %+.4f  %+.4f" % (level, Y, tone, dx, dy))


def add_target(parser):
    parser.add_argument("--target-white", nargs=2, type=float, metavar=("X", "Y"),
                        help="target white as xy (default: D65 under the measurement's observer)")
    parser.add_argument("--qd-oled", action="store_true",
                        help="aim at the QD-OLED white chosen by eye (x %.4f y %.4f under %s)"
                             % (colour.QD_OLED_WHITE + (colour.QD_OLED_OBSERVER,)))
    parser.add_argument("--tone", default="srgb", help="target tone curve: srgb (default) or a gamma such as 2.4")


def main():
    parser = argparse.ArgumentParser(prog="mindisplayprofiles")
    sub = parser.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="write a profile from an assumed native white (straight-line curves)")
    b.add_argument("--white", nargs=2, type=float, required=True, metavar=("X", "Y"),
                   help="the display's native white as CIE xy")
    b.add_argument("--primaries", nargs=6, type=float, metavar=("RX", "RY", "GX", "GY", "BX", "BY"),
                   help="the display's measured primaries as CIE xy (default: nominal P3)")
    b.add_argument("--name", required=True, help="profile name shown in System Settings")
    b.add_argument("--gamma", type=float, default=2.2, help="the display's gamma (default 2.2)")
    b.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    b.set_defaults(func=build)

    m = sub.add_parser("measure", help="read white, the primaries and a grey ramp with a colorimeter")
    m.add_argument("--display", type=int, required=True, help="CoreGraphics display ID")
    m.add_argument("--ccss", help="spectral correction file for the display's technology")
    m.add_argument("--observer", default="1931_2", choices=sorted(colour.D65_BY_OBSERVER),
                   help="observer used to turn spectra into numbers (default 1931_2; 2015_2 suits narrow-spectrum panels)")
    m.add_argument("--profile", help="measure through this profile instead of the bare display")
    m.add_argument("--installed", action="store_true", help="measure through the profile already assigned")
    m.add_argument("--between", action="store_true", help="read greys halfway between the usual steps (for verify only)")
    m.add_argument("--surround", type=float, default=0.0, help="grey level of the rest of the screen, 0..1 (default 0, black)")
    m.add_argument("--size", type=float, default=600, help="patch size in points (default 600)")
    m.add_argument("--note", help="free text stored in the file, such as the monitor's mode")
    m.add_argument("-o", "--output", required=True, help="measurement file to write (JSON)")
    m.set_defaults(func=measure)

    c = sub.add_parser("calibrate", help="write a profile from a native measurement")
    c.add_argument("measurement", help="file written by 'measure' without --profile or --installed")
    c.add_argument("--name", required=True, help="profile name shown in System Settings")
    c.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    c.add_argument("--base", help="profile whose colour description to keep (default: Display P3); "
                                  "in HDR use the display's factory profile")
    add_target(c)
    c.set_defaults(func=calibrate_command)

    r = sub.add_parser("refine", help="correct a profile using a measurement taken through it")
    r.add_argument("native", help="the native measurement the profile was built from")
    r.add_argument("through", help="a measurement taken through the profile")
    r.add_argument("--profile", required=True, help="the profile that was measured")
    r.add_argument("--name", help="name for the new profile (default: keep the old name)")
    r.add_argument("-o", "--output", help="output path (default: overwrite the profile)")
    add_target(r)
    r.set_defaults(func=refine)

    t = sub.add_parser("retarget", help="copy a profile, moving its white to a new target (no new measurement)")
    t.add_argument("native", help="the native measurement the profile was built from")
    t.add_argument("--profile", required=True, help="the finished profile to start from")
    t.add_argument("--from-white", nargs=2, type=float, metavar=("X", "Y"), help="the white it was built for (default D65)")
    t.add_argument("--to-white", nargs=2, type=float, required=True, metavar=("X", "Y"), help="the new target white")
    t.add_argument("--name", required=True, help="name for the new profile")
    t.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    t.set_defaults(func=retarget)

    p = sub.add_parser("primaries", help="copy a profile, describing the display's measured primaries instead of nominal ones")
    p.add_argument("measurement", help="a CIE 1931 measurement taken through the profile")
    p.add_argument("--profile", required=True, help="the finished profile to start from")
    p.add_argument("--name", required=True, help="name for the new profile")
    p.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    p.set_defaults(func=primaries)

    g = sub.add_parser("tag", help="mark profiles as belonging to one display, so macOS lists them under it")
    g.add_argument("profiles", nargs="+", help="profiles to tag in place")
    g.add_argument("--like", required=True, help="that display's factory profile, from /Library/ColorSync/Profiles/Displays")
    g.set_defaults(func=tag)

    v = sub.add_parser("verify", help="compare a measurement taken through a profile with the target")
    v.add_argument("measurement", help="file written by 'measure --profile' or 'measure --installed'")
    add_target(v)
    v.set_defaults(func=verify)

    d = sub.add_parser("displays", help="list displays with their IDs and assigned profiles")
    d.set_defaults(func=displays)

    i = sub.add_parser("install", help="copy a profile into ~/Library/ColorSync/Profiles")
    i.add_argument("profile", help="the .icc file to install")
    i.add_argument("--display", type=int, help="also make it this display's profile")
    i.set_defaults(func=install)

    a = sub.add_parser("assign", help="switch a display to a profile that is already installed")
    a.add_argument("name", help="profile file name, with or without .icc")
    a.add_argument("--display", type=int, required=True, help="CoreGraphics display ID")
    a.set_defaults(func=assign)

    u = sub.add_parser("uninstall", help="remove a profile from ~/Library/ColorSync/Profiles")
    u.add_argument("name", help="profile file name, with or without .icc")
    u.set_defaults(func=uninstall)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
