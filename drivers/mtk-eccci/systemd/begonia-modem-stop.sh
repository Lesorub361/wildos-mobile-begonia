#!/bin/sh
for pf in /run/begonia-at-mux.pid /run/begonia-ccci-fsd.pid; do
  if [ -f "$pf" ]; then
    kill "$(cat "$pf")" 2>/dev/null || true
    rm -f "$pf"
  fi
done
rm -f /run/begonia-modem.ready
