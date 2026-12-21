#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/sillydev_watchdog_state.sh"
assert_state() {
  local state="$1" booting="$2" expected="$3"
  local actual
  actual="$(classify_server_state "$state" "$booting")"
  if [[ "$actual" != "$expected" ]]; then
    echo "FAIL state=$state booting=$booting expected=$expected actual=$actual" >&2
    exit 1
  fi
}
assert_state running false RUNNING
assert_state running true RUNNING
assert_state offline false OFFLINE
assert_state starting true BOOTING
assert_state starting false STUCK_STARTING
assert_state unknown true BOOTING
assert_state unknown false UNKNOWN
echo "WATCHDOG_STATE_CLASSIFIER_TESTS=7/7 PASS"
