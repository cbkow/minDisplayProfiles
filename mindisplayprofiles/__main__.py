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
    """Drop macOS's cached profile list so System Settings sees the change.

    Apps that are already open still need to be quit and reopened.
    """
    cache_dir = subprocess.run(["getconf", "DARWIN_USER_CACHE_DIR"], stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
    cache = os.path.join(cache_dir, "com.apple.colorsync.profiles.%d" % os.getuid())
    if cache_dir and os.path.exists(cache):
        os.remove(cache)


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
    print("installed", target)
    if args.display is not None:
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


def write_profile(path, name, curves):
    with open(path, "wb") as f:
        f.write(icc.build_profile(name, curves))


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
    command = ["swift", HELPER, str(args.display)]
    if args.profile:
        command += ["--profile", args.profile]
    elif not args.installed:
        command += ["--native"]
    if args.ccss:
        command += ["--ccss", args.ccss]
    command += [",".join("%.6f" % v for v in p) for p in calibrate.PATCHES]

    result = {
        "date": datetime.date.today().isoformat(),
        "profile": os.path.basename(args.profile) if args.profile else ("installed" if args.installed else "native"),
        "ccss": os.path.basename(args.ccss) if args.ccss else None,
        "instrument": "ArgyllCMS spotread -y n",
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
                  % (len(result["readings"]), len(calibrate.PATCHES), item["rgb"], item["Y"], item["x"], item["y"]))
    if process.wait() != 0:
        sys.exit("measurement failed; nothing written")
    with open(args.output, "w") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    print("wrote", args.output)


def target_of(args):
    return tuple(args.target_white) if args.target_white else colour.D65


def calibrate_command(args):
    with open(args.measurement) as f:
        readings = json.load(f)["readings"]
    curves, info = calibrate.curves_from_measurement(readings, target_of(args), args.tone)
    out = args.output or args.name + ".icc"
    write_profile(out, args.name, curves)
    print("%s | native white x %.4f y %.4f at %.1f cd/m2 | linear gains R %.4f G %.4f B %.4f | peak brightness kept %.1f%%"
          % (out, info["native_white"][0], info["native_white"][1], info["native_peak"], *info["gains"], 100 * info["kept"]))


def verify(args):
    with open(args.measurement) as f:
        readings = json.load(f)["readings"]
    print("level   cd/m2     tone error   dx       dy")
    for level, Y, tone, dx, dy in calibrate.check(readings, target_of(args), args.tone):
        print("%.4f  %8.3f  %+8.1f%%   %+.4f  %+.4f" % (level, Y, tone, dx, dy))


def add_target(parser):
    parser.add_argument("--target-white", nargs=2, type=float, metavar=("X", "Y"), help="target white as CIE xy (default D65)")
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
    m.add_argument("--profile", help="measure through this profile instead of the bare display")
    m.add_argument("--installed", action="store_true", help="measure through the profile already assigned")
    m.add_argument("--note", help="free text stored in the file, such as the monitor's mode")
    m.add_argument("-o", "--output", required=True, help="measurement file to write (JSON)")
    m.set_defaults(func=measure)

    c = sub.add_parser("calibrate", help="write a profile from a native measurement")
    c.add_argument("measurement", help="file written by 'measure' without --profile or --installed")
    c.add_argument("--name", required=True, help="profile name shown in System Settings")
    c.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    add_target(c)
    c.set_defaults(func=calibrate_command)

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

    u = sub.add_parser("uninstall", help="remove a profile from ~/Library/ColorSync/Profiles")
    u.add_argument("name", help="profile file name, with or without .icc")
    u.set_defaults(func=uninstall)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
