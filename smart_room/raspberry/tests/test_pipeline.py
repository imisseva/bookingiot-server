import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vision.landmark import make_square_crop
from vision.alignment import align_arcface_112, five_points_from_wflw98
from vision.pipeline import VisionPipeline
from communication.image_uploader import ImageUploader


class FakeHttpResponse:
    def __init__(self, req, bad=False):
        self.request_id = req['request_id']
        self.bad = bad
    def raise_for_status(self):
        return None
    def json(self):
        return {"request_id": "wrong" if self.bad else self.request_id,
                "recognized": True, "person": {"id": "person_1"},
                "access": {"granted": True}}


class FakeSession:
    def __init__(self, bad=False):
        self.calls=[];self.bad=bad
    def post(self,url,**kwargs):
        self.calls.append((url,kwargs))
        return FakeHttpResponse(kwargs['data'],self.bad)


class TestPipeline(unittest.TestCase):
    def test_crop_padding_and_mapping(self):
        img = np.full((100, 120, 3), 150, np.uint8)
        geo = make_square_crop(img, (-8, 0, 50, 65), scale=1.25)
        self.assertEqual(geo.crop_rgb.shape, (256,256,3))
        xy = geo.to_original(np.array([[0,0],[1,1]],np.float32))
        self.assertAlmostEqual(float(xy[1,0]-xy[0,0]),geo.side)
        self.assertTrue(np.any(geo.crop_rgb[0,0]==0))

    def test_alignment_points(self):
        from vision.alignment import ARCFACE_TEMPLATE
        points = np.zeros((98,2),np.float32)
        points[96] = [45,50]
        points[97] = [76,50]
        points[60:68] = [45,50]
        points[68:76] = [76,50]
        points[54] = [60,73]
        points[76] = [45,92]
        points[82] = [75,92]
        keys = five_points_from_wflw98(points)
        self.assertEqual(keys.shape,(5,2))
        aligned=align_arcface_112(np.zeros((150,150,3),np.uint8),points)
        self.assertEqual(aligned.shape,(112,112,3))

    def test_real_models_astronaut(self):
        path=ROOT/'tests/fixtures/astronaut.jpg'
        if not path.exists():
            self.skipTest('Local demo image not available')
        image=cv2.imread(str(path))
        p=VisionPipeline(ROOT/'models/yunet.onnx', ROOT/'models/d3.onnx',
                         min_face_width=25,min_blur_variance=0,min_face_ratio=0)
        result=p.process(image)
        self.assertIsNotNone(result)
        self.assertEqual(result.bgr112.shape,(112,112,3))
        self.assertEqual(result.landmarks98.shape,(98,2))
        self.assertEqual(len(result.pose),3)

    def test_upload_contract_and_reject_wrong_id(self):
        fake_aligned=SimpleNamespace(bgr112=np.zeros((112,112,3),np.uint8),pose=(0,0,0))
        s=SimpleNamespace(web_recognition_url='https://example.test/api/v1/recognitions',
                          web_device_token='abc',room_id='room01',device_id='pi01',
                          upload_timeout=5,jpeg_quality=90)
        session=FakeSession()
        client=ImageUploader(s,session)
        result=client.recognize(fake_aligned)
        self.assertTrue(result['access']['granted'])
        self.assertIn('image',session.calls[0][1]['files'])
        with self.assertRaises(ValueError):
            ImageUploader(s,FakeSession(bad=True)).recognize(fake_aligned)


if __name__=='__main__':
    unittest.main()
