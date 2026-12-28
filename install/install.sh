#!/bin/bash
# Install the CPS testbed directly on Ubuntu 24.04 (no containers).
#
#   ./install.sh                 single server or cluster head (default)
#   ./install.sh --role node     compute node of a cluster
#
# Options:
#   --role head|node   what this machine is                                  [head]
#   --jobs N           parallel compile jobs                [all cores; 2 GB of memory each]
#   --no-services      build and install only; do not set up systemd services
#   --no-verify        skip the check at the end (later: sudo cps-verify)
#   --verbose          show the full output of every step
#   --force            go on although a check at the start fails
#
# Software goes to /opt/cps, data to /srv/cps, settings to /etc/cps/cps.env, the log to
# /var/log/cps-install.log. The services run as the system user "cps". Re-running the script
# updates the testbed code and skips the libraries that are already built; after an
# interruption it goes on with the step that was not finished. GridPACK, HELICS and NS-3 are
# compiled from source the first time, which can take an hour on a small machine.
set -euo pipefail
ROLE=head
SERVICES=1
VERIFY=1
VERBOSE=0
FORCE=0
PORT_WARN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --role) ROLE=${2:-}; shift 2 || true ;;
    --jobs) JOBS=${2:-}; shift 2 || true; [[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { echo "--jobs needs a number"; exit 2; }; export JOBS ;;
    --no-services) SERVICES=0; shift ;;
    --no-verify) VERIFY=0; shift ;;
    --verbose) VERBOSE=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,/^set -e/p' "$0" | grep '^#'; exit 0 ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
