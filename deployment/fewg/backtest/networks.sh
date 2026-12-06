#!/usr/bin/env bash
# Usage: networks.sh check|ensure. Never attaches existing services.
set -euo pipefail
case "${1:-}" in check|ensure) ;; *) exit 2;; esac
for net in fewg-backtest-control fewg-strike-backtest-network; do
  subnet=172.29.0.0/24
  [[ $net != fewg-backtest-control ]] || subnet=172.30.254.0/29
  if ! docker network inspect "$net" >/dev/null 2>&1 && [[ $1 == ensure ]]; then
    docker network create --driver bridge --internal --subnet "$subnet" "$net" >/dev/null
  fi
  actual="$(docker network inspect -f '{{.Driver}} {{.Internal}} {{.EnableIPv6}} {{range .IPAM.Config}}{{.Subnet}}{{end}}' "$net")"
  [[ $actual == "bridge true false $subnet" ]] || { echo "Unsafe $net topology: $actual" >&2; exit 1; }
  members="$(docker network inspect -f '{{range .Containers}}{{println .Name}}{{end}}' "$net")"
  while IFS= read -r name; do
    case "$net:$name" in
      *:|*:fewg-openclaw-backtest|fewg-backtest-control:fewg-claw3d|fewg-strike-backtest-network:fewg-strike-engine-backtest|fewg-strike-backtest-network:fewg-strike-market-data-backtest) ;;
      *) echo "Unexpected $name on $net" >&2; exit 1 ;;
    esac
  done <<< "$members"
done
