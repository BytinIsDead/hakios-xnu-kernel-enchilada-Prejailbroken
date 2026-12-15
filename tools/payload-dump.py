#!/usr/bin/env python3
"""Take a partition image out of an Android OTA (a payload.bin, or a ROM zip with one) with nothing but python3.

A full OTA's payload is, in order: the magic `CrAU`, the major version (2), the manifest's length, the metadata
signature's length (Android's update_engine reads it before the manifest, and so does this tool), the manifest, the
signature, and then the data the manifest's operations point into. Each
partition's operations say where their bytes go: raw (REPLACE), xz (REPLACE_XZ) or bzip2 (REPLACE_BZ) data at an
extent of the new image, or zeros (ZERO). This tool reads exactly that, and writes the partition it is asked for.

    tools/payload-dump.py --list OTA.zip                     # what partitions it holds
    tools/payload-dump.py -p vendor -o out/ OTA.zip           # out/vendor.img
    tools/payload-dump.py -p vendor,boot -o out/ payload.bin

The OnePlus 6 firmware: `-p vendor`, then tools/a630-fw.py --vendor out/vendor.img --write. Nothing is downloaded and
nothing of a vendor's is kept in the repository.

It reads a full OTA. An incremental (delta) OTA carries only the difference from the phone's own images
(SOURCE_COPY, SOURCE_BSDIFF, ...) and a base we do not have: this tool says so, and asks for the full ROM.

Exit status: 0 the partitions were written; 2 the file has no such partition, or it is a delta OTA; 1 the file is not
a payload this tool can read (the message says what it found instead).
"""
import argparse
import bz2
import hashlib
import lzma
import os
import struct
import sys
import zipfile

MAGIC = b"CrAU"
HEADER_SIZE = 20          # "CrAU" + the major version (8 bytes) + the manifest's length (8 bytes)
SIG_SIZE_FIELD = 4        # the metadata signature's length, a uint32: right after the header, before the manifest
DEFAULT_BLOCK = 4096

OP_REPLACE = 0            # the operation's data, as it is
OP_REPLACE_BZ = 1         # ... bzip2
OP_REPLACE_XZ = 8         # ... xz
OP_ZERO = 6               # zeros over the extents
OP_DISCARD = 7            # the image has nothing there either
OP_NAMES = {
    0: "REPLACE", 1: "REPLACE_BZ", 2: "MOVE", 3: "BSDIFF", 4: "SOURCE_COPY", 5: "SOURCE_BSDIFF",
    6: "ZERO", 7: "DISCARD", 8: "REPLACE_XZ", 9: "PUFFDIFF", 10: "BROTLI_BSDIFF", 11: "ZUCCHINI",
    12: "LZ4DIFF_BSDIFF", 13: "LZ4DIFF_PUFFDIFF", 14: "ZSTD",
}
# operations that need the phone's old images: an incremental OTA
DELTA = (2, 3, 4, 5, 9, 10, 11, 12, 13)


class PayloadError(Exception):
    """The file is not a payload this tool can read, or not one at all."""


class Unsupported(Exception):
    """A payload this tool reads the shape of but cannot write: a delta OTA, or an operation it does not know."""


def varint(data, at):
    """One protobuf varint starting at AT: (value, the position after it)."""
    shift = 0
    value = 0
    while True:
        if at >= len(data):
            raise PayloadError("a protobuf value runs past the end of what holds it")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
        shift += 7
        if shift > 63:
            raise PayloadError("a protobuf varint longer than 63 bits")