done
[ "$ROLE" = head ] || [ "$ROLE" = node ] || { echo "--role must be head or node"; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

REPO=$(cd "$(dirname "$0")/.." && pwd)
STEPS=$REPO/install/steps
LOG=/var/log/cps-install.log
export CPS_PREFIX=/opt/cps CPS_SHARED=${CPS_SHARED:-/srv/cps}
say() { echo "$*" | tee -a "$LOG"; }
exec 9>/run/lock/cps-install.lock
flock -n 9 || { echo "Another installation is running (log: $LOG)."; exit 1; }
echo "=== $(date '+%F %T') installing from $REPO" >> "$LOG"

# ---------------------------------------------------------------- checks before anything is changed
say "CPS testbed installer"
problems=0
problem() { say "  PROBLEM: $*"; problems=$((problems + 1)); }
. /etc/os-release
if [ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = 24.04 ]; then say "  Ubuntu 24.04: ok"; else problem "this is ${PRETTY_NAME:-unknown}; the testbed is made for Ubuntu 24.04"; fi
[ "$(uname -m)" = x86_64 ] || problem "processor type $(uname -m); only x86_64 is tested"
fresh=1; [ -x /opt/cps/gridpack/bin/dsf_server ] && [ -e /opt/cps/ns-3/helicstest ] && fresh=0
mem=$(awk '/^MemTotal/ {print int($2 / 1048576 + 0.5)}' /proc/meminfo)
[ "$mem" -ge 4 ] || problem "$mem GB of memory; at least 4 GB are needed, 8 GB are better"
mkdir -p /opt
disk=$(df -BG --output=avail /opt | tail -n 1 | tr -dc 0-9)
need=2; [ $fresh = 1 ] && need=12
[ "$disk" -ge $need ] || problem "$disk GB free on the disk of /opt; $need GB are needed"
if [ $fresh = 1 ] && [ -z "${http_proxy:-}${https_proxy:-}" ]; then
  for host in github.com gitlab.com pypi.org registry.npmjs.org; do
    timeout 15 bash -c ": < /dev/tcp/$host/443" 2>/dev/null || problem "cannot reach $host; the installation downloads software from there"
  done
fi
if pgrep -u cps -f run_experiment.py >/dev/null 2>&1; then problem "an experiment is running and would be stopped; wait until it has finished"; fi
if [ $problems -gt 0 ]; then
  if [ $FORCE = 1 ]; then say "  going on because of --force"; else say "Nothing was changed. (--force goes on anyway.)"; exit 1; fi
fi
if [ ! -d /run/systemd/system ] && [ $SERVICES = 1 ]; then
  say "  NOTE: systemd is not running here (container or WSL without systemd): the services are not set up"; SERVICES=0
fi
if [ -z "${JOBS:-}" ]; then     # compiling GridPACK needs up to 2 GB per job
  JOBS=$(( mem / 2 )); [ $JOBS -ge 1 ] || JOBS=1; [ $JOBS -le "$(nproc)" ] || JOBS=$(nproc)
fi
export JOBS
say "  $(nproc) cores, $mem GB memory, $disk GB free disk; $JOBS compile jobs"
if [ $fresh = 1 ]; then
  say "  The first installation takes from 15 minutes to over an hour, depending on the machine."
  if [ -n "${SSH_CONNECTION:-}${SUDO_USER:-}" ] && [ -z "${TMUX:-}${STY:-}" ]; then
    say "  If the connection breaks, run the same command again: it goes on where it stopped."; fi
fi

# ---------------------------------------------------------------- the steps
n=0
step() {        # step TITLE COMMAND...: output goes to the log; on the screen only what matters
  local title=$1 t0=$SECONDS code=0 pid shown=0; shift; n=$((n + 1))
  say "[$n/8] $title"
  if [ $VERBOSE = 1 ]; then "$@" 2>&1 | tee -a "$LOG" || code=$?
  else
    local from; from=$(wc -l < "$LOG")
    setsid "$@" >> "$LOG" 2>&1 < /dev/null 9>&- & pid=$!       # a process group of its own, so that all of it can be stopped
    while kill -0 $pid 2>/dev/null; do
      sleep 1; local s=$((SECONDS - t0))
      if [ $((s / 60)) -gt $shown ]; then shown=$((s / 60)); echo "      still working ($shown min; details: tail -f $LOG)"; fi
    done
    wait $pid || code=$?
    if [ $code != 0 ]; then echo "      ---- last lines of $LOG"; tail -n +$((from + 1)) "$LOG" | tail -n 25 | sed 's/^/      /'; fi
  fi
  if [ $code != 0 ]; then
    say "FAILED: $title"
    say "  Run the same command again: it goes on with this step. The whole output is in $LOG."
    exit 1
  fi
  s=$((SECONDS - t0)); say "      done ($((s / 60)) min $((s % 60)) s)"
}
trap 'for p in $(jobs -p); do kill -- -$p 2>/dev/null || true; done' EXIT
trap 'echo; say "Stopped. Run the same command again to go on."; exit 130' INT TERM
cd /
step "Ubuntu packages" "$STEPS/00-packages.sh"
step "Global Arrays" "$STEPS/10-ga.sh"
step "GridPACK (power grid simulator; the longest step)" "$STEPS/20-gridpack.sh" "$REPO/gridpack/patches"
step "HELICS (co-simulation)" "$STEPS/30-helics.sh"
step "NS-3 (network simulator)" "$STEPS/40-ns3.sh"
step "Python environment" "$STEPS/50-python.sh" "$REPO/requirements.txt"
step "Node-RED and dashboard" "$STEPS/60-nodered.sh" "$REPO/node-red/package.json"
step "Testbed programs, flows and logos" "$STEPS/70-testbed.sh" "$REPO"
say "Services and settings"

# service user and permissions
id cps >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/cps --shell /bin/bash cps
mkdir -p /etc/cps
if [ ! -f /etc/cps/cps.env ]; then
  sed "s/^CPS_ROLE=.*/CPS_ROLE=$ROLE/" "$REPO/install/cps.env.example" > /etc/cps/cps.env
  echo "[cps-install] wrote /etc/cps/cps.env"
fi
chown root:cps /etc/cps/cps.env && chmod 640 /etc/cps/cps.env
chown -R cps:cps /opt/cps/node-red
chmod 755 "$CPS_SHARED" "$CPS_SHARED"/runs "$CPS_SHARED"/grids "$CPS_SHARED"/legacy 2>/dev/null || true
chown -R cps:cps "$CPS_SHARED" 2>/dev/null || echo "[cps-install] note: could not chown $CPS_SHARED (NFS?); make it writable for user cps"

# command-line runner: cps-run --case 118 --duration 10 ...
cat > /usr/local/bin/cps-run <<'EOF'
#!/bin/bash
# Run one experiment from the command line with the settings of /etc/cps/cps.env (the logins
# are left out: a bcrypt hash would not survive the shell, and runs do not need them).
set -a; . <(grep -vE '^(CPS_WEB_PASSWORD|NODERED_ADMIN_HASH)=' /etc/cps/cps.env); set +a
exec /opt/cps/venv/bin/python /opt/cps/testbed/federates/run_experiment.py "$@"
EOF
chmod 755 /usr/local/bin/cps-run
# login of the dashboard, the editor and the API: sudo cps-passwd
install -m 755 "$REPO/install/cps-passwd" /usr/local/bin/cps-passwd
# health check: sudo cps-verify
install -m 755 "$REPO/install/cps-verify" /usr/local/bin/cps-verify

if [ "$SERVICES" = 1 ]; then
  systemctl enable --now ssh >/dev/null 2>&1 || systemctl enable --now sshd >/dev/null 2>&1 || true
  if [ "$ROLE" = head ]; then
    # another program on the dashboard or API port (e.g. an older testbed container) would keep
    # the services from starting, and the browser would reach that program instead
    for port in 1880 8080; do
      owner=$(ss -ltnpH "sport = :$port" 2>/dev/null | grep -o 'users:(("[^"]*"' | head -1 | cut -d'"' -f2 || true)
      case "$owner" in
        ""|node-red|node|uvicorn|python*) ;;
        *) PORT_WARN="$PORT_WARN  WARNING: port $port is used by '$owner' (docker-proxy = a container: sudo docker ps);
           stop it, then: sudo systemctl restart cps-api cps-nodered
