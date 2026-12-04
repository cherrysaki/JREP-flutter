"""Exercise real recorder and monitor methods without camera, network, or GUI."""
import ast
import importlib.util
import json
import math
import tempfile
import time
import unittest
from collections import deque, namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from google.protobuf import descriptor_pb2

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('face_recording', ROOT / 'libs/face_recording.py')
recording = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recording)


def definitions(path, namespace):
    tree = ast.parse(path.read_text())
    tree.body = [n for n in tree.body if isinstance(n, (ast.Assign, ast.FunctionDef, ast.ClassDef))]
    exec(compile(tree, str(path), 'exec'), namespace)
    return namespace


class Widget:
    def __init__(self, *args): pass
    def setWindowTitle(self, *args): pass
    def resize(self, *args): pass


def monitor_namespace():
    ns = dict(__file__=str(ROOT / 'all3.py'), Path=Path, np=np, cv2=cv2, math=math,
              time=time, deque=deque, QWidget=Widget, IRIS_OK=True,
              FaceRawRecorder=recording.FaceRawRecorder,
              PackageNotFoundError=LookupError, version=lambda name: 'test',
              QApplication=SimpleNamespace(primaryScreen=lambda: SimpleNamespace(
                  availableGeometry=lambda: SimpleNamespace(width=lambda:1280, height=lambda:820))),
              QTimer=Mock, QMessageBox=Mock(),
              FaceLandmarksDetector=lambda: SimpleNamespace(landmark_indices={}), IrisDetector=Mock)
    definitions(ROOT / 'all3.py', ns)
    cls = ns['IntegratedMonitorWindow']
    cls._apply_stylesheet = lambda self: None
    def ui(self):
        for key in ['edit_subject', 'btn_start', 'btn_stop', 'btn_calib', 'status_label',
                    'video_label', 'label_blink_total', 'label_blink_window', 'label_blink_rate',
                    'label_focused', 'label_concentration_score', 'label_drowsy_ratio',
                    'label_absence_count', 'label_absence_time', 'label_seated_rate',
                    'label_total_time', 'label_focused_time', 'label_face_pos']:
            setattr(self, key, Mock())
        self.edit_subject.text.return_value = 'subject/test'
        self.status_label.text.return_value = ''
    cls._init_ui = ui
    for name in ['_set_blink_calib_ui', '_show_blink_calibration_popup', '_draw_blink_calib_overlay',
                 '_update_focus_notification', '_update_face_close_notification', '_send_gas']:
        setattr(cls, name, Mock())
    ns['log_rate_limited'] = Mock()
    return ns


