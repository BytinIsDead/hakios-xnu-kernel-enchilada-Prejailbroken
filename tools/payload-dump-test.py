#!/usr/bin/env python3
"""Test tools/payload-dump.py: a payload made here, byte for byte, in a file and inside a zip.

The sample is the format a full OTA has: the CrAU header, a protobuf manifest with one PartitionUpdate per partition
(name, new size and sha256, operations with destination extents), and the operation data after it. Its three kinds of
operation are the ones a real OnePlus 6 ROM has (REPLACE, REPLACE_XZ, ZERO) plus bzip2 (an older OTA) and an
operation with two extents (the case payload-dumper-go fixed in 2.1.0). The expected image is built here in Python,
so every byte is checked, not just the length.

    tools/payload-dump-test.py            # the tests
    tools/payload-dump-test.py --write D  # also leave sample payload.bin and sample.zip in D, to try by hand
"""
import bz2
import hashlib
import lzma
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "payload-dump.py")
BLOCK = 4096


def vint(n):
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        if n:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def f_int(number, value):
    return vint(number << 3) + vint(value)


def f_bytes(number, data):
    return vint(number << 3 | 2) + vint(len(data)) + data


def sample():
    """(payload bytes, the expected vendor image, the expected boot image), a full OTA's shape."""
    data = bytearray()

    def blob(payload_bytes):
        at = len(data)
        data.extend(payload_bytes)
        return at, len(payload_bytes)

    # vendor: 6 blocks. block 0 zeros, 1-2 xz, 3 and 5 one operation with two extents, 4 zeros again.
    vendor = bytearray(BLOCK * 6)
    vendor[BLOCK * 1:BLOCK * 3] = b"X" * (BLOCK * 2)
    vendor[BLOCK * 3:BLOCK * 4] = b"A" * BLOCK
    vendor[BLOCK * 5:BLOCK * 6] = b"B" * BLOCK
    xz_at, xz_len = blob(lzma.compress(b"X" * (BLOCK * 2)))
    two_at, two_len = blob(b"A" * BLOCK + b"B" * BLOCK)
    vendor_hash = hashlib.sha256(bytes(vendor)).digest()

    # boot: one block of bzip2
    boot = bytearray(b"boot!" + b"\0" * (BLOCK - 5))
    bz_at, bz_len = blob(bz2.compress(bytes(boot)))
    boot_hash = hashlib.sha256(bytes(boot)).digest()

    def partition(name, size, digest, operations):
        out = f_bytes(1, name.encode())
        out += f_bytes(7, f_int(1, size) + f_bytes(2, digest))     # new_partition_info
        for op_type, (offset, length), extents in operations:
            one = f_int(1, op_type)                                 # InstallOperation: type 1
            if offset is not None:
                one += f_int(2, offset) + f_int(3, length)          # data_offset 2, data_length 3
            for start, blocks in extents:
                one += f_bytes(6, f_int(1, start) + f_int(2, blocks))   # dst_extents 6
            out += f_bytes(8, one)                                  # operations
        return out

    vendor_part = partition("vendor", len(vendor), vendor_hash, [
        (6, (None, 0), [(0, 1)]),                                   # ZERO
        (8, (xz_at, xz_len), [(1, 2)]),                             # REPLACE_XZ
        (0, (two_at, two_len), [(3, 1), (5, 1)]),                   # REPLACE, two extents
        (7, (None, 0), [(4, 1)]),                                   # DISCARD
    ])
    boot_part = partition("boot", len(boot), boot_hash, [
        (1, (bz_at, bz_len), [(0, 1)]),                             # REPLACE_BZ
    ])

    # header, the metadata signature's length (0: no signature), the manifest, the data (Android's own order)
    manifest = f_int(3, BLOCK) + f_bytes(13, vendor_part) + f_bytes(13, boot_part)
    payload = b"CrAU" + struct.pack(">Q", 2) + struct.pack(">Q", len(manifest)) + struct.pack(">I", 0) + manifest
    payload += bytes(data)
    return payload, bytes(vendor), bytes(boot)


def run(*args):
    return subprocess.run([sys.executable, TOOL] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)


