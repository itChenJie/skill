#!/usr/bin/env python3
"""Shared errors for local review-batch state and scope validation."""

from __future__ import annotations


class ReviewBatchError(RuntimeError):
    """A local batch state, export, upload, or scope validation failed."""
