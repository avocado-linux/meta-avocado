#!/usr/bin/env bash
# Host test for the ExecStart lines of avocado-ensure-extensions.service. The unit
# runs after the extension merge: it reloads the manager, re-reads modules-load.d,
# applies sysctl again for the modules that restart loaded, then restarts the
# targets that start every extension's services. Order matters (sysctl after the
# modules, the target restart last) and the two re-runs must be non-fatal, so one
# missing module or one failed sysctl key cannot skip the target restart.

# ok and bad only echo and increment, so `cond && ok || bad` cannot run both.
# shellcheck disable=SC2015
set -u
here=$(cd "$(dirname "$0")" && pwd)
unit=$here/../avocadoctl/avocado-ensure-extensions.service
pass=0
fail=0
total=0
ok() {
  echo "  ok   - $1"
  pass=$((pass + 1))
  total=$((total + 1))
}
bad() {
  echo "  FAIL - $1"
  fail=$((fail + 1))
  total=$((total + 1))
}

mapfile -t lines < <(grep '^ExecStart=' "$unit")

[ "${#lines[@]}" -eq 4 ] \
  && ok "the unit has four ExecStart lines" || bad "ExecStart lines: ${#lines[@]}"

[ "${lines[0]:-}" = 'ExecStart=/usr/bin/systemctl daemon-reload' ] \
  && ok "the daemon-reload comes first" || bad "first line: ${lines[0]:-}"

[ "${lines[1]:-}" = 'ExecStart=-/usr/bin/systemctl restart systemd-modules-load.service' ] \
  && ok "the modules-load restart is second and non-fatal" || bad "second line: ${lines[1]:-}"

[ "${lines[2]:-}" = 'ExecStart=-/usr/bin/systemctl restart systemd-sysctl.service' ] \
  && ok "the sysctl restart follows the modules-load restart and is non-fatal" || bad "third line: ${lines[2]:-}"

[ "${lines[3]:-}" = 'ExecStart=/usr/bin/systemctl restart --no-block sockets.target timers.target paths.target multi-user.target' ] \
  && ok "the target restart comes last and is unchanged" || bad "fourth line: ${lines[3]:-}"

echo
expected=5
echo "checks: $total/$expected run (passed: $pass  failed: $fail)"
[ $fail -eq 0 ] && [ "$total" -eq "$expected" ]
