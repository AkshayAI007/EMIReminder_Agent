#!/usr/bin/env bash
# Usage: bash tests/simulations/run.sh <agent_id> <test_id> <out.json>   (one simulation; run several in parallel)
cd "$(dirname "$0")/../.." || exit 1
E="timeout 40 npx -y @elevenlabs/cli@1.21.0"
id=$($E agents run_tests --agent-id "$1" --tests "[{\"test_id\":\"$2\"}]" --query id --format json | tr -d '"\r\n ')
for _ in 1 2 3 4 5 6 7 8; do
  sleep 4; $E agents tests invocations get --test-invocation-id "$id" > "$3" 2>&1
  grep -q '"status": "pending"' "$3" || exit 0
done
echo "still pending: $2" >&2; exit 1
