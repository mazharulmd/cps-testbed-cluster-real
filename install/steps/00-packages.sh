#!/bin/bash
# Ubuntu 24.04 packages: compilers, OpenMPI, PETSc (with MUMPS), ParMETIS, Boost, ZeroMQ,
# Python, Node.js, OpenSSH. Does nothing if all of them are installed.
source "$(dirname "$0")/common.sh"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
# Node.js: Ubuntu's nodejs + npm, unless a Node.js 18 or newer with its own npm is already
# installed (e.g. from NodeSource, whose nodejs package conflicts with Ubuntu's npm)
node_pkgs="nodejs npm"
node_major=$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)
if [ "$node_major" -ge 18 ] && command -v npm >/dev/null; then
  log "using the installed Node.js $(node --version) and npm $(npm --version)"
  node_pkgs=""
fi
pkgs="build-essential gfortran cmake ninja-build pkg-config git wget ca-certificates rsync
  python3 python3-dev python3-venv
  openmpi-bin libopenmpi-dev petsc-dev libparmetis-dev libmetis-dev
  libboost-dev libboost-mpi-dev libboost-serialization-dev libboost-random-dev
  libboost-filesystem-dev libboost-system-dev libzmq3-dev
  openssh-server openssh-client $node_pkgs procps iproute2 less"
missing=""
for p in $pkgs; do
  [ "$(dpkg-query -W -f '${db:Status-Status}' "$p" 2>/dev/null)" = installed ] || missing="$missing $p"
done
[ -n "$missing" ] || { log "all Ubuntu packages already installed"; exit 0; }
log "installing:$missing"
# a new machine often runs its own updates in the background: wait for them
apt="apt-get -o DPkg::Lock::Timeout=900 -o Acquire::Retries=5"
dpkg --configure -a || true            # finish an installation that was interrupted
$apt update
if ! apt-cache show petsc-dev >/dev/null 2>&1; then
  log "enabling Ubuntu's 'universe' packages"
  $apt install -y --no-install-recommends software-properties-common
  add-apt-repository -y universe
  $apt update
fi
$apt install -y --no-install-recommends $missing