def fields(data):
    """A protobuf message as [(field number, wire type, value)]: wire 0 is an int, 2 bytes, 1 and 5 fixed (skipped)."""
    out = []
    at = 0
    while at < len(data):
        key, at = varint(data, at)
        number, wire = key >> 3, key & 7
        if number == 0:
            raise PayloadError("a protobuf message with field number 0")
        if wire == 0:
            value, at = varint(data, at)
        elif wire == 2:
            length, at = varint(data, at)
            if at + length > len(data):
                raise PayloadError("a protobuf field is longer than what holds it")
            value = data[at:at + length]
            at += length
        elif wire == 1:
            value = data[at:at + 8]
            at += 8
        elif wire == 5:
            value = data[at:at + 4]
            at += 4
        else:
            raise PayloadError("a protobuf wire type this tool does not read (%d)" % wire)
        out.append((number, wire, value))
    return out


def int_of(message, number, default=None):
    for field, wire, value in message:
        if field == number and wire == 0:
            return value
    return default


def bytes_of(message, number):
    for field, wire, value in message:
        if field == number and wire == 2:
            return value
    return None


def extents(message, number):
    """The repeated Extent fields of a message: [(start_block, num_blocks)]."""
    out = []
    for field, wire, value in message:
        if field != number or wire != 2:
            continue
        one = fields(value)
        out.append((int_of(one, 1, 0), int_of(one, 2, 0)))
    return out


class Source(object):
    """The bytes of a payload.bin, in a zip (read in place, no copy) or a file of its own."""

    def __init__(self, path):
        self.path = path
        self._zip = None
        self._file = None
        self._member = None
        if not os.path.isfile(path):
            raise PayloadError("%s is not a file" % path)
        if zipfile.is_zipfile(path):
            self._zip = zipfile.ZipFile(path)
            names = [n for n in self._zip.namelist() if os.path.basename(n) == "payload.bin"]
            if not names:
                raise PayloadError("%s is a zip without a payload.bin (the ROM may be a recovery zip; its "
                                   "images are .img files, not a payload)" % path)
            if len(names) > 1:
                print("payload-dump: the zip holds %d payload.bin files; reading %s" % (len(names), names[0]),
                      file=sys.stderr)
            self._member = self._zip.open(names[0])
            self.size = self._zip.getinfo(names[0]).file_size
            self.what = "%s (%s in the zip)" % (path, names[0])
        else:
            self._file = open(path, "rb")
            self.size = os.path.getsize(path)
            self.what = path

    def read(self, offset, length):
        if offset < 0 or length < 0 or offset + length > self.size:
            raise PayloadError("a read of %d bytes at %d, past the end of a %d-byte payload: the file is cut short"
                               % (length, offset, self.size))
        handle = self._member or self._file
        handle.seek(offset)
        return handle.read(length)

    def close(self):
        for handle in (self._member, self._file, self._zip):
            if handle is not None:
                handle.close()


class Operation(object):
    __slots__ = ("type", "data_offset", "data_length", "dst")

    def __init__(self, message):
        # InstallOperation: type = 1, data_offset = 2, data_length = 3, dst_extents = 6 (update_metadata.proto)
        self.type = int_of(message, 1, 0)
        self.data_offset = int_of(message, 2, 0)
        self.data_length = int_of(message, 3, 0)
        self.dst = extents(message, 6)

    def where(self):
        return OP_NAMES.get(self.type, "type %d" % self.type)


class Partition(object):
    __slots__ = ("name", "size", "hash", "operations")

    def __init__(self, message):
        self.name = (bytes_of(message, 1) or b"").decode("utf-8", "replace")
        self.size = None
        self.hash = None
        info = bytes_of(message, 7)              # new_partition_info: size, then the image's sha256
        if info is not None:
            one = fields(info)
            self.size = int_of(one, 1)
            self.hash = bytes_of(one, 2)
        self.operations = [Operation(fields(value)) for field, wire, value in message
                           if field == 8 and wire == 2]

    def bytes_out(self, block_size):
        """How large the image is: what the manifest says, else the end of the last extent."""
        end = 0
        for op in self.operations:
            for start, blocks in op.dst:
                end = max(end, (start + blocks) * block_size)
        return self.size or end

    def delta(self):
        return any(op.type in DELTA for op in self.operations)


