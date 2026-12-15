#!/usr/bin/env python3
"""Make the Adreno 630's three generated C includes from firmware files.

The a630 driver includes its GPU firmware as C arrays, and those arrays are not in the repository: they are
bytes out of software the driver did not write (drivers/map says so, with "local"). This tool makes them from:

    a630_gmu.bin    the GMU's Cortex-M3 image (ITCM/DTCM)          -> drivers/gpu/hakios.a630.gmu.inc
    a630_sqe.fw     the command processor's SQE firmware            -> drivers/gpu/hakios.a630.sqe.inc
    a630_zap.mbn    the ZAP shader, the secure firmware of the GPU  -> drivers/gpu/hakios.a630.zap.inc
    a630_zap.mdt    its Qualcomm metadata (ELF header, PHDRs, hash)

Where they come from:
  * a630_gmu.bin and a630_sqe.fw are in linux-firmware (qcom/a630_gmu.bin, qcom/a630_sqe.fw). The driver pins
    the SQE file's size and SHA-256 from there. This tool downloads both from kernel.org, or takes them from
    --lf DIR (a linux-firmware checkout, or a directory that holds qcom/a630_gmu.bin and qcom/a630_sqe.fw).
  * a630_zap.mbn and a630_zap.mdt are the phone's own signed ZAP firmware: they come from the OnePlus 6's
    vendor partition (vendor.img, or a ROM zip with vendor.img or payload.bin), or from --dir. A vendor image
    holds a630_zap.elf and a630_zap.mdt, or a630_zap.mdt with a630_zap.b00/.b01/.b02. This tool reads those,
    builds the ELF from the .mdt and segments when the .elf is absent, and checks both against the driver's pins.

With --dir, a matching a630_gmu.bin or a630_sqe.fw in that directory is used as it is (no download for it).

The driver pins the revision it was written against (sizes and SHA-256s, in drivers/gpu/hakios.a630.alpha09*.inc),
and its own checks refuse another one at run time, so this tool compares first and says what it found.

    tools/a630-fw.py --rom OxygenOS-full.zip --write   # ZAP out of the ROM; GMU and SQE from linux-firmware
    tools/a630-fw.py --vendor vendor.img --write       # ... or the vendor image on its own
    tools/a630-fw.py --dir zap-files/ --write          # ... or ZAP files in a directory
    tools/a630-fw.py --rom ROM.zip --lf linux-firmware/ --write   # no download: local linux-firmware files
    tools/a630-fw.py --rom OxygenOS-full.zip           # check only, write nothing

Exit status: 0 all files match the pins and (with --write) the includes were written; 2 a file is missing or
another revision; 1 a problem with the arguments, the image or the download.
"""
import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPU = os.path.join(ROOT, "drivers", "gpu")

# the linux-firmware files, the includes this tool writes, and the symbols the driver reads from them
FILES = {
    "gmu": ("a630_gmu.bin", "hakios.a630.gmu.inc", "a630_a093_gmu_firmware", "HAKIOS_A630_GMU_INC"),
    "sqe": ("a630_sqe.fw", "hakios.a630.sqe.inc", "a630_a097_sqe_firmware_blob", "HAKIOS_A630_SQE_INC"),
}
ZAP_INC = "hakios.a630.zap.inc"
ZAP_GUARD = "HAKIOS_A630_ZAP_INC"
ZAP_MBN_SYMBOL = "a630_a092_zap_mbn"
ZAP_MDT_SYMBOL = "a630_a092_zap_mdt"

# where a vendor image keeps its firmware, and the ZAP files it can have
VENDOR_DIRS = ("/firmware", "/etc/firmware", "/firmware/image", "/vendor/firmware")
VENDOR_FILES = ("a630_zap.elf", "a630_zap.mbn", "a630_zap.mdt", "a630_zap.b00", "a630_zap.b01", "a630_zap.b02")

# linux-firmware's open firmware, from kernel.org
LF_URL = "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/qcom/"

# the driver's pins by #define name: (size, SHA-256). The values are read from drivers/gpu/hakios.a630.*.inc.
PINS = {
    "gmu": ("A630_A093_GMU_FW_MAX", None),
    "sqe": ("A630_A097_SQE_EXPECTED_BYTES", "A630_A097_SQE_EXPECTED_SHA256"),
    "zap": ("A630_A096_MBN_SIZE", "A630_A097_ZAP_EXPECTED_SHA256"),
    "zap_mdt": ("A630_A096_METADATA_BYTES", None),
}
ZAP_MANIFEST_SHA256 = "A630_A096_MBN_SHA256"


