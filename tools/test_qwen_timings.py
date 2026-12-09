"""Run with .venv/bin/python -m unittest discover -s tools -p test_qwen_timings.py."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from qwen_timings import corrections_from_qwen


def sample():
    return dict(duration=30, model="asr", aligner="aligner", segments=[
        dict(text="Don't stop. Straße, now!", words=[
            dict(text="Don't", start_time=20, end_time=21),
            dict(text="stop", start_time=21, end_time=22),
            dict(text="Straße", start_time=23, end_time=23),
            dict(text="now", start_time=23.5, end_time=25)])])


class QwenTimingsTests(unittest.TestCase):
    def test_text_offsets_and_zero_duration(self):
        data = corrections_from_qwen(sample())
        self.assertEqual([s["text"] for s in data["corrected_segments"]],
                         ["Don't stop.", "Straße, now!"])
        self.assertEqual(data["corrected_segments"][0]["start_time"], 20)
        self.assertEqual(data["metadata"]["zero_duration_words"], 1)

    def test_invalid_times_and_text(self):
        for start, end in [(float("nan"), 21), (-1, 21), (22, 21), (20, 31)]:
            data = sample()
            data["segments"][0]["words"][0].update(start_time=start, end_time=end)
            with self.assertRaises(ValueError):
                corrections_from_qwen(data)
        for text in ["different", ""]:
            data = sample()
            data["segments"][0]["text"] = text
            with self.assertRaises(ValueError):
                corrections_from_qwen(data)
        data = sample()
        data["segments"][0]["words"] = []
        with self.assertRaises(ValueError):
            corrections_from_qwen(data)
        data = sample()
        data["segments"][0]["words"][1].update(start_time=18, end_time=19)
        with self.assertRaises(ValueError):
            corrections_from_qwen(data)

    def test_apply_backups_and_failed_import(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
        import server
        class Job:
            base = "test"
            id = "testjob"
            result = {}
            def say(self, message):
                pass
        with tempfile.TemporaryDirectory() as temp, patch.object(server, "OUT", temp):
            folder = Path(temp) / "test" / "lyrics"
            folder.mkdir(parents=True)
            draft = Path(server.lyr("test", "Qwen Timings", ".json"))
            draft.write_text(json.dumps(corrections_from_qwen(sample())))
            sheet = Path(server.sheet_path("test"))
            timings = Path(server.corrections("test"))
            sheet.write_text("manual sheet")
            timings.write_text("manual timings")
            server.save_state("test", verified_at=123)
            asyncio.run(server.step_qwen_apply(Job()))
            backups = [p.read_text() for p in folder.glob("*.bak-*")]
            self.assertIn("manual sheet", backups)
            self.assertIn("manual timings", backups)
            self.assertEqual(server.load_state("test")["verified_at"], 0)
            before = timings.read_bytes()
            draft.write_text("{}")
            with self.assertRaises(RuntimeError):
                asyncio.run(server.step_qwen_apply(Job()))
            self.assertEqual(timings.read_bytes(), before)
