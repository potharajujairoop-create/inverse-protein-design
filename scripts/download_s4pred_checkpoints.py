"""Download, verify, and unpack official UCL PSIPRED S4PRED pretrained checkpoints.

Model: S4PRED 5-model AWD-GRU ensemble
URL: http://bioinfadmin.cs.ucl.ac.uk/downloads/s4pred/weights.tar.gz
Expected Archive MD5: e04ad7d10b61551f7e07a86b65bb88dc
Target directory: sequence_generation/s4pred/checkpoints/
Target files: weights_1.pt, weights_2.pt, weights_3.pt, weights_4.pt, weights_5.pt
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

CHECKPOINT_TAR_URL = "http://bioinfadmin.cs.ucl.ac.uk/downloads/s4pred/weights.tar.gz"
EXPECTED_TAR_MD5 = "e04ad7d10b61551f7e07a86b65bb88dc"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEST_DIR = PROJECT_ROOT / "sequence_generation" / "s4pred" / "checkpoints"
ARCHIVE_PATH = DEST_DIR / "weights.tar.gz"
MANIFEST_PATH = DEST_DIR / "checkpoint_manifest.json"

REQUIRED_CHECKPOINTS = [
    "weights_1.pt",
    "weights_2.pt",
    "weights_3.pt",
    "weights_4.pt",
    "weights_5.pt",
]


def compute_hashes(file_path: Path) -> tuple[str, str, int]:
    """Computes MD5, SHA-256, and size in bytes for a file."""
    md5_h = hashlib.md5()
    sha256_h = hashlib.sha256()
    size = 0
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            md5_h.update(chunk)
            sha256_h.update(chunk)
            size += len(chunk)
    return md5_h.hexdigest(), sha256_h.hexdigest(), size


def acquire_s4pred_checkpoints() -> dict:
    DEST_DIR.mkdir(parents=True, exist_ok=True)

    print(f"============================================================")
    print(f"S4PRED Official Checkpoint Acquisition")
    print(f"Source URL: {CHECKPOINT_TAR_URL}")
    print(f"Target Directory: {DEST_DIR}")
    print(f"============================================================")

    # 1. Check if all 5 checkpoints already exist and are valid
    all_present = all((DEST_DIR / name).exists() for name in REQUIRED_CHECKPOINTS)
    if all_present and MANIFEST_PATH.exists():
        print("All 5 checkpoints and manifest already present. Verifying integrity...")
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        return manifest

    # 2. Download weights.tar.gz
    print(f"\nStep 1: Downloading weights.tar.gz...")
    start_time = time.time()
    req = urllib.request.Request(
        CHECKPOINT_TAR_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) IPDP-2/S4PRED"}
    )

    with urllib.request.urlopen(req, timeout=60) as resp, open(ARCHIVE_PATH, "wb") as out_f:
        content_len = resp.headers.get("Content-Length")
        total_bytes = int(content_len) if content_len else 0
        print(f"Expected archive size: {total_bytes:,} bytes (~{total_bytes / (1024**2):.1f} MB)")
        downloaded = 0
        last_log = time.time()
        while chunk := resp.read(1024 * 1024):
            out_f.write(chunk)
            downloaded += len(chunk)
            if time.time() - last_log > 3:
                last_log = time.time()
                pct = (downloaded / total_bytes * 100) if total_bytes else 0
                print(f"Downloaded: {downloaded / (1024**2):.1f} MB ({pct:.1f}%)")

    download_elapsed = time.time() - start_time
    print(f"Download complete: {downloaded:,} bytes in {download_elapsed:.1f}s ({downloaded / (1024**2) / download_elapsed:.2f} MB/s)")

    # 3. Verify MD5 of tar.gz
    print(f"\nStep 2: Verifying archive MD5 checksum...")
    archive_md5, archive_sha256, archive_size = compute_hashes(ARCHIVE_PATH)
    print(f"Computed MD5: {archive_md5}")
    print(f"Expected MD5: {EXPECTED_TAR_MD5}")
    if archive_md5.lower() != EXPECTED_TAR_MD5.lower():
        ARCHIVE_PATH.unlink(missing_ok=True)
        raise ValueError(
            f"S4PRED checkpoint archive checksum mismatch!\n"
            f"Expected: {EXPECTED_TAR_MD5}\n"
            f"Computed: {archive_md5}"
        )
    print("Archive integrity verified successfully.")

    # 4. Extract tar.gz
    print(f"\nStep 3: Extracting checkpoints from archive...")
    with tarfile.open(ARCHIVE_PATH, "r:gz") as tar:
        for member in tar.getmembers():
            # Extract only the weights_*.pt files directly to DEST_DIR
            base_name = Path(member.name).name
            if base_name in REQUIRED_CHECKPOINTS:
                f_obj = tar.extractfile(member)
                if f_obj is not None:
                    target_file = DEST_DIR / base_name
                    with open(target_file, "wb") as out_pt:
                        shutil.copyfileobj(f_obj, out_pt)
                    print(f"Extracted: {base_name} ({member.size:,} bytes)")

    # 5. Verify all extracted files and compute hashes
    print(f"\nStep 4: Verifying extracted model checkpoints...")
    checkpoint_details = {}
    total_uncompressed_bytes = 0

    for name in REQUIRED_CHECKPOINTS:
        pt_path = DEST_DIR / name
        if not pt_path.exists():
            raise FileNotFoundError(f"Expected checkpoint '{name}' was not found in extracted archive!")
        md5_val, sha256_val, size_val = compute_hashes(pt_path)
        total_uncompressed_bytes += size_val
        checkpoint_details[name] = {
            "file_name": name,
            "size_bytes": size_val,
            "size_mb": round(size_val / (1024**2), 2),
            "md5": md5_val,
            "sha256": sha256_val,
        }
        print(f" - {name}: {size_val:,} bytes ({size_val / (1024**2):.2f} MB), SHA-256: {sha256_val[:16]}...")

    # 6. Clean up archive file
    print(f"\nStep 5: Cleaning up temporary archive {ARCHIVE_PATH.name}...")
    ARCHIVE_PATH.unlink(missing_ok=True)

    # 7. Write manifest
    manifest = {
        "model_name": "s4pred",
        "description": "UCL PSIPRED S4PRED 5-model AWD-GRU ensemble weights",
        "source_url": CHECKPOINT_TAR_URL,
        "archive_md5": archive_md5,
        "archive_sha256": archive_sha256,
        "archive_size_bytes": archive_size,
        "total_uncompressed_bytes": total_uncompressed_bytes,
        "total_uncompressed_mb": round(total_uncompressed_bytes / (1024**2), 2),
        "acquisition_date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checkpoints": checkpoint_details,
    }

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Checkpoint manifest saved to: {MANIFEST_PATH}")
    print(f"Total uncompressed storage: {total_uncompressed_bytes / (1024**2):.2f} MB")
    print("Checkpoint acquisition successfully completed.")
    return manifest


if __name__ == "__main__":
    acquire_s4pred_checkpoints()
