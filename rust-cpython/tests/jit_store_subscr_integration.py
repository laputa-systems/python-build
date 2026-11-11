import json
import os
import subprocess
import sys

PROGRAM = r'''
import _opcode
import array
import dis
import io
import json
import sys

WARM = 6000


class IntSub(int):
    pass


class PlainSub(array.array):
    pass


class Overriding(array.array):
    def __setitem__(self, index, value):
        super().__setitem__(index, -value)


class Index:
    def __init__(self, value):
        self.value = value

    def __index__(self):
        return self.value


def hexes(values):
    return [float.hex(item) for item in values]


def executor_entries(function):
    code = function.__code__
    for offset in range(0, len(code.co_code), 2):
        try:
            executor = _opcode.get_executor(code, offset)
        except (ValueError, RuntimeError):
            continue
        yield from executor


def uops(function):
    return sorted({entry[0] for entry in executor_entries(function)})


def store_opcodes(function):
    stream = io.StringIO()
    dis.dis(function, adaptive=True, file=stream)
    found = set()
    for line in stream.getvalue().splitlines():
        for token in line.split():
            if token.startswith("STORE_SUBSCR"):
                found.add(token)
    return sorted(found)


D_VALUES = [1.5, -0.0, 2, True, IntSub(3), 2 ** 100, -2 ** 29, 1e300]
D_INDICES = [0, 3, -1, -4, 7]
I_VALUES = [1, -2, 2 ** 30 - 1, -(2 ** 30), True, IntSub(9), 0]
I_INDICES = [0, 2, -1, -3, 3]


def stores_d(n, data):
    bad = []
    for k in range(n):
        if k < WARM:
            index, value = 0, 1.5
        else:
            index = D_INDICES[k % len(D_INDICES)]
            value = D_VALUES[k % len(D_VALUES)]
        offset = index if index >= 0 else index + len(data)
        want = float(value)
        data[index] = value
        if float.hex(data[offset]) != float.hex(want):
            bad.append([k, index, float.hex(data[offset]), float.hex(want)])
    return {"bad": bad[:4], "final": hexes(data)}


def stores_i(n, data):
    bad = []
    for k in range(n):
        if k < WARM:
            index, value = 0, 1
        else:
            index = I_INDICES[k % len(I_INDICES)]
            value = I_VALUES[k % len(I_VALUES)]
        offset = index if index >= 0 else index + len(data)
        data[index] = value
        if data[offset] != int(value):
            bad.append([k, index, data[offset], int(value)])
    return {"bad": bad[:4], "final": data.tolist()}


def int_values_d(n, data):
    for k in range(n):
        data[0] = 1.5 if k < WARM else k % 5
    return {"final": hexes(data)}


ERROR_CASES_D = [
    (4, 1.0),
    (-5, 1.0),
    ("x", 1.0),
    (0, "x"),
    (0, None),
    (0.0, 1.0),
    (True, 1.0),
    (0, 2 ** 100),
    (0, False),
]

ERROR_CASES_I = [
    (4, 1),
    (-5, 1),
    ("x", 1),
    (0, 1.5),
    (0, 2 ** 40),
    (0, 2 ** 100),
    (0, "x"),
    (0, True),
    (-4, -8),
    (0, IntSub(7)),
]


def errors_d(n, data):
    seen = []
    for k in range(n):
        if k < WARM:
            index, value = 0, 1.5
        else:
            index, value = ERROR_CASES_D[(k - WARM) % len(ERROR_CASES_D)]
        try:
            data[index] = value
        except BaseException as error:
            seen.append([type(error).__name__, str(error)])
        else:
            seen.append(["ok"])
    return {"errors": seen[-len(ERROR_CASES_D):], "final": hexes(data)}


def errors_i(n, data):
    seen = []
    for k in range(n):
        if k < WARM:
            index, value = 0, 1
        else:
            index, value = ERROR_CASES_I[(k - WARM) % len(ERROR_CASES_I)]
        try:
            data[index] = value
        except BaseException as error:
            seen.append([type(error).__name__, str(error)])
        else:
            seen.append(["ok"])
    return {"errors": seen[-len(ERROR_CASES_I):], "final": data.tolist()}


def mixed_typecodes(n):
    arrays = [array.array("d", [0.0] * 4), array.array("i", [0] * 4),
              array.array("f", [0.0] * 4), array.array("B", [0] * 4),
              array.array("l", [0] * 4)]
    values = [1.5, 2, 3.5, 4, 5]
    for k in range(n):
        slot = 0 if k < WARM else k % len(arrays)
        arrays[slot][0] = values[slot]
    return {"final": [hexes(arrays[0]), arrays[1].tolist(), hexes(arrays[2]),
                      arrays[3].tolist(), arrays[4].tolist()]}


def resized_d(n, data):
    reference = data.tolist()
    for k in range(n):
        if k < WARM:
            index = k % len(reference)
        else:
            index = k % 5
            if k == WARM:
                data.append(7.5)
                reference.append(7.5)
            elif k == WARM + 1:
                data.pop()
                reference.pop()
        value = float(k % 9) + 0.25
        try:
            data[index] = value
        except IndexError:
            continue
        reference[index] = value
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference))
           if float.hex(left) != float.hex(right)]
    return {"bad": bad, "final": hexes(stored)}


def resized_i(n, data):
    reference = data.tolist()
    for k in range(n):
        if k < WARM:
            index = k % len(reference)
        else:
            index = k % 5
            if k == WARM:
                data.append(7)
                reference.append(7)
            elif k == WARM + 1:
                data.pop()
                reference.pop()
        value = k % 31 - 15
        try:
            data[index] = value
        except IndexError:
            continue
        reference[index] = value
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference)) if left != right]
    return {"bad": bad, "final": stored}


def index_objects_d(n, data):
    indices = [Index(1), Index(2), Index(-1), 0]
    for k in range(n):
        index = 0 if k < WARM else indices[k % len(indices)]
        data[index] = 1.5
    stored = data.tolist()
    want = stored[:]
    for k in range(n):
        index = 0 if k < WARM else indices[k % len(indices)].__index__()
        want[index] = 1.5
    bad = [k for k, (left, right) in enumerate(zip(stored, want))
           if float.hex(left) != float.hex(right)]
    return {"bad": bad, "final": hexes(stored)}


def index_objects_i(n, data):
    indices = [Index(1), Index(2), Index(-1), 0]
    for k in range(n):
        index = 0 if k < WARM else indices[k % len(indices)]
        data[index] = 3
    stored = data.tolist()
    want = stored[:]
    for k in range(n):
        index = 0 if k < WARM else indices[k % len(indices)].__index__()
        want[index] = 3
    bad = [k for k, (left, right) in enumerate(zip(stored, want)) if left != right]
    return {"bad": bad, "final": stored}


OOB_VALUES_D = [2.5, 3, True, 2 ** 100, -0.5, IntSub(4)]
OOB_VALUES_I = [3, True, IntSub(4), 2 ** 30 - 1, -(2 ** 30)]


def oob_d(n, data):
    reference = data.tolist()
    errors = 0
    for k in range(n):
        if k < WARM:
            index, value = 0, 1.5
        else:
            index = len(reference) if k % 4 == 0 else k % len(reference)
            value = OOB_VALUES_D[k % len(OOB_VALUES_D)]
        try:
            data[index] = value
        except IndexError:
            errors += 1
            continue
        reference[index] = float(value)
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference))
           if float.hex(left) != float.hex(right)]
    return {"errors": errors, "bad": bad, "final": hexes(stored)}


def oob_i(n, data):
    reference = data.tolist()
    errors = 0
    for k in range(n):
        if k < WARM:
            index, value = 0, 1
        else:
            index = len(reference) if k % 4 == 0 else k % len(reference)
            value = OOB_VALUES_I[k % len(OOB_VALUES_I)]
        try:
            data[index] = value
        except IndexError:
            errors += 1
            continue
        reference[index] = int(value)
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference)) if left != right]
    return {"errors": errors, "bad": bad, "final": stored}


def float_arith_d(n, data):
    reference = [0.0] * len(data)
    for k in range(n):
        index = k % len(data)
        value = k * 0.5 + 1.0
        data[index] = value
        reference[index] = value
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference))
           if float.hex(left) != float.hex(right)]
    return {"bad": bad, "final": hexes(stored)}


def int_arith_i(n, data):
    reference = [0] * len(data)
    for k in range(n):
        index = k % len(data)
        value = k * 2 - 5
        data[index] = value
        reference[index] = value
    stored = data.tolist()
    bad = [k for k, (left, right) in enumerate(zip(stored, reference)) if left != right]
    return {"bad": bad, "final": stored}


def subclass_after(n, base, plain, overriding):
    for k in range(n):
        if k < WARM:
            base[0] = 1.5
        elif k % 2:
            base[0] = 2.5
        else:
            plain[0] = 3.5
    for k in range(n):
        if k < WARM:
            base[1] = 1.5
        elif k % 2:
            base[1] = 4.5
        else:
            overriding[1] = 5.5
    return {"base": hexes(base), "plain": hexes(plain),
            "overriding": hexes(overriding)}


def containers_mixed(n, doubles, values, mapping):
    targets = ((doubles, 1.5), (values, 2.5), (mapping, 3.5))
    for k in range(n):
        target, value = targets[k % len(targets)]
        target[0] = value
    return {"final": [doubles[0], values[0], mapping[0]]}


def run(n):
    results = {}
    probes = {}
    calls = (
        ("stores_d", stores_d, (n, array.array("d", [0.0] * 8))),
        ("stores_i", stores_i, (n, array.array("i", [0] * 8))),
        ("int_values_d", int_values_d, (n, array.array("d", [0.0] * 4))),
        ("errors_d", errors_d, (n, array.array("d", [0.0] * 4))),
        ("errors_i", errors_i, (n, array.array("i", [0] * 4))),
        ("mixed_typecodes", mixed_typecodes, (n,)),
        ("oob_d", oob_d, (n, array.array("d", [0.0] * 4))),
        ("oob_i", oob_i, (n, array.array("i", [0] * 4))),
        ("float_arith_d", float_arith_d, (n, array.array("d", [0.0] * 4))),
        ("int_arith_i", int_arith_i, (n, array.array("i", [0] * 4))),
        ("resized_d", resized_d, (n, array.array("d", [0.0, 0.0, 0.0]))),
        ("resized_i", resized_i, (n, array.array("i", [0, 0, 0]))),
        ("index_objects_d", index_objects_d, (n, array.array("d", [0.0] * 3))),
        ("index_objects_i", index_objects_i, (n, array.array("i", [0] * 3))),
        ("subclass_after", subclass_after,
         (n, array.array("d", [0.0] * 4), PlainSub("d", [0.0] * 4),
          Overriding("d", [0.0] * 4))),
        ("containers_mixed", containers_mixed,
         (n, array.array("d", [0.0] * 2), [0.0, 0.0], {0: 0.0})),
    )
    for name, function, args in calls:
        results[name] = function(*args)
        probes[name] = uops(function)
    opcodes = {name: store_opcodes(function) for name, function, _ in calls}
    print(json.dumps({"results": results, "uops": probes, "opcodes": opcodes},
                     sort_keys=True))


run(WARM + 900)
'''

