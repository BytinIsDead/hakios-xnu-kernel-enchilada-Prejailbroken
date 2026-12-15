#!/usr/bin/env python3
"""Test tools/payload-dump.py: a payload made here, byte for byte, in a file and inside a zip.

The sample is the format a full OTA has: the CrAU header, the metadata signature's length and the signature, the
manifest (one PartitionUpdate per partition: its name, its new size and sha256, and its operations with destination
extents), and the operation data after it. Its operations are the ones a real OnePlus 6 ROM has (REPLACE, REPLACE_XZ,
ZERO) plus bzip2 (an older OTA), DISCARD, and one operation with two destination extents (the case payload-dumper-go
fixed in 2.1.0). The expected images are built here in Python, so every byte is checked, not just the length.

The header's offsets are checked as bytes too: a builder and a reader that both drift are a test that passes and a tool
that fails, which is exactly what the first version of this tool did. `payload-dumper-go` 2.1.0 reads these same
samples and writes identical images.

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


def sample(signature=b""):
    """(payload bytes, {partition: expected image}), a full OTA's shape."""
    data = bytearray()

    def blob(payload_bytes):
        at = len(data)
        data.extend(payload_bytes)
        return at, len(payload_bytes)

    # vendor: 6 blocks. block 0 zeros, 1-2 xz, 3 and 5 one operation with two extents, 4 discarded (zeros).
    vendor = bytearray(BLOCK * 6)
    vendor[BLOCK * 1:BLOCK * 3] = b"X" * (BLOCK * 2)
    vendor[BLOCK * 3:BLOCK * 4] = b"A" * BLOCK
    vendor[BLOCK * 5:BLOCK * 6] = b"B" * BLOCK
    xz_at, xz_len = blob(lzma.compress(b"X" * (BLOCK * 2)))
    two_at, two_len = blob(b"A" * BLOCK + b"B" * BLOCK)

    # boot: one block of bzip2
    boot = bytearray(b"boot!" + b"\0" * (BLOCK - 5))
    bz_at, bz_len = blob(bz2.compress(bytes(boot)))

    # scratch: nothing but DISCARD
    scratch = bytearray(BLOCK * 2)

    def partition(name, image, operations, digest=None):
        out = f_bytes(1, name.encode())
        out += f_bytes(7, f_int(1, len(image)) + f_bytes(2, digest or hashlib.sha256(bytes(image)).digest()))
        for op_type, (offset, length), extents in operations:
            one = f_int(1, op_type)                                 # InstallOperation: type 1
            if offset is not None:
                one += f_int(2, offset) + f_int(3, length)          # data_offset 2, data_length 3
            for start, blocks in extents:
                one += f_bytes(6, f_int(1, start) + f_int(2, blocks))   # dst_extents 6
            out += f_bytes(8, one)                                  # operations 8
        return out

    manifest = f_int(3, BLOCK)                                      # block_size 3
    manifest += f_bytes(13, partition("vendor", vendor, [
        (6, (None, 0), [(0, 1)]),                                   # ZERO
        (8, (xz_at, xz_len), [(1, 2)]),                             # REPLACE_XZ
        (0, (two_at, two_len), [(3, 1), (5, 1)]),                   # REPLACE, two extents
        (7, (None, 0), [(4, 1)]),                                   # DISCARD
    ]))
    manifest += f_bytes(13, partition("boot", boot, [
        (1, (bz_at, bz_len), [(0, 1)]),                             # REPLACE_BZ
    ]))
    manifest += f_bytes(13, partition("scratch", scratch, [
        (7, (None, 0), [(0, 2)]),                                   # DISCARD only
    ]))

    payload = b"CrAU" + struct.pack(">Q", 2) + struct.pack(">Q", len(manifest))
    payload += struct.pack(">I", len(signature)) + manifest + signature
    payload += bytes(data)
    return payload, {"vendor": bytes(vendor), "boot": bytes(boot), "scratch": bytes(scratch)}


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
        payload, images = sample()
        signed, signed_images = sample(b"0123456789abcdef")

        # the header as bytes: the version at 4, the manifest's length at 12, the signature's length at 20, the
        # manifest at 24 and its first field the block size (3). A reader that disagrees with Android's own offsets
        # fails here, not on the phone.
        check(payload[0:4] == b"CrAU", "the magic is CrAU")
        check(struct.unpack(">Q", payload[4:12])[0] == 2, "the major version is 2")
        manifest_len = struct.unpack(">Q", payload[12:20])[0]
        check(struct.unpack(">I", payload[20:24])[0] == 0, "the signature's length sits at 20 (0 here)")
        check(payload[24] == 3 << 3, "the manifest starts at 24, and its first field is the block size")
        check(struct.unpack(">I", signed[20:24])[0] == 16, "a payload with a signature says 16 at 20")
        check(b"0123456789abcdef" not in signed[24:24 + manifest_len],
              "the manifest comes before the signature, not after it")

        raw = os.path.join(work, "payload.bin")
        with open(raw, "wb") as f:
            f.write(payload)
        signed_raw = os.path.join(work, "signed.bin")
        with open(signed_raw, "wb") as f:
            f.write(signed)
        stored = os.path.join(work, "stored.zip")
        with zipfile.ZipFile(stored, "w", zipfile.ZIP_STORED) as z:
            z.writestr("payload.bin", payload)
        deflated = os.path.join(work, "deflated.zip")
        with zipfile.ZipFile(deflated, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("payload.bin", payload)
        no_payload = os.path.join(work, "no-payload.zip")
        with zipfile.ZipFile(no_payload, "w") as z:
            z.writestr("vendor.img", b"PK is a zip")
        out = os.path.join(work, "out")

        result = run("-l", raw)
        check(result.returncode == 0, "the list of a payload reads", result)
        check(all(name in result.stdout for name in images), "the list names every partition", result)

        for source, expected in ((raw, images), (signed_raw, signed_images), (stored, images), (deflated, images)):
            shutil.rmtree(out, ignore_errors=True)
            result = run("-p", "vendor,boot,scratch", "-o", out, source)
            check(result.returncode == 0, "every partition comes out of %s" % os.path.basename(source), result)
            for name, image in expected.items():
                with open(os.path.join(out, name + ".img"), "rb") as f:
                    got = f.read()
                check(got == image, "%s's bytes from %s are the expected ones" % (name, os.path.basename(source)))
            check(not [f for f in os.listdir(out) if f.endswith(".part")], "no .part file is left behind")

        result = run("-p", "system", raw)
        check(result.returncode == 2 and "no system" in result.stderr, "a partition that is not there says so", result)
        result = run("-p", "system", stored)
        check(result.returncode == 2 and "no system" in result.stderr, "the same inside a zip", result)
        result = run("-l", no_payload)
        check(result.returncode == 1 and "payload.bin" in result.stderr, "a zip without a payload.bin says so", result)

        result = run(raw)
        check(result.returncode == 2 and "-p NAME" in result.stderr, "no -p and no -l is a mistake that says so", result)

        cut = os.path.join(work, "cut.bin")
        with open(cut, "wb") as f:
            f.write(payload[:120])
        result = run("-l", cut)
        check(result.returncode == 1 and "manifest" in result.stderr, "a payload cut short says so", result)

        not_payload = os.path.join(work, "nothing.bin")
        with open(not_payload, "wb") as f:
            f.write(b"PK\x03\x04not really")
        result = run("-l", not_payload)
        check(result.returncode == 1 and "CrAU" in result.stderr, "a file that is not a payload says so", result)

        # a delta OTA: SOURCE_COPY has no data of its own, and needs the phone's images
        delta_manifest = f_int(3, BLOCK) + f_bytes(13, f_bytes(1, b"vendor") + f_bytes(8, f_int(1, 4) +
                                                                                    f_bytes(6, f_int(1, 0) + f_int(2, 1))))
        delta = b"CrAU" + struct.pack(">Q", 2) + struct.pack(">Q", len(delta_manifest)) + struct.pack(">I", 0) + delta_manifest
        path = os.path.join(work, "delta.bin")
        with open(path, "wb") as f:
            f.write(delta)
        result = run("-p", "vendor", "-o", out, path)
        check(result.returncode == 2 and "delta" in result.stderr and "SOURCE_COPY" in result.stderr
              and "_all_" in result.stderr, "a delta OTA says it needs the full ROM", result)

        # a manifest hash that does not match the bytes written: no image is left, only a message
        wrong_hash = bytearray(payload.replace(hashlib.sha256(images["vendor"]).digest(), b"\0" * 32, 1))
        bad = os.path.join(work, "bad-hash.bin")
        with open(bad, "wb") as f:
            f.write(wrong_hash)
        shutil.rmtree(out, ignore_errors=True)
        result = run("-p", "vendor", "-o", out, bad)
        check(result.returncode == 1 and "sha256" in result.stderr, "a hash mismatch says so", result)
        check(not os.path.exists(os.path.join(out, "vendor.img")), "a hash mismatch leaves no vendor.img")
        check(not [f for f in os.listdir(out) if f.endswith(".part")], "a hash mismatch leaves no .part file")

        if keep:
            for name in (raw, signed_raw, stored):
                shutil.copy(name, os.path.join(keep, os.path.basename(name)))
            print("payload-dump-test: the samples are in %s" % keep)
        print("payload-dump-test: all tests pass")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
