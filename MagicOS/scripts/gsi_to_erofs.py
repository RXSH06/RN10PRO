#!/usr/bin/env python3
"""Inventory and repack a raw ext4 GSI while retaining Android metadata."""

import argparse
import ctypes as ct
import hashlib
import io
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from fix_erofs_symlinks import Image, fix_legacy_symlinks

PROJECT = Path(__file__).resolve().parents[1]
TOOLS = PROJECT / "tools"
FRAMEWORK_PATCH = PROJECT / "3_BUILD_WORKSPACE/patches/services-magic.jar"
POWER_PROFILE = PROJECT / "3_BUILD_WORKSPACE/patches/power/sweet-power-profile.xml"
POWER_PROFILE_PATHS = (
    "/product_h/etc/xml/power_profile.xml",
    "/product_h/hn_oem/BKQ-AN00/xml/power_profile.xml",
    "/product_h/hn_oem/BKQ-AN80/xml/power_profile.xml",
)
CAMERA_LIBRARY_SHA256 = "f88381ea9b18a6dc2d60dae4a1bea167b97c00877b50c3633dfeb7d202773ec9"
CAMERA_BUFFER_LOCK = (
    b"_ZN7android19lockImageFromBufferENS_2spINS_13GraphicBufferEEEjRKNS_4RectEi"
    b"PNS_11CpuConsumer12LockedBufferEb\0"
)
EXT2_ROOT_INO = 2
EXT2_FLAG_64BITS = 0x20000

# libext2fs supplies inode data in host byte order.
DIR_ENTRY = struct.Struct("=IHB")
DIR_CALLBACK = ct.CFUNCTYPE(
    ct.c_int, ct.c_uint, ct.c_int, ct.c_void_p, ct.c_int, ct.c_int,
    ct.c_void_p, ct.c_void_p,
)
XATTR_CALLBACK = ct.CFUNCTYPE(
    ct.c_int, ct.c_char_p, ct.c_void_p, ct.c_size_t, ct.c_void_p,
)


@dataclass
class Inode:
    mode: int
    uid: int
    gid: int
    size: int
    mtime: int
    links: int
    fast_symlink: bytes | None


