"""Save work: when nothing has moved since the last look, the model would only give the same answer again."""
import cv2

SMALL = (160, 90)                    # the picture is compared in this size: noise disappears, and it is fast
CHANGED = 12                         # a point must get this much lighter or darker (0 to 255)
POINTS = 5                           # so many of the 14,400 points must change
LOOK_ANYWAY = 2.0                    # seconds. Something can move too slowly or too far away to be noticed


class MotionCheck:
    def __init__(self):
        self.before, self.last_look = None, 0.0

    def moved(self, seconds: float, frame) -> bool:
        """Compare with the picture of the last look, not with the last picture. So something very slow is noticed too."""
        grey = cv2.cvtColor(cv2.resize(frame, SMALL, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        now = cv2.GaussianBlur(grey, (3, 3), 0)
        if self.before is not None and seconds - self.last_look < LOOK_ANYWAY:
            if int((cv2.absdiff(now, self.before) > CHANGED).sum()) < POINTS:
                return False
        self.before, self.last_look = now, seconds
        return True
