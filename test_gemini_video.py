import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import requests

from gemini_video import BATCH_SECONDS, ENDPOINT, VideoAnalysis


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
                {"type": "text", "text": "[한 줄 요약] 개요\n[핵심 내용] 핵심 요약\n[본편 근거] 06:37 화면 UI\n[게임 사업PM 관점] 가설 검증"}
            ]}],
        }

    def analyzer(self, key="local-test-only", day=10):
        return VideoAnalysis(lambda: sqlite3.connect(self.path), post=self.post,
                             clock=lambda: datetime(2026, 12, day), key=key,
                             monotonic=lambda: 0, sleep=Mock())

    def test_without_key_no_network_or_database(self):
        self.assertIsNone(self.analyzer(key="").summarize(self.VIDEO_ID, 1229))
        self.post.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_video_request_and_sequential_attempts(self):
        a = self.analyzer()
        self.assertIsNone(a.summarize("not a video", 1229))
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1801))
        self.assertIn("영상 본편", a.summarize(self.VIDEO_ID, 1229))
        self.assertIn("핵심 내용", a.summarize("T5DcuDXEV3s", 1229))
        self.assertEqual(self.post.call_count, 2)
        a.sleep.assert_called_once_with(5)
        args, kwargs = self.post.call_args_list[0]
        self.assertEqual(args[0], ENDPOINT)
        self.assertFalse(kwargs["json"]["store"])
        self.assertFalse(kwargs["allow_redirects"])
        part = kwargs["json"]["input"][0]
        self.assertEqual(part, {"type":"video","uri":"https://www.youtube.com/watch?v=fPEEA_Klh3g","processing":"agentic"})

    def test_daily_limit_persists_and_resets(self):
        for _ in range(14):
            self.assertIsNotNone(self.analyzer().summarize(self.VIDEO_ID, 1800))
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 420))
        self.assertEqual(self.post.call_count, 14)
        self.assertIsNotNone(self.analyzer(day=11).summarize(self.VIDEO_ID, 1800))
        self.assertEqual(self.post.call_count, 15)

    def test_legacy_budget_migration_and_failed_attempt_count(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE video_analysis_budget (day TEXT PRIMARY KEY, attempts INTEGER NOT NULL)")
            conn.execute("INSERT INTO video_analysis_budget VALUES ('2026-12-10', 3)")
        self.post.return_value.status_code = 503
        self.assertIsNone(self.analyzer().summarize(self.VIDEO_ID, 900))
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertEqual(conn.execute("SELECT attempts, seconds FROM video_analysis_budget").fetchone(), (4, 6300))

    def test_daily_count_limit_persists_and_shorter_video_fits(self):
        a = self.analyzer()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE video_analysis_budget (day TEXT PRIMARY KEY, attempts INTEGER NOT NULL, seconds INTEGER NOT NULL)")
            conn.execute("INSERT INTO video_analysis_budget VALUES ('2026-12-10', 39, 24200)")
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1800))
        self.assertIsNotNone(a.summarize(self.VIDEO_ID, 1000))
        self.assertIsNone(a.summarize(self.VIDEO_ID, 420))
        self.post.assert_called_once()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertEqual(conn.execute("SELECT attempts, seconds FROM video_analysis_budget").fetchone(), (40, 25200))

    def test_batch_cutoff(self):
        a = self.analyzer()
        a.batch_start = 0
        a.monotonic = lambda: BATCH_SECONDS
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1200))
        self.post.assert_not_called()

    def test_quota_timeout_and_incomplete_choose_fallback(self):
        self.post.return_value.status_code = 429
        a = self.analyzer()
        self.assertIsNone(a.summarize(self.VIDEO_ID, 1229))
        self.assertIsNone(a.summarize("T5DcuDXEV3s", 1229))
        self.post.assert_called_once()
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
