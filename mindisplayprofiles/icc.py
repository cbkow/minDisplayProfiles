"""Just enough ICC reading and writing to add a name and a vcgt tag."""

import struct

DISPLAY_P3 = "/System/Library/ColorSync/Profiles/Display P3.icc"
VCGT_ENTRIES = 256


def read_tags(data):
    """Return the tag table as a list of (signature, offset, size)."""
    n = struct.unpack(">I", data[128:132])[0]
    return [struct.unpack(">4sII", data[132 + 12 * k:144 + 12 * k]) for k in range(n)]


def mluc(text):
    """A multi-localised string tag holding one en-US record."""
    t = text.encode("utf-16-be")
    return b"mluc" + b"\0" * 4 + struct.pack(">II", 1, 12) + b"enUS" + struct.pack(">II", len(t), 28) + t


def read_mluc(tag):
    """The first record's text from an mluc tag."""
    length, offset = struct.unpack(">II", tag[20:28])
    return tag[offset:offset + length].decode("utf-16-be")


def text_description(text):
    """The ICC version 2 form of a profile name (ASCII only)."""
    t = text.encode("ascii", "replace") + b"\0"
    return b"desc" + b"\0" * 4 + struct.pack(">I", len(t)) + t + b"\0" * (4 + 4 + 2 + 1 + 67)


def read_name(tag):
    """A profile's name from its desc tag, whichever ICC version wrote it."""
    if tag[:4] == b"mluc":
        return read_mluc(tag)
    count = struct.unpack(">I", tag[8:12])[0]
    return tag[12:12 + count].rstrip(b"\0").decode("ascii", "replace")


def vcgt_table(curves):
    """A vcgt tag from three lists of floats in 0..1 (red, green, blue)."""
    out = b"vcgt" + b"\0" * 4 + struct.pack(">IHHH", 0, 3, len(curves[0]), 2)
    for curve in curves:
        out += b"".join(struct.pack(">H", round(min(1.0, max(0.0, v)) * 65535)) for v in curve)
    return out


def read_vcgt(tag):
    """Three lists of uint16 values from a table-type vcgt tag."""
    kind, channels, count, size = struct.unpack(">IHHH", tag[8:18])
    if kind != 0 or size != 2:
        raise ValueError("only 16-bit table vcgt tags are supported")
    values = struct.unpack(">%dH" % (channels * count), tag[18:18 + 2 * channels * count])
    return [list(values[c * count:(c + 1) * count]) for c in range(channels)]


def xyz_tag(xyz):
    """An XYZ tag (s15Fixed16 numbers)."""
    return b"XYZ " + b"\0" * 4 + struct.pack(">3i", *[round(v * 65536) for v in xyz])


def matrix_tag(m):
    """A 3x3 s15Fixed16 array tag, as used for chad."""
    return b"sf32" + b"\0" * 4 + struct.pack(">9i", *[round(v * 65536) for row in m for v in row])


def read_fixed(tag):
    """The numbers in an XYZ or sf32 tag."""
    n = (len(tag) - 8) // 4
    return [v / 65536 for v in struct.unpack(">%di" % n, tag[8:8 + 4 * n])]


def scale_curves(scales, entries=VCGT_ENTRIES):
    """Straight-line curves: out = in * scale, one per channel."""
    return [[i / (entries - 1) * k for i in range(entries)] for k in scales]


def build_profile(name, curves, base=None, extra=None):
    """Copy the base profile, rename it, and set its vcgt tag.

    Tag data shared between tags in the base (the three TRCs in Display P3)
    stays shared. The profile ID is left as zeros: sips rejects an MD5
    computed per the ICC spec, and Apple's own Display P3.icc has none.

    extra maps tag signatures to raw tag data to add or replace, such as the
    'mmod' tag that ties a profile to one display.
    """
    if base is None:
        with open(DISPLAY_P3, "rb") as f:
            base = f.read()
    tags = []  # (signature, sharing key, data)
    for sig, off, size in read_tags(base):
        if sig == b"vcgt" or (extra and sig in extra):
            continue
        if sig == b"desc":
            # Version 2 profiles (such as macOS's factory display profiles) need the older tag type.
            tags.append((sig, "desc", mluc(name) if base[8] >= 4 else text_description(name)))
        elif sig == b"dscm":
            # Apple's localised name, which macOS shows in preference to desc.
            tags.append((sig, "dscm", mluc(name)))
        else:
            tags.append((sig, (off, size), base[off:off + size]))
    tags.append((b"vcgt", "vcgt", vcgt_table(curves)))
    for sig, data in sorted((extra or {}).items()):
        tags.append((sig, sig, data))

    start = 132 + 12 * len(tags)
    body = b""
    where = {}
    table = b""
    for sig, key, data in tags:
        if key not in where:
            body += b"\0" * (-(start + len(body)) % 4)
            where[key] = (start + len(body), len(data))
            body += data
        table += struct.pack(">4sII", sig, *where[key])
    body += b"\0" * (-(start + len(body)) % 4)

    header = bytearray(base[:128])
    header[84:100] = b"\0" * 16
    out = bytes(header) + struct.pack(">I", len(tags)) + table + body
    return struct.pack(">I", len(out)) + out[4:]
