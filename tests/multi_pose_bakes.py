"""The bake tests that bake a mover in several poses, run by hand only (bake panel journal decision 56: no regular
suite bakes animated objects in many poses).

    test_ao_bake.py      test_pose_combine   the wheel W in 8 poses, three bakes: Most Lit against Average, the
                                             samples per pose under Split Samples (auto-bake decision 116)
    test_lo_gi_bake.py   test_copies_poses   a mover's LO in 5 poses against its views' per-texel lightest, shared
                                             copies in two views (light-occlusion journal, finish line 6)

Both tests stay in their suites (they use the suites' scenes and helpers) but are left out of the suites' full runs;
this script runs each through its suite's `-- only=` in a background Blender of its own, one after the other. Run it
for a review of a change to poses, Pose Combine, Shared Combine or LO Poses. From the repository root, under the CPU
cap (each Blender and its hidden bake Blenders inherit it):

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\5.2\\python\\bin\\python.exe
        tests\\multi_pose_bakes.py [only=test_pose_combine] [baker=optix]

FSS_TEST_BLENDER names the Blender (default the E2 portable one). baker=optix is passed to the LO suite (FSS OptiX
for its LO masters); the AO suite reads FSS_AO_BAKE_TEST_BAKER. Prints MULTI-POSE BAKES PASSED, or the failed tests
and exit code 1.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BLENDER = os.environ.get('FSS_TEST_BLENDER', r'G:\e-jets-e2\tools\blender\blender.exe')
TESTS = (  # (suite, test, the line its run prints when it passed)
    ('tests/test_ao_bake.py', 'test_pose_combine', 'SELECTED AO BAKE TESTS PASSED'),
    ('tests/test_lo_gi_bake.py', 'test_copies_poses', 'SELECTED LO GI BAKE TESTS PASSED'),
)


def main(argv):
    only = next((a[5:].split(',') for a in argv if a.startswith('only=')), None)
    extra = [a for a in argv if a.startswith('baker=')]
    runs = [t for t in TESTS if only is None or t[1] in only]
    if not runs:
        print(f'no such test: {only}; the tests: {", ".join(t[1] for t in TESTS)}')
        return 2
    failed = []
    t0 = time.time()
    for suite, test, ok_line in runs:
        args = [BLENDER, '-b', '--factory-startup', '--python-exit-code', '1', '--python', suite, '--',
                f'only={test}']
        if suite.endswith('test_lo_gi_bake.py'):
            args += extra
        print(f'== {test} ({suite})', flush=True)
        t = time.time()
        proc = subprocess.run(args, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding='utf-8', errors='replace')
        print(proc.stdout, end='' if proc.stdout.endswith('\n') else '\n', flush=True)
        passed = proc.returncode == 0 and ok_line in proc.stdout
        print(f'== {test}: {"passed" if passed else f"FAILED (exit code {proc.returncode})"} '
              f'({time.time() - t:.1f} s)', flush=True)
        if not passed:
            failed.append(test)
    if failed:
        print(f'MULTI-POSE BAKES FAILED: {", ".join(failed)} ({time.time() - t0:.1f} s)')
        return 1
    print(f'MULTI-POSE BAKES PASSED: {", ".join(t[1] for t in runs)} ({time.time() - t0:.1f} s)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
