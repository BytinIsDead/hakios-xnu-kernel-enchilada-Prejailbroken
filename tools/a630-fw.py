#!/usr/bin/env python3
"""Make the Adreno 630's three generated C includes from firmware files.

The a630 driver includes its GPU firmware as C arrays, and those arrays are not in the repository: they are
bytes out of a phone (drivers/map says so, with "local"). This tool makes them from four files that a phone has:

    a630_gmu.bin    the GMU's Cortex-M3 image (ITCM/DTCM)          -> drivers/gpu/hakios.a630.gmu.inc
    a630_sqe.fw     the command processor's SQE firmware            -> drivers/gpu/hakios.a630.sqe.inc
    a630_zap.mbn    the ZAP shader, the secure firmware of the GPU  -> drivers/gpu/hakios.a630.zap.inc

Where they come from: the phone's vendor partition (vendor.img of a OnePlus 6 ROM holds /firmware), or the phone
itself over adb. The driver pins the revision it was written against (a size and a SHA-256, in
drivers/gpu/hakios.a630.alpha09*.inc), and its own checks refuse another one at run time, so this tool compares
first and says what it found.

    tools/a630-fw.py --dir firmware/ --write          # the files in a directory
    tools/a630-fw.py --vendor vendor.img --write       # ... or read out of a vendor image (debugfs)
    tools/a630-fw.py --rom rom.zip --write             # ... or out of a ROM: its vendor.img, or the vendor
                                                       #     partition of its payload.bin (tools/payload-dump.py)
    tools/a630-fw.py --dir firmware/                   # check only, write nothing

Exit status: 0 all three match the pin and (with --write) the includes were written; 2 a file is missing or another
revision; 1 a problem with the arguments or the image.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPU = os.path.join(ROOT, "drivers", "gpu")

# the file the phone has, the include this tool writes, and the symbol the driver reads from it
FILES = {
    "gmu": ("a630_gmu.bin", "hakios.a630.gmu.inc", "a630_a093_gmu_firmware", "HAKIOS_A630_GMU_INC"),
    "sqe": ("a630_sqe.fw", "hakios.a630.sqe.inc", "a630_a097_sqe_firmware_blob", "HAKIOS_A630_SQE_INC"),
    "zap": ("a630_zap.mbn", "hakios.a630.zap.inc", "a630_a092_zap_mbn", "HAKIOS_A630_ZAP_INC"),
}

# where a vendor image keeps its firmware
VENDOR_DIRS = ("/firmware", "/etc/firmware", "/firmware/image", "/vendor/firmware")

# the driver's pin: the size and the SHA-256 of the revision it was written against
PINS = {
    "gmu": ("A630_A093_GMU_FW_MAX", 0x8000, None),
    "sqe": (None, None, "A630_A097_SQE_EXPECTED_SHA256"),
    "zap": ("A630_A096_MBN_SIZE", 14256, "A630_A097_ZAP_EXPECTED_SHA256"),
}


def read_pin(name, define, fallback):
    """The value of one #define of drivers/gpu/hakios.a630.alpha09[6-7].inc: a size, or a SHA-256 as a string."""
    pattern = re.compile(r"^#define\s+%s\s+(.+)$" % re.escape(define), re.M)
    for page in sorted(os.listdir(GPU)) if os.path.isdir(GPU) else []:
        if not page.endswith(".inc"):
            continue
        with open(os.path.join(GPU, page), encoding="utf-8", errors="replace") as f:
            found = pattern.search(f.read())
        if not found:
            continue
        text = found.group(1).strip()
        quote = re.match(r'"([0-9a-fA-F]{64})"', text)
        if quote:
            return quote.group(1).lower()
        number = re.match(r"(0x[0-9a-fA-F]+|\d+)u?$", text)
        if number:
            return int(number.group(1), 0)
        return fallback
    return fallback


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def from_vendor(image, work):
    """The three files out of a vendor image, with debugfs (e2fsprogs; no root and no mount needed)."""
    if not shutil.which("debugfs"):
        return None, "debugfs is not installed (e2fsprogs: apt-get install e2fsprogs)"
    out = os.path.join(work, "firmware")            # work is the caller's: one directory, removed at the end
    os.makedirs(out, exist_ok=True)
    missing = []
    for key, (name, _inc, _symbol, _guard) in FILES.items():
        for directory in VENDOR_DIRS:
            dst = os.path.join(out, name)
            if os.path.exists(dst):
                break
            # debugfs writes the file and prints nothing when it is there; a missing one prints an error
            done = subprocess.run(["debugfs", "-R", "dump %s/%s %s" % (directory, name, dst), image],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if done.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
                break
        if not os.path.isfile(os.path.join(out, name)) or os.path.getsize(os.path.join(out, name)) == 0:
            missing.append(name)
    return out, missing


def is_ext4(path):
    """An ext4 filesystem's magic, 0x53EF, at 1080 bytes in (no mount, no root, no file(1))."""
    try:
        with open(path, "rb") as f:
            f.seek(1080)
            return f.read(2) == b"\x53\xef"
    except OSError:
        return False


def vendor_from_rom(path, work):
    """A vendor image out of what a ROM URL gives: a zip's vendor.img, the vendor partition of its payload.bin, or an image."""
    if is_ext4(path):
        return path, None
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            inside = next((n for n in names if os.path.basename(n) == "vendor.img"), None)
            if inside:
                dst = os.path.join(work, "vendor-from-zip.img")
                with z.open(inside) as src, open(dst, "wb") as f:
                    shutil.copyfileobj(src, f, 1 << 20)
                print("a630-fw: %s -> %s" % (inside, dst))
                return dst, None
            if not any(os.path.basename(n) == "payload.bin" for n in names):
                return None, ("%s is a zip with no vendor.img and no payload.bin (its first entries: %s)"
                              % (os.path.basename(path), ", ".join(names[:8]) or "nothing"))
    # a payload.bin, or the zip that holds one: tools/payload-dump.py reads either
    out = os.path.join(work, "rom")
    os.makedirs(out, exist_ok=True)
    done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "payload-dump.py"),
                           "-p", "vendor", "-o", out, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if done.returncode != 0:
        return None, "no vendor image out of %s: %s" % (os.path.basename(path),
                                                         (done.stderr or done.stdout).strip())
    for line in (done.stdout or "").strip().splitlines():
        print("a630-fw: " + line)
    return os.path.join(out, "vendor.img"), None


