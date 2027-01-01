#!/usr/bin/env bash
# Run the fast lane exactly as CI runs it.
#
# CI calls this same script (.github/workflows/ci.yml), so the local and remote
# invocations cannot drift. That drift is the thing this file exists to prevent:
# a hand-rolled `pytest tests/` differs from CI's command in flags (no timeout)
# and, before the config moved into pyproject.toml, in which config file it
# loaded.
#
# Extra arguments are forwarded to pytest, which is how CI adds --junitxml.
# Without one, every run writes its own JUnit report to
# ${TMPDIR:-/tmp}/allwell-test-reports/<lane>-last.xml (or $ALLWELL_TEST_REPORT)
# and prints the path on stderr: it names the failed tests, and the test each
# crashed xdist worker was running, even when the summary never printed.
#
#   scripts/test.sh                      # the fast lane
#   scripts/test.sh --nanowell           # the nanowell end-to-end lane
#   scripts/test.sh --nanowell-features  # the rest of the nanowell tests
#   scripts/test.sh --remote             # the remote / HPC tests
#   scripts/test.sh --ui                 # only the GUI layout / appearance tests
#   scripts/test.sh --no-ui              # the fast lane without them (what CI runs)
#   scripts/test.sh -k threshold         # a subset of it
#   scripts/test.sh tests/test_app_smoke.py -m ""   # one full-app file
#   scripts/test.sh --files-from LIST    # the test files LIST names, one per line; stops if it names none,
#                                        # or one that does not exist
#
# The fast lane (the default, and --no-ui) runs only what the change can reach,
# as scripts/change_scope.py classifies it against origin/main:
#   version-only  nothing runs (exit 0): only the __version__ line moved
#   docs-only     the docs lane: just the test files that read the documents
#   code          the whole lane
# ALLWELL_FULL_LANE=1 runs the whole lane whatever changed; CI sets it on every run whose
# plan selects nothing (an untested push to main, a dispatch, the full-ci label) and on every narrowed
# lane, to which it hands the files itself. Naming test files, or choosing another lane, is never narrowed.
#
# Every run is recorded as it goes (tests/_results_log.py): a line per test the moment it lands, and a memory
# sample every 30 s, in ${ALLWELL_TEST_RESULTS_DIR:-${TMPDIR:-/tmp}/allwell-test-reports}/<lane>-<commit>-<time>.*,
# never overwritten and kept through a killed run or a restarted container. Check on a run with
# `python scripts/lane_status.py`, which gives one verdict (RUNNING, HUNG, KILLED BY RESTART, DIED, DONE) and names
# the failures; finish one that did not end with `ALLWELL_RESUME=1 scripts/test.sh [lane]`, which runs only the test
# files no run at this commit settled, plus what the changes since can reach.
#
# Before pytest starts it prints how long the run is likely to take, from the recorded runs
# (scripts/run_estimate.py); and on a branch that changes the harness together with feature code it warns that every
# lane runs whole (scripts/change_scope.py --harness-warning). Neither ever stops a run.
#
# NOT covered here: the `slow` full-app tests. Each builds a real ReviewApp
# whose Qt objects are never reclaimed in-process (~40 MB/test), so a bulk run
# hangs or gets OOM-killed. Run those a file or two at a time, as the last
# example above shows. See ARCHITECTURE.md §10.4.
set -euo pipefail

called_from="$PWD"
cd "$(dirname "$0")/.."

# A list of test files that comes out empty must not become a run of the whole lane, which is what pytest and this
# script make of "no files": the run then reports on tests nobody asked about, and nothing says so. An empty argument
# (an unset variable in quotes) is the same mistake, except after -m and -k, where it means "no filter".
before=""
for arg in "$@"; do
    if [[ -z "$arg" && "$before" != -m && "$before" != -k ]]; then
        echo "scripts/test.sh: an argument is empty, so the files meant to run are missing. Nothing was run" >&2
        exit 2
    fi
    before="$arg"
