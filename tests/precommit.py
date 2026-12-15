"""The tests before a commit, in 10 minutes at most (bake panel journal decision 83).

Picks the suites by the files that changed (git, against HEAD, with the new files), a quick version of the long ones,
and runs them one after the other in background Blenders under cpucap.exe 50. At 10 minutes it stops, whatever runs,
and names what it did not get to. From the repository root:

    python tests/precommit.py            the suites of the changed files
    python tests/precommit.py <files>    the suites of these files, as if they had changed
    python tests/precommit.py --list     what it would run
    python tests/precommit.py --beside   start although a compiler or a background Blender is running

Exit code 0: every suite passed; 1: one failed, or the time was up before the last; 3: a compiler or a background Blender
runs (it does not wait for them).
The whole suites are run by hand (tests/README.md), for a review or on the maintainer's request, not for a commit.
FSS_TEST_BLENDER names the Blender (default the E2 portable one).
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOGS = REPO / 'tests' / '_work' / 'precommit'
BLENDER = os.environ.get('FSS_TEST_BLENDER', r'G:\e-jets-e2\tools\blender\blender.exe')
CPUCAP = Path.home() / '.claude' / 'tools' / 'cpucap' / 'cpucap.exe'
LIMIT_S = 600
COMPILERS = ('cl.exe', 'link.exe', 'clang.exe', 'clang-cl.exe', 'cmake.exe', 'ninja.exe', 'nvcc.exe')

# a long suite's arguments here: its quick version
QUICK = {
    'ao_bake': 'quick',
    'ao_bake_queue': 'only=test_click_order,test_click_values,test_mesh_changed,test_apply_pause,test_cancel,test_panel',
    'lo_gi_bake': 'only=test_calibration,test_preview,test_flatten,test_staleness,test_lo_poses',
    'master_layout': 'only=test_seams,test_density',
    'layer_layouts': 'only=test_draw,test_migration',
    'bake_paths': 'only=test_draw,test_write_row',
}
PANEL = ['panels', 'bake_panel']
BAKE = PANEL + ['ao_bake_native_job', 'ao_bake_queue', 'normal_layer', 'ao_bake', 'lo_gi_bake', 'master_layout',
                'layer_layouts', 'bake_paths']
UV = ['uv_pack', 'density_marks', 'panels']
# (changed file, its suites), every rule that matches; the order of the suites is the order of their first rule
RULES = (
    (r'fss_blender_tools/(ao_bake_panel|ao_bake_queue)\.py', PANEL + ['ao_bake_queue']),
    (r'fss_blender_tools/ao_bake_lo(_native)?\.py', PANEL + ['lo_gi_bake']),
    (r'fss_blender_tools/ao_bake_preview(_files)?\.py', PANEL + ['normal_layer', 'lo_gi_bake']),
    (r'fss_blender_tools/ao_bake_normal(_apply)?\.py', PANEL + ['normal_layer']),
    (r'fss_blender_tools/ao_bake(_(?!panel|queue|lo|preview|normal)\w+)?\.py', BAKE),
    (r'(native/ao_copy/|fss_blender_tools/lib/ao_copy/)', ['ao_copy_native', 'ao_bake']),
    (r'fss_blender_tools/lib/ao_baker/', ['ao_bake_native_job', 'lo_gi_bake', 'ao_bake']),
    (r'(native/uv_pack/|fss_blender_tools/lib/uv_pack/|fss_blender_tools/(uv_|visibility))', UV),
    (r'fss_blender_tools/lod', ['lod_preview', 'lod_rules', 'panels']),
    (r'fss_blender_tools/(materials|texture_sets|emissive_preview)\.py',
     ['materials', 'texture_sets', 'emissive_preview', 'panels']),
    (r'fss_blender_tools/(tags|merge)\.py', ['zone_tree', 'markers', 'no_export', 'root_marker', 'panels']),
    (r'fss_blender_tools/\w+\.py', ['panels']),
)


def git(*args):
    return subprocess.run(['git', '-C', str(REPO), *args], capture_output=True, text=True, check=True).stdout


def changed():
    return sorted(set(git('diff', '--name-only', 'HEAD').split('\n')
                      + git('ls-files', '--others', '--exclude-standard').split('\n')) - {''})


def choose(files):
    out = []
    for pattern, suites in RULES:
        if any(re.match(pattern, f) for f in files):
            out += suites
    for f in files:  # a changed test: its own suite
        m = re.fullmatch(r'tests/test_(\w+)\.py', f)
        if m and (REPO / f).is_file():
            out.append(m.group(1))
    return list(dict.fromkeys(out))


def running():
    """The compilers and background Blenders running now (a test of another run writes the same folders). An open
    Blender window does not count: the tests take a fraction of one core and little of the GPU."""
    names = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True).stdout.lower()
    out = [c for c in COMPILERS if f'"{c}"' in names]
    if '"blender.exe"' in names:
        ask = "(Get-CimInstance Win32_Process -Filter \"Name='blender.exe'\").CommandLine"
        lines = subprocess.run(['powershell', '-NoProfile', '-Command', ask], capture_output=True, text=True).stdout
        if re.search(r'\s(-b|--background)\s', lines):
            out.append('a background Blender')
    return out


def run(suite, limit):
    """(passed, seconds, the line that says so or why not)."""
    log = LOGS / f'{suite}.log'
    args = [str(CPUCAP), '50', BLENDER, '-b', '--factory-startup', '--python', f'tests/test_{suite}.py']
    if suite in QUICK:
        args += ['--', QUICK[suite]]
    t = time.time()
    with open(log, 'w', encoding='utf-8') as f:
        proc = subprocess.Popen(args, cwd=REPO, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True)  # and its Blenders
            proc.wait()
            return False, time.time() - t, 'stopped: the 10 minutes are up'
    text = log.read_text(encoding='utf-8', errors='replace')
    ok = re.findall(r'^.*\bPASSED\b.*$|^[1-9]\d* passed, 0 failed.*$', text, re.M)
    bad = re.findall(r'^(?:FAIL.*|\w*Error: .*)$', text, re.M)
    if ok and not re.search(r'^FAIL', text, re.M):
        return True, time.time() - t, ok[-1].strip()[:110]
    return False, time.time() - t, (bad[-1] if bad else 'no PASSED line').strip()[:300] + f' ({log})'


def main():
    files = [a.replace('\\', '/') for a in sys.argv[1:] if not a.startswith('--')] or changed()
    suites = choose(files)
    print(f'{len(files)} changed files; {", ".join(suites) or "no suite covers them"}', flush=True)
    if '--list' in sys.argv or not suites:
        return 0
    busy = running()
    if busy and '--beside' not in sys.argv:
        print(f'not started: {", ".join(busy)} running (--beside starts anyway)')
        return 3
    LOGS.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    failed, left = [], list(suites)
    for suite in suites:
        rest = LIMIT_S - (time.time() - t0)
        if rest < 5:
            break
        left.remove(suite)
        ok, seconds, line = run(suite, rest)
        print(f'{"passed" if ok else "FAILED"} {suite} ({seconds:.0f} s{", quick" if suite in QUICK else ""}): {line}',
              flush=True)
        if not ok:
            failed.append(suite)
    print(f'{len(suites) - len(failed) - len(left)} of {len(suites)} suites passed in {time.time() - t0:.0f} s'
          + (f'; failed: {", ".join(failed)}' if failed else '')
          + (f'; NOT RUN, the 10 minutes are up: {", ".join(left)}' if left else ''))
    return 1 if failed or left else 0


if __name__ == '__main__':
    sys.exit(main())
