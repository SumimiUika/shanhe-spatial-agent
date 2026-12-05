"""Pack, download, and verify the files attached to a 山河有迹 release."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TAG = "v0.1.0"
MANIFEST = "release-manifest.json"
PART_BYTES = 1024**3
BUFFER_BYTES = 4 * 1024**2
CACHE_DIRS = {".cache", ".git", "__pycache__", "_compat", "dspy-cache",
              "onnx", "openvino", "original"}
NON_ARTIFACTS = {".log", ".pid", ".sqlite", ".sqlite-shm", ".sqlite-wal",
                 ".whl", ".lock", ".incomplete", ".tmp", ".pyc"}

GROUPS = {
    "geo": ("shanhe/runtime/geo",),
    "training": (
        "shanhe/runtime/batch01",
        "shanhe/runtime/batch02",
        "shanhe/runtime/batch02-raster",
        "shanhe/runtime/first-qlo-ra",
        "shanhe/runtime/second-qlo-ra",
        "shanhe/runtime/holdout-batch01",
        "shanhe/runtime/refinement-first",
        "shanhe/runtime/refinement-retry",
        "shanhe/runtime/sdpo-verified",
        "shanhe/runtime/sdpo-final",
        "shanhe/runtime/release/demo",
        "shanhe/runtime/visual-retrieval-smoke.json",
        "models-ready/training/qwen35_4b_int8-disaster-smoke-adapter",
        "models-ready/training/qwen4b_int8_bounded-disaster-smoke-adapter",
        "models-ready/training/requirements.txt",
        "models-ready/training/smoke_lora.py",
        "models-ready/reports",
        "models-ready/flood-overview.png",
        "models-ready/road-edge.png",
        "models-ready/bridge-span.png",
        "models-ready/woodland.png",
    ),
    "ollama": ("models-ready/ollama/blobs", "models-ready/ollama/manifests",
               "models-ready/ollama/manifests-v2", "models-ready/ollama/metadata"),
    "bases": ("models-ready/training/Qwen3.5-4B",
              "models-ready/training/Qwen3-VL-4B-Instruct"),
    "retrieval": (
        "shanhe/runtime/retrieval-models/bge-m3",
        "shanhe/runtime/retrieval-models/bge-reranker-v2-m3",
        "shanhe/runtime/retrieval-models/Qwen3-VL-Embedding-2B",
        "shanhe/runtime/retrieval-models/Qwen3-VL-Reranker-2B",
    ),
}

# The alternate NF4 model was originally stored outside the shareable archive.
ALTERNATE_BASE = "Qwen3-VL-4B-Instruct-bnb-4bit"


def asset_files(group):
    sources = [(ROOT / entry, entry) for entry in GROUPS[group]]
    if group == "bases":
        sources.append((ROOT / "work" / "local-vlm" / "training" / ALTERNATE_BASE,
                        f"models-ready/training/{ALTERNATE_BASE}"))
    for source, destination in sources:
        if not source.exists():
            raise FileNotFoundError(source)
        if source.is_file():
            yield source, destination
            continue
        for file in sorted(source.rglob("*")):
            relative = file.relative_to(source)
            if CACHE_DIRS.intersection(relative.parts) or file.suffix.lower() in NON_ARTIFACTS:
                continue
            if file.is_file():
                yield file, f"{destination}/{relative.as_posix()}"


class PartWriter:
    def __init__(self, destination, group, capacity):
        self.destination = destination
        self.group = group
        self.capacity = capacity
        self.parts = []
        self.file = None

    def write(self, data):
        remaining = memoryview(data)
        while remaining:
            if self.file is None:
                self.name = f"shanhe-{self.group}.tar.part{len(self.parts) + 1:03d}"
                self.file = (self.destination / self.name).open("wb")
                self.digest = hashlib.sha256()
                self.size = 0
            chunk = remaining[: self.capacity - self.size]
            self.file.write(chunk)
            self.digest.update(chunk)
            self.size += len(chunk)
            remaining = remaining[len(chunk) :]
            if self.size == self.capacity:
                self.close()
        return len(data)

    def close(self):
        if self.file is None:
            return
        self.file.close()
        self.file = None
        self.parts.append({"name": self.name, "bytes": self.size,
                           "sha256": self.digest.hexdigest()})
        print(f"{self.name}  {self.size:,} bytes", flush=True)


class PartReader(io.RawIOBase):
    def __init__(self, files):
        super().__init__()
        self.files = iter(files)
        self.current = None

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            if self.current is None:
                path = next(self.files, None)
                if path is None:
                    return 0
                self.current = path.open("rb")
            size = self.current.readinto(buffer)
            if size:
                return size
            self.current.close()
            self.current = None

    def close(self):
        if self.current is not None:
            self.current.close()
        super().close()


def pack(destination, groups, capacity):
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = destination / MANIFEST
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {
        "version": 1, "groups": {},
    }
    for group in groups:
        files = list(asset_files(group))
        if not files:
            raise ValueError(f"Empty asset group: {group}")
        writer = PartWriter(destination, group, capacity)
        byte_count = 0
        try:
            with tarfile.open(fileobj=writer, mode="w|", bufsize=BUFFER_BYTES) as archive:
                for source, relative in files:
                    info = tarfile.TarInfo(relative)
                    info.size = source.stat().st_size
                    info.mode = 0o644
                    with source.open("rb") as handle:
                        archive.addfile(info, handle)
                    byte_count += info.size
        finally:
            writer.close()
        manifest["groups"][group] = {"parts": writer.parts, "files": len(files),
                                     "unpacked_bytes": byte_count}
        current = manifest_path.with_suffix(".tmp")
        current.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        current.replace(manifest_path)


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(BUFFER_BYTES), b""):
            hasher.update(block)
    return hasher.hexdigest()


def verified(path, part):
    return (path.is_file() and path.stat().st_size == part["bytes"]
            and digest(path) == part["sha256"])


def extract(destination, directory, group, metadata):
    parts = metadata["parts"]
    if not parts or any(not re.fullmatch(rf"shanhe-{group}\.tar\.part\d{{3,}}", item["name"])
                        for item in parts):
        raise ValueError(f"Invalid part names for {group}")
    files = [directory / part["name"] for part in parts]
    for path, part in zip(files, parts, strict=True):
        if not verified(path, part):
            raise OSError(f"Checksum did not match: {path.name}")
    count, unpacked = 0, 0
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".shanhe-unpack-", dir=destination) as staging:
        stage = Path(staging)
        with io.BufferedReader(PartReader(files), buffer_size=BUFFER_BYTES) as joined:
            with tarfile.open(fileobj=joined, mode="r|", bufsize=BUFFER_BYTES) as archive:
                for item in archive:
                    relative = PurePosixPath(item.name)
                    permitted = tuple(GROUPS[group])
                    if group == "bases":
                        permitted += (f"models-ready/training/{ALTERNATE_BASE}",)
                    if (not item.isfile() or relative.is_absolute() or ".." in relative.parts
                            or "\\" in item.name or ":" in item.name
                            or not any(item.name == prefix or item.name.startswith(prefix + "/")
                                       for prefix in permitted)):
                        raise ValueError(f"Unexpected archive member: {item.name}")
                    output = stage.joinpath(*relative.parts)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    member = archive.extractfile(item)
                    with member, output.open("xb") as target:
                        shutil.copyfileobj(member, target, BUFFER_BYTES)
                    count += 1
                    unpacked += item.size
        if count != metadata["files"] or unpacked != metadata["unpacked_bytes"]:
            raise ValueError(f"Archive totals did not match the manifest: {group}")
        prepared = []
        for source in stage.rglob("*"):
            if source.is_file():
                target = destination / source.relative_to(stage)
                if not target.resolve().is_relative_to(destination.resolve()):
                    raise ValueError(f"Target is outside the project: {target}")
                prepared.append((source, target))
        for source, target in prepared:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.replace(target)
    print(f"{group}: restored {count} files", flush=True)


def selected_groups(manifest, requested):
    selection = requested or list(manifest["groups"])
    missing = [group for group in selection if group not in manifest["groups"]]
    if missing:
        raise ValueError(f"Groups missing from this release: {', '.join(missing)}")
    return selection


def fetch(repo, tag, gh, directory, destination, requested):
    directory.mkdir(parents=True, exist_ok=True)
    command = [gh, "release", "download", tag, "--repo", repo, "--dir", str(directory)]
    subprocess.run([*command, "--pattern", MANIFEST, "--clobber"], check=True)
    manifest = json.loads((directory / MANIFEST).read_text("utf-8"))
    for group in selected_groups(manifest, requested):
        metadata = manifest["groups"][group]
        missing = []
        for part in metadata["parts"]:
            if not verified(directory / part["name"], part):
                missing.extend(["--pattern", part["name"]])
        if missing:
            subprocess.run([*command, *missing, "--clobber"], check=True)
        extract(destination, directory, group, metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    builder = actions.add_parser("pack", help="build release parts and a checksum manifest")
    builder.add_argument("--output", type=Path, required=True)
    builder.add_argument("--part-mib", type=int, default=PART_BYTES // (1024**2))
    download = actions.add_parser("fetch", help="download and restore authenticated release assets")
    download.add_argument("--repo", required=True, help="GitHub owner/repository")
    download.add_argument("--tag", default=TAG)
    download.add_argument("--gh", default="gh")
    download.add_argument("--cache", type=Path)
    offline = actions.add_parser("restore", help="restore release parts already downloaded")
    offline.add_argument("--cache", type=Path, required=True)
    for operation in (builder, download, offline):
        operation.add_argument("--group", action="append", choices=GROUPS)
        if operation is not builder:
            operation.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.action == "pack":
        if not 1 <= args.part_mib < 2048:
            parser.error("--part-mib must be between 1 and 2047")
        pack(args.output, args.group or GROUPS, args.part_mib * 1024**2)
    elif args.action == "fetch":
        cache = args.cache or args.root / "shanhe" / "runtime" / "release-downloads" / args.tag
        fetch(args.repo, args.tag, args.gh, cache, args.root, args.group)
    else:
        manifest = json.loads((args.cache / MANIFEST).read_text("utf-8"))
        for group in selected_groups(manifest, args.group):
            extract(args.root, args.cache, group, manifest["groups"][group])


if __name__ == "__main__":
    main()
