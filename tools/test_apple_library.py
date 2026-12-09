"""Local integration checks; does not access Apple accounts or make purchases."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import apple_library
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
import server


class AppleLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.media = self.root / "media"
        self.media.mkdir()
        self.song = self.media / "Artist" / "Album" / "01 Song.m4a"
        self.song.parent.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.1",
                        "-metadata", "title=Song", "-metadata", "artist=Artist", "-metadata", "album=Album",
                        "-c:a", "aac", str(self.song)], check=True)
        config = self.root / "apple.json"
        config.write_text(json.dumps(dict(roots=[str(self.media)], store_country="kz")))
        self.patch_config = patch.object(apple_library, "CONFIG", config)
        self.patch_config.start()
        self.output = self.root / "output"
        self.output.mkdir()
        self.patch_output = patch.object(server, "OUT", str(self.output))
        self.patch_output.start()
        self.client = TestClient(server.app)

    def tearDown(self):
        self.client.close()
        self.patch_output.stop()
        self.patch_config.stop()
        self.temp.cleanup()

    def test_metadata_refresh_and_path_boundary(self):
        response = self.client.get("/api/apple-library", params={"q": "artist song"}).json()
        self.assertEqual(response["matched"], 1)
        row = response["items"][0]
        self.assertEqual(row["title"], "Song")
        self.assertTrue(row["playable"])
        self.assertEqual(apple_library.resolve(row["id"]), self.song)
        outside = self.root / "outside.wav"
        outside.write_bytes(b"not audio")
        (self.media / "escape.wav").symlink_to(outside)
        self.assertEqual(apple_library.search()["total"], 1)
        self.assertEqual(self.client.get("/api/apple-library/../../outside/audio").status_code, 404)
        self.assertEqual(self.client.get("/api/apple-library/" + "0" * 32 + "/audio").status_code, 400)
        self.song.rename(self.song.with_name("02 Renamed.m4a"))
        self.assertEqual(apple_library.search()["total"], 1)
        with self.assertRaises(ValueError):
            apple_library.resolve(row["id"])

    def test_import_exact_source_backup_and_decode_failure(self):
        original = self.song.read_bytes()
        ident = apple_library.search()["items"][0]["id"]
        response = self.client.post("/api/tracks", data=dict(artist="Artist", title="Song", library_id=ident))
        self.assertEqual(response.status_code, 200, response.text)
        base = response.json()["base"]
        d = self.output / base
        wav = d / f"{base} (Original).wav"
        first = wav.read_bytes()
        self.assertEqual(list((d / "source").glob("*.m4a"))[0].read_bytes(), original)
        self.assertEqual(self.song.read_bytes(), original)
        self.assertTrue(first.startswith(b"RIFF"))
        response = self.client.post(f"/api/tracks/{base}/audio", data=dict(library_id=ident))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(any(x.read_bytes() == first for x in (d / "archive").rglob("*.wav")))
        state = server.load_state(base)
        self.assertEqual(state["audio_from"], "apple_library")
        self.assertEqual(state["verified_at"], 0)
        broken = self.media / "Broken.m4a"
        broken.write_bytes(b"not audio")
        bad_id = next(i for i, p, root in apple_library.files() if p == broken)
        response = self.client.post(f"/api/tracks/{base}/audio", data=dict(library_id=bad_id))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(wav.read_bytes(), first)

    def test_store_purchase_link_and_downloaded_match(self):
        fixture = dict(results=[dict(kind="song", trackId=123, artistName="Artist", trackName="Song",
            collectionName="Album", trackViewUrl="https://music.apple.com/kz/album/song/1?i=123",
            trackPrice=69, currency="KZT", trackTimeMillis=100)])
        with patch.object(server, "http_json", return_value=fixture):
            response = self.client.get("/api/itunes/search", params={"q": "Artist Song"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["country"], "kz")
        row = data["items"][0]
        self.assertTrue(row["purchasable"])
        self.assertIn("app=itunes", row["buy_url"])
        self.assertIsNotNone(row["local"])
        self.assertEqual(row["local"]["title"], "Song")
        self.assertEqual(self.client.get("/api/itunes/search", params={"q": "Song", "country": "bad"}).status_code, 400)
