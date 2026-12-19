import unittest
import threading
from unittest.mock import patch
from types import SimpleNamespace as NS
from backend import timed_presence

class BackendTests(unittest.TestCase):
    def test_timestamps_and_pause(self):
        track=dict(title='Song',artist='Artist',playing=True,duration=180,position=30)
        data=timed_presence(track,now=1000)
        self.assertEqual(data['start'],970000)
        self.assertEqual(data['end'],1150000)
        track['playing']=False
        self.assertIsNone(timed_presence(track,now=1000))
if __name__=='__main__':unittest.main()
