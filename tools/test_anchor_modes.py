import asyncio
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
from fastapi.testclient import TestClient
from line_anchors import parse_lrc, with_sheet, regroup_segments
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
import server

LRC = "[00:01.00]old first\n[00:04.00]old second\n[00:07.00]\n"

class AnchorModeTests(unittest.TestCase):
    def test_current_words_and_blank_boundaries(self):
        rows = with_sheet(parse_lrc(LRC), "corrected first\n\ncorrected second\n")
        self.assertEqual(rows, [(1.0, "corrected first"), (4.0, "corrected second"), (7.0, "")])
        with self.assertRaises(ValueError):
            with_sheet(parse_lrc(LRC), "one line")

    def test_reflow_preserves_edited_words_and_imported_times(self):
        entries = parse_lrc("[00:01]one two\n[00:04]three four\n")
        mapped = with_sheet(entries, "one\n\ntwo edited three\nfour")
        self.assertEqual(mapped, [(1.0,"one two"), (4.0,"edited three four")])
        words = [dict(text=word,start_time=i,end_time=i+.5) for i,word in enumerate("one two edited three four".split())]
        regrouped = regroup_segments([dict(words=words)], "one\n\ntwo edited three\nfour")
        self.assertEqual([x["text"] for x in regrouped],["one","two edited three","four"])

    def test_import_only_stores_anchors(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(server, "OUT", temp), patch.object(server, "QUEUE", asyncio.Queue()):
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as audio:
                audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000); audio.writeframes(b"\0" * 32000)
            client = TestClient(server.app)
            response = client.post("/api/tracks", data=dict(artist="Test", title="Anchors", lyrics="edited first\nedited second", lrc=LRC), files={"audio": ("test.wav", buffer.getvalue(), "audio/wav")})
            self.assertEqual(response.status_code, 200, response.text)
            base = response.json()["base"]
            self.assertIsNone(response.json()["job"])
            self.assertTrue(server.QUEUE.empty())
            self.assertEqual(server.load_state(base)["lrc_anchors"]["lrc"], LRC)
            self.assertEqual(Path(server.sheet_path(base)).read_text(), "edited first\nedited second\n")
            self.assertFalse(Path(server.corrections(base)).exists())
            client.close()

    def test_routes_and_mismatch_preserve_active_files(self):
        class Job:
            base = "Test - Anchors"
            params = {}
            commands = []
            async def sh(self, argv): self.commands.append(argv); return []
            def say(self, message): pass
            def phase(self, name): pass
            def plan(self, *args): pass
        with tempfile.TemporaryDirectory() as temp, patch.object(server, "OUT", temp), patch.object(server, "vocal_stem", return_value="vocals.flac"), patch.object(server, "instrumentals", return_value=["minus.flac"]):
            base = Job.base
            folder = Path(temp) / base / "lyrics"; folder.mkdir(parents=True)
            sheet = Path(server.sheet_path(base)); sheet.write_text("edited first\nedited second\n")
            corrections = Path(server.corrections(base)); corrections.write_text("MANUAL TIMINGS")
            server.store_line_anchors(base, {"lrc": LRC})
            job = Job(); job.commands = []; job.params = dict(use_imported=True, dry_run=True)
            asyncio.run(server.step_align(job))
            self.assertIn("lrc_align.py", job.commands[0][1])
            self.assertIn("--sheet", job.commands[0])
            self.assertIn("--dry-run", job.commands[0])
            self.assertEqual(corrections.read_text(), "MANUAL TIMINGS")
            job = Job(); job.commands = []; job.params = dict(use_imported=False, dry_run=True)
            asyncio.run(server.step_align(job))
            self.assertIn("align_reference.py", job.commands[0][1])
            self.assertNotIn("--sheet", job.commands[0])
            self.assertEqual(server.saved_lrc_anchors(base, server.load_state(base))["lrc"], LRC)
            sheet.write_text("only one line")
            job = Job(); job.commands = []; job.params = dict(use_imported=True)
            with self.assertRaises(ValueError): asyncio.run(server.step_align(job))
            self.assertEqual(job.commands, [])
            self.assertEqual(sheet.read_text(), "only one line")
            self.assertEqual(corrections.read_text(), "MANUAL TIMINGS")
