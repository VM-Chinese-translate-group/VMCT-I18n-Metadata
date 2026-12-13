"""Validate patch metadata and stage the same verified bytes for GitHub and ESA."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from time import sleep
from http.client import IncompleteRead

DIGEST = re.compile(r"[0-9a-f]{64}")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}")
ID = re.compile(r"[a-z][a-z0-9_]{1,63}")
GITHUB = "https://github.com/VM-Chinese-translate-group/VMCT-I18n-Patches/releases/download/"
ESA = "https://files.vmct.top/vmct-i18n/"
MAXIMUM = 16 * 1024 * 1024
PATCH_ASSET = re.compile(
    r"patch-[0-9a-f]{64}\.jar|vmct-i18n-[a-z][a-z0-9_]*-[A-Za-z0-9_.+-]+-[0-9a-f]{12}\.(?:jar|zip)"
)

def field(pattern, value):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid metadata value {value!r}")
    return value

def selectors(row):
    sides = ("CLIENT", "SERVER") if row["side"] == "BOTH" else (row["side"],)
    return [(row["target"], row["targetVersion"], row["minecraft"], row["loader"], row["forge"], side)
            for side in sides]


def manifest():
    seen = {}
    assets = {}
    rows = []
    for path in sorted(Path("mods").glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8")):
            if row.get("packageFormat") != 1:
                raise ValueError(f"{path} contains a patch outside the VMCT ZIP format")
            target = field(ID, row["target"])
            if target != path.stem:
                raise ValueError(f"{path} contains data for {target}")
            version = field(TOKEN, row["targetVersion"])
            mc = field(TOKEN, row["minecraft"])
            loader = field(TOKEN, row["loader"])
            forge = field(TOKEN, row["forge"])
            side = row["side"]
            if side not in ("CLIENT", "SERVER", "BOTH"):
                raise ValueError(f"Invalid side for {target}: {side}")
            target_digest = field(DIGEST, row["targetSha256"]) if "targetSha256" in row else None
            for combination in selectors(row):
                hashes = seen.setdefault(combination, set())
                if target_digest in hashes or (hashes and (target_digest is None or None in hashes)):
                    raise ValueError(f"Overlapping patch compatibility: {combination}")
                hashes.add(target_digest)

            patch_id = field(ID, row["id"])
            release = field(TOKEN, row["patchVersion"])
            digest = field(DIGEST, row["sha256"])
            length = row["bytes"]
            if patch_id == target or type(length) is not int or not 0 < length <= MAXIMUM:
                raise ValueError(f"Invalid patch identity or size for {target}")
            tag = field(TOKEN, row["tag"])
            if not re.fullmatch(re.escape(target) + "-[0-9a-f]{40}", tag):
                raise ValueError(f"Invalid source release tag for {target}")
            name = f"vmct-i18n-{target}-{release}-{digest[:12]}.zip"
            asset = (GITHUB + tag + "/" + name, digest, length)
            if name in assets and assets[name][1:] != asset[1:]:
                raise ValueError(f"Patch filename collision: {name}")
            assets[name] = asset
            rows.append(dict(target=target, targetVersion=version, minecraft=mc, loader=loader, forge=forge,
                             side=side, id=patch_id, patchVersion=release, sha256=digest, bytes=length))
            kind = row.get("distribution", "runtime")
            if kind not in ("runtime", "resource", "early"):
                raise ValueError(f"Invalid patch distribution for {target}")
            if kind == "early" and (target != "super_early" or side != "CLIENT" or "targetSha256" not in row):
                raise ValueError("Early patches require an audited client target")
            if (target == "super_early") != (kind == "early"):
                raise ValueError("Unexpected Super Early distribution")
            rows[-1]["distribution"] = kind
            if "targetSha256" in row:
                rows[-1]["targetSha256"] = field(DIGEST, row["targetSha256"])
    return rows, assets

def fetch(url, digest, length):
    # Content-addressed ZIPs can use the nearest cached copy. Always verify the actual bytes.
    request = Request(url, headers={"User-Agent": "VMCT-I18n-CI"})
    for delay in (1, 2, 4, 8, 12, 15, 0):
        try:
            with urlopen(request, timeout=20) as response:
                data = response.read(length + 1)
            break
        except (OSError, IncompleteRead) as exc:
            if not delay or (isinstance(exc, HTTPError) and exc.code < 500 and exc.code not in (408, 429)):
                raise
            print(f"{url}: {exc}; retrying in {delay}s", flush=True)
            sleep(delay)
    if len(data) != length or sha256(data).hexdigest() != digest:
        raise ValueError(f"Patch SHA-256 or size mismatch at {url}")
    return data

def encode_catalog(rows, sequence):
    # Keep the first non-overlapping entries visible to old readers. New readers also
    # verify the additional signed rows. The source order within a selector is stable.
    base, variants, occupied = [], [], set()
    for row in sorted(rows, key=lambda r: (r["target"], r["targetVersion"], r["minecraft"], r["loader"], r["forge"])):
        keys = selectors(row)
        if occupied.intersection(keys):
            variants.append(row)
        else:
            base.append(row)
            occupied.update(keys)
    payload = [f"format=2\nsequence={sequence}\ncount={len(base)}\nvariantCount={len(variants)}\n"]
    for index, row in enumerate(base + variants):
        payload.extend(f"patch.{index}.{key}={value}\n" for key, value in row.items())
    return "".join(payload).encode("ascii")


def stage(folder, sequence):
    rows, assets = manifest()
    if not 0 < sequence or len(rows) > 256:
        raise ValueError("Invalid catalog sequence or size")
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, digest, length) in assets.items():
        (folder / name).write_bytes(fetch(url, digest, length))
    encoded = encode_catalog(rows, sequence)
    if len(encoded) > 190 * 1024:
        raise ValueError("Catalog exceeds the client envelope size limit")
    signer = base64.b64decode(os.environ["VMCT_SIGNING_KEY"], validate=True)
    with tempfile.TemporaryDirectory() as scratch:
        key = Path(scratch) / "signer.der"
        key.touch(mode=0o600)
        key.write_bytes(signer)
        source = Path(scratch) / "catalog.properties"
        source.write_bytes(encoded)
        signed = subprocess.check_output(
            ["openssl", "pkeyutl", "-sign", "-rawin", "-keyform", "DER", "-inkey", key, "-in", source]
        )
    envelope = base64.b64encode(encoded) + b"\n" + base64.b64encode(signed) + b"\n"
    (folder / "catalog.signed").write_bytes(envelope)


def obsolete_assets(assets, current):
    names = {asset["name"] for asset in assets}
    if not current or (current | {"catalog.signed"}) - names:
        raise ValueError("The GitHub release is missing part of the published catalog")
    # Keep every patch referenced by the new catalog, including separate compatibility entries.
    return [asset for asset in assets if asset["name"] not in current and PATCH_ASSET.fullmatch(asset["name"])]


def prune_release_assets():
    repo = os.environ["GITHUB_REPOSITORY"]
    current = set(manifest()[1])
    release_id = int(subprocess.check_output(["gh", "api", f"repos/{repo}/releases/tags/data", "--jq", ".id"]))
    pages = json.loads(subprocess.check_output(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases/{release_id}/assets?per_page=100"]
    ))
    for asset in obsolete_assets([asset for page in pages for asset in page], current):
        subprocess.run(["gh", "api", "--method", "DELETE", f"repos/{repo}/releases/assets/{asset['id']}"], check=True)
        print(f"Deleted obsolete data release asset {asset['name']}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sequence", type=int)
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--verify-esa", action="store_true")
    operation.add_argument("--prune-release-assets", action="store_true")
    args = parser.parse_args()
    if args.verify_esa:
        for name, (_, digest, length) in manifest()[1].items():
            fetch(ESA + name, digest, length)
    elif args.prune_release_assets:
        prune_release_assets()
    else:
        stage(args.folder, args.sequence)