" ;;
      esac
    done
    cp "$REPO"/install/systemd/cps-api.service "$REPO"/install/systemd/cps-nodered.service /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable cps-api cps-nodered >> "$LOG" 2>&1
    systemctl restart cps-api cps-nodered
  else
    cp "$REPO"/install/systemd/cps-node.service /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable cps-node >> "$LOG" 2>&1
    systemctl restart --no-block cps-node
  fi
fi

[ -z "$PORT_WARN" ] || printf "%s" "$PORT_WARN" | tee -a "$LOG"
result=0
if [ "$VERIFY" = 1 ]; then echo; "$REPO/install/cps-verify" 2>&1 | tee -a "$LOG" || result=1; fi

echo
if [ "$ROLE" = head ]; then
  ip=$(hostname -I 2>/dev/null | awk '{print $1}'); ip=${ip:-<server address>}
  me=${SUDO_USER:-<user>}; [ "$me" != root ] || me="<user>"
  listen=$(grep -E '^CPS_LISTEN=' /etc/cps/cps.env | cut -d= -f2- || true); listen=${listen:-127.0.0.1}
  echo "============================ next steps ============================"
  if grep -qE '^CPS_WEB_PASSWORD=.' /etc/cps/cps.env; then echo "1. The password is set (change it: sudo cps-passwd; user admin)."
  else echo "1. Set the password (user admin):"; echo "       sudo cps-passwd"; fi
  case "$listen" in
    127.*|localhost)
      echo "2. The dashboard answers on this machine only. On YOUR computer open a tunnel"
      echo "   and leave it open (the address may differ, for example on cloud servers):"
      echo "       ssh -L 1880:localhost:1880 -L 8080:localhost:8080 $me@$ip"
      echo "   MobaXterm: Tunneling > New SSH tunnel > Local port forwarding (see README.md)."
      echo "3. Open in the browser of your computer:"
      echo "       http://localhost:1880/dashboard/guide" ;;
    *) echo "2. Open  http://$ip:1880/dashboard/guide"
       grep -qE '^CPS_WEB_PASSWORD=.' /etc/cps/cps.env || echo "   WARNING: the network can reach the testbed and no password is set." ;;
  esac
  echo
  echo "Check: sudo cps-verify    Settings: /etc/cps/cps.env    Log: $LOG"
else
  echo "Mount the cluster's shared directory at $CPS_SHARED, then add this host on the"
  echo "Cluster page of the head's dashboard (or to CPS_NODES in its /etc/cps/cps.env)."
fi
if [ $result != 0 ]; then echo; echo "Installed, but a check FAILED: see the list above."; fi
exit $result