def write_include(path, symbol, guard, name, data, digest):
    lines = [
        "/*",
        " * %s: the Adreno 630's %s, as the driver reads it." % (os.path.basename(path), name),
        " *",
        " * Generated by tools/a630-fw.py from %s: %d bytes, sha256 %s" % (name, len(data), digest),
        " * Not in the repository: the bytes are the phone vendor's (drivers/map says \"local\").",
        " */",
        "#ifndef %s" % guard,
        "#define %s" % guard,
        "",
        "#include <stdint.h>",
        "",
        "static const uint8_t %s[] = {" % symbol,
    ]
    for start in range(0, len(data), 12):
        lines.append("\t" + " ".join("0x%02x," % b for b in data[start:start + 12]))
    lines += ["};", "", "#endif /* %s */" % guard, ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv):
    ap = argparse.ArgumentParser(description="generate the Adreno 630 firmware includes")
    ap.add_argument("--dir", help="a directory holding a630_gmu.bin, a630_sqe.fw and a630_zap.mbn")
    ap.add_argument("--vendor", help="a vendor.img holding /firmware (read with debugfs)")
    ap.add_argument("--rom", help="a ROM zip, its payload.bin, or a vendor image: the vendor image is taken out first")
    ap.add_argument("--write", action="store_true", help="write drivers/gpu/hakios.a630.{gmu,sqe,zap}.inc")
    ap.add_argument("--force", action="store_true", help="write them even for another revision (the driver will refuse it)")
    args = ap.parse_args(argv[1:])
    work = tempfile.mkdtemp(prefix="a630-fw.")      # whatever is taken out of a ROM goes here, and goes away after
    try:
        return run(args, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(args, work):
    given = [name for name, value in (("--dir", args.dir), ("--vendor", args.vendor), ("--rom", args.rom)) if value]
    if len(given) != 1:
        print("a630-fw: give one of --dir, --vendor, --rom%s" % ("" if not given else " (not %s)" % " and ".join(given)),
              file=sys.stderr)
        return 1

    missing = []
    vendor = args.vendor
    if args.rom:
        vendor, trouble = vendor_from_rom(args.rom, work)
        if vendor is None:
            print("a630-fw: %s" % trouble, file=sys.stderr)
            return 1
    if vendor:
        if not is_ext4(vendor):
            print("a630-fw: %s is not an ext4 filesystem, so debugfs cannot read it: give the ROM's full OTA zip or its "
                  "vendor.img, not a raw or compressed image of another kind" % os.path.basename(vendor), file=sys.stderr)
            return 1
        source, missing = from_vendor(vendor, work)
        if source is None:
            print("a630-fw: %s" % missing, file=sys.stderr)
            return 1
        if missing:
            print("a630-fw: the vendor image has no %s under %s" % (", ".join(missing), " or ".join(VENDOR_DIRS)),
                  file=sys.stderr)
            return 2
    else:
        source = args.dir

    ok = True
    data_of = {}
    for key, (name, inc, symbol, guard) in FILES.items():
        path = os.path.join(source, name)
        if not os.path.isfile(path):
            print("a630-fw: %s is not there" % path, file=sys.stderr)
            return 2
        with open(path, "rb") as f:
            data = f.read()
        digest = hashlib.sha256(data).hexdigest()
        data_of[key] = (name, inc, symbol, guard, data, digest)

        size_pin = read_pin(key, PINS[key][0], None) if PINS[key][0] else None
        hash_pin = read_pin(key, PINS[key][2], None) if PINS[key][2] else None
        size_ok = size_pin is None or len(data) == size_pin
        hash_ok = hash_pin is None or digest == hash_pin
        state = "matches the driver's pin" if size_ok and hash_ok else "another revision"
        print("a630-fw: %-14s %7d bytes  sha256 %s  %s%s%s" % (
            name, len(data), digest, state,
            "" if size_ok else " (the driver wants %s = %d bytes)" % (PINS[key][0], size_pin),
            "" if hash_ok else " (the driver wants %s)" % PINS[key][2]))
        if not (size_ok and hash_ok):
            ok = False

    if not args.write:
        print("a630-fw: %s" % ("the three are the pinned firmware; --write makes the includes" if ok
                               else "not the firmware the driver was written against; nothing written"))
        return 0 if ok else 2

    if not ok and not args.force:
        print("a630-fw: nothing written: the driver checks these bytes and would refuse them (--force writes anyway)",
              file=sys.stderr)
        return 2

    for key in ("gmu", "sqe", "zap"):
        name, inc, symbol, guard, data, digest = data_of[key]
        write_include(os.path.join(GPU, inc), symbol, guard, name, data, digest)
        print("a630-fw: %s -> %s (%d bytes)" % (name, os.path.join("drivers", "gpu", inc), len(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
