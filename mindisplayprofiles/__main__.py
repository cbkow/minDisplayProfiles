"""Command line: python3 -m mindisplayprofiles build ..."""

import argparse

from . import colour, icc


def build(args):
    primaries = colour.P3_PRIMARIES
    if args.primaries:
        primaries = tuple(zip(args.primaries[0::2], args.primaries[1::2]))
    gains, Y = colour.white_gains(tuple(args.white), primaries=primaries)
    scales = colour.signal_scales(gains, args.gamma)
    data = icc.build_profile(args.name, icc.scale_curves(scales))
    out = args.output or args.name + ".icc"
    with open(out, "wb") as f:
        f.write(data)
    print("%s | linear gains R %.4f G %.4f B %.4f | signal R %.1f%% G %.1f%% B %.1f%% | peak brightness kept %.1f%%"
          % (out, gains[0], gains[1], gains[2], *[100 * s for s in scales], 100 * Y))


def main():
    parser = argparse.ArgumentParser(prog="mindisplayprofiles")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write a Display P3 profile with a white-point correction curve")
    b.add_argument("--white", nargs=2, type=float, required=True, metavar=("X", "Y"),
                   help="the display's native white as CIE xy")
    b.add_argument("--primaries", nargs=6, type=float, metavar=("RX", "RY", "GX", "GY", "BX", "BY"),
                   help="the display's measured primaries as CIE xy (default: nominal P3)")
    b.add_argument("--name", required=True, help="profile name shown in System Settings")
    b.add_argument("--gamma", type=float, default=2.2, help="the display's gamma (default 2.2)")
    b.add_argument("-o", "--output", help="output path (default: <name>.icc)")
    b.set_defaults(func=build)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
