#!/bin/sh
# Tour Agent — local smoke test.
#
# Hits /healthz on every HTTP service on its published host port. Designed to
# run on the developer's host (not inside a container), so it uses 127.0.0.1.
# Exits non-zero on any failure so it can gate CI / Makefile chains.

set -u

# service-name : host-url
TARGETS="
agent-api|http://127.0.0.1:8000/healthz
travel-catalog|http://127.0.0.1:8001/healthz
fake-irix|http://127.0.0.1:9090/healthz
chat-widget|http://127.0.0.1:5173/
"

fail=0
total=0

probe() {
  url=$1
  # curl is the lowest-common-denominator probe; -fsS makes it quiet on
  # success and loud on failure, -m bounds the wait so a hung process does
  # not stall the whole run.
  curl -fsS -m 5 -o /dev/null "$url"
}

printf '%-18s %-40s %s\n' "SERVICE" "URL" "STATUS"
printf '%-18s %-40s %s\n' "-------" "---" "------"

# POSIX sh iteration over a here-doc; avoids the bash-only `<<<` and arrays.
echo "$TARGETS" | while IFS='|' read -r name url; do
  [ -z "$name" ] && continue
  total=$((total + 1))
  if probe "$url"; then
    printf '%-18s %-40s %s\n' "$name" "$url" "OK"
  else
    printf '%-18s %-40s %s\n' "$name" "$url" "FAIL"
    fail=$((fail + 1))
  fi
  # Propagate counters to a sidecar file because the `while` runs in a
  # subshell on POSIX sh and would otherwise lose them.
  echo "$fail" > /tmp/.tour-agent-smoke.fail
done

fail=$(cat /tmp/.tour-agent-smoke.fail 2>/dev/null || echo 0)
rm -f /tmp/.tour-agent-smoke.fail

if [ "$fail" -gt 0 ]; then
  echo
  echo "Smoke test FAILED: $fail service(s) unhealthy."
  exit 1
fi

echo
echo "Smoke test passed."
exit 0
