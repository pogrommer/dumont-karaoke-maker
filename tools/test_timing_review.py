import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch
from http.server import ThreadingHTTPServer
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'webapp'))
import server
import timing_server

class ReviewTests(unittest.TestCase):
    def test_completion_and_reset_override_click_progress(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(server, 'OUT', temp):
            base = 'Test - Review'
            folder = Path(temp, base, 'lyrics'); folder.mkdir(parents=True)
            Path(server.corrections(base)).write_text(json.dumps({'corrected_segments':[{'words':[{'text':'one'},{'text':'two'}]}]}))
            Path(server.lyr(base, 'Timing Progress', '.json')).write_text(json.dumps({'done':1,'total':2}))
            server.save_state(base, align_at=10)
            self.assertEqual(server.manual_progress(base)['pct'], 50)
            server.api_state(base, {'verified':True})
            self.assertEqual(server.manual_progress(base), {'done':2,'total':2,'pct':100,'verified':True})
            # Later clicks from an already open editor must not overwrite sign-off.
            Path(server.lyr(base, 'Timing Progress', '.json')).write_text(json.dumps({'done':0,'total':2}))
            self.assertEqual(server.manual_progress(base)['pct'], 100)
            self.assertEqual(next(r for r in server.api_tracks() if r['base']==base)['manual']['pct'],100)
            server.api_state(base, {'verified':False})
            self.assertEqual(server.manual_progress(base)['pct'], 0)
            server.save_state(base, verified_at=20, align_at=30)
            self.assertFalse(server.stages(base)['verified'])
            self.assertEqual(server.manual_progress(base)['pct'],0)

    def test_editor_saves_before_signoff_and_rejects_wrong_track(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp, 'Test - Review'); folder.mkdir()
            state = folder/'web_state.json'; state.write_text('{"style":"kept.json"}')
            class FakeAligner:
                fail = False
                def save(self, segments, authoritative):
                    self.last = (segments, authoritative)
                    if self.fail: raise ValueError('save failed')
                    return {'backup':'backup.json'}
            aligner = FakeAligner()
            http = ThreadingHTTPServer(('127.0.0.1',0), timing_server.make_handler(aligner,str(folder)))
            thread = threading.Thread(target=http.serve_forever,daemon=True); thread.start()
            def post(payload):
                req = urllib.request.Request(f'http://127.0.0.1:{http.server_port}/api/complete',json.dumps(payload).encode(),{'Content-Type':'application/json'})
                try:
                    with urllib.request.urlopen(req) as response: return response.status,json.load(response)
                except urllib.error.HTTPError as error: return error.code,json.load(error)
            try:
                self.assertEqual(post({'track':'wrong','segments':[]})[0],409)
                self.assertNotIn('verified_at',json.loads(state.read_text()))
                aligner.fail = True
                self.assertEqual(post({'track':folder.name,'segments':[{'text':'edited'}]})[0],500)
                self.assertNotIn('verified_at',json.loads(state.read_text()))
                aligner.fail = False
                code,result = post({'track':folder.name,'segments':[{'text':'edited'}]})
                self.assertEqual(code,200)
                self.assertEqual(result['pct'],100)
                self.assertEqual(aligner.last,([{'text':'edited'}],True))
                self.assertEqual(json.loads(state.read_text())['style'],'kept.json')
                self.assertGreater(json.loads(state.read_text())['verified_at'],0)
            finally: http.shutdown(); http.server_close(); thread.join()

if __name__ == '__main__': unittest.main()
