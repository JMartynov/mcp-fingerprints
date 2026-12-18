#!/usr/bin/env bash
set -uo pipefail

PYPI_PKG=""
PYPI_VERSION=""
RUN_ID=""
TIMEOUT="${WAIT_CI_TIMEOUT:-1200}"
INTERVAL="${WAIT_CI_INTERVAL:-15}"
HEAD_SHA=""
PYPI_BASE_URL="${PYPI_BASE_URL:-https://pypi.org/pypi}"

GH_TOKEN="${GH_TOKEN:-$(gh auth token --user JMartynov 2>/dev/null || true)}"
if [[ -n "$GH_TOKEN" ]]; then
  export GH_TOKEN
fi

usage() {
  cat <<'EOF'
Usage: wait_ci.sh [--pypi <pkg> <version>] [--run-id <ID>] [--timeout <seconds>] [--interval <seconds>] [--sha <sha>]
EOF
}

die() {
  echo "$*" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pypi)
      [[ $# -ge 3 ]] || die "--pypi requires <pkg> <version>"
      PYPI_PKG="$2"
      PYPI_VERSION="$3"
      shift 3
      ;;
    --run-id)
      [[ $# -ge 2 ]] || die "--run-id requires a value"
      RUN_ID="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || die "--timeout requires a value"
      TIMEOUT="$2"
      shift 2
      ;;
    --interval)
      [[ $# -ge 2 ]] || die "--interval requires a value"
      INTERVAL="$2"
      shift 2
      ;;
    --sha)
      [[ $# -ge 2 ]] || die "--sha requires a value"
      HEAD_SHA="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

[[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die "Invalid --timeout: $TIMEOUT"
[[ "$INTERVAL" =~ ^[0-9]+$ ]] || die "Invalid --interval: $INTERVAL"
(( INTERVAL > 0 )) || die "Invalid --interval: $INTERVAL"

START=$SECONDS
DEADLINE=$((START + TIMEOUT))

remaining() {
  echo $((DEADLINE - SECONDS))
}

HAVE_TIMEOUT=0
if [[ -x /usr/bin/timeout ]]; then
  HAVE_TIMEOUT=1
fi

run_with_timeout() {
  local secs="$1"
  shift
  if (( HAVE_TIMEOUT )); then
    /usr/bin/timeout "$secs" "$@"
    return $?
  fi
  "$@" &
  local cmd_pid=$!
  ( sleep "$secs"; kill -TERM "$cmd_pid" 2>/dev/null ) >/dev/null 2>&1 &
  local watcher_pid=$!
  wait "$cmd_pid"
  local rc=$?
  kill -TERM "$watcher_pid" 2>/dev/null
  wait "$watcher_pid" 2>/dev/null
  if (( rc >= 128 )); then
    return 124
  fi
  return "$rc"
}

sleep_until_poll() {
  local rem
  rem=$(remaining)
  (( rem > 0 )) || return 1
  local s="$INTERVAL"
  (( s > rem )) && s="$rem"
  sleep "$s"
  return 0
}

if [[ -z "$RUN_ID" ]]; then
  if [[ -z "$HEAD_SHA" ]]; then
    HEAD_SHA="$(git rev-parse HEAD 2>/dev/null)" || HEAD_SHA=""
  fi
  if [[ -z "$HEAD_SHA" ]]; then
    die "Could not resolve HEAD sha"
  fi

  while true; do
    rem=$(remaining)
    if (( rem <= 0 )); then
      echo "Timed out waiting for CI run for $HEAD_SHA" >&2
      exit 2
    fi

    candidate="$(run_with_timeout "$rem" gh run list --commit "$HEAD_SHA" --limit 1 --json databaseId --jq '.[0].databaseId // empty' 2>/dev/null)" || candidate=""
    candidate="$(printf '%s' "$candidate" | tr -d '[:space:]')"
    if [[ -n "$candidate" ]]; then
      RUN_ID="$candidate"
      break
    fi

    sleep_until_poll || {
      echo "Timed out waiting for CI run for $HEAD_SHA" >&2
      exit 2
    }
  done
fi

rem=$(remaining)
if (( rem <= 0 )); then
  echo "Timed out before watching CI run $RUN_ID" >&2
  exit 2
fi

run_with_timeout "$rem" gh run watch "$RUN_ID" --exit-status --interval "$INTERVAL"
WATCH_RC=$?

if (( WATCH_RC == 124 )); then
  echo "Timed out watching CI run $RUN_ID" >&2
  exit 2
fi

if (( WATCH_RC != 0 )); then
  echo "CI failed for run $RUN_ID" >&2
  exit 1
fi

if [[ -n "$PYPI_PKG" ]]; then
  url="${PYPI_BASE_URL%/}/${PYPI_PKG}/${PYPI_VERSION}/json"
  while true; do
    rem=$(remaining)
    if (( rem <= 0 )); then
      echo "Timed out waiting for PyPI package ${PYPI_PKG}==${PYPI_VERSION}" >&2
      exit 2
    fi

    code="$(run_with_timeout "$rem" curl -sS -o /dev/null -w '%{http_code}' "$url" 2>/dev/null)" || code=""
    code="$(printf '%s' "$code" | tr -d '[:space:]')"
    if [[ "$code" == "200" ]]; then
      break
    fi

    sleep_until_poll || {
      echo "Timed out waiting for PyPI package ${PYPI_PKG}==${PYPI_VERSION}" >&2
      exit 2
    }
  done
fi

exit 0