def check(condition, message, result=None):
    if condition:
        return
    print("FAIL: %s" % message)
    if result is not None:
        print("  exit %d\n  stdout: %s\n  stderr: %s" % (result.returncode, result.stdout.strip(), result.stderr.strip()))
    sys.exit(1)


def main(argv):
    keep = None
    if "--write" in argv:
        keep = os.path.abspath(argv[argv.index("--write") + 1])
        os.makedirs(keep, exist_ok=True)

    work = tempfile.mkdtemp(prefix="payload-dump-test.")
    try:
        payload, vendor, boot = sample()
        raw = os.path.join(work, "payload.bin")
        with open(raw, "wb") as f:
            f.write(payload)
        in_zip = os.path.join(work, "rom.zip")
        zipfile.ZipFile(in_zip, "w", zipfile.ZIP_DEFLATED).writestr("payload.bin", payload)
        flat_zip = os.path.join(work, "flat.zip")           # stored, as an OTA keeps it
        with zipfile.ZipFile(flat_zip, "w", zipfile.ZIP_STORED) as z:
            z.writestr("payload.bin", payload)
        out = os.path.join(work, "out")

        result = run("-l", raw)
        check(result.returncode == 0, "the list of a payload reads", result)
        check("vendor" in result.stdout and "boot" in result.stdout, "the list names both partitions", result)

        result = run("-p", "vendor", "-o", out, raw)
        check(result.returncode == 0, "vendor comes out of payload.bin", result)
        check(open(os.path.join(out, "vendor.img"), "rb").read() == vendor, "vendor's bytes are the expected ones")

        for archive in (flat_zip, in_zip):
            shutil.rmtree(os.path.join(work, "out"), ignore_errors=True)
            result = run("-p", "vendor,boot", "-o", out, archive)
            check(result.returncode == 0, "the partitions come out of %s" % os.path.basename(archive), result)
            check(open(os.path.join(out, "vendor.img"), "rb").read() == vendor,
                  "vendor's bytes in %s are the expected ones" % os.path.basename(archive))
            check(open(os.path.join(out, "boot.img"), "rb").read() == boot,
                  "boot's bytes in %s are the expected ones" % os.path.basename(archive))

        result = run("-p", "system", raw)
        check(result.returncode == 2 and "no system" in result.stderr, "a partition that is not there says so", result)

        result = run(raw)
        check(result.returncode == 2 and "-p NAME" in result.stderr, "no -p and no -l is a mistake that says so", result)

        cut = os.path.join(work, "cut.bin")
        with open(cut, "wb") as f:
            f.write(payload[:120])
        result = run("-l", cut)
        check(result.returncode == 1 and "manifest" in result.stderr, "a payload cut short says so", result)

        wrong = os.path.join(work, "wrong.bin")
        with open(wrong, "wb") as f:
            f.write(b"PK\x03\x04not really")
        result = run("-l", wrong)
        check(result.returncode == 1 and "CrAU" in result.stderr, "a file that is not a payload says so", result)

        # a delta OTA: SOURCE_COPY has no data of its own, and needs the phone's images
        delta_manifest = f_int(3, BLOCK) + f_bytes(13, f_bytes(1, b"vendor") + f_bytes(8, f_int(1, 4) + f_bytes(6, f_int(1, 0) + f_int(2, 1))))
        delta = b"CrAU" + struct.pack(">Q", 2) + struct.pack(">Q", len(delta_manifest)) + struct.pack(">I", 0) + delta_manifest
        path = os.path.join(work, "delta.bin")
        with open(path, "wb") as f:
            f.write(delta)
        result = run("-p", "vendor", "-o", out, path)
        check(result.returncode == 2 and "delta" in result.stderr and "SOURCE_COPY" in result.stderr,
              "a delta OTA says it needs the full ROM", result)

        result = run("-p", "vendor", "-o", out, raw)
        check(result.returncode == 0, "and the good file still works after the failures", result)

        if keep:
            for name in (raw, in_zip, flat_zip):
                shutil.copy(name, os.path.join(keep, os.path.basename(name)))
            print("payload-dump-test: the samples are in %s" % keep)
        print("payload-dump-test: all tests pass")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
