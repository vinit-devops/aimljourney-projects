#!/bin/sh
# Safety tests for lab.sh. They use a fake `docker`, so nothing is started or downloaded.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd -P)
tmp=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/low-code/week-01-good/expected" "$tmp/low-code/week-01-good/breaks/bad-data" "$tmp/low-code/week-02-other" "$tmp/outside"
cp "$root/lab.sh" "$root/compose.yaml" "$root/images.txt" "$root/models.txt" "$tmp/low-code/"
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

for step in 'git push' 'git clone remote local' 'cosign login' 'dvc remote list' 'opa run' 'curl a.yaml' 'redis a.json' 'promptfoo a.yaml x/b.json' 'onnx unknown' 'up desk' 'up mock n8n-ui' 'kill desk' 'fails fails' 'save x save' 'rm -rf .' 'sql ../x.sql' 'sql /etc/passwd' 'sql a;id' 'up mock --privileged' 'node $(id)' 'up -v' \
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

for step in 'git ../x' 'git log /etc' 'git -C ../x log' 'git clone ext::sh x' \
  'save ../x git log' 'save -x git log' 'save x git log ../y' 'save x sql -v' 'fails git log /etc' 'outcome ../x git log' \
  'outcome x cosign sign-blob ../y' 'outcome x rm y' 'redis ../x' 'redis -h x' 'caddy /etc/x' 'k6 a.js b 1 -e' 'cosign sign-blob /etc/passwd' 'opa eval $(id)' 'save x fails save ../y git log' 'dvc add a;id' 'dvc add $(id)' 'curl -o x' 'promptfoo --help x' 'check ../x.json'; do
  echo "$step" > "$tmp/low-code/week-01-good/steps.txt"
  lab run week-01; ok "refuses the step '$step'" '[ $code = 2 ] && ! grep -qE " (up|run) " "$FAKE_LOG"'
done
# Structurizr reads one .dsl file. Caddy takes one .caddy file. k6 takes a .js file, a plain .jsonl name and a count from 1 to 100.
for step in structurizr 'structurizr validate' 'structurizr local a.dsl' 'structurizr push a.dsl' 'structurizr validate a.json' 'structurizr validate ../a.dsl' \
  'structurizr validate https://example.com/a.dsl' 'structurizr validate a.dsl json' 'structurizr export a.dsl' 'structurizr export a.dsl theme' 'structurizr export a.dsl json -o' \
  caddy 'caddy a.txt' 'caddy a.caddy b.caddy' 'caddy ../a.caddy' 'caddy /a.caddy' 'caddy --config a.caddy' 'caddy .caddy' 'caddy a.caddy --force' \
  k6 'k6 a.js' 'k6 a.js b.jsonl' 'k6 a.js b.jsonl 5 6' 'k6 a.js b.jsonl 0' 'k6 a.js b.jsonl 05' 'k6 a.js b.jsonl -5' 'k6 a.js b.jsonl 1.5' 'k6 a.js b.jsonl ten' \
  'k6 a.js b.jsonl 101' 'k6 a.js b.jsonl 99999999999999999999' 'k6 a.txt b.jsonl 5' 'k6 a.js b.txt 5' 'k6 a.js x/b.jsonl 5' 'k6 a.js .b.jsonl 5' 'k6 a.js ../b.jsonl 5' \
  'k6 ../a.js b.jsonl 5' 'k6 /a.js b.jsonl 5' 'k6 https://example.com/a.js b.jsonl 5' 'k6 a.js b.jsonl 5 --vus' 'k6 --vus a.js b.jsonl' 'k6 a.js b.jsonl $(id)' \
  'save x.txt k6 a.js b.jsonl 101' 'fails caddy a.txt' 'outcome x k6 a.js b.jsonl'; do
  echo "$step" > "$tmp/low-code/week-01-good/steps.txt"
  lab run week-01; ok "refuses the step '$step'" '[ $code = 2 ] && ! grep -qE " (up|run|exec) " "$FAKE_LOG"'
done
for count in 1 100; do
  echo "k6 a.js b-1.jsonl $count" > "$tmp/low-code/week-01-good/steps.txt"
  lab run week-01; ok "k6 may send $count requests" '[ $code = 0 ] && grep -q -- "--pull never k6 run .*--console-output out/b-1.jsonl -e COUNT=$count a.js" "$FAKE_LOG"'
done
echo 'structurizr export workspace.dsl json' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "structurizr exports into out/" '[ $code = 0 ] && grep -q -- "--pull never structurizr export -w workspace.dsl -f json -o out/json" "$FAKE_LOG"'
echo 'caddy caddy/half.caddy' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "caddy loads one settings file" 'grep -q "exec -T caddy caddy reload --adapter caddyfile --config /lab/caddy/half.caddy" "$FAKE_LOG"'
ok "no service publishes a port except the desk, on this computer only" '[ "$(grep -c "ports:" "$root/compose.yaml")" = 1 ] && ! grep "ports:" "$root/compose.yaml" | grep -vq "127.0.0.1:"'

