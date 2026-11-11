"""Prove inline-frame elision against absolute observable behaviour.

Runs the same program with the JIT on and off.  The on run must match the
hard-coded expectations below, agree with the off run on every observable
field, and demonstrably contain ``_INLINE_*`` call and frame uops whose
segments no longer contain the concrete ``_INIT_CALL_PY_EXACT_ARGS*``,
``_PUSH_FRAME``, ``_RETURN_VALUE``, ``_TIER2_RESUME_CHECK`` or
``_CHECK_STACK_SPACE_OPERAND`` uops.
"""

import json
import os
import subprocess
import sys

WARM = 4000

PROGRAM = r'''
import gc
import inspect
import json
import sys
import threading
import traceback
import types

WARM = 4000
TOOL = 4
MARKER = 0x494E4C494E45
TRACE_EVENTS = []
MONITOR_EVENTS = []
INLINE_TRACES = {}
INLINE_DONE = threading.Event()


class Slots:
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


class DictObject:
    def __init__(self, value):
        self.value = value


class Missing:
    pass


def get_value(obj):
    return obj.value


def is_positive(obj):
    return obj.value > 0


def loop_getter(values):
    total = 0
    for item in values:
        total += get_value(item)
    return total


def loop_predicate(values):
    hits = 0
    for item in values:
        if is_positive(item):
            hits += 1
    return hits


def observer(obj):
    frame = sys._getframe()
    return (frame.f_code.co_name, frame.f_locals["obj"] is obj,
            sys._getframe(1).f_code.co_name)


def inspect_current(obj):
    value = get_value(obj)
    frame = inspect.currentframe()
    return (value, frame.f_code.co_name)


def locals_probe(a, b):
    frame = sys._getframe()
    return (sorted(frame.f_locals), frame.f_locals["a"], frame.f_locals["b"])


def traced_callee(x):
    y = x + 1
    return y


def tracer(frame, event, arg):
    if frame.f_code is traced_callee.__code__ and event in ("call", "line", "return"):
        TRACE_EVENTS.append((event, frame.f_lineno - frame.f_code.co_firstlineno))
    return tracer


def trace_loop(n):
    total = 0
    for k in range(n):
        if k == WARM:
            sys.settrace(tracer)
            sys._getframe().f_trace = tracer
        elif k == WARM + 40:
            sys.settrace(None)
            sys._getframe().f_trace = None
        total += traced_callee(k)
    return total


def monitored_callee(x):
    y = x + 2
    return y


def monitor_start(code, offset):
    MONITOR_EVENTS.append((code.co_name, offset))


def monitor_loop(n):
    total = 0
    for k in range(n):
        if k == WARM:
            sys.monitoring.set_local_events(TOOL, monitored_callee.__code__,
                                            sys.monitoring.events.PY_START)
        elif k == WARM + 40:
            sys.monitoring.set_local_events(TOOL, monitored_callee.__code__, 0)
        total += monitored_callee(k)
    return total


def generator_caller(n):
    total = 0
    for k in range(n):
        total += get_value(Slots(k))
        yield total


def recursive(n):
    if n == 0:
        return 0
    return get_value(Slots(n)) + recursive(n - 1)


def frame_source():
    return sys._getframe()


def snapshot_inline_traces():
    for obj in gc.get_objects():
        if type(obj).__name__ != "uop_executor":
            continue
        try:
            entries = tuple((entry[0], entry[3]) for entry in obj)
        except (TypeError, IndexError):
            continue
        if any(name == "_INLINE_MATERIALIZE_FRAME" for name, _ in entries):
            INLINE_TRACES.setdefault(entries, None)


def poll_inline_traces():
    while not INLINE_DONE.wait(0.002):
        snapshot_inline_traces()


def marked(entry, name):
    return entry[0] == name and entry[1] == MARKER


def inline_segment_is_clean(entries, start):
    names = [entry[0] for entry in entries]
    if entries[start][1] != MARKER:
        return False
    try:
        push = next(index for index in range(start + 1, len(entries))
                    if marked(entries[index], "_PUSH_FRAME"))
    except StopIteration:
        return False
    try:
        end = next(index for index in range(push + 1, len(entries))
                   if marked(entries[index], "_RETURN_VALUE"))
    except StopIteration:
        return False
    return (any(name == "_CHECK_STACK_SPACE_OPERAND" for name in names[max(0, start - 8):push])
            and any(name == "_TIER2_RESUME_CHECK" for name in names[push:end]))


def traceback_frames(error):
    frames = []
    tb = error.__traceback__
    while tb is not None:
        code = tb.tb_frame.f_code
        frames.append((code.co_name, tb.tb_lineno - code.co_firstlineno))
        tb = tb.tb_next
    return frames


def run(n):
    values = [Slots(k) for k in range(n)]
    mixed = [Slots(1), DictObject(2), Slots(3)]
    warm_calls = [Slots(k) for k in range(64)]

    loop_getter(values)
    loop_predicate(values)
    for _ in range(64):
        loop_getter(warm_calls)
        loop_predicate(warm_calls)

    sys.monitoring.use_tool_id(TOOL, "jit-inline")
    sys.monitoring.register_callback(TOOL, sys.monitoring.events.PY_START, monitor_start)

    poller = threading.Thread(target=poll_inline_traces, daemon=True)
    poller.start()

    results = {}
    results["getter"] = loop_getter(values[:20])
    results["predicate"] = loop_predicate([Slots(k - 3) for k in range(20)])
    results["side_exit"] = loop_getter(mixed)

    try:
        loop_getter([Slots(1), Missing()])
    except AttributeError as error:
        results["exception"] = (type(error).__name__, str(error),
                                traceback_frames(error))
    else:
        results["exception"] = None

    results["observer"] = [observer(values[0]) for _ in range(3)]
    results["inspect"] = [inspect_current(values[0]) for _ in range(3)]
    results["locals"] = locals_probe(7, 9)

    results["traced"] = trace_loop(WARM + 80)
    results["trace_events"] = sorted(set(TRACE_EVENTS))
    results["trace_calls"] = sum(event == "call" for event, _ in TRACE_EVENTS)
    results["trace_returns"] = sum(event == "return" for event, _ in TRACE_EVENTS)

    results["monitored"] = monitor_loop(WARM + 80)
    results["monitor_starts"] = len(MONITOR_EVENTS)
    results["monitor_names"] = sorted({name for name, _ in MONITOR_EVENTS})

    results["generator"] = list(generator_caller(5))
    results["recursive"] = recursive(200)

    frame = frame_source()
    holder = [frame]
    referrers = gc.get_referrers(frame)
    results["frame_referrers"] = (holder in referrers, globals() in referrers,
                                  sorted({type(item).__name__ for item in referrers}))
    del holder

    try:
        loop_getter([Slots(1), Missing()])
    except AttributeError as error:
        tb = error.__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        frame = tb.tb_frame
        referrers = gc.get_referrers(frame)
        results["traceback_frame_referrers"] = (
            frame.f_code.co_name,
            sorted({type(item).__name__ for item in referrers}),
            any(isinstance(item, types.TracebackType) for item in referrers),
        )
    else:
        results["traceback_frame_referrers"] = None

    INLINE_DONE.set()
    poller.join()
    snapshot_inline_traces()
    traces = [list(entries) for entries in INLINE_TRACES]
    loop_names = sorted({name for entries in traces for name, _ in entries})
    results["inline_uops"] = sorted(
        name for name in set(loop_names) if name.startswith("_INLINE_"))
    results["marked_calls"] = [
        inline_segment_is_clean(entries, index)
        for entries in traces
        for index, (name, operand) in enumerate(entries)
        if name.startswith("_INIT_CALL_PY_EXACT_ARGS") and operand == MARKER
    ]
    results["loop_uop_names"] = loop_names
    sys.monitoring.free_tool_id(TOOL)
    print(json.dumps(results, sort_keys=True))


run(WARM + 200)
'''

