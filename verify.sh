#!/bin/bash
# Check an installed CPS testbed and print a PASS/FAIL list:   ./verify.sh   (--quick: no test run)
here=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] && exec bash "$here/install/cps-verify" "$@"
exec sudo bash "$here/install/cps-verify" "$@"