EXPECTED_UOPS = {
    "stores_d": "_STORE_SUBSCR_ARRAY_D",
    "stores_i": "_STORE_SUBSCR_ARRAY_I",
    "int_values_d": "_STORE_SUBSCR_ARRAY_D",
    "resized_d": "_STORE_SUBSCR_ARRAY_D",
    "resized_i": "_STORE_SUBSCR_ARRAY_I",
    "subclass_after": "_STORE_SUBSCR_ARRAY_D",
    "oob_d": "_STORE_SUBSCR_ARRAY_D",
    "oob_i": "_STORE_SUBSCR_ARRAY_I",
    "float_arith_d": "_STORE_SUBSCR_ARRAY_D",
    "int_arith_i": "_STORE_SUBSCR_ARRAY_I",
}

EXPECTED_OPCODES = {
    "stores_d": "STORE_SUBSCR_ARRAY_D",
    "stores_i": "STORE_SUBSCR_ARRAY_I",
    "int_values_d": "STORE_SUBSCR_ARRAY_D",
    "resized_d": "STORE_SUBSCR_ARRAY_D",
    "resized_i": "STORE_SUBSCR_ARRAY_I",
    "subclass_after": "STORE_SUBSCR_ARRAY_D",
    "oob_d": "STORE_SUBSCR_ARRAY_D",
    "oob_i": "STORE_SUBSCR_ARRAY_I",
    "float_arith_d": "STORE_SUBSCR_ARRAY_D",
    "int_arith_i": "STORE_SUBSCR_ARRAY_I",
}

