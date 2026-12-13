"""Shared path-identifier validation and descriptor-safe PDB file reading helpers."""

from __future__ import annotations

import errno
import os
from pathlib import Path
import re
import stat
from typing import Optional

from fastapi import HTTPException, status

_SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_single_path_identifier(raw_val: Optional[str], label: str) -> str:
    """Validate an identifier as a single safe non-empty path component."""
    if not raw_val or not isinstance(raw_val, str) or not raw_val.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} must be a non-empty string.",
        )
    clean = raw_val.strip()
    if (
        any(ch in clean for ch in ("/", "\\", ":", "\0"))
        or ".." in clean
        or not _SAFE_ID_PATTERN.fullmatch(clean)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} '{clean}'.",
        )
    return clean


def read_regular_file_bytes_no_follow(
    unresolved_or_verified_path: Path,
    *,
    not_found_detail: str,
    max_bytes: Optional[int] = None,
) -> bytes:
    """
    Open a verified regular file via os.open (using O_NOFOLLOW when supported by OS),
    verify stat.S_ISREG on the open file descriptor, and read exact raw bytes.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = -1
    try:
        try:
            fd = os.open(str(unresolved_or_verified_path), flags)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=not_found_detail,
                ) from exc
            if exc.errno in {getattr(errno, "ELOOP", -1), errno.EISDIR}:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Target path is a symlink or directory and cannot be served.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to read structure file from storage.",
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Structure target is not a regular file.",
            )
        if max_bytes is not None and st.st_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Structure file exceeds permitted maximum size.",
            )

        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read()
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
