import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import matplotlib.tri as tri
import numpy as np
from matplotlib import ft2font

assert matplotlib.__version__ == "3.11.2", matplotlib.__version__
assert ft2font.__freetype_version__ == "2.14.3", ft2font.__freetype_version__
figure, axes = plt.subplots(figsize=(2, 2), dpi=50)
axes.plot([0, 1, 2], [0, 1, 4])
axes.set_title("check")
figure.canvas.draw()
pixels = np.asarray(figure.canvas.buffer_rgba())
assert pixels.shape == (100, 100, 4) and pixels.std() > 0, pixels.shape
triangulation = tri.Triangulation([0.0, 1.0, 0.0, 1.0, 0.5], [0.0, 0.0, 1.0, 1.0, 0.5])
assert len(triangulation.triangles) == 4, triangulation.triangles
print("matplotlib", matplotlib.__version__, "ok")
