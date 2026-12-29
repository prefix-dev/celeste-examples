import unittest

from fetch_model import SHA256, verify


class ModelTest(unittest.TestCase):
    def test_refuses_a_truncated_or_replaced_model(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify(b"not an ONNX file", SHA256)