def read_pin(define):
    """The value of one #define of drivers/gpu/hakios.a630.alpha09[6-7].inc: a size, or a SHA-256 as a string."""
    if not define:
        return None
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
        break
    raise ValueError("no #define %s in drivers/gpu/hakios.a630.*.inc" % define)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def is_ext4(path):
    """An ext4 filesystem's magic, 0x53EF, at 1080 bytes in (no mount, no root, no file(1))."""
    try:
        with open(path, "rb") as f:
            f.seek(1080)
            return f.read(2) == b"\x53\xef"
    except OSError:
        return False


def from_vendor(image, work):
    """The ZAP files out of a vendor image, with debugfs (e2fsprogs; no root and no mount needed)."""
    if not shutil.which("debugfs"):
        return None, "debugfs is not installed (e2fsprogs: apt-get install e2fsprogs)"
    out = os.path.join(work, "firmware")            # work is the caller's: one directory, removed at the end
    os.makedirs(out, exist_ok=True)
    for name in VENDOR_FILES:
        dst = os.path.join(out, name)
        for directory in VENDOR_DIRS:
            # debugfs writes the file and prints nothing when it is there; a missing one prints an error
            done = subprocess.run(["debugfs", "-R", "dump %s/%s %s" % (directory, name, dst), image],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if done.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
                break
            if os.path.isfile(dst) and os.path.getsize(dst) == 0:
                os.remove(dst)
    return out, None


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


# ---- the Qualcomm ELF32 MBN and its metadata (.mdt): the little bit of pil-squasher this needs ----

def le16(buf, off):
    return struct.unpack_from("<H", buf, off)[0]


def le32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def elf_phdrs(buf):
    """(program-header offset, entry size, list of program headers) of a little-endian ELF32 file."""
    if len(buf) < 52 or buf[:4] != b"\x7fELF" or buf[4] != 1 or buf[5] != 1:
        raise ValueError("not a little-endian ELF32 file")
    phoff, phentsize, phnum = le32(buf, 28), le16(buf, 42), le16(buf, 44)
    if phentsize != 32 or phoff < 52 or phoff + phnum * 32 > len(buf):
        raise ValueError("bad ELF32 program-header table")
    headers = []
    for i in range(phnum):
        p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = \
            struct.unpack_from("<8I", buf, phoff + i * 32)
        headers.append({"index": i, "type": p_type, "offset": p_offset, "vaddr": p_vaddr, "paddr": p_paddr,
                        "filesz": p_filesz, "memsz": p_memsz, "flags": p_flags, "align": p_align})
    return phoff, phentsize, headers


def mdt_from_mbn(mbn):
    """The Qualcomm metadata of an MBN ELF: its ELF header, program headers and HASH bytes, one after another."""
    phoff, phentsize, headers = elf_phdrs(mbn)
    table_end = phoff + len(headers) * phentsize
    mdt = bytearray(mbn[:table_end])
    for header in headers:
        if header["filesz"] and ((header["flags"] >> 24) & 7) == 2:
            mdt += mbn[header["offset"]:header["offset"] + header["filesz"]]
    return bytes(mdt)


def mbn_from_mdt(mdt_path, directory):
    """Build the MBN ELF from a630_zap.mdt and its .bNN segment files (the Qualcomm layout, as pil-squasher does)."""
    mdt = read_bytes(mdt_path)
    phoff, phentsize, headers = elf_phdrs(mdt)
    table_end = phoff + len(headers) * phentsize
    size = max([table_end] + [h["offset"] + h["filesz"] for h in headers if h["filesz"]])
    mbn = bytearray(size)
    mbn[:table_end] = mdt[:table_end]
    hash_offset = table_end
    base = os.path.basename(mdt_path)
    if base.endswith(".mdt"):
        base = base[:-4]
    for header in headers:
        if header["filesz"] == 0:
            continue
        if ((header["flags"] >> 24) & 7) == 2:
            # the HASH segment is the bytes that follow the ELF header and program headers in the .mdt
            data = mdt[hash_offset:hash_offset + header["filesz"]]
            hash_offset += header["filesz"]
            if len(data) != header["filesz"]:
                raise ValueError("the HASH bytes are missing from %s" % os.path.basename(mdt_path))
        elif header["index"] == 0 and header["offset"] == 0:
            # the first program header covers the ELF header and the program-header table itself
            part = os.path.join(directory, "%s.b00" % base)
            data = read_bytes(part) if os.path.isfile(part) else mdt[:header["filesz"]]
        else:
            part = os.path.join(directory, "%s.b%02d" % (base, header["index"]))
            if not os.path.isfile(part):
                raise ValueError("%s is not there" % part)
            data = read_bytes(part)
        if len(data) < header["filesz"]:
            data = data + b"\0" * (header["filesz"] - len(data))
        mbn[header["offset"]:header["offset"] + header["filesz"]] = data[:header["filesz"]]
    return bytes(mbn)


def load_zap(directory):
    """(mbn, mdt, notes) out of a directory, or (None, trouble)."""
    elf_path = next((os.path.join(directory, n) for n in ("a630_zap.elf", "a630_zap.mbn")
                     if os.path.isfile(os.path.join(directory, n))), None)
    mdt_path = os.path.join(directory, "a630_zap.mdt")
    notes = []
    if elf_path:
        mbn = read_bytes(elf_path)
        try:
            built_mdt = mdt_from_mbn(mbn)
        except ValueError as exc:
            return None, "%s: %s" % (elf_path, exc)
        if os.path.isfile(mdt_path):
            mdt = read_bytes(mdt_path)
            if mdt != built_mdt:
                return None, ("a630_zap.mdt does not match the HASH bytes in %s (use one revision's files)"
                              % os.path.basename(elf_path))
        else:
            mdt = built_mdt
            notes.append("a630_zap.mdt built from %s (ELF header, program headers and HASH bytes)"
                         % os.path.basename(elf_path))
        return (mbn, mdt, notes), None
    if os.path.isfile(mdt_path) and os.path.isfile(os.path.join(directory, "a630_zap.b02")):
        try:
            mbn = mbn_from_mdt(mdt_path, directory)
        except ValueError as exc:
            return None, str(exc)
        notes.append("a630_zap.mbn built from a630_zap.mdt and a630_zap.b02")
        return (mbn, read_bytes(mdt_path), notes), None
    return None, "no a630_zap.elf, a630_zap.mbn, or a630_zap.mdt with a630_zap.b02"


# ---- linux-firmware's a630_gmu.bin and a630_sqe.fw ----

def local_lf_file(name, directory):
    for candidate in (os.path.join(directory, "qcom", name), os.path.join(directory, name)):
        if os.path.isfile(candidate):
            return candidate
    return None


def download_lf_file(name, work):
    """Download one file from linux-firmware's qcom/ directory into work; (path, trouble)."""
    dst = os.path.join(work, "linux-firmware-" + name)
    url = LF_URL + name
    last = None
    for _ in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "a630-fw"})
            with urllib.request.urlopen(request, timeout=30) as src, open(dst, "wb") as f:
                shutil.copyfileobj(src, f, 1 << 16)
            if os.path.getsize(dst) == 0:
                raise IOError("empty file")
            print("a630-fw: fetched linux-firmware qcom/%s (%d bytes)" % (name, os.path.getsize(dst)))
            return dst, None
        except Exception as exc:                    # network errors: try again, then say what happened
            last = exc
    return None, "could not fetch %s: %s (give a local copy with --lf DIR)" % (url, last)


