#!/usr/bin/env bash
# Install the modules of this repository in fresh databases, run their tests (the JavaScript unit tests included), and
# take the modules off again. Where the shop floor is, a short random run of taps too. Runs:
#   all       everything here, with demo data, beside Subcontracting and Sales: all tests
#   quality   pan_quality alone, without Manufacturing
#   floor     pan_shop_floor alone, without Quality
#   plm       pan_plm alone, without Quality
#   suggest   pan_shop_floor_plm, without Quality
#   cost      pan_shop_floor_cost, without Quality; Production Analysis comes with it
#   analysis  pan_mrp_analysis alone
#   maintenance  pan_mrp_maintenance alone
#   forecast  pan_mrp_forecast, with the modules of the OCA it needs, fetched from GitHub at the commits below
#
# A test that is skipped fails the run: Odoo skips the JavaScript tests in silence when there is no Chrome.
#
# Default: the official Odoo image, Docker only (CI and laptops), plus Chrome and python3-websocket, which that image
#   does not have. They go in an image of our own on top of it, built the first time and used again after.
# ODOO_SRC=/path/to/odoo ODOO_PYTHON=/path/to/python: a local Odoo instead, against the Postgres in
#   DB_HOST/DB_USER/DB_PASSWORD (default localhost, odoo, odoo). Needs google-chrome and the package websocket-client.
# SEEDS=0-200 STEPS=350: a longer random run (tools/random_run.py and random_chain.py) than the short one here.
# RUNS="all plm": only those. ODOO_IMAGE / PG_IMAGE override the images. CI_NAME: what its containers are called.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
series="19.0"
export TOOLS="$here/tools" SEEDS="${SEEDS:-0-5}" STEPS="${STEPS:-200}"
# Chrome for Testing keeps every version, so what CI tests with does not move.
chrome="159.0.8154.112"
chrome_sha256="6b10f4a9d82f26bff4c2ad4884f3ff955245de7cd8c9ec0745eee485fdd2f4eb"
# What docs/FORECAST.md was tried with.
oca_manufacture="6d35f7413467119ddd4a82265326aa21528002ae"
oca_warehouse="7b3fb302b5583c7eeeba38b29bd8a5557af1d844"
# Chrome for Testing has no build for Linux on arm.
export DOCKER_DEFAULT_PLATFORM="${DOCKER_DEFAULT_PLATFORM:-linux/amd64}"