EXPECTED = {
    "getter": sum(range(20)),
    "predicate": 16,
    "side_exit": 6,
    "exception": [
        "AttributeError",
        "'Missing' object has no attribute 'value'",
        [["run", 23], ["loop_getter", 3], ["get_value", 1]],
    ],
    "observer": [["observer", True, "run"], ["observer", True, "run"], ["observer", True, "run"]],
    "inspect": [[0, "inspect_current"], [0, "inspect_current"], [0, "inspect_current"]],
    "locals": [["a", "b", "frame"], 7, 9],
    "traced": sum(range(WARM + 80)) + (WARM + 80),
    "trace_events": [["call", 0], ["line", 1], ["line", 2], ["return", 2]],
    "trace_calls": 40,
    "trace_returns": 40,
    "monitored": sum(range(WARM + 80)) + 2 * (WARM + 80),
    "monitor_starts": 40,
    "monitor_names": ["monitored_callee"],
    "generator": [0, 1, 3, 6, 10],
    "recursive": sum(range(201)),
    "frame_referrers": [True, False, ["list"]],
    "traceback_frame_referrers": [
        "get_value",
        ["traceback"],
        True,
    ],
}
JIT_ONLY = {
    "inline_uops": ["_INLINE_MATERIALIZE_FRAME"],
}


def run(jit: bool) -> dict[str, object]:
    env = dict(os.environ, PYTHON_JIT="1" if jit else "0")
    completed = subprocess.run([sys.executable, "-c", PROGRAM], env=env,
                               capture_output=True, text=True, timeout=900)
    if completed.returncode != 0:
        raise AssertionError(f"PYTHON_JIT={int(jit)} exited {completed.returncode}:\n"
                             f"{completed.stderr[-8000:]}")
    return json.loads(completed.stdout)


def main() -> int:
    jit = run(True)
    off = run(False)
    failures = []
    for field, expected in EXPECTED.items():
        if jit[field] != expected:
            failures.append(f"{field}: jit {jit[field]!r} != expected {expected!r}")
        if off[field] != expected:
            failures.append(f"{field}: off {off[field]!r} != expected {expected!r}")
    for field, expected in JIT_ONLY.items():
        if jit[field] != expected:
            failures.append(f"{field}: jit {jit[field]!r} != expected {expected!r}")
    if not jit["marked_calls"]:
        failures.append("the hot caller has no marked inline frame segment")
    if not all(jit["marked_calls"]):
        failures.append(f"an inline segment is missing its marked frame uops: "
                        f"{jit['loop_uop_names']}")
    if "_INLINE_MATERIALIZE_FRAME" not in jit["loop_uop_names"]:
        failures.append(f"no exit materializes an inline frame: {jit['loop_uop_names']}")
    for failure in failures:
        print(f"FAIL  {failure}")
    if not failures:
        print(f"OK    {len(EXPECTED)} observable checks match on the JIT and the "
              f"interpreter; {len(jit['marked_calls'])} inline call segments carry "
              f"the elision marker")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