class Ext4:
    def __init__(self, image):
        self.lib = ct.CDLL("libext2fs.so.2")
        self.errors = ct.CDLL("libcom_err.so.2")
        self.errors.error_message.argtypes = [ct.c_long]
        self.errors.error_message.restype = ct.c_char_p
        pointer = ct.c_void_p
        handle = ct.POINTER(pointer)
        uint = ct.c_uint
        integer = ct.c_int
        for name, args in {
            "open": [ct.c_char_p, integer, integer, uint, pointer, handle],
            "close": [pointer],
            "read_inode_full": [pointer, uint, pointer, integer],
            "dir_iterate2": [pointer, uint, integer, pointer, DIR_CALLBACK, pointer],
            "xattrs_open": [pointer, uint, handle],
            "xattrs_read": [pointer],
            "xattrs_iterate": [pointer, XATTR_CALLBACK, pointer],
            "xattrs_close": [handle],
            "file_open": [pointer, uint, integer, handle],
            "file_read": [pointer, pointer, uint, ct.POINTER(uint)],
            "file_close": [pointer],
        }.items():
            function = getattr(self.lib, f"ext2fs_{name}")
            function.argtypes = args
            function.restype = ct.c_long

        self.handle = pointer()
        manager = pointer.in_dll(self.lib, "unix_io_manager")
        self.call("open", os.fsencode(image), EXT2_FLAG_64BITS, 0, 0,
                  manager, ct.byref(self.handle))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.call("close", self.handle)

    def call(self, name, *args):
        error = getattr(self.lib, f"ext2fs_{name}")(*args)
        if error:
            message = self.errors.error_message(error).decode()
            raise OSError(f"ext2fs_{name}: {message} ({error})")

    def inode(self, number):
        data = ct.create_string_buffer(160)
        self.call("read_inode_full", self.handle, number, data, len(data))
        mode, uid, size = struct.unpack_from("=HHI", data)
        mtime, _, gid, links, blocks = struct.unpack_from("=IIHHI", data, 16)
        size_hi, = struct.unpack_from("=I", data, 108)
        uid_hi, gid_hi = struct.unpack_from("=HH", data, 120)
        fast_symlink = data.raw[40:40 + size] if stat.S_ISLNK(mode) and not blocks else None
        if stat.S_ISREG(mode):
            size |= size_hi << 32
        return Inode(mode, uid | uid_hi << 16, gid | gid_hi << 16, size, mtime,
                     links, fast_symlink)

    def children(self, number):
        entries = []

        @DIR_CALLBACK
        def collect(directory, entry, raw, offset, blocksize, buffer, private):
            inode, _, name_length = DIR_ENTRY.unpack(ct.string_at(raw, DIR_ENTRY.size))
            name = os.fsdecode(ct.string_at(raw + 8, name_length))
            if inode and name not in (".", ".."):
                entries.append((name, inode))
            return 0

        self.call("dir_iterate2", self.handle, number, 0, None, collect, None)
        return sorted(entries)

    def xattrs(self, number):
        values = {}

        @XATTR_CALLBACK
        def collect(name, raw, length, private):
            values["SCHILY.xattr." + os.fsdecode(name)] = os.fsdecode(ct.string_at(raw, length))
            return 0

        handle = ct.c_void_p()
        self.call("xattrs_open", self.handle, number, ct.byref(handle))
        try:
            self.call("xattrs_read", handle)
            self.call("xattrs_iterate", handle, collect, None)
        finally:
            self.call("xattrs_close", ct.byref(handle))
        return values

    @contextmanager
    def file(self, number):
        handle = ct.c_void_p()
        self.call("file_open", self.handle, number, 0, ct.byref(handle))
        buffer = ct.create_string_buffer(1024 * 1024)
        filesystem = self

        class Reader:
            def read(self, length):
                output = bytearray()
                while len(output) < length:
                    count = ct.c_uint()
                    chunk = min(length - len(output), len(buffer))
                    filesystem.call("file_read", handle, buffer, chunk, ct.byref(count))
                    if not count.value:
                        break
                    output.extend(buffer[:count.value])
                return output

        try:
            yield Reader()
        finally:
            self.call("file_close", handle)

    def walk(self, excluded, path=".", number=EXT2_ROOT_INO):
        if path in excluded:
            return
        inode = self.inode(number)
        yield path, number, inode
        if stat.S_ISDIR(inode.mode):
            for name, child in self.children(number):
                child_path = name if path == "." else f"{path}/{name}"
                yield from self.walk(excluded, child_path, child)


def inventory(fs, excluded, depth):
    totals = {}
    seen = set()
    for path, number, inode in fs.walk(excluded):
        if not stat.S_ISREG(inode.mode) or number in seen:
            continue
        seen.add(number)
        parts = path.split("/")
        for level in range(min(depth, len(parts))):
            prefix = "/".join(parts[:level + 1])
            totals[prefix] = totals.get(prefix, 0) + inode.size
    for name, size in sorted(totals.items(), key=lambda item: (-item[1], item[0]))[:120]:
        print(f"{size / 2**20:9.1f} MiB  /{name}")


