#!/bin/bash
# After a molab session reset, with nobody at the studio: code, Google Drive login, GPU environment, then carry on
# with the build remembered on Drive (namma.resume), as the studio does when someone opens it.
#
# From molab's Scratchpad (its terminal can lose keyboard input after a reconnect), one line:
#   __import__('os').system('git clone -q -b round2 /marimo/namma-space.bundle /opt/namma-space; nohup bash /opt/namma-space/scripts/molab_recover.sh > /opt/recover.log 2>&1 &')
#
# The bundle and the kept login (/marimo/namma-drive-login.json) are files molab restores after a reset because they
# were made through its Files panel. The Cloudflare token comes from Drive if it was remembered there.
set -u
REPO=/opt/namma-space
[ -d "$REPO/.git" ] || git clone -q -b round2 /marimo/namma-space.bundle "$REPO"
cd "$REPO" || exit 1
echo "$(date +%T) code: $(git log --oneline -1)"

python -c 'from namma import session; print("drive login:", session.keep_login()); session.start_setup()'
sleep 30
while pgrep -f 'bash molab_setu[p]' > /dev/null; do sleep 30; done
python -c 'from namma import session; s = session.setup_state(); print("setup:", s["state"])'

# One line a minute about memory and the GPU, in a file molab keeps (made in its Files panel), for diagnosing resets.
if ! pgrep -f 'namma-vitals[.]log' > /dev/null; then
  nohup bash -c 'while true; do echo "$(date +%F_%T) rss_mb=$(ps -eo rss= | awk "{s+=\$1} END {print int(s/1024)}") gpu=$(nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader | tr -d " ") # namma-vitals.log" >> /marimo/namma-vitals.log; sleep 60; done' > /dev/null 2>&1 &
fi

if pgrep -f 'namma[.]driver' > /dev/null; then
  echo "$(date +%T) a build is already running"; exit 0
fi
export CLOUDFLARE_API_TOKEN="$(python -c 'from namma import publish; print(publish.saved_token("NammaSpaceBackups") or "")')"
export NAMMA_MAX_VIDEO_GB="${NAMMA_MAX_VIDEO_GB:-6}" PYTHONPATH="$REPO"
echo "$(date +%T) resuming the build remembered on Drive"
exec python -m namma.driver --resume --automatic --jobs-root /opt/namma-jobs --remote-root NammaSpaceBackups \
  --venv-python "$REPO/.venv/bin/python"
