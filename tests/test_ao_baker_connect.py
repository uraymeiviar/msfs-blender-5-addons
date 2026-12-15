"""Connecting to an AO Baker that is still starting (OptiX baker journal 20261114.optix-baker.md): the server makes its
shared memory, then its two events and its lock, and writes the header's magic last (Glider's SharedChannel::create).
connect() must wait at each of these steps, and still refuse at once a channel of another layout.

No Blender, no baker, no GPU: the server's steps are played here, a pause between them.

    python -I tests/test_ao_baker_connect.py [--starts 20]

--starts N also starts the shipped aobaker.exe N times, connecting as the add-on does (Baker); needs the GPU.
"""
import ctypes
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ao_baker_client as client  # noqa: E402

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
for fn, args in (('CreateFileMappingW', [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_uint32] * 3 + [ctypes.c_wchar_p]),
                 ('MapViewOfFile', [ctypes.c_void_p] + [ctypes.c_uint32] * 3 + [ctypes.c_size_t]),
                 ('CreateEventW', [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]),
                 ('CreateMutexW', [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p])):
    getattr(k32, fn).argtypes, getattr(k32, fn).restype = args, ctypes.c_void_p
k32.CloseHandle.argtypes = k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
RING = 4096


class Server:
    """The steps of SharedChannel::create, `pause` seconds between them, on a thread."""

    def __init__(self, name, pause, layout=client.LAYOUT):
        self.full, self.pause, self.layout = 'Local\\' + client.PREFIX + name, pause, layout
        self.handles, self.view = [], None
        self.thread = threading.Thread(target=self.make)
        self.thread.start()

    def put(self, off, v, kind=ctypes.c_uint32):
        kind.from_address(self.view + off).value = v

    def make(self):
        time.sleep(self.pause)
        size = client.HEADER_BYTES + 2 * RING
        self.handles.append(k32.CreateFileMappingW(ctypes.c_void_p(-1), None, 4, 0, size, self.full))
        self.view = k32.MapViewOfFile(self.handles[0], 0xF001F, 0, 0, 0)
        for end in ('.s', '.c'):
            time.sleep(self.pause)
            self.handles.append(k32.CreateEventW(None, 0, 0, self.full + end))
        time.sleep(self.pause)
        self.handles.append(k32.CreateMutexW(None, 0, self.full + '.lock'))
        time.sleep(self.pause)
        self.put(client.OFF_LAYOUT, self.layout)
        self.put(client.OFF_RING, RING)
        self.put(client.OFF_SERVER_PID, os.getpid())
        time.sleep(self.pause)
        self.put(client.OFF_MAGIC, client.MAGIC, ctypes.c_uint64)

    def close(self):
        self.thread.join()
        k32.UnmapViewOfFile(self.view)
        for h in self.handles:
            k32.CloseHandle(h)


def test_waits():
    s = Server(f't{os.getpid()}', 0.15)
    t = time.perf_counter()
    try:
        with client.connect(f't{os.getpid()}', wait=10.0) as ch:
            took = time.perf_counter() - t
            assert ch.ring == RING and ch.server_pid == os.getpid(), (ch.ring, ch.server_pid)
        assert took > 0.7, took
    finally:
        s.close()
    print(f'PASS: test_waits (connected {took:.2f} s after the start, once the magic was written)')


def test_refused():
    name = f'l{os.getpid()}'
    s = Server(name, 0.0, layout=client.LAYOUT + 1)
    s.thread.join()
    t = time.perf_counter()
    try:
        client.connect(name, wait=10.0)
        raise AssertionError('connected to a channel of another layout')
    except client.ChannelError as exc:
        took = time.perf_counter() - t
        assert 'not a channel of layout' in str(exc) and took < 1.0, (exc, took)
    finally:
        s.close()
    t = time.perf_counter()
    try:
        client.connect(f'none{os.getpid()}', wait=0.5)
        raise AssertionError('connected to no server')
    except client.ChannelError as exc:
        assert 'no server' in str(exc) and 0.4 < time.perf_counter() - t < 2.0, exc
    print(f'PASS: test_refused (another layout refused after {took:.3f} s; no server given up after the wait)')


def starts(n):
    bad, worst = [], 0.0
    for i in range(n):
        t = time.perf_counter()
        try:
            with client.Baker(tag=f'start{i}') as b:
                worst = max(worst, time.perf_counter() - t)
                assert b.ok, b.why
        except client.ChannelError as exc:
            bad.append(str(exc))
    print(f"{'FAIL' if bad else 'PASS'}: starts ({n} starts of the shipped baker, {len(bad)} failed, the slowest ready "
          f'in {worst:.2f} s) {bad[:2]}')
    return bad


if __name__ == '__main__':
    n = int(sys.argv[sys.argv.index('--starts') + 1]) if '--starts' in sys.argv else 0
    failed = starts(n) if n else []
    test_waits()
    test_refused()
    assert not failed, failed
    print('ALL AO BAKER CONNECT TESTS PASSED')
