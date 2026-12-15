#!/usr/bin/env python3
"""Tests for tools/a630-fw.py: the ZAP ELF/metadata layout and the driver pins it reads.

Run: python3 tools/a630-fw-test.py
"""
import importlib.util
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load_tool():
    spec = importlib.util.spec_from_file_location("a630_fw", os.path.join(HERE, "a630-fw.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_elf():
    """A small ELF32 with the three program headers of an A630 ZAP: header, HASH metadata, one load segment."""
    ident = b"\x7fELF\x01\x01\x01" + b"\0" * 9
    ehdr = ident + struct.pack("<HHIIIIIHHHHHH", 2, 164, 1, 0x5000, 52, 0, 0, 52, 32, 3, 0, 0, 0)
    assert len(ehdr) == 52
    phdrs = b"".join([
        struct.pack("<8I", 0, 0, 0, 0, 148, 0, 0x07000000, 0),
        struct.pack("<8I", 0, 0x1000, 0x6000, 0x6000, 0x1988, 0x2000, 0x02200000, 0x1000),
        struct.pack("<8I", 1, 0x3000, 0x5000, 0x5000, 0x7b0, 0x7b0, 0x08000007, 0x100000),
    ])
    header = ehdr + phdrs
    hash_bytes = bytes((i * 7 + 3) & 0xff for i in range(0x1988))
    load = bytes((i * 11 + 5) & 0xff for i in range(0x7b0))
    mdt = header + hash_bytes
    mbn = (header + b"\0" * (0x1000 - len(header)) + hash_bytes +
           b"\0" * (0x3000 - 0x1000 - len(hash_bytes)) + load)
    return mbn, mdt, load


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    tool = load_tool()
    mbn, mdt, load = make_elf()
    check(len(mbn) == 14256 and len(mdt) == 6684, "the made-up pair has the wrong sizes")
    check(tool.mdt_from_mbn(mbn) == mdt, "MDT derived from the MBN differs from the original")

    with tempfile.TemporaryDirectory() as tmp:
        mdt_path = os.path.join(tmp, "a630_zap.mdt")
        b02_path = os.path.join(tmp, "a630_zap.b02")
        elf_path = os.path.join(tmp, "a630_zap.elf")
        with open(mdt_path, "wb") as f:
            f.write(mdt)
        with open(b02_path, "wb") as f:
            f.write(load)
        pair, trouble = tool.load_zap(tmp)
        check(pair is not None, "load_zap(.mdt + .b02) failed: %s" % trouble)
        check(pair[0] == mbn and pair[1] == mdt, ".mdt + .b02 did not rebuild the ELF")

        with open(elf_path, "wb") as f:
            f.write(mbn)
        bad = bytearray(mdt)
        bad[200] ^= 0xff
        with open(mdt_path, "wb") as f:
            f.write(bytes(bad))
        pair, _trouble = tool.load_zap(tmp)
        check(pair is None, "a mismatched .mdt and .elf were accepted")

        os.remove(mdt_path)
        pair, trouble = tool.load_zap(tmp)
        check(pair is not None and pair[1] == mdt, "load_zap(.elf only) failed: %s" % trouble)

    try:
        for define, kind in (("A630_A093_GMU_FW_MAX", int), ("A630_A097_SQE_EXPECTED_BYTES", int),
                             ("A630_A097_SQE_EXPECTED_SHA256", str), ("A630_A096_MBN_SHA256", str),
                             ("A630_A096_METADATA_BYTES", int)):
            value = tool.read_pin(define)
            check(isinstance(value, kind), "%s is %r, not %s" % (define, value, kind.__name__))
        check(tool.read_pin("A630_A097_ZAP_EXPECTED_SHA256") == tool.read_pin("A630_A096_MBN_SHA256"),
              "the driver's two ZAP SHA-256 pins disagree")
        try:
            tool.read_pin("A630_A000_DOES_NOT_EXIST")
            raise AssertionError("read_pin accepted a define that does not exist")
        except ValueError:
            pass
    except ValueError as exc:
        raise AssertionError(str(exc))

    print("a630-fw-test: all tests pass")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print("a630-fw-test: %s" % exc, file=sys.stderr)
        sys.exit(1)
