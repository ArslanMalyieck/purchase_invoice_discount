#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[[ $# -eq 2 ]] || die "Usage: $0 MAJOR /absolute/path/to/test-bench"
major="$1"
case "$major" in 14|15|16) ;; *) die "Expected 14, 15, or 16";; esac
cd "$2"
site="pid-v${major}.localhost"
app="purchase_invoice_discount"
repo="apps/$app"
[[ "${PID_DISPOSABLE_SITE:-}" == "$site" ]] || die "Confirm this is a disposable site by setting PID_DISPOSABLE_SITE=$site"
[[ -f "sites/$site/site_config.json" && -d "$repo/$app" && -x env/bin/python ]] || die "Wrong Bench, missing app checkout, or missing disposable site"
command -v bench >/dev/null || die "bench not on PATH"

logdir="$PWD/pid-test-logs/v$major-$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$logdir"
exec > >(tee "$logdir/run.log") 2>&1
trap 'printf "\nRunner stopped (exit %s). Logs: %s\n" "$?" "$logdir" >&2' ERR

export EXPECTED_MAJOR="$major"
env/bin/python - <<'PY'
import os
import re
import erpnext
import frappe
expected = os.environ["EXPECTED_MAJOR"]
for mod in (frappe, erpnext):
    version = str(mod.__version__)
    print(f"{mod.__name__}: {version}")
    match = re.match(r"^v?(\d+)\.", version)
    if not match or match.group(1) != expected:
        raise SystemExit(f"Wrong {mod.__name__} version: {version}; expected v{expected}")
PY
for repo_path in apps/frappe apps/erpnext "$repo"; do
    printf '\n%s\n' "$repo_path"
    if git -C "$repo_path" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        git -C "$repo_path" rev-parse HEAD
        git -C "$repo_path" status --short
    else
        printf 'not a git checkout (editable deployment)\n'
    fi
done
env/bin/python --version
bench version
bench --site "$site" list-apps | tee "$logdir/installed-apps.log"
grep -Eq "^[[:space:]]*$app([[:space:]]|$)" "$logdir/installed-apps.log" || die "Install $app on the disposable site first"
bench --site "$site" migrate
bench build --app "$app"
bench --site "$site" clear-cache

(
    cd "$repo"
    "$OLDPWD/env/bin/python" -m unittest -v \
        purchase_invoice_discount.tests.test_calculations
) 2>&1 | tee "$logdir/unit.log"
grep -Eq '^Ran [1-9][0-9]* tests' "$logdir/unit.log" || die "Unit tests did not run"
if grep -Eiq 'skipped[[:space:]=:]|FAILED \(' "$logdir/unit.log"; then
    die "Skipped or failed unit tests reported; inspect unit.log"
fi

bench --site "$site" run-tests --app "$app" 2>&1 | tee "$logdir/integration.log"
grep -Eq '^Ran [1-9][0-9]* tests' "$logdir/integration.log" || die "Integration tests did not run"
if grep -Eiq 'skipped[[:space:]=:]|no tests (ran|found)|ran[[:space:]]+0[[:space:]]+tests|FAILED \(' \
    "$logdir/integration.log"; then
    die "Skipped, failed, or empty tests reported; inspect integration.log"
fi
printf '\nCommands finished. Inspect test names/counts and verify mandatory cases actually ran: %s\n' "$logdir"