def write_include(path, symbol, guard, name, data, digest):
    lines = [
        "/*",
        " * %s: the Adreno 630's %s, as the driver reads it." % (os.path.basename(path), name),
        " *",
        " * Generated by tools/a630-fw.py from %s: %d bytes, sha256 %s" % (name, len(data), digest),
        " * Not in the repository: the bytes are the vendor's or linux-firmware's (drivers/map says \"local\").",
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


def write_zap_include(path, mbn, mdt, mbn_digest, mdt_digest):
    lines = [
        "/*",
        " * %s: the Adreno 630's ZAP firmware (MBN and its Qualcomm metadata), as the driver reads it." % os.path.basename(path),
        " *",
        " * Generated by tools/a630-fw.py:",
        " *   a630_a092_zap_mbn %d bytes, sha256 %s" % (len(mbn), mbn_digest),
        " *   a630_a092_zap_mdt %d bytes, sha256 %s" % (len(mdt), mdt_digest),
        " * Not in the repository: the bytes are the phone vendor's (drivers/map says \"local\").",
        " */",
        "#ifndef %s" % ZAP_GUARD,
        "#define %s" % ZAP_GUARD,
        "",
        "#include <stdint.h>",
        "",
    ]
    for symbol, data in ((ZAP_MBN_SYMBOL, mbn), (ZAP_MDT_SYMBOL, mdt)):
        lines.append("static const uint8_t %s[] = {" % symbol)
        for start in range(0, len(data), 12):
            lines.append("\t" + " ".join("0x%02x," % b for b in data[start:start + 12]))
        lines += ["};", ""]
    lines += ["#endif /* %s */" % ZAP_GUARD, ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv):
    ap = argparse.ArgumentParser(description="generate the Adreno 630 firmware includes")
    ap.add_argument("--dir", help="a directory holding the ZAP files (a630_zap.elf or a630_zap.mbn and a630_zap.mdt, "
                                  "or a630_zap.mdt with a630_zap.b*); a matching a630_gmu.bin or a630_sqe.fw there is "
                                  "used too")
    ap.add_argument("--vendor", help="a vendor.img holding /firmware (read with debugfs)")
    ap.add_argument("--rom", help="a full OnePlus 6 ROM zip, its payload.bin, or a vendor image: the vendor image is "
                                  "taken out first")
    ap.add_argument("--lf", metavar="DIR", help="a linux-firmware checkout or a directory with qcom/a630_gmu.bin and "
                                               "qcom/a630_sqe.fw: use these instead of downloading them")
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
    if args.lf and not os.path.isdir(args.lf):
        print("a630-fw: --lf %s is not a directory" % args.lf, file=sys.stderr)
        return 1
    try:
        gmu_size_pin = read_pin(PINS["gmu"][0])
        sqe_size_pin = read_pin(PINS["sqe"][0])
        sqe_sha_pin = read_pin(PINS["sqe"][1])
        mbn_size_pin = read_pin(PINS["zap"][0])
        mbn_sha_pin = read_pin(PINS["zap"][1])
        manifest_sha_pin = read_pin(ZAP_MANIFEST_SHA256)
        mdt_size_pin = read_pin(PINS["zap_mdt"][0])
    except ValueError as exc:
        print("a630-fw: %s" % exc, file=sys.stderr)
        return 1
    if mbn_sha_pin != manifest_sha_pin:
        print("a630-fw: the driver's two ZAP SHA-256 pins disagree: %s=%s, %s=%s"
              % (PINS["zap"][1], mbn_sha_pin, ZAP_MANIFEST_SHA256, manifest_sha_pin), file=sys.stderr)
        return 1
    pins = {"gmu": (gmu_size_pin, None), "sqe": (sqe_size_pin, sqe_sha_pin)}

    from_rom = bool(args.vendor or args.rom)
    if args.dir:
        if not os.path.isdir(args.dir):
            print("a630-fw: %s is not a directory" % args.dir, file=sys.stderr)
            return 1
        source = args.dir
    else:
        vendor = args.vendor
        if args.rom:
            vendor, trouble = vendor_from_rom(args.rom, work)
            if vendor is None:
                print("a630-fw: %s" % trouble, file=sys.stderr)
                return 1
        if not is_ext4(vendor):
            print("a630-fw: %s is not an ext4 filesystem, so debugfs cannot read it: give the full ROM zip (the full "
                  "system package, about 2 GB) or its vendor.img, not a raw or compressed image of another kind"
                  % os.path.basename(vendor), file=sys.stderr)
            return 1
        source, trouble = from_vendor(vendor, work)
        if source is None:
            print("a630-fw: %s" % trouble, file=sys.stderr)
            return 1

    zap, trouble = load_zap(source)
    if zap is None:
        if from_rom and trouble.startswith("no a630_zap"):
            print("a630-fw: the vendor image has no ZAP firmware under %s (want a630_zap.elf and a630_zap.mdt, or "
                  "a630_zap.mdt with a630_zap.b02): %s" % (" or ".join(VENDOR_DIRS), trouble), file=sys.stderr)
        elif from_rom:
            print("a630-fw: the vendor image's ZAP files are inconsistent: %s" % trouble, file=sys.stderr)
        else:
            print("a630-fw: %s in %s" % (trouble, source), file=sys.stderr)
        return 2
    mbn, mdt, zap_notes = zap

    records = []
    for key in ("gmu", "sqe"):
        name, inc, symbol, guard = FILES[key]
        size_define, sha_define = PINS[key]
        size_pin, sha_pin = pins[key]
        data = None
        origin = None
        # a matching file in --dir is used as it is; otherwise GMU and SQE come from linux-firmware
        if args.dir:
            candidate = os.path.join(args.dir, name)
            if os.path.isfile(candidate):
                candidate_data = read_bytes(candidate)
                candidate_digest = sha256_bytes(candidate_data)
                if (size_pin is None or len(candidate_data) == size_pin) and \
                        (sha_pin is None or candidate_digest == sha_pin):
                    data, origin = candidate_data, candidate
        if data is None:
            if args.lf:
                candidate = local_lf_file(name, args.lf)
                if candidate is None:
                    print("a630-fw: %s is not in %s (looked for qcom/%s and %s)"
                          % (name, args.lf, name, name), file=sys.stderr)
                    return 1
                origin = candidate
            else:
                candidate, trouble = download_lf_file(name, work)
                if candidate is None:
                    print("a630-fw: %s" % trouble, file=sys.stderr)
                    return 1
                origin = "linux-firmware qcom/%s" % name
            data = read_bytes(candidate)
        records.append({"name": name, "inc": inc, "symbol": symbol, "guard": guard, "data": data,
                        "digest": sha256_bytes(data), "origin": origin, "size_pin": size_pin,
                        "size_define": size_define, "hash_pin": sha_pin, "sha_define": sha_define})

    mbn_size_define, mbn_sha_define = PINS["zap"]
    mdt_size_define = PINS["zap_mdt"][0]
    zap_origin = "vendor firmware" if from_rom else args.dir
    records.append({"name": "a630_zap.mbn", "data": mbn, "digest": sha256_bytes(mbn), "origin": zap_origin,
                    "size_pin": mbn_size_pin, "size_define": mbn_size_define,
                    "hash_pin": mbn_sha_pin, "sha_define": mbn_sha_define})
    records.append({"name": "a630_zap.mdt", "data": mdt, "digest": sha256_bytes(mdt), "origin": zap_origin,
                    "size_pin": mdt_size_pin, "size_define": mdt_size_define,
                    "hash_pin": None, "sha_define": None})

    ok = True
    for record in records:
        data = record["data"]
        size_ok = record["size_pin"] is None or len(data) == record["size_pin"]
        hash_ok = record["hash_pin"] is None or record["digest"] == record["hash_pin"]
        state = "matches the driver's pin" if size_ok and hash_ok else "another revision"
        why = ""
        if not size_ok:
            why += " (the driver wants %s = %d bytes)" % (record["size_define"], record["size_pin"])
        if not hash_ok:
            why += " (the driver wants %s)" % record["sha_define"]
        print("a630-fw: %-14s %7d bytes  sha256 %s  %s%s  [%s]" % (
            record["name"], len(data), record["digest"], state, why, record["origin"]))
        if not (size_ok and hash_ok):
            ok = False
    for note in zap_notes:
        print("a630-fw: note: %s" % note)

    if not args.write:
        print("a630-fw: %s" % ("all files are the pinned firmware; --write makes the includes" if ok
                               else "not the firmware the driver was written against; nothing written"))
        return 0 if ok else 2

    if not ok and not args.force:
        print("a630-fw: nothing written: the driver checks these bytes and would refuse them (--force writes anyway)",
              file=sys.stderr)
        return 2

    for record in records[:2]:
        dst = os.path.join(GPU, record["inc"])
        write_include(dst, record["symbol"], record["guard"], record["name"], record["data"], record["digest"])
        print("a630-fw: %s -> %s (%d bytes)" % (record["name"], os.path.join("drivers", "gpu", record["inc"]),
                                                len(record["data"])))
    dst = os.path.join(GPU, ZAP_INC)
    write_zap_include(dst, mbn, mdt, records[2]["digest"], records[3]["digest"])
    print("a630-fw: a630_zap.mbn + a630_zap.mdt -> %s (%d + %d bytes)"
          % (os.path.join("drivers", "gpu", ZAP_INC), len(mbn), len(mdt)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
