#!/bin/sh
# Run a low-code lab. Needs Docker with Compose v2 and nothing else.
#
#   sh low-code/lab.sh list                    show the labs
#   sh low-code/lab.sh setup <lab>             show the images a lab needs and their download size
#   sh low-code/lab.sh setup <lab> --download  download them; no other command downloads anything
#   sh low-code/lab.sh run   <lab>             run it and print the results
#   sh low-code/lab.sh check <lab>             run it and compare with expected/
#   sh low-code/lab.sh break <lab> [<fault>]   inject a fault; the named checks must fail
#   sh low-code/lab.sh open  <lab>             open the lab's web page, such as the n8n editor
#   sh low-code/lab.sh stop  <lab>             delete its containers, networks and scratch files
#
# <lab> can be any unique prefix, such as week-03. Work happens in low-code/.lab/<lab>, a private
# scratch copy that is replaced on every run. Your files in low-code/week-* are never changed.
set -euf
umask 077
unset COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_PROFILES COMPOSE_ENV_FILES
here=$(cd "$(dirname "$0")" && pwd -P)
die() { echo "lab: $*" >&2; exit 2; }
is_slug() { case $1 in '' | -* | *[!a-z0-9-]*) return 1 ;; esac; }
folders() { # names of the real sub-folders of $1, one per line
  [ -d "$1" ] || return 0
  find "$1" -mindepth 1 -maxdepth 1 -type d -exec basename {} \; | sort
}
labs() { folders "$here" | grep -E '^week-[0-9][0-9]-[a-z0-9-]+$'; }

