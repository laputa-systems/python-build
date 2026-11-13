import argparse
import json
import os
import subprocess
import sys

PROGRAM = r'''
import _opcode
import _testcapi
import gc
import importlib.util
import json
import struct
import sys
import tracemalloc

spec = importlib.util.spec_from_file_location('_reference_probe', sys.argv[1])
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
initial_gc = gc.isenabled()
for enabled in (True, False):
    (gc.enable if enabled else gc.disable)()
    counts = probe.run()
    assert counts == ((512, 512),) * 4, counts
    assert gc.isenabled() == enabled
(gc.enable if initial_gc else gc.disable)()
_testcapi.start_counting_list_destroys()
try:
    for _ in range(2):
        try:
            probe.run()
        except RuntimeError as error:
            assert str(error) == 'reference probe requires no installed tracer'
        else:
            raise AssertionError('probe replaced an installed tracer')
    tracked = [None]
    del tracked
finally:
    destroyed = _testcapi.stop_counting_list_destroys()
assert destroyed == 1, destroyed
assert gc.isenabled() == initial_gc
for failure_at in (0, 5, 64):
    failed = False
    _testcapi.set_nomemory(failure_at, failure_at + 1)
    try:
        probe.run()
    except MemoryError:
        failed = True
    finally:
        _testcapi.remove_mem_hooks()
    assert failed, failure_at
    assert gc.isenabled() == initial_gc
    assert probe.run() == ((512, 512),) * 4

def numeric(a, b, active_fn):
    values = []
    active = False
    for index in range(7000):
        active = active_fn()
        values.append(a + b)
    return values, active

values, active = numeric(float('1.25'), float('0.5'), sys._jit.is_active)
assert len(values) == 7000 and all(value == 1.75 for value in values)
assert len({id(value) for value in values}) == len(values)
if sys.argv[2] == '1':
    assert active
    names = []
    for offset in range(0, len(numeric.__code__.co_code), 2):
        try:
            names.extend(entry[0] for entry in _opcode.get_executor(numeric.__code__, offset))
        except (ValueError, RuntimeError):
            pass
    assert any(name.startswith('_BINARY_OP_ADD_FLOAT') for name in names), names
del values

def exercise(n):
    values = []
    for i in range(n):
        f = float(i) + 0.25
        number = i + 1000
        item = [f, number]
        values.append((item, item, f, number))
    return values

for _ in range(4):
    values = exercise(256)
    for i, (a, b, f, number) in enumerate(values):
        assert a is b and a[0] is f and a[1] is number
        assert f == i + 0.25 and number == i + 1000
        assert sys.getrefcount(a) == 5 and sys.getrefcount(f) == 4
        assert struct.pack('>d', f).hex() == struct.pack('>d', i + 0.25).hex()
    del a, b, f, number, values

bits = [struct.pack('>d', x).hex() for x in (0.0, -0.0, 1.25, -2.5)]
assert bits == ['0000000000000000', '8000000000000000', '3ff4000000000000', 'c004000000000000']
events = []
class Finalizer:
    def __del__(self):
        events.append('destroyed')
obj = Finalizer()
holder = [obj, obj]
del obj
assert events == []
holder.clear()
assert events == ['destroyed']

tracemalloc.start()
values = exercise(256)
assert tracemalloc.get_object_traceback(values[-1][0]) is not None
tracemalloc.stop()
del values
observed = []
def observer(frame, event, arg):
    if frame.f_code is exercise.__code__ and event == 'return':
        observed.append(len(arg))
    return observer
for setter in (sys.settrace, sys.setprofile):
    setter(observer)
    try:
        exercise(3)
    finally:
        setter(None)
assert observed == [3, 3], observed
gc.collect()
print(json.dumps({'counts': counts, 'bits': bits, 'finalizers': events, 'observers': observed}))
'''


def run(probe, jit, optimize):
    result = subprocess.run(
        [sys.executable, '-S', '-c', PROGRAM, probe, '1' if jit else '0'],
        env=dict(os.environ, PYTHON_JIT='1' if jit else '0',
                 PYTHON_UOPS_OPTIMIZE='1' if optimize else '0',
                 PYTHONDONTWRITEBYTECODE='1'),
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, (jit, optimize, result.stderr)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', required=True)
    args = parser.parse_args()
    probe = os.path.abspath(args.probe)
    on = run(probe, True, True)
    off = run(probe, False, True)
    noopt = run(probe, True, False)
    assert on == off == noopt, (on, off, noopt)
    print('OK reference initialization and observers')


if __name__ == '__main__':
    main()
