"""Build reproducible packages from the pinned Git snapshots, without running skill code.

An exact, pre-approved hash is required even for a fresh archive. No local
policy is changed. Use --verify-directory to compare previously downloaded ZIPs.
"""
import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import zipfile

from native_policy import load_rules, portable, MAX_PACKAGE

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[3]
REVISIONS = {
    "easyeda-eprj3": "93c2598e19ca433f833a32ad727aaaf3543c37ac",
    "easyeda-cli": "0bbcd31e0903db6b4ca2db35129d8a68fea27bb0",
    "easyeda-api": "0a4d671b3df9bcb5c305d32cca30452854be6697",
    "easyeda-format": "dd668f5ba5148365c89df0b45d5afc5e60ce8404",
}


def official(name):
    repo = BASE / "upstream" / "easyeda" / (name + "-skill")
    revision = REVISIONS[name] + (":skill_zh-cn" if name == "easyeda-format" else "")
    cmd = ["git", "--no-replace-objects", "-C", str(repo)]
    raw = subprocess.check_output([*cmd, "archive", "--format=tar", revision])
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for item in tar:
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError("Unexpected git member")
            filename = portable(name + "-skill/" + item.name)
            result[filename] = tar.extractfile(item).read()
    return result


def build(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for filename, data in sorted(entries.items()):
            entry = zipfile.ZipInfo(filename)
            entry.create_system = 0
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return buf.getvalue()


def verify(raw, entries):
    if len(raw) > MAX_PACKAGE:
        raise ValueError("Package exceeds the Studio limit")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if len(archive.filelist) != len(entries) or set(archive.namelist()) != set(entries):
            raise ValueError("Unexpected package file list")
        for entry in archive.filelist:
            reference = entries[entry.filename]
            if (entry.file_size != len(reference) or entry.external_attr >> 28 not in (0, 8)
                    or archive.read(entry) != reference):
                raise ValueError(f"Unexpected package content in {entry.filename}")
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-directory", type=Path, help="Check existing archives without writing anything")
    parser.add_argument("--out", type=Path, default=BASE / ".runtime" / "easyeda-packages")
    args = parser.parse_args()
    policy = load_rules(HERE / "easyeda-policy.json")
    if not args.verify_directory:
        args.out.mkdir(parents=True, exist_ok=True)
    for name in REVISIONS:
        files = official(name)
        filename = name + "-skill.zip"
        if args.verify_directory:
            data = (args.verify_directory / filename).read_bytes()
        else:
            data = build(files)
        digest = verify(data, files)
        print(name, len(files), digest)
        if policy.get(digest,{}).get("name") != name:
            raise ValueError(f"{name}: content matches but the exact archive is not in the default policy")
        if not args.verify_directory:
            path = args.out / filename
            if path.exists() and path.read_bytes() != data:
                raise FileExistsError(f"Refusing to replace a different archive at {path}")
            if not path.exists():
                path.write_bytes(data)


if __name__ == "__main__":
    main()
