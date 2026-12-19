import asyncio
import time
from cli import read_track, presence_data


def timed_presence(track, now=None):
    data = presence_data(track)
    if data is None:
        return None
    now = time.time() if now is None else now
    duration = float(track.get('duration') or 0)
    position = max(0, float(track.get('position') or 0))
    if 0 < duration < 86400 and position < duration:
        data.update(start=int((now-position)*1000), end=int((now-position+duration)*1000))
    return data


