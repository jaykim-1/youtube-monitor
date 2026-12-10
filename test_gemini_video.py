import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import requests

from gemini_video import ENDPOINT, VideoAnalysis


class GeminiVideoTests(unittest.TestCase):
    VIDEO_ID = "fPEEA_Klh3g"

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "budget.db"
        self.post = Mock()
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {
            "status": "completed",
            "steps": [{"type": "model_output", "content": [
                {"type": "text", "text": "[화면 관찰] 06:37 UI\n[발언 요지] 발언.\n[사업 가설과 KPI] 예시"}
            ]}],
        }

    def analyzer(self, key="local-test-only", day=10):
        return VideoAnalysis(lambda: sqlite3.connect(self.path), post=self.post,
                             clock=lambda: datetime(2026, 12, day), key=key)

    def test_without_key_no_network_or_database(self):
        self.assertIsNone(self.analyzer(key="").summarize(self.VIDEO_ID, 1229))
        self.post.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_video_request_and_one_attempt(self):
        a = self.analyzer()
        self.assertIsNone(a.summarize("not a video", 1229))
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1801))
        self.assertIn("영상 본편", a.summarize(self.VIDEO_ID, 1229))
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1229))
        self.post.assert_called_once()
        args, kwargs = self.post.call_args
        self.assertEqual(args[0], ENDPOINT)
        self.assertFalse(kwargs["json"]["store"])
        self.assertFalse(kwargs["allow_redirects"])
        part = kwargs["json"]["input"][0]
        self.assertEqual(part, {"type":"video","uri":"https://www.youtube.com/watch?v=fPEEA_Klh3g","processing":"agentic"})

    def test_daily_limit_persists_and_resets(self):
        for _ in range(3):
            self.assertIsNotNone(self.analyzer().summarize(self.VIDEO_ID, 1229))
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 1229))
        self.assertEqual(self.post.call_count, 3)
        self.assertIsNotNone(self.analyzer(day=11).summarize(self.VIDEO_ID, 1229))
        self.assertEqual(self.post.call_count, 4)

    def test_quota_timeout_and_incomplete_choose_fallback(self):
        self.post.return_value.status_code = 429
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 1229))
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value["status"] = "incomplete"
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 1229))
        self.post.side_effect = requests.Timeout("do-not-log-request-details")
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 1229))
        self.assertEqual(self.post.call_count, 3)

    def test_timestamp_outside_video_chooses_fallback(self):
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 100))


if __name__ == "__main__":
    unittest.main()