echo 'git commit -m first' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "git may take options" '[ $code = 0 ] && grep -q "git commit -m first" "$FAKE_LOG"'
echo 'save x.csv git show v1:data/x.csv' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "save may be followed by a git step with a revision" '[ $code = 0 ] && grep -q "git show v1:data/x.csv" "$FAKE_LOG"'
outcomes=$tmp/low-code/.lab/week-01-good/out/outcomes
printf 'outcome good sql a.sql\noutcome bad sql broken.sql\n' > "$tmp/low-code/week-01-good/steps.txt"
lab run week-01; ok "outcome records a refusal and goes on" '[ $code = 0 ] && [ "$(cat "$outcomes/good.json")" = "{\"good\": 0}" ] && [ "$(cat "$outcomes/bad.json")" = "{\"bad\": 1}" ]'

# Model files. The fake curl writes FAKE_BODY to the file named after -o.
cat > "$tmp/bin/curl" <<'E'
#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" != -o ] || { printf '%s' "$FAKE_BODY" > "$2"; exit 0; }; shift; done
E
chmod +x "$tmp/bin/curl"
models=$tmp/low-code/.models list=$tmp/low-code/models.txt
sum=$(printf good | { sha256sum 2> /dev/null || shasum -a 256; } | cut -c1-64)
echo "tiny.gguf 1MB MIT $sum https://huggingface.co/x/tiny.gguf" > "$list"
echo 'LLAMA_ARG_MODEL=/models/tiny.gguf' > "$tmp/low-code/week-01-good/llama.env"
echo 'up llama' > "$tmp/low-code/week-01-good/steps.txt"
export FAKE_BODY=good
lab setup week-01; ok "setup alone downloads no model" '[ $code = 0 ] && [ ! -e "$models" ] && echo "$output" | grep -q "model tiny.gguf"'
lab setup week-01 --download; ok "keeps a model whose checksum matches" '[ $code = 0 ] && [ "$(cat "$models/tiny.gguf")" = good ]'
echo precious > "$models/other.gguf"
echo old > "$models/tiny.gguf"
FAKE_BODY=bad
lab setup week-01 --download
ok "never gives a wrong download a model's name" '[ $code = 2 ] && [ "$(cat "$models/tiny.gguf")" = old ] && [ -z "$(find "$models" -name "incoming.*" -size +0)" ]'
ok "keeps the download file private" '[ -z "$(find "$models" -name "incoming.*" ! -perm 600)" ] && [ -n "$(find "$models" -name "incoming.*")" ]'
ok "leaves other files in the model folder alone" '[ "$(cat "$models/other.gguf")" = precious ]'
FAKE_BODY=good
for name in ../../outside/precious /etc/x .hidden -rf 'a$(id)'; do
  echo "$name 1MB MIT $sum https://huggingface.co/x" > "$list"
  echo "LLAMA_ARG_MODEL=$name" > "$tmp/low-code/week-01-good/llama.env"
  lab setup week-01 --download; ok "refuses the model name '$name'" '[ $code = 2 ] && echo "$output" | grep -q "bad file name" && [ "$(cat "$tmp/outside/precious")" = keep ]'
done
echo "tiny.gguf 1MB MIT $sum https://example.com/tiny.gguf" > "$list"
echo 'LLAMA_ARG_MODEL=/models/tiny.gguf' > "$tmp/low-code/week-01-good/llama.env"
lab setup week-01 --download; ok "refuses a model from another address" '[ $code = 2 ] && echo "$output" | grep -q "unexpected address"'
echo "tiny.gguf 1MB MIT $sum https://huggingface.co/x/tiny.gguf" > "$list"
ln -s "$tmp/outside/precious" "$models/incoming.part"
lab setup week-01 --download; ok "ignores a file planted under the old download name" '[ $code = 0 ] && [ "$(cat "$tmp/outside/precious")" = keep ]'
ln -sf "$tmp/outside/precious" "$models/tiny.gguf"
lab setup week-01 --download; ok "refuses a model name that is a link to a file" '[ $code = 2 ] && echo "$output" | grep -q "not a plain file" && [ "$(cat "$tmp/outside/precious")" = keep ]'
ln -sfn "$tmp/outside" "$models/tiny.gguf"
lab setup week-01 --download; ok "refuses a model name that is a link to a folder" '[ $code = 2 ] && echo "$output" | grep -q "not a plain file" && [ "$(ls "$tmp/outside")" = precious ]'
ln -sfn "$tmp/outside/missing" "$models/tiny.gguf"
lab setup week-01 --download; ok "refuses a model name that is a broken link" '[ $code = 2 ] && echo "$output" | grep -q "not a plain file" && [ ! -e "$tmp/outside/missing" ]'
mv "$models" "$tmp/models-moved"; ln -s "$tmp/outside" "$models"
lab setup week-01 --download; ok "refuses a linked model folder" '[ $code = 2 ] && echo "$output" | grep -q "symbolic link" && [ ! -e "$tmp/outside/tiny.gguf" ]'

echo "$((total - failed))/$total lab.sh safety tests passed"
[ $failed = 0 ]