done
LISTED=()
if [[ " $* " == *" --files-from"* ]]; then
    rest=()
    list=""
    while (( $# > 0 )); do
        case "$1" in
            --files-from)   list="${2:-}"; shift; (( $# > 0 )) && shift ;;
            --files-from=*) list="${1#*=}"; shift ;;
            --nanowell|--nanowell-features|--remote|--public-data|--gl|--ui|--no-ui)
                echo "scripts/test.sh: --files-from names the files to run, so $1 cannot be given with it" >&2
                exit 2 ;;
            *)              rest+=("$1"); shift ;;
        esac
    done
    [[ "$list" == /* || -z "$list" ]] || list="$called_from/$list"
    if [[ -z "$list" || ! -r "$list" ]]; then
        echo "scripts/test.sh: --files-from: cannot read '${list}'. Nothing was run" >&2
        exit 2
    fi
    while IFS= read -r f || [[ -n "$f" ]]; do
        f="${f%$'\r'}"
        [[ -z "${f// /}" ]] && continue
        if [[ ! -f "${f%%::*}" ]]; then
            echo "scripts/test.sh: --files-from: $list names '$f', which does not exist. Nothing was run" >&2
            exit 2
        fi
        LISTED+=("$f")
    done < "$list"
    if (( ${#LISTED[@]} == 0 )); then
        echo "scripts/test.sh: --files-from: $list names no test file. Nothing was run" >&2
        exit 2
    fi
    echo "scripts/test.sh: running the ${#LISTED[@]} test file(s) $list names" >&2
    set -- "${LISTED[@]}" "${rest[@]+"${rest[@]}"}"
fi

# A branch that changes the harness and feature code together runs every lane whole on every round: say so first.
if [[ -f scripts/change_scope.py ]]; then
    python scripts/change_scope.py --harness-warning > /dev/null || true
fi

# Qt must not look for a display; matplotlib must not look for a GUI backend.
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
export MPLBACKEND="${MPLBACKEND:-Agg}"

# Test in the fonts CI tests in. The Claude Code web container maps sans-serif to Inter (a fontconfig rule,
# /etc/fonts/conf.d/56-prefer-inter.conf) and carries a site matplotlibrc that draws in Inter; CI's runner and a
# user's machine have neither, so Qt and matplotlib draw in DejaVu Sans, which is wider and taller. A layout test that
# measures text then passed here and failed in CI, again and again. So where that rule exists, a run gets a fontconfig
# without it (and without 51-local.conf) and an empty matplotlibrc, unless the caller chose its own (FONTCONFIG_FILE, or
# a MATPLOTLIBRC other than the container's /etc/matplotlib, which its environment sets) or asks for the site fonts with
# ALLWELL_SITE_FONTS=1.
# A run that chooses its own markers (-m "", the full-app and slow-lane files) keeps Inter: the slow-lane workflow
# installs Inter and prefers it (slow-lane.yml), and the phone snapshot baseline was recorded in it.
own_markers=""
for arg in "$@"; do [[ "$arg" == -m* ]] && own_markers=1; done
# The copy is built in a directory of its own and renamed into place whole, so two runs starting together never read
# each other's half-written conf.d; it is keyed on the site's conf.d listing, so a changed container gets a fresh copy.
if [[ -f /etc/fonts/conf.d/56-prefer-inter.conf && -f /etc/fonts/fonts.conf && -z "${ALLWELL_SITE_FONTS:-}" \
      && -z "$own_markers" ]]; then
    fonts_key="$(ls /etc/fonts/conf.d | cksum | cut -d' ' -f1)"
    ci_fonts="${TMPDIR:-/tmp}/allwell-ci-fonts-$fonts_key"
    if [[ ! -f "$ci_fonts/fonts.conf" ]]; then
        building="$(mktemp -d "${TMPDIR:-/tmp}/allwell-ci-fonts-build.XXXXXX")"
        mkdir -p "$building/conf.d" "$building/mpl"
        for f in /etc/fonts/conf.d/*.conf; do
            case "$(basename "$f")" in 56-prefer-inter.conf|51-local.conf) ;; *) cp "$f" "$building/conf.d/" ;; esac
        done
        sed "s#<include ignore_missing=\"yes\">conf.d</include>#<include ignore_missing=\"yes\">$ci_fonts/conf.d</include>#" \
            /etc/fonts/fonts.conf > "$building/fonts.conf"
        : > "$building/mpl/matplotlibrc"
        mv -T "$building" "$ci_fonts" 2>/dev/null || rm -rf "$building"     # another run got there first: use its copy
    fi
    export FONTCONFIG_FILE="${FONTCONFIG_FILE:-$ci_fonts/fonts.conf}"
    if [[ -z "${MATPLOTLIBRC:-}" || "${MATPLOTLIBRC%/}" == /etc/matplotlib ]]; then
        export MATPLOTLIBRC="$ci_fonts/mpl"
    fi
    echo "scripts/test.sh: fonts as in CI (DejaVu Sans); ALLWELL_SITE_FONTS=1 keeps this container's Inter" >&2
fi

# Coverage is opt-in (ALLWELL_COVERAGE=1), so the default run — which is the gate
# for every push and is run many times a day — pays nothing for it. Both lanes
# read the same variable and write parallel-mode data files that
# scripts/coverage.sh combines; measuring one lane alone reports every
# full-app-only module as dead, which is worse than not measuring at all.
COV=()
if [[ -n "${ALLWELL_COVERAGE:-}" ]]; then
    COV=(--cov --cov-report=)
    # A data file of this lane's own, for two reasons that both cost a whole
    # measurement when they bite. Neither is theoretical; both were reproduced.
    #
    # Left on the default name, this lane writes plain `.coverage` — pytest-cov
    # combines its parallel files at session end and saves under the base name.
    # `coverage combine` then globs `<data_file>.*`, which never matches
    # `.coverage` itself, so the slow lane's `.coverage.slow-*` files combine
    # *without* it and overwrite it. Measured: a module the fast lane covers
    # reported 0% after the documented fast-then-slow-then-combine sequence,
    # and `coverage combine` said "Combined 1 file".
    #
    # Worse in the other order. pytest-cov calls `Coverage.erase()` at session
    # start, and in parallel mode that globs `<data_file>.*` and unlinks every
    # match — so a fast lane run after the slow one deletes every
    # `.coverage.slow-*` on disk. Hours of work gone, and `coverage.sh` then
    # reports the fast lane alone with nothing saying the rest is missing.
    #
    # Under its own name the lane can neither be skipped by the combine nor
    # erase anything but its own files, and run order genuinely stops mattering.
    export COVERAGE_FILE="${COVERAGE_FILE:-.coverage.fast}"
fi

# Parallel by default (pytest-xdist): one worker per CPU, each test FILE kept on one worker
# (``--dist loadfile``) so module-scoped fixtures are built once and tests that run in order
# within a file still do. ALLWELL_TEST_WORKERS=0 runs serially — the right setting for
# ``--durations`` profiling, which a parallel run reports per worker; any other number sets the
# worker count. A run the gate below calls heavy or light takes its count from there instead of the CPUs, when none was
# set. Without xdist installed the lane runs serially, as it always did.
#
# Two lanes share this script. The default is the fast lane. `--nanowell` runs the nanowell
# end-to-end files instead (tests/_lanes.py NANOWELL_E2E_FILES: rendered tiles through the real
# detection, about 1,075 s of work), which CI runs as a job of its own beside the fast lane. That
# lane distributes by test (`--dist load`) rather than by file: one of its files is 475 s, and kept
# on one worker it would set the lane's wall time. `--nanowell-features`, `--remote`, `--public-data` and `--gl` run the
# other gated rosters (tests/_lanes.py); preflight and CI run each only when
# `scripts/lane_needed.py` says the change can reach them, and CI runs them whole when it selects
# nothing. The GUI layout and
# appearance files (UI_LANE_FILES) are part of the local fast lane but not of CI's: CI passes
# `--no-ui` to leave them out, and `--ui` runs them alone.
# Naming test files on the command line selects
# them whichever lane they belong to, so `scripts/test.sh tests/test_nanowell_run.py` runs it.
FAST="not slow and not nanowell_e2e and not nanowell_feature and not remote_lane and not public_data and not gl_lane"
MARK="$FAST"
DIST=loadfile
LANE_NAME=fast
case "${1:-}" in
    --nanowell)          shift; MARK="nanowell_e2e and not slow"; DIST=load; LANE_NAME=nanowell ;;
    --nanowell-features) shift; MARK="nanowell_feature and not slow"; LANE_NAME=nanowell-features ;;
    --remote)            shift; MARK="remote_lane and not slow"; LANE_NAME=remote ;;
    --public-data)       shift; MARK="public_data and not slow"; LANE_NAME=public-data ;;
    --gl)                shift; MARK="gl_lane and not slow"; LANE_NAME=gl ;;
    --ui)                shift; MARK="ui_lane and not slow"; LANE_NAME=ui ;;
    --no-ui)             shift; MARK="$FAST and not ui_lane"; LANE_NAME=no-ui ;;
    *)
        for arg in "$@"; do
            if [[ "$arg" == tests/* || "$arg" == *.py || "$arg" == *.py::* ]]; then
                MARK="not slow"
                LANE_NAME=files
                break
            fi
        done ;;
esac

# Narrow a gated lane to the test files the change can reach (scripts/lane_needed.py <gate> --files):
# the files a changed definition reaches through its importers, or the whole lane when the change
# touches what every test receives (a harness file, the pytest configuration, a conftest hook). A
# lane nothing can reach runs nothing. Naming test files, or ALLWELL_FULL_LANE=1, runs exactly what
# was asked; CI sets ALLWELL_FULL_LANE on every run whose plan selects nothing (an untested push
# to main, a dispatch, the full-ci label) and on every narrowed lane, whose file list it hands to pytest itself.
# Hand pytest a selection as a file rather than as arguments. pytest collects a named file's directory again
# for every argument, which cost 142 s for 1,155 files against 12 s for the whole of tests/, paid again by each
# xdist worker; with --lane-files it walks tests/ (testpaths) once and the tests/_lane_files.py plugin
# skips every test file the selection leaves out. The file stays in TMPDIR: pytest is exec-ed and reads it
# through the run, so there is no shell left to remove it.
LANE_ARGS=()
narrow_to_selected() {
    LANE_FILES=$(mktemp "${TMPDIR:-/tmp}/allwell-lane-files.XXXXXX")
    printf '%s\n' "${SELECTED[@]}" > "$LANE_FILES"
    # One word: as two, pytest reads the path as a test argument before the plugin has declared the option.
    LANE_ARGS=(-p tests._lane_files "--lane-files=$LANE_FILES")
}

# ALLWELL_RESUME=1: run only what the recorded runs of this lane left unsettled (scripts/lane_status.py --unsettled):
# the files holding a test no run at this commit passed, plus what the changes since the last run can reach. It
# replaces the narrowing below; with nothing recorded to resume from, the lane runs as it would have.
# A long list goes to pytest as a file too, unless it names single tests, which the plugin does not read.
if (( ${#LISTED[@]} > 20 )) && [[ "${LISTED[*]}" != *::* ]]; then
    set -- "${rest[@]+"${rest[@]}"}"
    SELECTED=("${LISTED[@]}")
    narrow_to_selected
fi

RESUMED=""
if [[ -n "${ALLWELL_RESUME:-}" ]]; then
    SELECTED=()
    status=0
    while IFS= read -r f; do [[ -n "$f" ]] && SELECTED+=("$f"); done \
        < <(python scripts/lane_status.py --lane "$LANE_NAME" --unsettled && echo "__status=0" || echo "__status=$?")
    last=$(( ${#SELECTED[@]} - 1 ))
    status="${SELECTED[$last]#__status=}"
    unset "SELECTED[$last]"
    if [[ "$status" == "3" ]]; then
        echo "scripts/test.sh: every test of the $LANE_NAME lane is settled at this commit — nothing to resume" >&2
        exit 0
    elif [[ "$status" == "0" && "${SELECTED[*]:-}" == "ALL" ]]; then
        echo "scripts/test.sh: resuming the $LANE_NAME lane: the changes since its last run reach all of it" >&2
        RESUMED=1
    elif [[ "$status" == "0" ]]; then
        echo "scripts/test.sh: resuming the $LANE_NAME lane: ${#SELECTED[@]} test files left unsettled" \
             "(scripts/lane_status.py --lane $LANE_NAME --unsettled lists them)" >&2
        RESUMED=1
        narrow_to_selected
    else
        echo "scripts/test.sh: no run of the $LANE_NAME lane to resume from — running it as usual" >&2
    fi
fi

GATE=""
case "$MARK" in
    "nanowell_e2e and not slow")     GATE=nanowell-e2e ;;
    "nanowell_feature and not slow") GATE=nanowell-features ;;
    "remote_lane and not slow")      GATE=remote ;;
    "public_data and not slow")      GATE=public-data ;;
    "gl_lane and not slow")          GATE=gl ;;
esac
if [[ -n "$GATE" && -z "${ALLWELL_FULL_LANE:-}" && -z "$RESUMED" ]]; then
    NAMED=""
    for arg in "$@"; do
        if [[ "$arg" == tests/* || "$arg" == *.py || "$arg" == *.py::* ]]; then NAMED=1; break; fi
    done
    if [[ -z "$NAMED" ]]; then
        SELECTED=()   # read line by line, not with mapfile: macOS still ships bash 3.2
        status=0
        while IFS= read -r f; do [[ -n "$f" ]] && SELECTED+=("$f"); done \
            < <(python scripts/lane_needed.py "$GATE" --files && echo "__status=0" || echo "__status=$?")
        last=$(( ${#SELECTED[@]} - 1 ))
        status="${SELECTED[$last]#__status=}"
        unset "SELECTED[$last]"
        if [[ "$status" == "3" ]]; then   # lane_needed.SKIP; any other failure runs the lane whole
            echo "scripts/test.sh: nothing this change touches reaches the $GATE lane — no tests to run" \
                 "(ALLWELL_FULL_LANE=1 runs it anyway)" >&2
            exit 0
        elif [[ "$status" != "0" || "${SELECTED[*]:-}" == "ALL" || ${#SELECTED[@]} -eq 0 ]]; then
            echo "scripts/test.sh: running the whole $GATE lane" >&2
        else
            echo "scripts/test.sh: running the ${#SELECTED[@]} $GATE test files this change can reach" \
                 "(ALLWELL_FULL_LANE=1 runs the whole lane; scripts/lane_needed.py $GATE says why)" >&2
            narrow_to_selected
        fi
    fi
fi

# A gated lane that runs whole still hands pytest its roster (tests/_lanes.py). Every xdist worker collects for
# itself, so without this each of them imports all of tests/ to keep a few dozen files, which took over a minute
# of every gated job on CI before its first test. A roster that cannot be read leaves pytest to collect everything.
if [[ -n "$GATE" && ${#LANE_ARGS[@]} -eq 0 ]]; then
    NAMED=""
    for arg in "$@"; do
        if [[ "$arg" == tests/* || "$arg" == *.py || "$arg" == *.py::* ]]; then NAMED=1; break; fi
    done
    if [[ -z "$NAMED" ]]; then
        SELECTED=()
        while IFS= read -r f; do [[ -n "$f" ]] && SELECTED+=("$f"); done \
            < <(python -c 'import sys; sys.path.insert(0, "tests"); import _lanes
for roster in _lanes.GATES[sys.argv[1]][0]:
    print(*(f"tests/{name}" for name in roster), sep="\n")' "$GATE")
        if (( ${#SELECTED[@]} > 0 )); then narrow_to_selected; fi
    fi
fi

# Narrow the fast lane to what the change can reach (scripts/change_scope.py). Only the default lane
# and --no-ui are narrowed, and only when no test files were named: a run that names its files, or
# asks for another lane, gets exactly what it asked for.
if [[ -z "${ALLWELL_FULL_LANE:-}" && -z "$RESUMED" && ( "$MARK" == "$FAST" || "$MARK" == "$FAST and not ui_lane" ) ]]; then
    SCOPE=$(python scripts/change_scope.py) || SCOPE=code   # a classifier that fails runs everything
    case "$SCOPE" in
        version-only)
            echo "scripts/test.sh: only the version number changed — no tests to run" \
                 "(ALLWELL_FULL_LANE=1 runs the fast lane anyway)" >&2
            exit 0 ;;
        docs-only)
            DOCS_TESTS=()   # read line by line, not with mapfile: macOS still ships bash 3.2
            while IFS= read -r f; do [[ -n "$f" ]] && DOCS_TESTS+=("$f"); done \
                < <(python scripts/change_scope.py --docs-tests)
            echo "scripts/test.sh: documentation-only change — running the docs lane" \
                 "(${#DOCS_TESTS[@]} files; ALLWELL_FULL_LANE=1 runs the whole fast lane)" >&2
            # The docs lane crosses rosters (a gated or UI file that reads a document runs here too), so
            # its marker keeps only the slow exclusion — and CI's --no-ui exclusion when it was asked for.
            # An empty docs lane (nothing reads the documents) leaves the whole lane to run.
            if (( ${#DOCS_TESTS[@]} > 0 )); then
                if [[ "$MARK" == "$FAST" ]]; then MARK="not slow"; else MARK="not slow and not ui_lane"; fi
                set -- "${DOCS_TESTS[@]}" "$@"
            fi ;;
        code)
            # A code change runs the fast-lane files it can reach (scripts/lane_needed.py fast --files): what a
            # changed definition reaches through its importers, plus every file that reads the whole tree, walks
            # the repository, imports by a computed name or reads a changed document, which run on every change.
            # Naming test files runs exactly those; ALLWELL_FULL_LANE=1 runs the whole lane.
            NAMED=""
            for arg in "$@"; do
                if [[ "$arg" == tests/* || "$arg" == *.py || "$arg" == *.py::* ]]; then NAMED=1; break; fi
            done
            if [[ -z "$NAMED" ]]; then
                SELECTED=()
                while IFS= read -r f; do [[ -n "$f" ]] && SELECTED+=("$f"); done \
                    < <(python scripts/lane_needed.py fast --files && echo "__status=0" || echo "__status=$?")
                last=$(( ${#SELECTED[@]} - 1 ))
                status="${SELECTED[$last]#__status=}"
                unset "SELECTED[$last]"
                if [[ "$status" == "3" ]]; then   # lane_needed.SKIP; any other failure runs the lane whole
                    echo "scripts/test.sh: nothing this change touches reaches a fast-lane test — no tests to run" \
                         "(ALLWELL_FULL_LANE=1 runs the lane anyway)" >&2
                    exit 0
                elif [[ "$status" != "0" || "${SELECTED[*]:-}" == "ALL" || ${#SELECTED[@]} -eq 0 ]]; then
                    echo "scripts/test.sh: running the whole fast lane" >&2
                else
                    echo "scripts/test.sh: running the ${#SELECTED[@]} fast-lane test files this change can reach" \
                         "(ALLWELL_FULL_LANE=1 runs the whole lane; scripts/lane_needed.py fast says why)" >&2
                    narrow_to_selected
                fi
            fi ;;
    esac
fi

# One BLAS thread per process. numpy and scipy otherwise start one per CPU inside every xdist worker, and on a lane that
# already fills the CPUs those threads mostly wait on each other: one nanowell detection used 3.9-4.2 s of CPU with
# them and 1.9-2.0 s without, and finished no later. OMP_NUM_THREADS is left alone, because the app reads it to size
# its own thread pools (pipeline/nanowell_parallel.py). A count of the caller's own wins.
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"

XDIST=()
workers="${ALLWELL_TEST_WORKERS:-auto}"
if [[ "$workers" != "0" ]] && python -c "import xdist" 2>/dev/null; then
    XDIST=(-n "$workers" --dist "$DIST")
fi
# The worker count this run will have, for the gate, its record and its estimate; a -n of the caller's own wins. A count
# set by hand is kept; one that is not may be changed by the gate below.
nworkers=1
hand_set="${ALLWELL_TEST_WORKERS:-}"
[[ "$hand_set" == auto ]] && hand_set=""
if (( ${#XDIST[@]} > 0 )); then
    nworkers="$workers"
    prev=""
    for arg in "$@"; do
        [[ "$prev" == -n || "$prev" == --numprocesses ]] && nworkers="$arg" && hand_set="$arg"
        [[ "$arg" == -n?* ]] && nworkers="${arg#-n}" && hand_set="$nworkers"
        [[ "$arg" == --numprocesses=* ]] && nworkers="${arg#*=}" && hand_set="$nworkers"
        prev="$arg"
    done
    [[ "$nworkers" == auto ]] && nworkers=$(nproc 2> /dev/null || echo 4)
    [[ "$nworkers" =~ ^[1-9][0-9]*$ ]] || nworkers=1
fi

# A container-wide gate, so test runs started side by side (several agents, a coordinator, a person) cannot together
# take the container past its memory and have the kernel kill one of them, and so heavy runs follow one another with
# every free slot each rather than overlap with one each: whole fast lanes run at one worker beside other lanes took 60
# to 100 minutes where one alone takes about 4. Four slots; a slot is one xdist worker, and a run starts only when
# ALLWELL_TEST_GATE_MIN_MB (4,000) plus 1,500 MB per slot it takes is free: the measured peak of a lane worker is about
# 2.7 GB, of a one-worker full-app file about 2. What a run takes follows its size (scripts/run_estimate.py --size):
#   heavy     any lane (the fast one, a gated one, or what the change reaches of it, past three files), or over 5,000
#             tests. It waits its turn (one heavy run at a time), then takes every slot that is free, at least two, and
#             no more than the CPUs or the memory allow, and runs that many workers.
#   light     up to three test files: one slot and one worker.
#   ordinary  anything else: one slot per worker, the CPU count unless told otherwise.
# A worker count set by hand (ALLWELL_TEST_WORKERS, or -n) wins for a light or ordinary run, which takes that many
# slots, never more than four. A heavy run ignores it and says so: whole lanes started with two workers took 40 to 55
# minutes where four workers took 20 to 25. ALLWELL_TEST_WORKERS_WHY="<reason>" keeps the count (a --durations profile,
# which needs 0; a container short of memory), and the run still waits its turn. The every-page tour takes two, since it renders three cases at a time in
# subprocesses. A one-slot run that finds every slot taken while a heavy run is going takes a fifth, spare slot, so a
# few files need not wait for a whole lane.
# The slots, the heavy runs' turn and the spare are flock locks on files under ALLWELL_TEST_GATE_DIR, held on file
# descriptors 4 to 9, which survive the exec below, so they are freed exactly when this run's pytest ends, however it
# ends. A run started by another run (a harness test driving this script) inherits ALLWELL_TEST_GATE_HELD and passes
# straight through: waiting for a slot its parent holds would never end. ALLWELL_TEST_GATE=0 turns the gate off.
overruled=""
if [[ "${ALLWELL_TEST_GATE:-1}" != "0" && -z "${ALLWELL_TEST_GATE_HELD:-}" ]] && command -v flock > /dev/null; then
    gate_dir="${ALLWELL_TEST_GATE_DIR:-${TMPDIR:-/tmp}/allwell-test-gate}"
    gate_min_mb="${ALLWELL_TEST_GATE_MIN_MB:-4000}"
    mkdir -p "$gate_dir"
    size=ordinary
    if [[ -f scripts/run_estimate.py ]]; then
        size_args=(--size --lane "$LANE_NAME")
        [[ -n "${LANE_ARGS[*]:-}" ]] && size_args+=(--files-from "$LANE_FILES")
        size=$(python scripts/run_estimate.py "${size_args[@]}" -- "$@") || size=ordinary
    fi
    if [[ "$size" == heavy && -n "$hand_set" ]]; then
        if [[ -n "${ALLWELL_TEST_WORKERS_WHY:-}" ]]; then
            echo "scripts/test.sh: $hand_set worker(s), as set by hand: $ALLWELL_TEST_WORKERS_WHY" >&2
        elif python -c "import xdist" 2>/dev/null; then
            echo "scripts/test.sh: ignoring the worker count set by hand ($hand_set): a heavy run takes every free slot" \
                 "(ALLWELL_TEST_WORKERS_WHY=\"<reason>\" keeps the count)" >&2
            hand_set=""
            nworkers=$(nproc 2> /dev/null || echo 4)
            XDIST=(-n "$nworkers" --dist "$DIST")
            overruled=1
        fi
    fi
    least=$nworkers
    [[ -z "$hand_set" && "$size" == light ]] && least=1
    for arg in "$@"; do
        [[ "$arg" == *test_every_page_renders* ]] && (( least < 2 )) && least=2
    done
    (( least > 4 )) && least=4
    want=$least
    [[ -z "$hand_set" && "$size" == heavy ]] && least=$(( want < 2 ? want : 2 ))
    gets="$want slot(s)"
    [[ "$size" == heavy && -z "$hand_set" ]] && gets="every free slot, $least to $want, with a worker for each"

    turn=""
    [[ "$size" == heavy ]] || turn=none
    waited=0
    while :; do
        free_mb=$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo 2> /dev/null || echo 999999)
        if [[ -z "$turn" ]]; then
            exec 9> "$gate_dir/heavy"
            if flock -n 9; then turn=mine; else exec 9>&-; fi
        fi
        got=()
        why="another heavy run is going, and they run one at a time"
        if [[ -n "$turn" ]]; then
            fits=$(( (free_mb - gate_min_mb) / 1500 ))
            why="${free_mb} MB is free, and $least slot(s) need $(( gate_min_mb + 1500 * least ))"
            if (( fits >= least )); then
                for n in 1 2 3 4; do
                    (( ${#got[@]} == want || ${#got[@]} == fits )) && break
                    fd=$((4 + n))
                    eval "exec $fd> \"\$gate_dir/slot$n\""
                    if flock -n "$fd"; then got+=("$fd"); else eval "exec $fd>&-"; fi
                done
                (( ${#got[@]} >= least )) && break
                why="${#got[@]} of 4 slots free, and it needs $least"
                for fd in "${got[@]+"${got[@]}"}"; do
                    eval "exec $fd>&-"
                done
                # Every slot taken, by a heavy run among others: a one-slot run has the spare.
                if [[ "$turn" == none ]] && (( want == 1 )) && [[ -f "$gate_dir/heavy" ]] \
                        && ! flock -n "$gate_dir/heavy" true; then
                    exec 4> "$gate_dir/spare"
                    if flock -n 4; then got=(spare); break; fi
                    exec 4>&-
                fi
            fi
        fi
        (( waited % 60 == 0 )) && echo "scripts/test.sh: waiting ($size run): $why. It will get $gets" >&2
        sleep 5
        waited=$((waited + 5))
    done
    export ALLWELL_TEST_GATE_HELD=1
    if [[ -z "$hand_set" && "$size" != ordinary ]] && (( ${#XDIST[@]} > 0 )); then
        nworkers=1
        [[ "$size" == heavy ]] && nworkers=${#got[@]}
        XDIST=(-n "$nworkers" --dist "$DIST")
    fi
    if [[ "${got[0]}" == spare ]]; then
        echo "scripts/test.sh: the spare test slot taken, beside a heavy run ($size run, $nworkers worker(s))" >&2
    else
        echo "scripts/test.sh: test slots taken (${#got[@]} of 4; $size run, $nworkers worker(s))" >&2
    fi
fi

# An overruled -n stands later on pytest's command line than the count above and would win there, so the count is said
# again at the end.
LAST=()
[[ -n "$overruled" ]] && LAST=(-n "$nworkers")

# Every run writes a JUnit report, so a run whose summary never printed still names what failed. A worker
# that crashes is recorded there as a failure of the test it was running ("worker 'gw0' crashed while
# running …"), and a pytest INTERNALERROR or a run stopped with Ctrl-C can leave no summary in the log at
# all. The report goes outside the repository, one file per lane, overwritten by that lane's next run;
# ALLWELL_TEST_REPORT names another path. A --junitxml of the caller's own (CI passes one) wins.
REPORT=()
OWN_REPORT=""
for arg in "$@"; do
    [[ "$arg" == --junitxml* || "$arg" == --junit-xml* ]] && OWN_REPORT=1
done
# A run started from inside a test (the harness's own tests drive this script against a stand-in repository) writes
# no report of its own unless it is given ALLWELL_TEST_REPORT: at the shared path it overwrote the report of the
# lane that was running it. pytest sets PYTEST_CURRENT_TEST for the length of each test, and a subprocess inherits it.
if [[ -z "$OWN_REPORT" && -n "${PYTEST_CURRENT_TEST:-}" && -z "${ALLWELL_TEST_REPORT:-}" ]]; then
    OWN_REPORT=nested
fi
if [[ -z "$OWN_REPORT" ]]; then
    report="${ALLWELL_TEST_REPORT:-${TMPDIR:-/tmp}/allwell-test-reports/$LANE_NAME-last.xml}"
    mkdir -p "$(dirname "$report")"
    REPORT=("--junitxml=$report")
    echo "scripts/test.sh: JUnit report -> $report" >&2
fi

# The run's record (tests/_results_log.py, read by scripts/lane_status.py): written unless this is a run started from
# inside a test, as the JUnit report above is, or a stand-in repository with no plugin to write it.
RESULTS=()
if [[ -f tests/_results_log.py && ( -z "${PYTEST_CURRENT_TEST:-}" || -n "${ALLWELL_TEST_RESULTS_DIR:-}" ) ]]; then
    results_dir="${ALLWELL_TEST_RESULTS_DIR:-${TMPDIR:-/tmp}/allwell-test-reports}"
    mkdir -p "$results_dir"
    sha=$(git rev-parse --short HEAD 2>/dev/null || echo none)
    dirty=0
    [[ -n "$(git status --porcelain --untracked-files=no 2>/dev/null)" ]] && dirty=1
    stem="$results_dir/$LANE_NAME-$sha-$(date -u +%Y%m%dT%H%M%SZ)"
    export ALLWELL_TEST_RESULTS="$stem"
    export ALLWELL_TEST_RESULTS_HEAD="lane=$LANE_NAME commit=$sha dirty=$dirty workers=$nworkers"
    RESULTS=(-p tests._results_log)
    echo "scripts/test.sh: results -> $stem.results (python scripts/lane_status.py reads them)" >&2
    # Memory every 30 s for as long as pytest runs (exec keeps this shell's pid), so a run that may have brought the
    # container down says so: free memory, and the resident size of pytest and each of its workers. Linux only; its
    # output goes nowhere, so a caller piping this script's output is not held open by the sampler's sleep, and it closes
    # the gate's descriptors, or it would hold this run's slots for up to 30 s after the run ended.
    if [[ -r /proc/meminfo ]]; then
        (
            runner=$$
            while kill -0 "$runner" 2>/dev/null; do
                {
                    printf '%s ' "$(date -u +%H:%M:%S)"
                    awk '/^MemAvailable/ {printf "available_mb=%d ", $2 / 1024}' /proc/meminfo
                    printf 'rss_mb='
                    ps -o rss= -p "$runner" --ppid "$runner" 2>/dev/null \
                        | awk '{printf "%s%d", (NR > 1 ? "," : ""), $1 / 1024} END {print ""}'
                } >> "$stem.mem"
                sleep 30
            done
        ) > /dev/null 2>&1 4>&- 5>&- 6>&- 7>&- 8>&- 9>&- &
    fi
fi

# How long this is likely to take, from the recorded runs of this lane: the files the lane was narrowed to, or the
# files named, or the whole lane. It only prints.
if [[ -f scripts/run_estimate.py ]]; then
    estimate_args=(--lane "$LANE_NAME" --workers "$nworkers")
    [[ -n "${LANE_ARGS[*]:-}" ]] && estimate_args+=(--files-from "$LANE_FILES")
    python scripts/run_estimate.py "${estimate_args[@]}" -- "$@" || true
fi

# Every run gets a base temp directory of its own. Left to pytest, every run in the container draws a numbered
# directory from one shared pool (/tmp/pytest-of-<user>/pytest-<N>), and nothing marks which run owns which: a worker
# that cleared pytest-15* and pytest-16* to free disk took the directory of a reviewer's every-page run that was still
# going, which then wrote into deleted files and reported nothing useful. Here the directory is named after this run's
# pid (exec keeps it), so a cleanup can tell a live run's directory from a dead one's, and the ones whose run has
# ended are removed at the next start, keeping the newest three for reading after a failure. A --basetemp of the
# caller's own wins; a run started from inside a test keeps pytest's default, as it does for the JUnit report.
BASETEMP=()
OWN_BASETEMP=""
for arg in "$@"; do
    [[ "$arg" == --basetemp* ]] && OWN_BASETEMP=1
done
if [[ -z "$OWN_BASETEMP" && -z "${PYTEST_CURRENT_TEST:-}" ]]; then
    bt_root="${ALLWELL_TEST_TEMP_ROOT:-${TMPDIR:-/tmp}/aw-bt}"
    mkdir -p "$bt_root"
    # Directories are <lane>-<pid>; one whose pid is no longer running belongs to a finished run.
    dead=()
    while IFS= read -r dir; do
        pid="${dir##*-}"
        [[ "$pid" =~ ^[0-9]+$ ]] || continue
        kill -0 "$pid" 2>/dev/null || dead+=("$dir")
    done < <(ls -1dt "$bt_root"/*-* 2>/dev/null)
    for dir in "${dead[@]:3}"; do
        rm -rf -- "$dir"
    done
    basetemp="$bt_root/$LANE_NAME-$$"
    rm -rf -- "$basetemp"
    BASETEMP=("--basetemp=$basetemp")
    echo "scripts/test.sh: temp -> $basetemp (this run's own)" >&2
fi

exec python -m pytest -m "$MARK" -q \
    "${LANE_ARGS[@]+"${LANE_ARGS[@]}"}" \
    "${BASETEMP[@]+"${BASETEMP[@]}"}" \
    "${RESULTS[@]+"${RESULTS[@]}"}" \
    "${REPORT[@]+"${REPORT[@]}"}" \
    "${XDIST[@]+"${XDIST[@]}"}" \
    --timeout=90 --timeout-method=signal \
    "${COV[@]+"${COV[@]}"}" \
    "$@" "${LAST[@]+"${LAST[@]}"}"