[ $# -ge 1 ] || { sed -n '2,15p' "$0" | cut -c3-; exit 2; }
action=$1
[ "$action" != list ] || { labs; exit 0; }
case $action in setup | run | check | break | open | stop) ;; *) die "unknown action" ;; esac
[ $# -ge 2 ] || die "name a lab, for example: sh low-code/lab.sh $action week-01"
[ $# -le 3 ] || die "too many arguments"

# The lab must be one of the folders listed above. Input is only ever compared with that list.
is_slug "$2" || die "a lab name has only lowercase letters, digits and hyphens"
lab='' count=0
for name in $(labs); do
  [ "$name" != "$2" ] || { lab=$name; count=1; break; }
  case $name in "$2"*) lab=$name; count=$((count + 1)) ;; esac
done
[ "$count" = 1 ] || die "that name matches $count labs; run: sh low-code/lab.sh list"
src=$here/$lab
[ "$(cd "$src" && pwd -P)" = "$src" ] || die "the lab folder is outside low-code"
[ -z "$(find "$src" -type l | head -1)" ] || die "the lab contains a symbolic link; refusing to use it"
[ -f "$src/steps.txt" ] || die "the lab has no steps.txt"

scratch=$here/.lab
LAB_DIR=$scratch/$lab
LAB_USER=$(id -u):$(id -g)
MODELS_DIR=$here/.models        # the only folder model files are ever written to
DESK_TO=n8n-ui:5678 DESK_PORT=5678 # what `open` shows, and on which local port
export LAB_DIR LAB_USER MODELS_DIR DESK_TO DESK_PORT
project=aimlj-lc-$lab

dc() { docker compose --progress quiet --env-file /dev/null -p "$project" -f "$here/compose.yaml" "$@"; }

plain_args() { case $1 in '' | *[!A-Za-z0-9_./\ -]* | *..* | -* | *' -'* | /* | *' /'*) die "steps.txt: unsafe arguments" ;; esac; }
lab_file() { # lab_file extension path: a file inside the lab with exactly this extension and a visible name
  case $2 in *[!A-Za-z0-9_./-]* | /* | -* | */-* | *..* | *//*) die "steps.txt: unsafe file name" ;; esac
  case ${2##*/} in .*) die "steps.txt: unsafe file name" ;; ?*".$1") ;; *) die "steps.txt: expected a .$1 file" ;; esac
}
known_step() { # known_step verb "arguments": is this a safe step we know? What follows a prefix is checked as a step too.
  case $1 in
    # These see only the scratch copy and can't reach the internet, so they may take options.
    git | dvc | cosign | opa)
      case $2 in '' | *[!A-Za-z0-9_./:\ ~=-]* | *::* | *..* | /* | *' /'*) die "steps.txt: unsafe arguments" ;; esac
      case "$1 ${2%% *}" in
        'opa test' | 'opa eval' | 'git init' | 'git add' | 'git commit' | 'git tag' | 'git ls-tree' | 'git show' | 'git log' | \
        'dvc add' | 'dvc diff' | 'dvc gc' | 'dvc get' | 'dvc push' | 'dvc remove' | 'dvc repro' | 'dvc status' | \
        'cosign attest-blob' | 'cosign verify-blob-attestation' | 'cosign signing-config' | 'cosign generate-key-pair') ;;
        *) case "$1 $2" in
          'git clone -q . colleague' | 'git -C colleague status --porcelain' | 'dvc --cd colleague pull' | 'dvc --cd colleague repro --force') ;;
          *) die "steps.txt: unsupported tool command" ;;
        esac ;;
      esac ;;
    up | kill)
      plain_args "$2"
      for service in $2; do
        case $service in
          mock | opa | qdrant | postgres | opensearch | kafka | stub | llama | llama-b | litellm | redis | caddy) ;;
          *) die "steps.txt: unknown lab service" ;;
        esac
      done ;;
    flow | sql | psql | node) plain_args "$2" ;;
    structurizr) # exactly: validate or inspect a .dsl file, or export it as json or static
      plain_args "$2"
      # shellcheck disable=SC2086  # checked above and meant to split
      set -- $2
      case "$# $1 ${3:-}" in '2 validate ' | '2 inspect ' | '3 export json' | '3 export static') ;; *) die "steps.txt: unknown structurizr step" ;; esac
      lab_file dsl "$2" ;;
    kafka-topic | kafka-send | kafka-read) plain_args "$2" ;;
    curl | check | redis)
      plain_args "$2"
      case $1 in curl) lab_file curl "$2" ;; check) lab_file json "$2" ;; redis) lab_file redis "$2" ;; esac ;;
    onnx) case $2 in shrink | judge) ;; *) die "steps.txt: unknown ONNX action" ;; esac ;;
    promptfoo)
      plain_args "$2"
      # shellcheck disable=SC2086
      set -- $2
      [ $# = 2 ] || die "steps.txt: promptfoo takes a config and output name"
      lab_file yaml "$1"
      lab_file json "$2"
      case $2 in */*) die "steps.txt: use a plain output name" ;; esac ;;
    caddy) # exactly one settings file
      plain_args "$2"
      case $2 in *' '*) die "steps.txt: caddy takes one file" ;; esac
      lab_file caddy "$2" ;;
    k6) # exactly a script, a plain name for the results, and 1 to 100 requests
      plain_args "$2"
      # shellcheck disable=SC2086  # checked above and meant to split; set -f keeps * and ? as they are
      set -- $2
      [ $# = 3 ] || die "steps.txt: k6 takes a script, a results file and a count"
      lab_file js "$1"
      lab_file jsonl "$2"
      case $2 in */*) die "steps.txt: k6 results need a plain file name" ;; esac
      case $3 in [1-9] | [1-9][0-9] | 100) ;; *) die "steps.txt: k6 sends 1 to 100 requests" ;; esac ;;
    fails) case $2 in *" "*) ;; *) die "steps.txt: missing step" ;; esac; known_step "${2%% *}" "${2#* }" ;;
    save | outcome) case $2 in *" "*" "*) ;; *) die "steps.txt: missing step" ;; esac; plain_args "${2%% *}"; rest=${2#* }; known_step "${rest%% *}" "${rest#* }" ;;
    *) die "steps.txt: unknown step '$1'" ;;
  esac
}
# Print "verb arguments" for each step. steps.txt is parsed, never executed by the shell.
steps() {
  while read -r verb args || [ -n "$verb" ]; do
    case $verb in '' | '#'*) continue ;; esac
    known_step "$verb" "$args"
    echo "$verb $args"
  done < "$1/steps.txt"
}
services() { # compose services this lab uses
  steps "$src" | while read -r verb args; do
    while [ "$verb" = fails ] || [ "$verb" = save ] || [ "$verb" = outcome ]; do # look behind the prefixes
      [ "$verb" = fails ] || args=${args#* }
      verb=${args%% *} args=${args#* }
    done
    case $verb in
      up) echo "$args" | tr ' ' '\n' ;;
      flow) echo n8n ;;
      sql) echo duckdb ;;
      node | opa | structurizr | curl | promptfoo | git | dvc | onnx | cosign | k6) echo "$verb" ;;
      check) echo node ;;
    esac
  done
  [ ! -d "$src/workflow" ] || printf 'n8n\nnode\n' # `open` needs the editor and its port forwarder
  [ ! -f "$src/open.txt" ] || echo node
}
get_image() { # pull a published image, or build one of ours from images/<service>
  if [ -d "$here/images/$1" ]; then
    docker build -q -t "$(dc config --images "$1")" "$here/images/$1"
  else
    dc pull "$1"
  fi
}
models() { # the lines of models.txt for the model files this lab names in its settings
  grep -v '^#' "$here/models.txt" | while read -r name rest; do
    ! grep -rqF --include='*.env' --include='*.yaml' --include='*.json' -- "$name" "$src" || echo "$name $rest"
  done
}
own_models() { # stop unless the model folder is a plain folder exactly where we expect it
  [ -n "$here" ] && [ "$MODELS_DIR" = "$here/.models" ] || die "unexpected model folder"
  [ ! -L "$here/.models" ] || die "the model folder is a symbolic link; refusing to use it"
  mkdir -p "$here/.models"
  [ "$(cd "$here/.models" && pwd -P)" = "$here/.models" ] || die "the model folder is outside low-code"
}
plain_or_absent() { [ ! -L "./$1" ] && { [ ! -e "./$1" ] || [ -f "./$1" ]; } || die "$1 is not a plain file; refusing to use it"; }
sha256() { if command -v sha256sum > /dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -c1-64; }
get_model() ( # get_model name sha256 url: a file gets its real name only after its checksum matched
  case $1 in '' | .* | -* | *[!a-z0-9._-]*) die "models.txt: bad file name" ;; esac
  case $3 in https://huggingface.co/*) ;; *) die "models.txt: unexpected address for $1" ;; esac
  own_models
  cd "$here/.models" || die "cannot open the model folder"
  plain_or_absent "$1"
  if [ -f "./$1" ] && [ "$(sha256 "./$1")" = "$2" ]; then exit 0; fi
  part=$(mktemp ./incoming.XXXXXXXX) || die "cannot create a private download file" # new, and only yours
  trap ': > "$part"' EXIT # after any failure: empty our own file; nothing is ever deleted here
  trap 'exit 130' INT TERM
  curl -fL --retry 3 -o "$part" "$3" || die "could not download $1"
  [ "$(sha256 "$part")" = "$2" ] || die "$1 has the wrong checksum and was not kept"
  plain_or_absent "$1"
  mv -f "$part" "./$1"
  trap - EXIT
)

own_project() { # refuse to touch a Compose project that another file created
  other=$(docker ps -a --filter "label=com.docker.compose.project=$project" \
    --format '{{.Label "com.docker.compose.project.config_files"}}' | grep -vxF "$here/compose.yaml" | head -1 || true)
  [ -z "$other" ] || die "Compose project $project belongs to $other; not touching it"
}
own_scratch() { # .lab and .lab/<lab> must be plain folders exactly where we expect them
  [ ! -L "$scratch" ] && [ ! -L "$LAB_DIR" ] || die "the scratch folder is a symbolic link; refusing to use it"
  mkdir -p "$scratch"
  [ "$(cd "$scratch" && pwd -P)" = "$here/.lab" ] || die "the scratch folder is outside low-code"
}
down() { dc down -v --remove-orphans > /dev/null 2>&1 || echo "lab: could not remove every container of $project" >&2; }
clean() { own_project; own_scratch; down; rm -rf "${LAB_DIR:?}"; }

prepare() {
  clean
  mkdir "$LAB_DIR"
  cp -R "$src/." "$LAB_DIR/"
  [ -z "${1:-}" ] || cp -R "$src/breaks/$1/." "$LAB_DIR/"
  mkdir -p "$LAB_DIR/out"
  echo "lab:x:$LAB_USER:lab:/tmp:/bin/sh" > "$LAB_DIR/.passwd" # some tools insist on a user name
}
step() { # step verb arguments...
  verb=$1
  shift
  case $verb in
    up) dc up -d --wait --pull never "$@" ;;
    kill) dc kill "$@" ;;                                          # SIGKILL, like a crash
    flow) once n8n "$@" ;;
    sql) once duckdb duckdb -bail -f "$@" ;;                       # sql file.sql [database-file]
    psql) dc exec -T postgres psql -qX -v ON_ERROR_STOP=1 -U lab -f "/lab/$1" ;;
    caddy) dc exec -T caddy caddy reload --adapter caddyfile --config "/lab/$1" ;; # new settings, no restart
    k6) # k6 script.js out.jsonl count, where the script prints one JSON line for each request
      once k6 run --quiet --no-usage-report --log-format raw --console-output "out/$2" -e "COUNT=$3" "$1" ;;
    redis) dc exec -T redis redis-cli --json < "$LAB_DIR/$1" ;;    # redis commands.redis, one JSON answer per line
    structurizr) # structurizr validate|inspect file.dsl, or export file.dsl json|static into out/json or out/static
      case $1 in
        validate) once structurizr validate -w "$2" ;;
        inspect) once structurizr inspect -w "$2" -s error ;;
        export) once structurizr export -w "$2" -f "$3" -o "out/$3" ;;
      esac ;;
    opa | node | onnx | cosign) once "$verb" "$@" ;;
    git | dvc) once "$verb" "$@" ;;                                # in the lab's repo/ folder
    curl) once curl -sS --config "$1" ;;                           # curl requests.curl
    promptfoo) # promptfoo config.yaml results.json; 100 means a failed assertion, which is a result
      once promptfoo eval --config "$1" --output "out/$2" --no-cache --no-progress-bar || [ $? = 100 ] ;;
    check) once node /checks.mjs "$1" ;;                           # check checks.json
    kafka-topic) # kafka-topic name partitions
      kafka topics --create --topic "$1" --partitions "$2" ;;
    kafka-send) # kafka-send name file, where each line is key|message
      kafka console-producer --topic "$1" --reader-property parse.key=true --reader-property 'key.separator=|' < "$LAB_DIR/$2" ;;
    kafka-read) # kafka-read name group count [forget]; "forget" reads without saving the position, like a crash
      [ "${4:-}" = forget ] && keep=false || keep=true
      kafka console-consumer --topic "$1" --group "$2" --max-messages "$3" --timeout-ms 8000 --from-beginning \
        --command-property "enable.auto.commit=$keep" --formatter-property print.key=true \
        --formatter-property print.partition=true --formatter-property print.offset=true --formatter-property 'key.separator=|' ;;
    save) name=$1; shift; (step "$@") > "$LAB_DIR/out/$(basename "$name")" ;; # keep what a step prints
    outcome) # outcome name <step>: a refusal is a result, so keep the exit code in out/outcomes/name.json
      name=$(basename "$1") code=0; shift; mkdir -p "$LAB_DIR/out/outcomes"
      (step "$@") || code=$?
      printf '{"%s": %s}\n' "$name" "$code" > "$LAB_DIR/out/outcomes/$name.json" ;;
    fails) if (step "$@"); then echo "this step should have failed: $*" >&2; return 1; fi ;;
  esac
}
kafka() { # one of Kafka's own command-line tools, inside the broker
  tool=$1
  shift
  dc exec -T -e KAFKA_HEAP_OPTS=-Xmx128m kafka "/opt/kafka/bin/kafka-$tool.sh" --bootstrap-server localhost:9092 "$@"
}
once() { dc run --rm -T --no-deps --pull never "$@"; }
run_steps() { # run_steps [flow]: run every step, or only those before the first n8n flow
  while read -r verb args <&3; do
    [ "${1:-}" != flow ] || case "$verb $args" in "flow "* | *" flow "*) return 0 ;; esac
    # shellcheck disable=SC2086  # arguments were checked in steps() and are meant to split
    (step $verb $args) > "$LAB_DIR/.printed" || {
      tail -15 "$LAB_DIR/.printed" | cut -c1-300 >&2
      dc logs --no-color --no-log-prefix --tail 5 2>&1 | cut -c1-300 >&2 || true
      die "step failed: $verb $args (if an image is missing, run: sh low-code/lab.sh setup $lab)"
    }
  done 3< "$LAB_DIR/.steps"
}
run() {
  prepare "${1:-}"
  steps "$LAB_DIR" > "$LAB_DIR/.steps"
  trap down EXIT
  trap 'exit 130' INT TERM
  run_steps
  [ -s "$LAB_DIR/out/checks.csv" ] || die "the lab wrote no checks"
  down
  trap - EXIT
}
results() { # print the checks; return 1 if any did not pass
  sed 1d "$LAB_DIR/out/checks.csv" |
    awk -F, '{printf "  %-5s %s\n", $2, $1; if ($2 != "PASS") bad = 1} END {exit bad}'
}

if [ "$action" = break ]; then
  known=$(folders "$src/breaks")
  if [ -n "${3:-}" ]; then
    is_slug "$3" || die "a fault name has only lowercase letters, digits and hyphens"
    echo "$known" | grep -qxF -- "$3" || die "no such fault; choose from: $(echo "$known" | xargs)"
    known=$3
  fi
  [ -n "$known" ] || die "$lab has no faults"
elif [ $# = 3 ]; then
  [ "$action" = setup ] && [ "$3" = --download ] || die "unexpected extra argument"
fi

case $action in
  setup)
    steps "$src" > /dev/null
    for service in $(services | sort -u); do
      line=$(grep -E "^$service " "$here/images.txt") || die "images.txt has no entry for $service"
      echo "  $line"
      [ "${3:-}" != --download ] || get_image "$service"
    done
    models | while read -r name size licence sum url; do
      echo "  model $name $size, $licence"
      [ "${3:-}" != --download ] || get_model "$name" "$sum" "$url"
    done
    [ $# = 3 ] || echo "sizes are compressed downloads; add --download to fetch them" ;;
  run)
    run
    results || true
    echo "results are in $LAB_DIR/out" ;;
  check)
    run
    status=0
    results || status=1
    for name in $(ls "$src/expected"); do
      cmp -s "$src/expected/$name" "$LAB_DIR/out/$name" && continue
      echo "  DIFF  expected/$name"
      diff "$src/expected/$name" "$LAB_DIR/out/$name" | head -20 || true
      status=1
    done
    [ $status = 0 ] && echo "$lab: all checks passed and every expected file matches"
    exit $status ;;
  break)
    status=0
    for fault in $known; do
      echo "$lab with fault: $fault"
      run "$fault"
      results || true
      sed 1d "$LAB_DIR/out/checks.csv" | awk -F, '$2 != "PASS" {print $1}' | sort > "$LAB_DIR/out/failed.txt"
      if sort "$src/breaks/$fault/must-fail.txt" | cmp -s - "$LAB_DIR/out/failed.txt"; then
        echo "  caught by exactly the checks that should catch it"
      else
        echo "  MISMATCH: these checks should have failed, and no others:"
        cat "$src/breaks/$fault/must-fail.txt"
        status=1
      fi
    done
    exit $status ;;
  open)
    if [ -f "$src/open.txt" ]; then # "service port": run the lab, then leave that service's page open
      read -r page port < "$src/open.txt"
      is_slug "$page" || die "open.txt: bad service name"
      case $port in '' | *[!0-9]*) die "open.txt: bad port" ;; esac
      prepare
      steps "$LAB_DIR" > "$LAB_DIR/.steps"
      trap down EXIT
      run_steps
      DESK_TO=$page:$port DESK_PORT=$port
      dc up -d --wait --no-deps --pull never desk
      trap - EXIT
      echo "$page is ready at http://localhost:$port and has no internet access."
      echo "When you finish: sh low-code/lab.sh stop $lab"
      exit 0
    fi
    [ -d "$src/workflow" ] || die "$lab has no web page to open; its README says how to look inside"
    prepare
    extra=$(steps "$src" | sed -n 's/^up //p' | xargs)
    echo "starting n8n; this can take half a minute"
    steps "$LAB_DIR" > "$LAB_DIR/.steps"
    trap down EXIT # remove containers if a step or the editor fails to start
    run_steps flow # whatever the first flow needs, such as prepared data
    # shellcheck disable=SC2086
    dc up -d --wait --pull never $extra n8n-ui desk
    trap - EXIT
    echo "n8n is ready at http://localhost:5678 and has no internet access."
    echo "It asks for a local owner account: any made-up email will do. Download workflows you want to keep."
    echo "When you finish: sh low-code/lab.sh stop $lab" ;;
  stop)
    clean
    echo "$lab stopped; its containers, networks and scratch files are gone" ;;
esac