class Payload(object):
    def __init__(self, path):
        self.source = Source(path)
        self.block_size = DEFAULT_BLOCK
        self.partitions = []
        magic = self.source.read(0, len(MAGIC))
        if magic != MAGIC:
            raise PayloadError("%s does not start with CrAU, so it is not an Android payload%s"
                               % (self.source.what, self._what_it_is(magic)))
        (version,) = struct.unpack(">Q", self.source.read(len(MAGIC), 8))
        if version != 2:
            raise PayloadError("%s is payload major version %d: this tool reads version 2 (Android 9 and later)"
                               % (self.source.what, version))
        (manifest_size,) = struct.unpack(">Q", self.source.read(len(MAGIC) + 8, 8))
        manifest_at = HEADER_SIZE + SIG_SIZE_FIELD
        if manifest_at + manifest_size > self.source.size:
            raise PayloadError("%s says its manifest is %d bytes, past the end of the file: it is cut short"
                               % (self.source.what, manifest_size))
        (sig_size,) = struct.unpack(">I", self.source.read(HEADER_SIZE, SIG_SIZE_FIELD))
        manifest = fields(self.source.read(manifest_at, manifest_size))
        self.data_start = manifest_at + manifest_size + sig_size
        if self.data_start > self.source.size:
            raise PayloadError("%s says its signature is %d bytes, past the end of the file: it is cut short"
                               % (self.source.what, sig_size))
        self.block_size = int_of(manifest, 3, DEFAULT_BLOCK) or DEFAULT_BLOCK
        self.partitions = [Partition(fields(value)) for field, wire, value in manifest if field == 13 and wire == 2]
        if not self.partitions:
            raise PayloadError("%s has no partitions in its manifest: not a full OTA's payload" % self.source.what)

    @staticmethod
    def _what_it_is(magic):
        if magic[:2] == b"PK":
            return " (a zip of its own: give the zip, this tool looks inside it)"
        if magic[:4] == b"\x7fELF" or magic[:4] == b"\x53\xef\x00\x00":
            return " (it is an image, not a payload)"
        return ""

    def close(self):
        self.source.close()


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0


def decompress(op, blob, who):
    if op.type == OP_REPLACE:
        return blob
    if op.type == OP_REPLACE_XZ:
        return lzma.decompress(blob)
    if op.type == OP_REPLACE_BZ:
        return bz2.decompress(blob)
    raise Unsupported("%s: a %s operation" % (who, op.where()))


def write_zeros(out, start, length):
    out.seek(start)
    block = b"\0" * (1 << 20)
    while length > 0:
        out.write(block[:min(length, len(block))])
        length -= min(length, len(block))


def extract(payload, part, out_path):
    """One partition's image at OUT_PATH: its operations, extent by extent, and its sha256 checked when it has one."""
    if not part.name:
        raise PayloadError("a partition in the manifest has no name")
    if part.delta():
        first = next(op for op in part.operations if op.type in DELTA)
        raise Unsupported("%s: %s, which copies from the phone's own images: this is an incremental (delta) OTA, and "
                          "it needs those images. Use the full ROM: the full system package is about 2 GB and its "
                          "name has _all_; an incremental update is about 380 MB, has _patch_ in its name, and "
                          "gives no image by itself" % (part.name, first.where()))
    block = payload.block_size
    digest = hashlib.sha256()
    part_path = out_path + ".part"       # written, checked, and only then given its name: a failure leaves no image
    try:
        _extract_into(payload, part, part_path, block, digest)
        if part.size is not None and os.path.getsize(part_path) != part.size:
            raise PayloadError("%s: %s is %d bytes, but the manifest says %d"
                               % (part.name, out_path, os.path.getsize(part_path), part.size))
        if part.hash and digest.digest() != part.hash:
            raise PayloadError("%s: its sha256 does not match the manifest's (%s, wanted %s): the file is damaged"
                               % (part.name, digest.hexdigest()[:16], part.hash.hex()))
        os.replace(part_path, out_path)
    finally:
        if os.path.exists(part_path):
            os.remove(part_path)
    return digest.hexdigest()


