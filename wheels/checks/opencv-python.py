import cv2
import numpy as np

assert cv2.__version__ == "5.1.0", cv2.__version__
image = np.zeros((64, 64, 3), dtype=np.uint8)
cv2.rectangle(image, (16, 16), (47, 47), (0, 200, 0), -1)
gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
assert int(gray[32, 32]) == round(0.587 * 200), int(gray[32, 32])
contours, _ = cv2.findContours((gray > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
assert len(contours) == 1 and cv2.contourArea(contours[0]) == 31 * 31, contours
blurred = cv2.GaussianBlur(gray, (5, 5), 0)
assert blurred[32, 32] == gray[32, 32] and 0 < blurred[16, 16] < gray[32, 32], (blurred[32, 32], blurred[16, 16])
ok, png = cv2.imencode(".png", image)
assert ok and np.array_equal(cv2.imdecode(png, cv2.IMREAD_COLOR), image)
ok, jpeg = cv2.imencode(".jpg", image)
assert ok and cv2.imdecode(jpeg, cv2.IMREAD_COLOR).shape == image.shape
resized = cv2.resize(image, (32, 32), interpolation=cv2.INTER_AREA)
assert resized.shape == (32, 32, 3) and tuple(resized[16, 16]) == (0, 200, 0), resized[16, 16]
print("opencv-python", cv2.__version__, "ok")
