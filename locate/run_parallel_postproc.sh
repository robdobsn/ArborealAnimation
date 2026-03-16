#!/usr/bin/env bash
# Run all four parallel post-processing phases in sequence.
#
# Usage:
#   ./run_parallel_postproc.sh <project>           # e.g. ./run_parallel_postproc.sh example
#   ./run_parallel_postproc.sh <project> --display  # show interactive viewers
#
# The script must be run from the locate/ directory (or it cd's there
# automatically if invoked from elsewhere in the repo).

set -euo pipefail

# ---------------------------------------------------------------------------
# Resolve locate/ directory (script may be invoked from the repo root)
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ---------------------------------------------------------------------------
# Parse arguments
# ---------------------------------------------------------------------------
PROJECTS_DIR="$SCRIPT_DIR/../projects"

if [ $# -ge 1 ] && [ "${1:0:1}" != "-" ]; then
    PROJECT="$1"
    shift
else
    # Auto-detect: use the sole project if only one exists
    dirs=( "$PROJECTS_DIR"/*/ )
    dirs=( "${dirs[@]%/}" )          # strip trailing slashes
    dirs=( "${dirs[@]##*/}" )        # keep folder name only
    if [ ${#dirs[@]} -eq 1 ] && [ -d "$PROJECTS_DIR/${dirs[0]}" ]; then
        PROJECT="${dirs[0]}"
        echo "Auto-detected project: $PROJECT"
    elif [ ${#dirs[@]} -eq 0 ]; then
        echo "Error: no project folders found under $PROJECTS_DIR" >&2
        exit 1
    else
        echo "Usage: $0 [project] [--display]"
        echo "  project   Project name (folder under projects/)"
        echo "  --display Show interactive viewers (disabled by default)"
        echo ""
        echo "Multiple projects found: ${dirs[*]}"
        exit 1
    fi
fi

DISPLAY_FLAG="--no-display"
EXTRA_ARGS=()
for arg in "$@"; do
    if [ "$arg" = "--display" ]; then
        DISPLAY_FLAG=""
    else
        EXTRA_ARGS+=("$arg")
    fi
done

# ---------------------------------------------------------------------------
# Run each phase
# ---------------------------------------------------------------------------
echo "=========================================="
echo "  Parallel Post-Processing: $PROJECT"
echo "=========================================="

echo ""
echo "--- Phase 1: Brightness timeline & sync detection ---"
uv run python -m methods.parallel.PostProcPh1 "$PROJECT" $DISPLAY_FLAG "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"

echo ""
echo "--- Phase 2: Anchor extraction & binary decoding ---"
uv run python -m methods.parallel.PostProcPh2 "$PROJECT" $DISPLAY_FLAG "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"

echo ""
echo "--- Phase 3: Cross-cycle voting ---"
uv run python -m methods.parallel.PostProcPh3 "$PROJECT" "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"

echo ""
echo "--- Phase 4: Multi-camera triangulation ---"
uv run python -m methods.parallel.PostProcPh4 "$PROJECT" "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"

echo ""
echo "=========================================="
echo "  All phases complete."
echo "=========================================="
