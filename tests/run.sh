#!/bin/sh
# Runs the test files side by side: sh tests/run.sh [python]
cd "$(dirname "$0")/.." || exit 1
python=${1:-python}; logs=$(mktemp -d); failed=0
for file in tests/test_*.py; do
  ("$python" -m pytest -q --tb=short -p no:cacheprovider "$file" > "$logs/$(basename "$file")" 2>&1; echo $? > "$logs/$(basename "$file").code") &
done
wait
for file in tests/test_*.py; do
  name=$(basename "$file"); code=$(cat "$logs/$name.code")
  echo "$name: $(tail -1 "$logs/$name")"
  [ "$code" = 0 ] || { failed=1; cat "$logs/$name"; }
done
rm -r "$logs"; exit $failed
