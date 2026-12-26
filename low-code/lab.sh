#!/bin/sh
# Run a low-code lab. Needs Docker with Compose v2 and nothing else.
#
#   sh low-code/lab.sh list                    show the labs
#   sh low-code/lab.sh setup <lab>             show the images a lab needs and their download size
#   sh low-code/lab.sh setup <lab> --download  download them; no other command downloads anything
#   sh low-code/lab.sh run   <lab>             run it and print the results
#   sh low-code/lab.sh check <lab>             run it and compare with expected/
#   sh low-code/lab.sh break <lab> [<fault>]   inject a fault; the named checks must fail
#   sh low-code/lab.sh open  <lab>             open the workflow in n8n at http://localhost:5678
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
export LAB_DIR LAB_USER
project=aimlj-lc-$lab

dc() { docker compose --progress quiet --env-file /dev/null -p "$project" -f "$here/compose.yaml" "$@"; }

known_step() { # known_step verb "arguments": is this a step we know? Prefixes are checked too.
  case $1 in
    up | flow | sql | psql | node | opa | structurizr | kill) ;;
    kafka-topic | kafka-send | kafka-read) ;;
    fails) known_step "${2%% *}" "${2#* }" ;;
    save) rest=${2#* }; known_step "${rest%% *}" "${rest#* }" ;;
    *) die "steps.txt: unknown step '$1'" ;;
  esac
}
# Print "verb arguments" for each step. steps.txt is parsed, never executed by the shell.
steps() {
  while read -r verb args || [ -n "$verb" ]; do
    case $verb in '' | '#'*) continue ;; esac
    known_step "$verb" "$args"
    case $args in '' | *[!A-Za-z0-9_./\ -]* | *..* | -* | *' -'* | /* | *' /'*) die "steps.txt: unsafe arguments" ;; esac
    echo "$verb $args"
  done < "$1/steps.txt"
}
services() { # compose services this lab uses
  steps "$src" | while read -r verb args; do
    while [ "$verb" = fails ] || [ "$verb" = save ]; do # look behind the prefixes
      [ "$verb" = fails ] || args=${args#* }
      verb=${args%% *} args=${args#* }
    done
    case $verb in
      up) echo "$args" | tr ' ' '\n' ;;
      flow) echo n8n ;;
      sql) echo duckdb ;;
      node | opa | structurizr) echo "$verb" ;;
    esac
  done
  [ ! -d "$src/workflow" ] || printf 'n8n\nnode\n' # `open` needs the editor and its port forwarder
}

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
    opa | structurizr | node) once "$verb" "$@" ;;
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
    for service in $(services | sort -u); do
      line=$(grep -E "^$service " "$here/images.txt") || die "images.txt has no entry for $service"
      echo "  $line"
      [ "${3:-}" != --download ] || dc pull "$service"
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
    [ -d "$src/workflow" ] || die "$lab has no n8n workflow; its README says how to open its tools"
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
