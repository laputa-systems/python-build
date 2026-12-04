import _sha3
import array
import hashlib
import warnings
from concurrent.futures import ThreadPoolExecutor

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
assert _sha3.shake_128(b"abc").hexdigest(64) == (
    "5881092dd818bf5cf8a3ddb793fbcba74097d5c526a6d35f97b83351940f2cc8"
    "44c50af32acd3f2cdd066568706f509bc1bdde58295dae3f891a9a0fca578378"
)
assert _sha3.shake_256(b"abc").hexdigest(64) == (
    "483366601360a8771c6863080cc4114d8db44530f8f1e1ee4f94ea37e78b5739"
    "d5a15bef186a5386c75744c0527e1faa9f8726e462a12a4feb06bd8801e751e4"
)

for name, rate in (("shake_128", 168), ("shake_256", 136)):
    constructor = getattr(_sha3, name)
    for size in (0, 1, rate - 1, rate, rate + 1, 2 * rate + 1):
        message = bytes(i % 256 for i in range(size))
        value = constructor(message[:size // 2])
        value.update(memoryview(message[size // 2:]))
        copied = value.copy()
        for length in (0, 1, rate - 1, rate, rate + 1, 2 * rate + 1, 1023, 1024, 1025, 2051):
            expected = constructor(message).digest(length)
            assert value.digest(length) == expected
            assert value.digest(length) == expected
            assert value.hexdigest(length) == expected.hex()
            assert copied.digest(length) == expected
        copied.update(b"!")
        assert copied.digest(rate + 1) == constructor(message + b"!").digest(rate + 1)
        assert value.digest(rate + 1) == constructor(message).digest(rate + 1)
    for length, error in ((-1, ValueError), (1 << 32, OverflowError)):
        for method in ("digest", "hexdigest"):
            try:
                getattr(constructor(), method)(length)
            except error:
                pass
            else:
                raise AssertionError((name, method, length))
    shared = constructor()
    chunk = b"a" * 4096
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(shared.update, (chunk,) * 4))
    assert shared.digest(rate + 1) == constructor(chunk * 4).digest(rate + 1)