EXPECTED_ERRORS_D = [
    ["IndexError", "array assignment index out of range"],
    ["IndexError", "array assignment index out of range"],
    ["TypeError", "array indices must be integers"],
    ["TypeError", "must be real number, not str"],
    ["TypeError", "must be real number, not NoneType"],
    ["TypeError", "array indices must be integers"],
    ["ok"],
    ["ok"],
    ["ok"],
]

EXPECTED_ERRORS_I = [
    ["IndexError", "array assignment index out of range"],
    ["IndexError", "array assignment index out of range"],
    ["TypeError", "array indices must be integers"],
    ["TypeError", "'float' object cannot be interpreted as an integer"],
    ["OverflowError", "signed integer is greater than maximum"],
    ["OverflowError", "Python int too large to convert to C long"],
    ["TypeError", "'str' object cannot be interpreted as an integer"],
    ["ok"],
    ["ok"],
    ["ok"],
]

# Absolute finals, derived from the unspecialized incumbent build and checked in
# both runs; a tier-1 defect that the JIT shares cannot hide behind "on == off".
EXPECTED = {
    "stores_d": ["0x1.7e43c8800759cp+996", "0x0.0p+0", "0x0.0p+0",
                 "0x1.8000000000000p+0", "0x1.0000000000000p+1", "0x0.0p+0",
                 "0x0.0p+0", "0x1.0000000000000p+0"],
    "stores_i": [1, 0, -2, 1, 0, -1073741824, 0, 1073741823],
    "int_values_d": ["0x1.0000000000000p+2", "0x0.0p+0", "0x0.0p+0", "0x0.0p+0"],
    "errors_d": ["0x0.0p+0", "0x1.0000000000000p+0", "0x0.0p+0", "0x0.0p+0"],
    "errors_i": [7, 0, 0, 0],
    "oob_d": ["0x1.8000000000000p+0", "0x1.0000000000000p+100",
              "-0x1.0000000000000p-1", "0x1.0000000000000p+2"],
    "oob_i": [1, 4, 1073741823, -1073741824],
    "float_arith_d": ["0x1.af20000000000p+11", "0x1.af30000000000p+11",
                  "0x1.af40000000000p+11", "0x1.af50000000000p+11"],
    "int_arith_i": [13787, 13789, 13791, 13793],
    "mixed_typecodes": [["0x1.8000000000000p+0", "0x0.0p+0", "0x0.0p+0", "0x0.0p+0"],
                        [2, 0, 0, 0],
                        ["0x1.c000000000000p+1", "0x0.0p+0", "0x0.0p+0", "0x0.0p+0"],
                        [4, 0, 0, 0],
                        [5, 0, 0, 0]],
    "subclass_after": {
        "base": ["0x1.4000000000000p+1", "0x1.2000000000000p+2",
                 "0x0.0p+0", "0x0.0p+0"],
        "plain": ["0x1.c000000000000p+1", "0x0.0p+0", "0x0.0p+0", "0x0.0p+0"],
        "overriding": ["0x0.0p+0", "-0x1.6000000000000p+2", "0x0.0p+0",
                       "0x0.0p+0"],
    },
}