modules=()
for file in "$here"/*/__manifest__.py; do
  module="$(basename "$(dirname "$file")")"
  version="$(python3 -c "import ast,sys;print(ast.literal_eval(open(sys.argv[1]).read())['version'])" "$file")"
  [[ "$version" =~ ^19\.0(\.[0-9]+){3}$ ]] || { echo "$module: version $version is not like 19.0.1.0.0."; exit 1; }
  echo "$module $version"
  # It needs modules that are not here, so it has a run of its own.
  [[ "$module" == pan_mrp_forecast ]] || modules+=("$module")
done
list="$(IFS=,; echo "${modules[*]}")"

work="$(mktemp -d)"
# Read by the user in the container too.
chmod 755 "$work" && mkdir "$work/oca"
net="${CI_NAME:-open-manufacturing-ci}-$$"
made=()
cleanup() {
  if [[ -z "${ODOO_SRC:-}" ]]; then
    docker rm -f -v "$net-odoo" "$net-db" >/dev/null 2>&1 || true
    docker volume rm "$net-data" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
  else
    for db in "${made[@]}"; do
      PGPASSWORD="${DB_PASSWORD:-odoo}" dropdb -h "${DB_HOST:-localhost}" -U "${DB_USER:-odoo}" --if-exists "$db" || true
    done
  fi
  rm -rf "$work"
}
trap cleanup EXIT
fail() { echo "FAILED: $1"; exit 1; }

# oca REPOSITORY COMMIT MODULE...: those modules, in $work/oca.
oca() {
  local from="$work/oca-$1" repository="$1" commit="$2"
  shift 2
  git init -q "$from"
  git -C "$from" fetch -q --depth 1 "https://github.com/OCA/$repository" "$commit"
  git -C "$from" checkout -q FETCH_HEAD -- "$@"
  (cd "$from" && mv "$@" "$work/oca/")
}

# The Odoo image with Chrome, by name: another base, Chrome or recipe is another name.
image_with_chrome() {
  local base="$1" context="$work/image" tag
  mkdir "$context"
  cat >"$context/Dockerfile" <<DOCKERFILE
FROM $base
USER root
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends python3-websocket \
    fonts-liberation libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 \
    libcairo2 libcups2t64 libdbus-1-3 libexpat1 libgbm1 libglib2.0-0t64 libnspr4 libnss3 \
    libpango-1.0-0 libudev1 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
    libxkbcommon0 libxrandr2 >/dev/null && rm -rf /var/lib/apt/lists/*
COPY chrome-linux64 /opt/chrome
RUN ln -s /opt/chrome/chrome /usr/local/bin/google-chrome
USER odoo
DOCKERFILE
  docker image inspect "$base" >/dev/null 2>&1 || docker pull -q "$base" >&2
  tag="$( (docker image inspect -f '{{.Id}}' "$base"; echo "$chrome"; cat "$context/Dockerfile") | cksum | cut -d' ' -f1)"
  tag="open-manufacturing-ci:$series-$tag"
  if ! docker image inspect "$tag" >/dev/null 2>&1; then
    echo "Building $tag: $base with Chrome $chrome" >&2
    curl -fsSL --retry 3 -o "$work/chrome.zip" \
      "https://storage.googleapis.com/chrome-for-testing-public/$chrome/linux64/chrome-linux64.zip"
    python3 - "$work/chrome.zip" "$chrome_sha256" <<'PYTHON'
import hashlib, sys
got = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
sys.exit(None if got == sys.argv[2] else f"Chrome's zip has sha256 {got}, not {sys.argv[2]}.")
PYTHON
    unzip -q "$work/chrome.zip" -d "$context"
    docker build -q -t "$tag" "$context" >&2
  fi
  echo "$tag"
}

if [[ -z "${ODOO_SRC:-}" ]]; then
  image="$(image_with_chrome "${ODOO_IMAGE:-odoo:$series}")"
  docker network create "$net" >/dev/null
  docker run -d --name "$net-db" --network "$net" \
    -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres "${PG_IMAGE:-postgres:16}" \
    -c fsync=off -c full_page_writes=off >/dev/null
  for _ in $(seq 1 30); do docker exec "$net-db" pg_isready -U odoo >/dev/null 2>&1 && break; sleep 1; done
fi

# Behind the addons path, only in the run that needs it: Odoo refuses a folder without modules.
oca_path=""
# odoo DATABASE ARGS...: ARGS as for odoo-bin, `shell` first when it is a shell.
odoo() {
  local db="$1" command=()
  shift
  [[ "$1" == shell ]] && { command=(shell); shift; }
  if [[ -n "${ODOO_SRC:-}" ]]; then
    "${ODOO_PYTHON:-python3}" "$ODOO_SRC/odoo-bin" "${command[@]}" -d "$db" \
      --db_host="${DB_HOST:-localhost}" --db_user="${DB_USER:-odoo}" --db_password="${DB_PASSWORD:-odoo}" \
      --addons-path="$ODOO_SRC/addons,$here$oca_path" --http-port="${HTTP_PORT:-18575}" "$@"
  else
    # The image's entrypoint takes the database from HOST / USER / PASSWORD and waits for it.
    docker run --rm -i --name "$net-odoo" --network "$net" -v "$here:/mnt/extra-addons:ro" -v "$work/oca:/mnt/oca:ro" \
      -v "$net-data:/var/lib/odoo" -e HOST="$net-db" -e USER=odoo -e PASSWORD=odoo \
      -e TOOLS=/mnt/extra-addons/tools -e SEEDS -e STEPS "$image" \
      odoo "${command[@]}" -d "$db" --addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons"$oca_path" "$@"
  fi
}

# An uninstall first deletes the stages and types that came with a module, one by one. Those in use refuse, and Odoo logs that
# and goes on: their whole table is dropped after it. The alias of a type goes with its type. ci_uninstall.py looks whether they are gone.
in_use='odoo.sql_db: bad query: b.DELETE FROM "(pan_plm_stage|pan_plm_type|pan_quality_alert_stage|mail_alias)" WHERE id IN'

# run NAME MODULES MORE [ARGS]: MORE are modules of Odoo beside them, with a comma in front.
# install, test and uninstall in a database of its own.
run() {
  local name="$1" ours="$2" more="$3" db="manufacturing_ci_$1_$$" log="$work/$1.log" code=0 summary bad module ran
  shift 3
  made+=("$db")
  echo "== $name: $ours"
  odoo "$db" -i "$ours$more" "$@" --test-enable --test-tags="/${ours//,/,/}" --stop-after-init --log-level=test \
    </dev/null 2>&1 | tee "$log" || code=$?
  summary="$(grep -E "[0-9]+ failed, [0-9]+ error\(s\) of [0-9]+ tests" "$log" | tail -1 || true)"
  echo "summary $name: ${summary:-none}"
  [[ -n "$summary" ]] || fail "no test summary, the tests did not run (exit code $code)."
  [[ "$summary" =~ \ 0\ failed,\ 0\ error ]] || fail "tests failed."
  (( code == 0 )) || fail "Odoo stopped with exit code $code."
  bad="$(grep -E "odoo\.addons\.[a-z0-9_.]+: skipped " "$log" || true)"
  [[ -z "$bad" ]] || { echo "$bad"; fail "tests were skipped."; }
  bad="$(grep -E " WARNING .*(pan_|pan\.)" "$log" || true)"
  [[ -z "$bad" ]] || { echo "$bad"; fail "warnings about our modules."; }
  for module in ${ours//,/ }; do
    grep -qE "odoo\.addons\.$module\.tests\..*Starting " "$log" || fail "no test of $module ran."
    # A module with JavaScript tests has to show that Chrome ran them, and how many.
    if compgen -G "$here/$module/static/tests/*" >/dev/null; then
      ran="$(grep -E "odoo\.addons\.$module\.tests\..*\[HOOT\] Passed [1-9][0-9]* tests?" "$log" | tail -1 | grep -oE "Passed [0-9]+ tests?" || true)"
      [[ -n "$ran" ]] || fail "no JavaScript test of $module ran."
      echo "$module JavaScript: $ran"
    fi
  done
  if [[ ",$ours," == *,pan_shop_floor,* ]]; then
    odoo "$db" shell --no-http --log-level=error <"$here/tools/random_run.py" >"$log" 2>&1 || { tail -40 "$log"; fail "the random run stopped."; }
    grep "^RANDOM RUN" "$log" || { tail -40 "$log"; fail "the random run found a difference."; }
    odoo "$db" shell --no-http --log-level=error <"$here/tools/random_chain.py" >"$log" 2>&1 || { tail -40 "$log"; fail "the random chain stopped."; }
    grep "^RANDOM CHAIN" "$log" || { tail -40 "$log"; fail "the random chain found a difference."; }
  fi
  odoo "$db" shell --no-http --log-level=info <"$here/tools/ci_uninstall.py" >"$log" 2>&1 || { tail -40 "$log"; fail "uninstall stopped."; }
  bad="$(grep -E " (WARNING|ERROR|CRITICAL) |LEFT BEHIND|NOT CLEAN|Traceback|Error:" "$log" | grep -vE "odoo.tools.config|$in_use" || true)"
  { [[ -z "$bad" ]] && grep -q "UNINSTALLED" "$log"; } || { echo "$bad"; tail -20 "$log"; fail "the uninstall was not clean."; }
  echo "uninstall $name: clean"
}

# What ours only meets when somebody has it: subcontracting, kits in sales orders, purchase orders, batches and landed costs.
with=",mrp_subcontracting,sale_mrp,purchase,stock_picking_batch,mrp_landed_costs"
runs=" ${RUNS:-all quality floor plm suggest cost analysis maintenance forecast} "
[[ "$runs" != *" all "* ]] || run all "$list" "$with" --with-demo
[[ "$runs" != *" quality "* ]] || run quality pan_quality ""
[[ "$runs" != *" floor "* ]] || run floor pan_shop_floor ""
[[ "$runs" != *" plm "* ]] || run plm pan_plm ""
[[ "$runs" != *" suggest "* ]] || run suggest pan_shop_floor_plm ""
[[ "$runs" != *" cost "* ]] || run cost pan_shop_floor_cost,pan_mrp_analysis,pan_mrp_analysis_labour ""
[[ "$runs" != *" analysis "* ]] || run analysis pan_mrp_analysis ""
[[ "$runs" != *" maintenance "* ]] || run maintenance pan_mrp_maintenance ""
if [[ "$runs" == *" forecast "* ]]; then
  oca manufacture "$oca_manufacture" mrp_multi_level mrp_multi_level_estimate mrp_warehouse_calendar
  oca stock-logistics-warehouse "$oca_warehouse" stock_demand_estimate stock_warehouse_calendar
  oca_path=",/mnt/oca"
  [[ -z "${ODOO_SRC:-}" ]] || oca_path=",$work/oca"
  run forecast pan_mrp_forecast ""
fi
