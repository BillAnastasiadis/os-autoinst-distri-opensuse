#!/usr/bin/python3
"""Run SAPHanaSR-tester cases in sequence and write a JUnit report.

The script starts SAPHanaSR-testCluster one time for each case. It needs
SAPHanaSR-tester on this machine and SSH access to the cluster nodes. It does
not change the configuration of the cluster.

The script uses only the Python standard library and must support Python 3.6,
which is /usr/bin/python3 on SLE 15.

Exit codes: 0 all the cases passed, 1 a case did not pass, 2 the run did not
start (wrong option or missing file).
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from xml.sax.saxutils import quoteattr

TESTER = "SAPHanaSR-testCluster"
REPORT = "junit-saphanasr-tester.xml"
# Results of a case that the tester did not end.
TIMEOUT = "timeout"
INTERRUPTED = "interrupted"
# Seconds between SIGTERM and SIGKILL when the script stops the tester.
STOP_DELAY = 10


def log(message):
    """Print a message with the time."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


def interrupt(_signum, _frame):
    """Stop the run: this is the handler of Ctrl-C and of SIGTERM.

    Ignore more signals, so that they cannot stop the cleanup. For example,
    the command 'timeout' sends SIGTERM two times.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise KeyboardInterrupt


def create_parser():
    """Return the parser of the command line."""
    parser = argparse.ArgumentParser(
        description="Run SAPHanaSR-tester cases in sequence and write a JUnit report."
    )
    parser.add_argument(
        "--config",
        metavar="FILE",
        help="JSON file with values for the options below. A key is an option name"
        " with '_' in place of '-'. An option on the command line has priority.",
    )
    parser.add_argument(
        "--nodes",
        nargs="+",
        default=[],
        metavar="NODE",
        help="names of the cluster nodes (required)",
    )
    parser.add_argument(
        "--cases",
        default="",
        help="comma-separated names of the cases, run in this sequence (required)",
    )
    parser.add_argument(
        "--user",
        default="",
        help="SSH user on the nodes (default: the default of the tester, root)",
    )
    parser.add_argument(
        "--sudo",
        action="store_true",
        help="the SSH user runs the commands on the nodes with sudo",
    )
    parser.add_argument(
        "--results-dir",
        default="/tmp/saphanasr-tester-results",
        metavar="DIR",
        help="directory where the tester runs and where all the result files are"
        " (default: %(default)s)",
    )
    parser.add_argument(
        "--properties",
        default="",
        metavar="FILE",
        help="properties file of the tester"
        " (default: properties.json in the results directory)",
    )
    parser.add_argument(
        "--tests-dir",
        default="/usr/share/SAPHanaSR-tester/json",
        metavar="DIR",
        help="directory of the case suites (default: %(default)s)",
    )
    parser.add_argument(
        "--suite",
        default="angi-ScaleUp",
        help="directory of the case files in the tests directory"
        " (default: %(default)s)",
    )
    parser.add_argument(
        "--case-timeout",
        type=int,
        default=3600,
        metavar="SEC",
        help="time limit for one case (default: %(default)s)",
    )
    parser.add_argument(
        "--pause",
        type=int,
        default=120,
        metavar="SEC",
        help="time between two cases (default: %(default)s)",
    )
    parser.add_argument(
        "--continue-on-fail",
        action="store_true",
        help="run the remaining cases after a case that did not pass",
    )
    return parser


def read_config(path, defaults):
    """Return the options of the config file.

    Raise OSError or ValueError if the file is not a JSON object that has
    only known options with values of the correct type.
    """
    with open(path, encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not isinstance(config, dict):
        raise ValueError("the content is not a JSON object")
    for key, value in config.items():
        if key not in defaults:
            raise ValueError(f"unknown key '{key}'")
        if type(value) is not type(defaults[key]):
            expected = type(defaults[key]).__name__
            raise ValueError(f"the value of '{key}' must have the type {expected}")
    return config


def parse_arguments(argv):
    """Return the options of the run.

    The values of the config file replace the defaults of the command line.
    The cases are a list. The paths are absolute, because the tester runs in
    the results directory.
    """
    parser = create_parser()
    args = parser.parse_args(argv)
    if args.config:
        defaults = vars(parser.parse_args([]))
        del defaults["config"]
        try:
            parser.set_defaults(**read_config(args.config, defaults))
        except (OSError, ValueError) as error:
            parser.error(f"config file {args.config}: {error}")
        args = parser.parse_args(argv)

    if not args.nodes:
        parser.error("no cluster nodes: use --nodes or the key 'nodes' of --config")
    args.cases = [case.strip() for case in args.cases.split(",")]
    if not all(args.cases) or len(set(args.cases)) != len(args.cases):
        parser.error("--cases needs a comma-separated list of different case names")
    if args.case_timeout <= 0 or args.pause < 0:
        parser.error("--case-timeout must be more than 0 and --pause 0 or more")

    args.results_dir = os.path.abspath(args.results_dir)
    args.tests_dir = os.path.abspath(args.tests_dir)
    args.properties = os.path.abspath(
        args.properties or os.path.join(args.results_dir, "properties.json")
    )
    return args


def suite_file(args, name):
    """Return the path of a file of the suite: a case or 'defaults'."""
    return os.path.join(args.tests_dir, args.suite, f"{name}.json")


def check_setup(args):
    """Create the results directory. Return the problems that prevent the run."""
    problems = []
    if not shutil.which(TESTER):
        problems.append(f"{TESTER} is not in the PATH")
    files = [args.properties, suite_file(args, "defaults")]
    files += [suite_file(args, case) for case in args.cases]
    problems += [f"Missing file: {path}" for path in files if not os.path.isfile(path)]
    try:
        os.makedirs(args.results_dir, exist_ok=True)
        with tempfile.TemporaryFile(dir=args.results_dir):
            pass
    except OSError as error:
        problems.append(f"Cannot write to the results directory: {error}")
    return problems


def tester_command(args, case):
    """Return the command line of the tester for one case."""
    command = [TESTER, "--testFile", suite_file(args, case)]
    command += ["--defaultsFile", suite_file(args, "defaults")]
    command += ["--properties", args.properties]
    command += ["--remoteNodes"] + args.nodes
    if args.user:
        command += ["--user", args.user]
    if args.sudo:
        command += ["--sudo"]
    command += ["--logFile", f"{case}.log", "--jsonOut", f"{case}.json"]
    command += ["--dumpFailures"]
    return command


def stop_tester(tester):
    """Stop the tester and its child processes: they are one process group."""
    os.killpg(tester.pid, signal.SIGTERM)
    try:
        tester.wait(timeout=STOP_DELAY)
    except subprocess.TimeoutExpired:
        os.killpg(tester.pid, signal.SIGKILL)
        tester.wait()


def run_case(args, case):
    """Run one case. Return the return code of the tester, or TIMEOUT."""
    result_file = os.path.join(args.results_dir, f"{case}.json")
    if os.path.exists(result_file):
        os.remove(result_file)
    # The tester runs in the results directory: it writes the file
    # .test_properties in its current directory for its helper scripts.
    # The tester gets its own process group, so that the script can stop the
    # tester together with the helper scripts. It gets no input, so that it
    # cannot wait for input or read the input of the terminal.
    with open(os.path.join(args.results_dir, f"{case}.out"), "wb") as output:
        with subprocess.Popen(
            tester_command(args, case),
            cwd=args.results_dir,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as tester:
            try:
                return tester.wait(timeout=args.case_timeout)
            except subprocess.TimeoutExpired:
                return TIMEOUT
            finally:
                if tester.poll() is None:
                    stop_tester(tester)


def run_cases(args, results):
    """Run the cases in sequence. Put the result of each case in 'results'."""
    for case in args.cases:
        if results and args.pause:
            log(f"Wait {args.pause} seconds before the next case")
            time.sleep(args.pause)
        log(f"{case}: start")
        # This result stays if the case does not end, for example after Ctrl-C.
        results[case] = INTERRUPTED
        results[case] = run_case(args, case)
        if results[case] == 0:
            log(f"{case}: passed")
        else:
            log(f"{case}: failed (return code: {results[case]})")
            if not args.continue_on_fail:
                break


def read_result(args, case):
    """Return the result file that the tester wrote for the case.

    The file is missing when the tester did not end the case.
    """
    path = os.path.join(args.results_dir, f"{case}.json")
    try:
        with open(path, encoding="utf-8") as result_file:
            return json.load(result_file)
    except (OSError, ValueError):
        return {}


def write_report(args, results):
    """Write the JUnit file. A case with no result is a skipped case."""
    failures = len(results) - list(results.values()).count(0)
    skipped = len(args.cases) - len(results)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<testsuite name="saphanasr_tester" tests="{len(args.cases)}"'
        f' failures="{failures}" errors="0" skipped="{skipped}">',
    ]
    for case in args.cases:
        name = f"classname={quoteattr(args.suite)} name={quoteattr(case)}"
        if case not in results:
            lines.append(f"  <testcase {name}>")
            lines.append(
                '    <skipped message="Not run because a case before it failed"/>'
            )
        else:
            result = read_result(args, case)
            runtime = quoteattr(str(result.get("runtime", 0)))
            lines.append(f"  <testcase {name} time={runtime}>")
            if results[case] != 0:
                steps = result.get("steps", {})
                failed = ", ".join(
                    step for step in steps if steps[step].get("status") == "failed"
                )
                message = (
                    f"Return code: {results[case]}."
                    f" Failed steps: {failed}. See {case}.log"
                )
                lines.append(f"    <failure message={quoteattr(message)}/>")
        lines.append("  </testcase>")
    lines.append("</testsuite>")
    path = os.path.join(args.results_dir, REPORT)
    with open(path, "w", encoding="utf-8") as report:
        report.write("\n".join(lines) + "\n")


def main(argv=None):
    """Run the cases and write the report. Return the exit code."""
    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    args = parse_arguments(argv)
    problems = check_setup(args)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2

    results = {}
    try:
        run_cases(args, results)
    except KeyboardInterrupt:
        log("Interrupted")
    finally:
        write_report(args, results)
    passed = list(results.values()).count(0)
    log(f"{passed} of {len(args.cases)} cases passed. Results: {args.results_dir}")
    return 0 if passed == len(args.cases) else 1


if __name__ == "__main__":
    sys.exit(main())