class FaceRecordingTests(unittest.TestCase):
    def test_numeric_precision_missing_and_protobuf_presence(self):
        proto = descriptor_pb2.FileDescriptorProto(name='example', package='face')
        # Repeated fields and nested messages must also survive serialization.
        proto.message_type.add(name='Landmark')
        value = {'v': np.float32(.12345678), 'xyz': np.array([[1., 2., 3.]]),
                 'nan': float('nan'), 'absent': None, 'proto': proto}
        data = recording.json_value(value)
        self.assertEqual(data['v'], float(value['v']))
        self.assertEqual(data['xyz'], [[1., 2., 3.]])
        self.assertIsNone(data['nan'])
        self.assertNotIn('syntax', data['proto'])
        self.assertEqual(data['proto']['message_type'][0]['name'], 'Landmark')
        json.dumps(data, allow_nan=False)
        solution = namedtuple('SolutionOutputs', ['multi_face_landmarks', 'extra_output'])
        solution.multi_face_landmarks = [proto]
        solution.extra_output = None
        native = recording.json_value(solution)
        self.assertEqual(native['multi_face_landmarks'][0]['name'], 'example')
        self.assertIsNone(native['extra_output'])

    def test_frames_end_restart_and_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            rec = recording.FaceRawRecorder(directory, '../subject', {})
            data = {'xyz': np.array([[.12345678901234567, -.5, 3.]]), 'state': {'blink': 1}}
            rec.write_frame(1234567890.125, (480,640,3), data, .25)
            data['state']['blink'] = 999
            rec.write_frame(1234567891, None, {'face_detected':False}, 1.25)
            rec.close(); rec.close()
            rows = [json.loads(line) for line in rec.path.read_text().splitlines()]
            self.assertEqual([r['type'] for r in rows], ['session','frame','frame','session_end'])
            self.assertEqual(rows[1]['data']['xyz'], data['xyz'].tolist())
            self.assertEqual(rows[1]['data']['state']['blink'], 1)
            self.assertEqual(rows[1]['elapsed_sec'], .25)
            self.assertEqual(rows[1]['image_width'], 640)
            self.assertIsNone(rows[2]['image_width'])
            self.assertEqual(rows[-1]['frame_count'], 2)
            with self.assertRaises(ValueError): rec.write_frame(0, None, {})
            other = recording.FaceRawRecorder(directory, '../subject', {})
            self.assertNotEqual(rec.path, other.path)
            other.close()

    def test_detector_clears_native_result_on_error(self):
        ns = definitions(ROOT / 'libs/face.py', dict(np=np))
        det = ns['FaceLandmarksDetector'].__new__(ns['FaceLandmarksDetector'])
        lm = SimpleNamespace(x=.25, y=.5, z=-.1)
        result = namedtuple('Result','multi_face_landmarks')([SimpleNamespace(landmark=[lm])])
        det.face_mesh_detector = SimpleNamespace(process=Mock(return_value=result))
        image = np.zeros((100,200,3), dtype=np.uint8)
        np.testing.assert_allclose(det.predict(image)[0], [[50,50,-20]])
        self.assertIs(det.last_result, result)
        det.face_mesh_detector.process.side_effect = RuntimeError('lost')
        with self.assertRaises(RuntimeError): det.predict(image)
        self.assertIsNone(det.last_result)
        det.face_mesh_detector.process.side_effect = None
        det.face_mesh_detector.process.return_value = SimpleNamespace(multi_face_landmarks=None)
        self.assertEqual(det.predict(image), [])

    def test_iris_keeps_exact_network_output_before_right_eye_correction(self):
        ns = definitions(ROOT / 'libs/iris.py', dict(
            np=np, torch=Mock(), Variable=lambda x: x,
            Image=SimpleNamespace(fromarray=lambda image: image),
            nn=SimpleNamespace(Module=object)))
        det = ns['IrisDetector'].__new__(ns['IrisDetector'])
        contour = np.full((71, 3), .12345678, dtype=np.float32)
        iris = np.full((5, 3), .23456789, dtype=np.float32)
        outputs = []
        for values in (contour, iris):
            tensor = Mock()
            tensor.squeeze.return_value.reshape.return_value.detach.return_value.cpu.return_value.numpy.side_effect = values.copy
            outputs.append(tensor)
        det.iris_detector = Mock(return_value=tuple(outputs))
        det.horizontal_flip = np.fliplr
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        det.predict(image)
        left = det.last_model_output
        right_contour, right_iris = det.predict(image, isLeft=False)
        right = det.last_model_output
        self.assertFalse(left['input_horizontally_flipped'])
        self.assertTrue(right['input_horizontally_flipped'])
        np.testing.assert_array_equal(right['eye_contour_xyz'], contour)
        np.testing.assert_array_equal(right['iris_xyz'], iris)
        np.testing.assert_array_equal(right_contour[:, 0], 64 - contour[:, 0])
        np.testing.assert_array_equal(right_iris[:, 0], 64 - iris[:, 0])
        # Subtraction in float32 loses low bits, so reversing the correction
        # cannot recover the exact raw network output from returned coordinates.
        self.assertFalse(np.array_equal(64 - right_contour[:, 0], contour[:, 0]))
        right_contour[:] = 0
        np.testing.assert_array_equal(left['eye_contour_xyz'], contour)
        np.testing.assert_array_equal(right['eye_contour_xyz'], contour)
        with tempfile.TemporaryDirectory() as directory:
            rec = recording.FaceRawRecorder(directory, 'test', {})
            rec.write_frame(time.time(), image.shape, {'left': left, 'right': right})
            rec.close()
            data = json.loads(rec.path.read_text().splitlines()[1])['data']
            self.assertEqual(data['right']['eye_contour_xyz'], contour.tolist())
            self.assertEqual(data['right']['iris_xyz'], iris.tolist())
        det.iris_detector.side_effect = RuntimeError('inference failed')
        with self.assertRaises(RuntimeError):
            det.predict(image)
        self.assertIsNone(det.last_model_output)

    def test_start_stop_close_restart_and_write_failure(self):
        ns = monitor_namespace()
        with tempfile.TemporaryDirectory() as directory:
            ns['FACE_RAW_OUTPUT_DIR'] = Path(directory)
            cap = Mock()
            cap.isOpened.return_value = True
            cap.read.return_value = (True, np.zeros((100,200,3), dtype=np.uint8))
            old_capture = cv2.VideoCapture
            cv2.VideoCapture = Mock(return_value=cap)
            try:
                mon = ns['IntegratedMonitorWindow']()
                mon.start_monitor()
                first = mon.face_recorder
                mon._face_frame = {'face_detected':False}
                self.assertTrue(mon._record_face_frame(time.time(), (100,200,3), 0))
                mon.stop_monitor()
                self.assertTrue(first.file.closed)
                self.assertEqual(json.loads(first.path.read_text().splitlines()[-1])['frame_count'],1)
                mon.start_monitor()
                second = mon.face_recorder
                self.assertNotEqual(first.path, second.path)
                second.write_frame = Mock(side_effect=OSError('disk full'))
                self.assertFalse(mon._record_face_frame(time.time(), (100,200,3), 0))
                self.assertIsNone(mon.face_recorder)
                self.assertIsNone(mon.cap)
                self.assertTrue(second.file.closed)
                mon.start_monitor()
                third = mon.face_recorder
                event = Mock()
                mon.closeEvent(event)
                self.assertTrue(third.file.closed)
                event.accept.assert_called_once()
                ns['FaceRawRecorder'] = Mock(side_effect=OSError('permission denied'))
                mon.start_monitor()
                self.assertIsNone(mon.cap)
            finally:
                cv2.VideoCapture = old_capture

    def test_frame_loop_records_capture_failures_and_clears_old_values(self):
        ns = monitor_namespace()
        ns.update(QImage=Mock(), QPixmap=Mock(),
                  Qt=SimpleNamespace(KeepAspectRatio=1, SmoothTransformation=2))
        mon = ns['IntegratedMonitorWindow']()
        frame = np.zeros((100,200,3), dtype=np.uint8)
        mon.cap = Mock()
        mon.cap.read.side_effect = [(True,frame),(True,frame),(False,None)]
        mon._process_vpg = Mock()
        count = [0]
        def process(f,d):
            if count[0] == 0:
                mon._face_frame['face_detected'] = True
                mon._face_frame['face_landmarks_image_xyz'] = [[[1.,2.,3.]]]
                count[0] += 1
            else:
                raise RuntimeError('lost tracking')
        mon._process_iris = process
        with tempfile.TemporaryDirectory() as directory:
            rec = recording.FaceRawRecorder(directory, 'test', {})
            mon.face_recorder = rec
            mon._on_frame(); mon._on_frame(); mon._on_frame()
            rec.close()
            frames = [json.loads(line) for line in rec.path.read_text().splitlines()][1:-1]
            self.assertEqual(len(frames),3)
            self.assertTrue(frames[0]['data']['face_detected'])
            self.assertFalse(frames[1]['data']['face_detected'])
            self.assertEqual(frames[1]['data']['face_landmarks_image_xyz'],[])
            self.assertEqual(frames[1]['data']['errors'][0]['stage'],'face_processing')
            self.assertEqual(frames[2]['data']['errors'][0]['stage'],'camera')
            self.assertIsNone(frames[2]['image_width'])

    def test_full_iris_snapshot_and_missing_face(self):
        ns = monitor_namespace()
        mon = ns['IntegratedMonitorWindow']()
        frame = np.zeros((480,640,3), dtype=np.uint8)
        rng = np.random.default_rng(10)
        mesh = rng.uniform(50,200,(478,3))
        contour = rng.uniform(10,50,(71,3)).astype(np.float32)
        iris = rng.uniform(20,40,(5,3)).astype(np.float32)
        mon.face_lm_detector = SimpleNamespace(predict=Mock(return_value=[mesh]),
            last_result=namedtuple('Result','multi_face_landmarks')(None))
        mon.iris_detector = SimpleNamespace(patch_size=64,
            preprocess=lambda f,d:(frame,frame,(np.array([100,200,0]),2.),(np.array([300,200,0]),2.)),
            predict=lambda *a,**kw:(contour,iris),
            postprocess=lambda c,i,config:(c*2+config[0],i*2+config[0]))
        def predict_eye(image, isLeft=True):
            mon.iris_detector.last_model_output = {
                'eye_contour_xyz': contour.copy(), 'iris_xyz': iris.copy(),
                'input_horizontally_flipped': not isLeft}
            return contour, iris
        mon.iris_detector.predict = predict_eye
        mon.session_start_time=time.time()
        mon.last_focus_eval_time=time.time()
        mon.left_blinker.calib_done = mon.right_blinker.calib_done = True
        def empty():
            return {'face_detected':False, 'face_landmarks_image_xyz':[],
                    'face_model_output':None,'iris':{},'derived':{},'errors':[]}
        mon._face_frame = empty()
        mon._process_iris(frame,frame.copy())
        data = recording.json_value(mon._face_frame)
        self.assertTrue(data['face_detected'])
        self.assertEqual(len(data['face_landmarks_image_xyz'][0]),478)
        self.assertEqual(data['iris']['left']['model_contour_xyz'],contour.tolist())
        self.assertEqual(data['iris']['left']['native_model_output']['eye_contour_xyz'],contour.tolist())
        self.assertFalse(data['iris']['left']['native_model_output']['input_horizontally_flipped'])
        self.assertTrue(data['iris']['right']['native_model_output']['input_horizontally_flipped'])
        self.assertEqual(data['iris']['right']['image_iris_xyz'],(iris*2+np.array([300,200,0])).tolist())
        expected_ear = ns['compute_eye_metrics'](contour*2+np.array([100,200,0]),iris*2+np.array([100,200,0]),None)[0]
        self.assertEqual(data['derived']['eyes']['left']['ear'],expected_ear)
        self.assertIn('rotation_vector',data['derived']['head_pose'])
        self.assertIn('score_inputs',data['derived'])
        self.assertEqual(data['errors'],[])
        mon.face_lm_detector.predict.return_value=[]
        mon._face_frame=empty()
        mon._process_iris(frame,frame.copy())
        data=recording.json_value(mon._face_frame)
        self.assertEqual(data['iris'],{})
        self.assertIsNone(data['derived']['face_position'])
        self.assertIsNone(data['derived']['is_focused'])
        self.assertNotIn('head_pose', data['derived'])
        # A failed iris call must leave face coordinates and a stage-specific error.
        mon.face_lm_detector.predict.return_value=[mesh]
        mon.iris_detector.predict=Mock(side_effect=RuntimeError('bad crop'))
        mon._face_frame=empty()
        mon._process_iris(frame,frame.copy())
        self.assertTrue(mon._face_frame['face_detected'])
        self.assertEqual(mon._face_frame['errors'][0]['stage'],'iris')
        self.assertNotIn('eyes',mon._face_frame['derived'])

if __name__ == '__main__':
    unittest.main()