def write_tar(fs, target, excluded):
    links = {}
    with tarfile.open(fileobj=target, mode="w|", format=tarfile.PAX_FORMAT) as archive:
        for path, number, inode in fs.walk(excluded):
            entry = tarfile.TarInfo(path)
            entry.mode = stat.S_IMODE(inode.mode)
            entry.uid, entry.gid, entry.mtime = inode.uid, inode.gid, inode.mtime
            entry.pax_headers = fs.xattrs(number)

            if stat.S_ISDIR(inode.mode):
                entry.type = tarfile.DIRTYPE
            elif number in links:
                entry.type = tarfile.LNKTYPE
                entry.linkname = links[number]
            elif stat.S_ISLNK(inode.mode):
                entry.type = tarfile.SYMTYPE
                destination = inode.fast_symlink
                if destination is None:
                    with fs.file(number) as source:
                        destination = bytes(source.read(inode.size))
                entry.linkname = os.fsdecode(destination)
            elif stat.S_ISREG(inode.mode):
                entry.size = inode.size
                with fs.file(number) as source:
                    archive.addfile(entry, source)
                if inode.links > 1:
                    links[number] = path
                continue
            else:
                raise ValueError(f"Unsupported inode type {inode.mode:#o} at /{path}")

            archive.addfile(entry)


def export_tar(fs, output, excluded):
    with TemporaryDirectory(prefix=".tar-", dir=output.parent) as staging:
        path = Path(staging) / output.name
        with path.open("wb") as target:
            write_tar(fs, target, excluded)
        path.replace(output)


def apply_framework_patches(image):
    def read_file(path):
        return subprocess.run(
            [TOOLS / "dump.erofs", "--cat", f"--path={path}", image],
            capture_output=True, check=True,
        ).stdout

    paths = (
        "/system/build.prop",
        "/product_h/etc/prop/local.prop",
        "/product_h/hn_oem/BKQ-AN00/prop/local.prop",
        "/product_h/hn_oem/BKQ-AN80/prop/local.prop",
    )
    replacements = {}
    for path in paths:
        original = read_file(path)
        properties = re.sub(
            rb"^(ro\.sf\.(?:real_)?lcd_density)=\d+\r?$", rb"\g<1>=440",
            original, flags=re.M,
        )
        properties, count = re.subn(
            rb"^(ro\.config\.default_screensize)=\d+,\d+\r?$", rb"\g<1>=1080,2400",
            properties, flags=re.M,
        )
        if not count:
            raise ValueError(f"Expected Honor screen size property in {path}")
        if properties != original:
            replacements[path] = properties

    framework = "/system/framework/services-magic.jar"
    patch = FRAMEWORK_PATCH.read_bytes()
    if read_file(framework) != patch:
        replacements[framework] = patch

    power_profile = POWER_PROFILE.read_bytes()
    for path in POWER_PROFILE_PATHS:
        if read_file(path) != power_profile:
            replacements[path] = power_profile

    with image.open("r+b") as stream:
        filesystem = Image(stream)
        for path, content in replacements.items():
            filesystem.replace_regular_file(path, content)


def camera_compatible_binary(library):
    binary = library.read_bytes()
    if hashlib.sha256(binary).hexdigest() != CAMERA_LIBRARY_SHA256:
        raise ValueError("The camera ABI adjustment requires the verified HyperOS JNI binary")
    if binary.count(CAMERA_BUFFER_LOCK) != 1:
        raise ValueError("Expected one Xiaomi graphics buffer import")
    # This binary has one call site and passes false in the extra ARM64 argument.
    # MagicOS exports the same buffer-lock interface with that argument omitted.
    return binary.replace(CAMERA_BUFFER_LOCK, CAMERA_BUFFER_LOCK[:-2] + b"\0\0")


