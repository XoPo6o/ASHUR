#!/usr/bin/env bash
# Classify provider state without issuing power actions.
classify_server_state() {
  local state="$1"
  local booting="$2"
  case "$state:$booting" in
    running:*) echo "RUNNING" ;;
    offline:false) echo "OFFLINE" ;;
    starting:true) echo "BOOTING" ;;
    starting:false) echo "STUCK_STARTING" ;;
    *:true) echo "BOOTING" ;;
    *) echo "UNKNOWN" ;;
  esac
}
