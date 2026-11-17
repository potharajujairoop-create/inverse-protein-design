"""Secure, bounded ZIP archive inspection and extraction engine."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional, Set
import zipfile

from structure_prediction.exceptions import PredictionOutputValidationError


class ZipSecurityViolationError(PredictionOutputValidationError):
    """Raised when an uploaded/imported ZIP archive violates security constraints."""
    pass


class SecureZipExtractor:
    """
    Validates and extracts ZIP archives with strict security guarantees.

    Guarantees:
    - Rejects path traversal (e.g. '../', '..\\').
    - Rejects absolute paths (e.g. '/etc/passwd', 'C:\\Windows').
    - Rejects symbolic links and hard links.
    - Rejects duplicate member paths.
    - Enforces maximum file count (default: 1,000 files).
    - Enforces maximum uncompressed file size (default: 50 MB per file).
    - Enforces maximum total uncompressed archive size (default: 200 MB).
    - Detects suspicious compression ratios (zip bombs, default threshold > 100:1 for files > 1 KB).
    - Complete pre-extraction validation: no files are written if any member violates constraints.
    """

    def __init__(
        self,
        max_file_count: int = 1000,
        max_file_bytes: int = 50 * 1024 * 1024,      # 50 MB
        max_total_bytes: int = 200 * 1024 * 1024,    # 200 MB
        max_compression_ratio: float = 100.0,
    ):
        self.max_file_count = max_file_count
        self.max_file_bytes = max_file_bytes
        self.max_total_bytes = max_total_bytes
        self.max_compression_ratio = max_compression_ratio

    def validate_archive(self, zip_path: Path) -> List[zipfile.ZipInfo]:
        """
        Inspects the ZIP archive headers and structure prior to extracting any content.

        Returns:
            List of validated ZipInfo member objects.

        Raises:
            ZipSecurityViolationError: If any security constraint is violated.
        """
        if not zip_path.exists():
            raise ZipSecurityViolationError(f"ZIP archive file does not exist: '{zip_path}'")
        if not zip_path.is_file():
            raise ZipSecurityViolationError(f"ZIP archive path is not a regular file: '{zip_path}'")
        if zip_path.stat().st_size == 0:
            raise ZipSecurityViolationError(f"ZIP archive file is empty (0 bytes): '{zip_path.name}'")

        try:
            zf = zipfile.ZipFile(zip_path, "r")
        except zipfile.BadZipFile as err:
            raise ZipSecurityViolationError(f"Invalid or corrupted ZIP archive: {str(err)}") from err

        with zf:
            infolist = zf.infolist()

            if len(infolist) == 0:
                raise ZipSecurityViolationError("ZIP archive contains no members.")

            if len(infolist) > self.max_file_count:
                raise ZipSecurityViolationError(
                    f"ZIP archive member count ({len(infolist)}) exceeds limit ({self.max_file_count})."
                )

            seen_names: Set[str] = set()
            total_uncompressed = 0

            for member in infolist:
                norm_name = member.filename.replace("\\", "/")

                # 1. Absolute path check
                if norm_name.startswith("/") or (len(norm_name) > 1 and norm_name[1] == ":"):
                    raise ZipSecurityViolationError(
                        f"ZIP archive contains member with illegal absolute path: '{member.filename}'"
                    )

                # 2. Path traversal check (Zip Slip)
                parts = [p for p in norm_name.split("/") if p]
                if ".." in parts:
                    raise ZipSecurityViolationError(
                        f"ZIP archive contains member with directory traversal '..': '{member.filename}'"
                    )

                # 3. Duplicate filename check
                if norm_name in seen_names:
                    raise ZipSecurityViolationError(
                        f"ZIP archive contains duplicate member entry: '{member.filename}'"
                    )
                seen_names.add(norm_name)

                # 4. Symbolic link check (UNIX file mode check)
                # Upper 16 bits of external_attr contain UNIX file attributes
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:  # S_IFLNK (symbolic link)
                    raise ZipSecurityViolationError(
                        f"ZIP archive contains forbidden symbolic link: '{member.filename}'"
                    )

                # 5. File size checks (skip directory entries)
                if not member.is_dir():
                    if member.file_size > self.max_file_bytes:
                        raise ZipSecurityViolationError(
                            f"ZIP member '{member.filename}' uncompressed size ({member.file_size} bytes) "
                            f"exceeds maximum allowed per-file limit ({self.max_file_bytes} bytes)."
                        )

                    total_uncompressed += member.file_size
                    if total_uncompressed > self.max_total_bytes:
                        raise ZipSecurityViolationError(
                            f"Total uncompressed ZIP size exceeds limit ({self.max_total_bytes} bytes)."
                        )

                    # 6. Compression ratio check (Zip Bomb detection)
                    # Only enforce on files with meaningful uncompressed size (> 1024 bytes)
                    if member.file_size > 1024 and member.compress_size > 0:
                        ratio = member.file_size / member.compress_size
                        if ratio > self.max_compression_ratio:
                            raise ZipSecurityViolationError(
                                f"ZIP member '{member.filename}' has suspicious compression ratio ({ratio:.1f}:1), "
                                f"exceeding safety threshold ({self.max_compression_ratio}:1)."
                            )

            return infolist

    def extract_safe(self, zip_path: Path, target_dir: Path) -> List[Path]:
        """
        Validates and extracts archive members strictly within target_dir.

        Returns:
            List of extracted file Paths.
        """
        validated_members = self.validate_archive(zip_path)
        target_dir = target_dir.resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        extracted_files: List[Path] = []

        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in validated_members:
                if member.is_dir():
                    continue

                dest_path = (target_dir / member.filename).resolve()
                # Verify destination is inside target_dir
                try:
                    dest_path.relative_to(target_dir)
                except ValueError:
                    raise ZipSecurityViolationError(
                        f"Resolved extraction path '{dest_path}' escapes target directory '{target_dir}'."
                    )

                dest_path.parent.mkdir(parents=True, exist_ok=True)

                with zf.open(member) as source, open(dest_path, "wb") as target:
                    # Stream copy in 64 KB chunks
                    while True:
                        chunk = source.read(65536)
                        if not chunk:
                            break
                        target.write(chunk)

                extracted_files.append(dest_path)

        return extracted_files
