#!/usr/bin/env bash
# Namma Space in one command: phone videos in, a walkable website out, on this Linux machine's NVIDIA GPU.
# No notebook, no Google Drive, no Molab, nothing to answer while it runs.
#
#   bash build_space.sh VIDEO_OR_FOLDER ... [--title "Name"] [--out DIR]
#
#   bash build_space.sh ~/videos/lhc --title "Lecture Hall Complex"     # a folder: its videos in name order
#   bash build_space.sh 01_entrance.mp4 02_hall.mp4 --title "LHC"        # or the videos, in walking order
#
# The first run installs the pinned GPU environment (molab_setup.sh: Python 3.12, PyTorch, gsplat, MoGe, the web
# viewer, GPU self-checks): needs internet, about 20-40 minutes. Later runs reuse it (--setup installs it again).
# Then the build (python -m namma.local): a 10-minute smoke test, then frames, cameras, depth, splats, collision and
# the website, with a status line as it goes. Running the same command again carries on where it stopped.
# The website ends up in <out>/<job>/site and site.zip (default out: spaces/ next to this script). With
# CLOUDFLARE_API_TOKEN set (free Cloudflare account; see README "How it goes online"), it also goes online.
# Other options: --settings JSON (experts), --no-smoke, --keep-low-score (finish a space that scored under 16 dB).
# Everything printed is also kept in build-logs/.
set -Eeuo pipefail
unset PYTHONPATH PYTHONSAFEPATH PYTHONHOME   # a host's own Python settings break the isolated venv

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"
VENV_PY="$REPO_ROOT/.venv/bin/python"
TOOLS="$REPO_ROOT/.namma-tools"

usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "${BASH_SOURCE[0]}"; }

SETUP=auto
ARGS=()
for arg in "$@"; do
    case "$arg" in
        --setup) SETUP=always ;;
        --skip-setup) SETUP=never ;;
        -h|--help) usage; exit 0 ;;
        *) ARGS+=("$arg") ;;
    esac
done
[[ ${#ARGS[@]} -gt 0 ]] || { usage; exit 2; }

mkdir -p "$REPO_ROOT/build-logs"
LOG="$REPO_ROOT/build-logs/build-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
echo "Namma Space build, $(date). This output is also in $LOG"

[[ "$(uname -s)" == Linux ]] || { echo "Run this on Linux with an NVIDIA GPU (WSL2 works too)."; exit 1; }
command -v nvidia-smi >/dev/null || { echo "nvidia-smi not found: this needs an NVIDIA GPU and its driver."; exit 1; }

writable() { mkdir -p "$1" 2>/dev/null && [[ -w "$1" ]]; }
# Without root, the setup keeps its source checkouts and compiled builds here instead of under /opt.
writable /opt/namma-src || export NAMMA_SRC_DIR="${NAMMA_SRC_DIR:-$REPO_ROOT/.namma-src}"
writable /opt/namma-cache || export NAMMA_CACHE_DIR="${NAMMA_CACHE_DIR:-$REPO_ROOT/.namma-cache}"

ensure_uv() {  # the setup installs Python packages with uv
    export PATH="$TOOLS/bin:$TOOLS/py/bin:$PATH"
    command -v uv >/dev/null && return
    echo "Installing uv (the Python package installer) into $TOOLS ..."
    if python3 -m pip --version >/dev/null 2>&1; then
        python3 -m pip install --quiet --target "$TOOLS/py" uv 2>/dev/null \
            || python3 -m pip install --quiet --break-system-packages --target "$TOOLS/py" uv 2>/dev/null || true
    fi
    command -v uv >/dev/null && return
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$TOOLS/bin" UV_NO_MODIFY_PATH=1 sh
    export PATH="$TOOLS/bin/bin:$PATH"
    command -v uv >/dev/null || { echo "Could not install uv: install it (https://docs.astral.sh/uv/) and run again."; exit 1; }
}

setup_ready() {  # the newest setup run passed its GPU checks and left the venv
    [[ -x "$VENV_PY" && -f setup-logs/LATEST ]] || return 1
    "$VENV_PY" - "setup-logs/$(cat setup-logs/LATEST)/report.json" 2>/dev/null <<'PY'
import json, sys
sys.exit(0 if json.load(open(sys.argv[1])).get("overall") == "pass" else 1)
PY
}

if [[ $SETUP == always ]] || { [[ $SETUP == auto ]] && ! setup_ready; }; then
    ensure_uv
    echo "Installing the GPU environment (the first time: about 20-40 minutes) ..."
    if ! bash molab_setup.sh; then
        echo "The GPU environment did not install. Its log: setup-logs/$(cat setup-logs/LATEST 2>/dev/null)/setup.log"
        echo "Send us setup-logs/namma-setup-*.tar.gz and this build's log ($LOG)."
        exit 1
    fi
elif [[ $SETUP == never && ! -x "$VENV_PY" ]]; then
    echo "--skip-setup, but there is no GPU environment yet ($VENV_PY)."; exit 1
else
    echo "GPU environment ready (setup-logs/$(cat setup-logs/LATEST 2>/dev/null)); --setup installs it again."
fi

"$VENV_PY" -X utf8 -m namma.local "${ARGS[@]}"
