"""Local OpenCV preview: the camera thread supplies frames; main thread shows them."""
import threading
import cv2

class PreviewBuffer:
    """Keep only the newest frame, so GUI never delays face recognition."""
    def __init__(self):
        self.lock = threading.Lock()
        self.latest_frame = None

    def update(self, frame):
        with self.lock:
            self.latest_frame = frame.copy()

    def get_frame(self):
        with self.lock:
            return None if self.latest_frame is None else self.latest_frame.copy()


def draw_debug(frame, debug, status):
    """Draw latest recognition diagnostics; no face images are saved to disk."""
    frame = frame.copy()
    if debug:
        box = debug.get('bbox')
        if box is not None:
            x,y,w,h = map(int, box)
            cv2.rectangle(frame, (x,y), (x+w,y+h), (0,255,0), 2)
        for pt in (debug.get('landmarks') if debug.get('landmarks') is not None else []):
            cv2.circle(frame, (int(pt[0]),int(pt[1])), 1, (0,180,255), -1)
    cv2.rectangle(frame, (0,0), (frame.shape[1],76), (0,0,0), -1)
    text = (status or 'waiting for scan')[:90]
    cv2.putText(frame, text, (10,23), cv2.FONT_HERSHEY_SIMPLEX, .58,
                (0,255,180), 2, cv2.LINE_AA)
    if debug:
        parts = [debug.get('status', '?')]
        if debug.get('score') is not None: parts.append(f"score={debug['score']:.2f}")
        if debug.get('blur') is not None: parts.append(f"blur={debug['blur']:.1f}")
        if debug.get('pose') is not None:
            yaw,pitch,_ = debug['pose']
            parts.append(f"yaw={yaw:.1f} pitch={pitch:.1f}")
        cv2.putText(frame, '  '.join(parts), (10,52), cv2.FONT_HERSHEY_SIMPLEX,
                    .45, (255,255,255), 1, cv2.LINE_AA)
    return frame
