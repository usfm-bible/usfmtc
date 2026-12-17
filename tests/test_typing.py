# Typing is being made stronger file by file. mypy runs with the settings in pyproject.toml
# ([tool.mypy]) plus --strict, the aim, and no file may have more errors than
# tests/mypy-baseline.json allows it. A file not in the baseline is allowed none, so new files
# start fully typed.
# When a file has fewer errors than allowed, the test passes and warns (see the warnings summary
# at the end of the run) so the baseline can be lowered and the gain kept:
#     USFMTC_MYPY_BASELINE=update pytest tests/test_typing.py
# Skipped if mypy isn't installed. Counts can shift a little between mypy versions.

import json, os, re, subprocess, sys, tempfile, warnings
from collections import defaultdict
import pytest

testdir = os.path.dirname(os.path.abspath(__file__))
repodir = os.path.dirname(testdir)
baselinefile = os.path.join(testdir, "mypy-baseline.json")

def _hasmypy():
    try:
        return subprocess.run([sys.executable, "-m", "mypy", "--version"], capture_output=True,
                              timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False

def _runmypy():
    """ Returns {file: [error lines]}, file relative to the repo root with / separators """
    with tempfile.TemporaryDirectory() as td:
        res = subprocess.run([sys.executable, "-m", "mypy", "--strict", "--cache-dir", td,
                              "--no-pretty", "--no-error-summary"], cwd=repodir,
                             capture_output=True, text=True, timeout=1200)
    # 1 means errors were found, which is expected; 2 means mypy couldn't check the code
    if res.returncode not in (0, 1):
        pytest.fail(f"mypy could not check the code (exit {res.returncode}):\n"
                    + (res.stdout + res.stderr)[-3000:])
    errors = defaultdict(list)
    for l in res.stdout.splitlines():
        m = re.match(r"^(.+?):\d+(?::\d+)?: error: ", l)
        if m:
            errors[m.group(1).replace(os.sep, "/")].append(l)
    return errors

@pytest.mark.skipif(not _hasmypy(), reason="mypy is not installed (pip install mypy)")
def test_typing():
    errors = _runmypy()
    counts = {f: len(v) for f, v in sorted(errors.items())}
    if os.environ.get("USFMTC_MYPY_BASELINE") == "update":
        with open(baselinefile, "w", encoding="utf-8") as outf:
            json.dump(counts, outf, indent=2)
            outf.write("\n")
        return
    with open(baselinefile, encoding="utf-8") as inf:
        baseline = json.load(inf)
    worse = {f: n for f, n in counts.items() if n > baseline.get(f, 0)}
    better = {f: n for f, n in baseline.items() if counts.get(f, 0) < n}
    if better:
        warnings.warn("mypy: fewer errors than the baseline allows, so lower it "
                      "(USFMTC_MYPY_BASELINE=update): "
                      + ", ".join(f"{f} {n}->{counts.get(f, 0)}" for f, n in better.items()))
    if worse:
        msg = ["More mypy errors than tests/mypy-baseline.json allows:"]
        for f, n in worse.items():
            msg.append(f"\n{f}: {n} errors, {baseline.get(f, 0)} allowed")
            msg.extend(errors[f])
        pytest.fail("\n".join(msg), pytrace=False)