def _extract_into(payload, part, out_path, block, digest):
    with open(out_path, "wb") as out:
        for op in part.operations:
            who = part.name
            if not op.dst:
                raise PayloadError("%s: a %s operation with no destination extent" % (who, op.where()))
            if op.type in (OP_ZERO, OP_DISCARD):
                for start, blocks in op.dst:
                    write_zeros(out, start * block, blocks * block)
                continue
            if op.data_length == 0:
                raise PayloadError("%s: a %s operation with no data" % (who, op.where()))
            blob = payload.source.read(payload.data_start + op.data_offset, op.data_length)
            try:
                data = decompress(op, blob, who)
            except (lzma.LZMAError, OSError, ValueError) as e:
                raise PayloadError("%s: its %s data does not decompress (%s)" % (who, op.where(), e))
            wanted = sum(blocks for _start, blocks in op.dst) * block
            if len(data) != wanted:
                raise PayloadError("%s: a %s operation holds %d bytes but its extents hold %d"
                                   % (who, op.where(), len(data), wanted))
            at = 0
            for start, blocks in op.dst:
                out.seek(start * block)
                out.write(data[at:at + blocks * block])
                at += blocks * block
        size = part.bytes_out(block)
        out.truncate(size)
        out.flush()
    with open(out_path, "rb") as again:
        for chunk in iter(lambda: again.read(1 << 20), b""):
            digest.update(chunk)


def main(argv):
    ap = argparse.ArgumentParser(description="take a partition image out of an Android OTA payload")
    ap.add_argument("payload", help="a payload.bin, or a ROM zip that holds one")
    ap.add_argument("-p", "--partitions", default="", help="the partitions to write, comma separated (default: none)")
    ap.add_argument("-o", "--output", default=".", help="the directory the images go in (default: .)")
    ap.add_argument("-l", "--list", action="store_true", help="only say what partitions the payload holds")
    args = ap.parse_args(argv[1:])

    wanted = [name.strip() for name in args.partitions.split(",") if name.strip()]
    if not args.list and not wanted:
        print("payload-dump: give -p NAME (or -l to see what the payload holds)", file=sys.stderr)
        return 2

    payload = None
    try:
        payload = Payload(args.payload)
        if args.list:
            for part in payload.partitions:
                print("%-16s %10s  %4d operations%s" % (
                    part.name, human(part.bytes_out(payload.block_size)), len(part.operations),
                    "  (delta: needs the phone's own images)" if part.delta() else ""))
            return 0

        by_name = {part.name: part for part in payload.partitions}
        missing = [name for name in wanted if name not in by_name]
        if missing:
            print("payload-dump: %s has no %s (it has: %s)" % (payload.source.what, ", ".join(missing),
                                                               ", ".join(sorted(by_name)) or "nothing"),
                  file=sys.stderr)
            return 2
        os.makedirs(args.output, exist_ok=True)
        for name in wanted:
            part = by_name[name]
            out_path = os.path.join(args.output, name + ".img")
            print("payload-dump: %s -> %s (%s, %d operations)" % (name, out_path,
                                                                 human(part.bytes_out(payload.block_size)),
                                                                 len(part.operations)))
            digest = extract(payload, part, out_path)
            print("payload-dump: %s: %d bytes, sha256 %s" % (out_path, os.path.getsize(out_path), digest))
        return 0
    except Unsupported as e:
        print("payload-dump: %s" % e, file=sys.stderr)
        return 2
    except (PayloadError, OSError, struct.error) as e:
        print("payload-dump: %s" % e, file=sys.stderr)
        return 1
    finally:
        if payload is not None:
            payload.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
