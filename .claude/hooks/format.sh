#!/usr/bin/env bash
# format.sh - Runs ruff format on the codebase

ruff format . >/dev/null 2>&1 || true
exit 0