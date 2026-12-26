#!/bin/sh
# Safety tests for lab.sh. They use a fake `docker`, so nothing is started or downloaded.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd -P)
tmp=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/low-code/week-01-good/expected" "$tmp/low-code/week-01-good/breaks/bad-data" "$tmp/low-code/week-02-other" "$tmp/outside"
cp "$root/lab.sh" "$root/compose.yaml" "$root/images.txt" "$tmp/low-code/"
echo keep > "$tmp/outside/precious"
echo keep > "$tmp/low-code/week-02-other/precious"
printf 'up mock\nsql sql/report.sql\n' > "$tmp/low-code/week-01-good/steps.txt"
echo 'a check' > "$tmp/low-code/week-01-good/breaks/bad-data/must-fail.txt"
cat > "$tmp/bin/docker" <<'E'
#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$1" in ps) printf '%s' "${FAKE_OWNER:-}"; exit 0 ;; esac
case "$*" in *" run "*) printf 'check,result\na check,%s\n' "${FAKE_RESULT:-PASS}" > "$LAB_DIR/out/checks.csv" ;; esac
E
chmod +x "$tmp/bin/docker"
PATH=$tmp/bin:$PATH FAKE_LOG=$tmp/log
export PATH FAKE_LOG
failed=0 total=0
lab() { : > "$FAKE_LOG"; code=0; output=$(sh "$tmp/low-code/lab.sh" "$@" 2>&1) || code=$?; }
ok() { total=$((total + 1)); if eval "$2"; then echo "ok    $1"; else failed=$((failed + 1)); echo "FAIL  $1 (exit $code) $output"; fi; }
refused() { ok "$1" '[ $code = 2 ] && [ ! -s "$FAKE_LOG" ] && [ -f "$tmp/outside/precious" ]'; }

for name in ../outside /etc week-01/../../outside 'week-*' 'week-01 ' '$(id)' -rf . '' tests week-99; do
  lab stop "$name"; refused "refuses the lab name '$name'"
done
for fault in ../../outside .. / 'bad-data/..' '*' unknown -x; do
  lab break week-01 "$fault"; refused "refuses the fault name '$fault'"
done
lab erase week-01; refused "refuses an unknown action"
lab stop week-0; refused "refuses a prefix that matches two labs"

lab run week-01; ok "runs a lab named by prefix" '[ $code = 0 ] && [ -f "$tmp/low-code/.lab/week-01-good/out/checks.csv" ]'
ok "never downloads during a run" 'grep -q -- "--pull never" "$FAKE_LOG" && ! grep -qE " pull |missing" "$FAKE_LOG"'
ok "names only its own Compose project" '! grep "^compose" "$FAKE_LOG" | grep -v -- "-p aimlj-lc-week-01-good "'
ok "keeps the scratch folder private" '[ "$(ls -ld "$tmp/low-code/.lab/week-01-good" | cut -c5-10)" = "------" ]'
lab setup week-01; ok "setup alone downloads nothing" '[ $code = 0 ] && ! grep -q pull "$FAKE_LOG"'
lab setup week-01 --download; ok "setup --download is what downloads" 'grep -q " pull duckdb" "$FAKE_LOG"'
FAKE_RESULT=FAIL; export FAKE_RESULT
lab break week-01 bad-data; ok "accepts a fault that fails the named check" '[ $code = 0 ]'
lab check week-01; ok "check fails when a check fails" '[ $code = 1 ]'
unset FAKE_RESULT
lab break week-01 bad-data; ok "rejects a fault that nothing caught" '[ $code = 1 ]'

mkdir -p "$tmp/low-code/.lab/week-02-other"; echo keep > "$tmp/low-code/.lab/week-02-other/precious"
lab stop week-01; ok "stop removes only its own scratch folder" '[ ! -e "$tmp/low-code/.lab/week-01-good" ] && [ -f "$tmp/low-code/.lab/week-02-other/precious" ] && [ -f "$tmp/low-code/week-01-good/steps.txt" ]'

FAKE_OWNER='/somewhere/else/compose.yaml
'; export FAKE_OWNER
lab stop week-01; ok "refuses a Compose project made by another file" '[ $code = 2 ] && ! grep -q "^compose" "$FAKE_LOG"'
unset FAKE_OWNER

rm -rf "$tmp/low-code/.lab"; mkdir "$tmp/low-code/.lab"
ln -s "$tmp/outside" "$tmp/low-code/.lab/week-01-good"
lab stop week-01; ok "refuses a linked scratch folder" '[ $code = 2 ] && [ -f "$tmp/outside/precious" ]'
rm -rf "$tmp/low-code/.lab"; ln -s "$tmp/outside" "$tmp/low-code/.lab"
lab run week-01; ok "refuses a linked .lab" '[ $code = 2 ] && [ -f "$tmp/outside/precious" ]'
rm "$tmp/low-code/.lab"
ln -s "$tmp/outside" "$tmp/low-code/week-01-good/link"
lab run week-01; refused "refuses a lab that contains a link"
rm "$tmp/low-code/week-01-good/link"

for step in 'rm -rf .' 'sql ../x.sql' 'sql /etc/passwd' 'sql a;id' 'up mock --privileged' 'node $(id)' 'up -v' \
  'fails rm x' 'save x.txt rm y' 'save x.txt fails sh y' 'fails' 'save x'; do
  echo "$step" > "$tmp/low-code/week-01-good/steps.txt"
  lab run week-01; ok "refuses the step '$step'" '[ $code = 2 ] && ! grep -qE " (up|run) " "$FAKE_LOG"'
done
echo 'fails sql a.sql' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "an expected failure that succeeds stops the lab" '[ $code = 2 ]'
printf 'save x.txt opa test policy\nsql a.sql\n' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "save keeps what a step prints" '[ $code = 0 ] && [ -f "$tmp/low-code/.lab/week-01-good/out/x.txt" ]'
lab setup week-01; ok "setup sees behind step prefixes" 'echo "$output" | grep -q "opa 28 MB"'
sed 's/^echo "$\*" >>/case "$*" in *broken.sql*) echo "useful message"; exit 1 ;; esac; &/' "$tmp/bin/docker" > "$tmp/docker2" && cat "$tmp/docker2" > "$tmp/bin/docker"
echo 'sql broken.sql' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "a failed step shows what the tool said" '[ $code = 2 ] && echo "$output" | grep -q "useful message"'
mkdir "$tmp/low-code/week-01-good/workflow"
printf 'sql first.sql\nflow abc\nsql later.sql\n' > "$tmp/low-code/week-01-good/steps.txt"
lab open week-01; ok "open runs only the steps before the first flow" '[ $code = 0 ] && grep -q first.sql "$FAKE_LOG" && ! grep -qE "later.sql|run .*n8n abc" "$FAKE_LOG"'
echo "$((total - failed))/$total lab.sh safety tests passed"
[ $failed = 0 ]
