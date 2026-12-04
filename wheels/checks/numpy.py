import numpy as np

assert np.__version__ == "2.3.5", np.__version__
matrix = np.array([[4.0, 7.0], [2.0, 6.0]])
assert np.allclose(matrix @ np.linalg.inv(matrix), np.eye(2))
assert np.allclose(np.linalg.solve(matrix, [1.0, 2.0]), [-0.5, 0.5])
signal = np.sin(np.linspace(0.0, 8.0 * np.pi, 256))
assert np.allclose(np.fft.ifft(np.fft.fft(signal)).real, signal)
values = np.random.default_rng(1).standard_normal(100_000)
assert abs(float(values.mean())) < 0.02
assert np.array_equal(np.sort(np.array([3, 1, 2], dtype=np.int64)), [1, 2, 3])
assert np.dtype("float16").itemsize == 2
print("numpy", np.__version__, "ok")
