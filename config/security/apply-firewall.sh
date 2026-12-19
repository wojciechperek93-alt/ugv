#!/bin/sh
# Zastosowanie firewalla UGV z dry-run. Użycie: ./apply-firewall.sh [--check]
set -eu
DIR=$(dirname "$0")
nft -c -f "$DIR/firewall.nft"
if [ "${1:-}" = "--check" ]; then echo "firewall.nft: składnia OK (dry-run)"; exit 0; fi
[ "$(id -u)" = "0" ] || { echo "wymagany root"; exit 1; }
nft -f "$DIR/firewall.nft"
echo "firewall UGV zastosowany (policy drop)"
