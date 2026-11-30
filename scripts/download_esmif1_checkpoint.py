"""Download and verify official Facebook Research ESM-IF1 pretrained checkpoint.

Model: esm_if1_gvp4_t16_142M_UR50.pt
URL: https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt
Target directory: sequence_generation/esmif1/checkpoints/
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

CHECKPOINT_URL = "https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt"
DEST_DIR = Path("sequence_generation/esmif1/checkpoints")
DEST_FILE = DEST_DIR / "esm_if1_gvp4_t16_142M_UR50.pt"
MANIFEST_FILE = DEST_DIR / "checkpoint_manifest.json"


def download_checkpoint() -> None:
    DEST_DIR.mkdir(parents=True, exist_ok=True)
    
    print(f"Downloading ESM-IF1 checkpoint from: {CHECKPOINT_URL}")
    print(f"Target file: {DEST_FILE.resolve()}")
    
    start_time = time.time()
    hasher = hashlib.sha256()
    bytes_downloaded = 0

    req = urllib.request.Request(
        CHECKPOINT_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    )

    with urllib.request.urlopen(req) as response, open(DEST_FILE, "wb") as out_file:
        content_length = response.headers.get("Content-Length")
        total_size = int(content_length) if content_length else None
        print(f"Expected size: {total_size:,} bytes" if total_size else "Size unknown")
        
        chunk_size = 1024 * 1024  # 1MB
        last_print = time.time()
        
        while True:
            chunk = response.read(chunk_size)
            if not chunk:
                break
            out_file.write(chunk)
            hasher.update(chunk)
            bytes_downloaded += len(chunk)
            
            if time.time() - last_print > 3:
                last_print = time.time()
                pct = (bytes_downloaded / total_size * 100) if total_size else 0
                mb = bytes_downloaded / (1024 * 1024)
                print(f"Downloaded: {mb:.1f} MB ({pct:.1f}%)")

    elapsed = time.time() - start_time
    sha256_hex = hasher.hexdigest()
    
    print(f"\nDownload completed in {elapsed:.2f}s ({bytes_downloaded / (1024*1024) / elapsed:.2f} MB/s)")
    print(f"Total bytes: {bytes_downloaded:,}")
    print(f"SHA-256: {sha256_hex}")
    
    manifest = {
        "model_id": "esm_if1_gvp4_t16_142M_UR50",
        "checkpoint_file": DEST_FILE.name,
        "source_url": CHECKPOINT_URL,
        "file_size_bytes": bytes_downloaded,
        "sha256": sha256_hex,
        "download_duration_seconds": round(elapsed, 2),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Manifest written to: {MANIFEST_FILE}")


if __name__ == "__main__":
    download_checkpoint()
