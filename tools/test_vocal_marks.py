import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
import timing_server

class VocalMarksTests(unittest.TestCase):
    def test_roundtrip_validation_and_legacy_marks_are_independent(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp, 'Test - Vocals'); folder.mkdir()
            class FakeAligner:
                lock = threading.Lock()
            http = ThreadingHTTPServer(('127.0.0.1', 0), timing_server.make_handler(FakeAligner(), str(folder)))
            thread = threading.Thread(target=http.serve_forever, daemon=True); thread.start()
            def post(endpoint, data):
                request = urllib.request.Request(f'http://127.0.0.1:{http.server_port}/api/{endpoint}', json.dumps(data).encode(), {'Content-Type': 'application/json'})
                try:
                    with urllib.request.urlopen(request) as response: return response.status, json.load(response)
                except urllib.error.HTTPError as error: return error.code, json.load(error)
            try:
                values = {'L0': 4, 'W0.0': 2, 'S0.0.0': 3}
                payload = {'track': folder.name, 'at': 123, 'vocals': values}
                self.assertEqual(post('vocals', payload), (200, {'vocals': 3}))
                path = folder / 'timing vocals.json'
                saved = json.loads(path.read_text())
                self.assertEqual(saved['vocals'], values)
                self.assertEqual(saved['at'], 123)
                self.assertEqual(saved['track'], folder.name)
                for invalid in [None, [], {'L0': 0}, {'L0': 5}, {'L0': True}, {'L0': '1'}]:
                    self.assertEqual(post('vocals', {**payload, 'vocals': invalid})[0], 400)
                    self.assertEqual(json.loads(path.read_text()), saved)
                self.assertEqual(post('vocals', {**payload, 'track': 'other'})[0], 409)
                for marks in [{'L0': 'miss'}, {}]:
                    self.assertEqual(post('marks', {'track': folder.name, 'marks': marks})[0], 200)
                    self.assertEqual(json.loads(path.read_text()), saved)
                self.assertEqual(post('vocals', {**payload, 'vocals': {}})[0], 200)
                self.assertEqual(json.loads(path.read_text())['vocals'], {})
                backup = next(folder.glob('timing vocals.json.bak-*'))
                self.assertEqual(json.loads(backup.read_text()), saved)
            finally:
                http.shutdown(); http.server_close(); thread.join()

if __name__ == '__main__': unittest.main()
