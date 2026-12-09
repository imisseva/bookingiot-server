import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.recognition import RecognitionService


class FakeUploader:
    def __init__(self, granted=True):
        self.granted = granted

    def recognize(self, face, purpose='entry'):
        return {'recognized':self.granted,'request_id':'rec_000101',
                'person':{'id':'person_123'} if self.granted else None,
                'access':{'granted':self.granted}}


class FakeUART:
    def __init__(self): self.calls=[]
    def send(self, cmd, **kwargs): self.calls.append((cmd,kwargs))


class FakeOccupancy:
    def __init__(self): self.entry=None
    def authorize_entry(self, **kwargs): self.entry=kwargs;return True


class TestRecognitionEntryLink(unittest.TestCase):
    def test_granted_face_links_uart_session_to_person_and_request(self):
        uart=FakeUART(); occupancy=FakeOccupancy()
        service=RecognitionService(SimpleNamespace(open_door_on_grant=True),
                                   FakeUploader(),uart,occupancy=occupancy)
        service._recognize_async(object())
        self.assertEqual(len(uart.calls),1)
        cmd, kwargs=uart.calls[0]
        self.assertEqual(cmd,'open_door')
        self.assertEqual(kwargs['recognition_request_id'],'rec_000101')
        self.assertEqual(occupancy.entry['person_id'],'person_123')
        self.assertEqual(occupancy.entry['recognition_request_id'],'rec_000101')
        self.assertEqual(occupancy.entry['session_id'],kwargs['command_id'])

    def test_denied_face_does_not_open_door(self):
        uart=FakeUART(); occupancy=FakeOccupancy()
        service=RecognitionService(SimpleNamespace(open_door_on_grant=True),
                                   FakeUploader(False),uart,occupancy=occupancy)
        service._recognize_async(object())
        self.assertEqual(uart.calls,[])
        self.assertIsNone(occupancy.entry)


if __name__=='__main__':unittest.main()