def run(jit: bool) -> dict[str, object]:
    env = dict(os.environ, PYTHON_JIT="1" if jit else "0")
    completed = subprocess.run([sys.executable, "-c", PROGRAM], env=env,
                               capture_output=True, text=True, timeout=600)
    if completed.returncode != 0:
        raise AssertionError(f"PYTHON_JIT={int(jit)} exited {completed.returncode}:\n"
                             f"{completed.stderr[-4000:]}")
    return json.loads(completed.stdout)


def check(result: dict[str, object], failures: list[str], label: str,
          jitted: bool) -> None:
    results = result["results"]
    for name in ("stores_d", "stores_i", "resized_d", "resized_i",
                 "index_objects_d", "index_objects_i", "oob_d", "oob_i",
                 "float_arith_d", "int_arith_i"):
        if results[name]["bad"]:
            failures.append(f"{label} {name} differs from its list reference: "
                            f"{results[name]['bad']}")
    for name in ("stores_d", "stores_i", "int_values_d", "errors_d", "errors_i",
                 "mixed_typecodes", "oob_d", "oob_i", "float_arith_d",
                 "int_arith_i"):
        if results[name]["final"] != EXPECTED[name]:
            failures.append(f"{label} {name} final: {results[name]['final']}")
    for name, expected in (("errors_d", EXPECTED_ERRORS_D),
                           ("errors_i", EXPECTED_ERRORS_I)):
        if results[name]["errors"] != expected:
            failures.append(f"{label} {name} errors:\n  got  {results[name]['errors']}\n"
                            f"  want {expected}")
    for name in ("oob_d", "oob_i"):
        if results[name]["errors"] != 225:
            failures.append(f"{label} {name} raised {results[name]['errors']} "
                            f"IndexErrors, want 225")
    if results["subclass_after"] != EXPECTED["subclass_after"]:
        failures.append(f"{label} subclass_after: {results['subclass_after']}")
    for name, expected in EXPECTED_OPCODES.items():
        if expected not in result["opcodes"][name]:
            failures.append(f"{label} {name} never showed {expected}: "
                            f"{result['opcodes'][name]}")
    if not any("STORE_SUBSCR_ARRAY_" in opcode
               for opcode in result["opcodes"]["mixed_typecodes"]):
        failures.append(f"{label} mixed_typecodes never showed an array store: "
                        f"{result['opcodes']['mixed_typecodes']}")
    if not jitted:
        return
    for name, expected in EXPECTED_UOPS.items():
        if expected not in result["uops"][name]:
            failures.append(f"{label} {name} never ran {expected}: {result['uops'][name]}")


def main() -> int:
    jit, interpreter, again = run(True), run(False), run(False)
    failures: list[str] = []
    if jit["results"] != interpreter["results"]:
        failures.append(f"results differ with the JIT:\n  jit {jit['results']}\n"
                        f"  off {interpreter['results']}")
    if interpreter != again:
        failures.append("the JIT-off runs disagree; the program is not deterministic")
    check(jit, failures, "jit", True)
    check(interpreter, failures, "off", False)
    for failure in failures:
        print(f"FAIL  {failure}")
    if not failures:
        print(f"OK    {len(EXPECTED_UOPS)} array store kernels match absolutely with the JIT on and off")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