def add_camera_library(image, library):
    """Add the HyperOS Camera JNI dependency to the system linker namespace."""
    name = "libcamera_algoup_jni.xiaomi.so"
    files = {
        f"system/lib64/{name}": (camera_compatible_binary(library), "system_lib_file"),
        "system/etc/public.libraries-xiaomi.txt": (f"{name}\n".encode(), "system_file"),
    }
    with TemporaryDirectory(prefix="magicos-camera-") as staging:
        layer = Path(staging) / "camera.tar"
        with tarfile.open(layer, "w", format=tarfile.PAX_FORMAT) as archive:
            for path, (content, label) in files.items():
                entry = tarfile.TarInfo(path)
                entry.mode = 0o644
                entry.size = len(content)
                entry.pax_headers["SCHILY.xattr.security.selinux"] = f"u:object_r:{label}:s0\0"
                archive.addfile(entry, io.BytesIO(content))
        subprocess.run([
            TOOLS / "mkfs.erofs", "--incremental=data", "--tar=f", "-b4096", "-C4096",
            "-Elegacy-compress", "-zlz4hc,level=12", image, layer,
        ], check=True)
        for path, (expected, _) in files.items():
            actual = subprocess.check_output([TOOLS / "dump.erofs", "--cat", f"--path=/{path}", image])
            if actual != expected:
                raise ValueError(f"Camera dependency verification failed for {path}")


def apply_power_compat(image, directory):
    paths = {
        f"/system/framework/{name}": (directory / name).read_bytes()
        for name in ("services.jar", "services-magic.jar")
    }
    with image.open("r+b") as stream:
        filesystem = Image(stream)
        for path, content in paths.items():
            filesystem.replace_regular_file(path, content)
    for path, content in paths.items():
        actual = subprocess.check_output([TOOLS / "dump.erofs", "--cat", f"--path={path}", image])
        if actual != content:
            raise ValueError(f"Power framework verification failed for {path}")


def pack(archive, output, camera_library=None, power_compat=None, sweet_release=False):
    with TemporaryDirectory(prefix=".erofs-", dir=output.parent) as staging:
        image = Path(staging) / output.name
        command = [
            TOOLS / "mkfs.erofs", "-d1", "--tar=f", "-b4096", "-C4096",
            "-Elegacy-compress", "-zlz4hc,level=12", image, archive,
        ]
        subprocess.run(command, check=True)
        fix_legacy_symlinks(image)
        apply_framework_patches(image)
        if sweet_release:
            from sweet_release import append_release, PATCHES

            library = PATCHES / "camera/libcamera_algoup_jni.xiaomi.so"
            append_release(image, camera_compatible_binary(library))
            fix_legacy_symlinks(image, incremental=True)
        elif camera_library is not None:
            add_camera_library(image, camera_library)
        if power_compat is not None:
            apply_power_compat(image, power_compat)
        subprocess.run([TOOLS / "fsck.erofs", "--extract", image], check=True)
        image.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("inventory")
    listing.add_argument("image", type=Path)
    listing.add_argument("--depth", type=int, default=2)
    exporter = commands.add_parser("export-tar")
    exporter.add_argument("image", type=Path)
    exporter.add_argument("output", type=Path)
    exporter.add_argument("--exclude", action="append", default=[], metavar="/PATH")
    packer = commands.add_parser("pack")
    packer.add_argument("archive", type=Path)
    packer.add_argument("output", type=Path)
    variant = packer.add_mutually_exclusive_group()
    variant.add_argument("--camera-library", type=Path, help="HyperOS libcamera_algoup_jni.xiaomi.so")
    variant.add_argument("--sweet-release", action="store_true",
                         help="Bundle the Sweet Camera, Google services, Gemini and first-boot defaults")
    packer.add_argument("--power-compat", type=Path,
                        help="Directory containing the patched Honor charging and HyperHold JARs")
    args = parser.parse_args()
    if args.command == "pack":
        if args.archive.resolve() == args.output.resolve():
            parser.error("choose an output path distinct from the archive")
        pack(args.archive, args.output, args.camera_library, args.power_compat, args.sweet_release)
        return
    with Ext4(args.image) as filesystem:
        if args.command == "export-tar":
            if args.image.resolve() == args.output.resolve():
                parser.error("choose an output path distinct from the image")
            export_tar(filesystem, args.output, {path.strip("/") for path in args.exclude})
        else:
            inventory(filesystem, set(), args.depth)


if __name__ == "__main__":
    main()
