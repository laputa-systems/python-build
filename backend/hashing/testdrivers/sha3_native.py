import _sha3
import array
import hashlib
import warnings

vectors = {
    "sha3_224": "e642824c3f8cf24ad09234ee7d3c766fc9a3a5168d0c94ad73b46fdf",
    "sha3_256": "3a985da74fe225b2045c172d6bd390bd855f086e3e9d525b46bfe24511431532",
    "sha3_384": "ec01498288516fc926459f58e2c6ad8df9b473cb0fc08c2596da7cf0e49be4b298d88cea927ac7f539f1edf228376d25",
    "sha3_512": "b751850b1a57168a5693cd924b6b096e08f621827444f70d884f5d0240d2712e10e116e9192af3c91a7ec57647e3934057340b4cf408d5a56592f8274eec53f0",
}

for name, expected in vectors.items():
    constructor = getattr(_sha3, name)
    value = constructor(b"a")
    assert type(value) is constructor
    assert type(value)(b"abc").hexdigest() == expected
    value.update(b"")
    value.update(memoryview(b""))
    copied = value.copy()
    value.update(b"bc")
    assert value.hexdigest() == expected
    assert value.hexdigest() == expected
    copied.update(memoryview(b"bc"))
    assert copied.hexdigest() == expected
    copied.update(array.array("B", [33]))
    assert copied.hexdigest() != value.hexdigest()
    assert getattr(hashlib, name)(b"abc").hexdigest() == expected
    for kwargs in ({"string": None}, {"data": b"a", "string": None}):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            try:
                constructor(**kwargs)
            except TypeError:
                pass
            else:
                raise AssertionError((name, kwargs))
    try:
        constructor().update(memoryview(b"abc")[::2])
    except BufferError:
        pass
    else:
        raise AssertionError((name, "accepted non-contiguous input"))

assert len({type(getattr(_sha3, name)()) for name in vectors}) == 4
assert _sha3.shake_128(b"abc").hexdigest(4) == "5881092d"
assert _sha3.shake_256(b"abc").hexdigest(4) == "48336660"
