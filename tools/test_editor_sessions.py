"""Real socket/process tests; no models, GPU or user tracks."""
import concurrent.futures
import asyncio
from unittest.mock import patch
import json
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
import urllib.request

from editor_sessions import EditorSessions
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"webapp"))
import server

STUB = '''import argparse, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ap=argparse.ArgumentParser(); ap.add_argument('base'); ap.add_argument('--host'); ap.add_argument('--port',type=int); ap.add_argument('--socket-fd',type=int); a=ap.parse_args()
class Handler(BaseHTTPRequestHandler):
 def do_HEAD(self): self.send_response(200); self.end_headers()
 def do_GET(self):
  self.send_response(200); self.end_headers(); self.wfile.write(a.base.encode())
 def log_message(self,*args): pass
http=ThreadingHTTPServer((a.host,a.port),Handler,bind_and_activate=False)
http.socket.close(); http.socket=socket.socket(fileno=a.socket_fd); http.server_activate(); http.serve_forever()
'''

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root/'tools').mkdir()
        (self.root/'tools/timing_server.py').write_text(STUB)
        probe=socket.socket();probe.bind(('127.0.0.1',0));self.first=probe.getsockname()[1];probe.close()
        self.manager=EditorSessions(str(self.root),sys.executable,self.first,10)
        self.procs=[]

    def tearDown(self):
        for port in list(self.manager.rows): self.manager.close(port)
        for proc in self.procs:
            try: proc.wait(timeout=3)
            except Exception: proc.kill();proc.wait()
        self.temp.cleanup()

    def start(self, base):
        row,created=self.manager.reserve(base)
        self.assertTrue(created)
        self.manager.launch(row,str(self.root/f'{row["port"]}.log'))
        self.procs.append(row['proc'])
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            self.manager.list()
            if row['status']=='ready':return row
            time.sleep(.02)
        self.fail('server did not become ready')

    def test_busy_port_skipped_reserved_until_launch(self):
        busy=socket.socket();busy.bind(('0.0.0.0',self.first));busy.listen()
        try:
            row,_=self.manager.reserve('A')
            self.assertNotEqual(row['port'],self.first)
            competitor=socket.socket()
            try:
                with self.assertRaises(OSError):competitor.bind(('0.0.0.0',row['port']))
            finally:competitor.close()
            self.manager.close(row['port'])
            self.assertEqual(busy.getsockname()[1],self.first)
        finally:busy.close()

    def test_tracks_isolated_reopen_reuses_close_is_scoped(self):
        a=self.start('Artist - One');b=self.start('Artist - Two')
        self.assertNotEqual(a['port'],b['port'])
        same,created=self.manager.reserve(a['base'])
        self.assertFalse(created);self.assertIs(same,a)
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for row in (a,b):
            self.assertEqual(opener.open(self.manager.url(row)).read().decode(),row['base'])
        self.manager.close(a['port']);a['proc'].wait(timeout=3)
        self.assertTrue(self.manager.alive(b))
        self.assertEqual(opener.open(self.manager.url(b)).read().decode(),b['base'])
        with self.assertRaises(KeyError):self.manager.close(self.first+100)

    def test_restart_discovers_owned_editors_and_retains_track(self):
        a=self.start('Artist - Recovered')
        other=EditorSessions(str(self.root),sys.executable,self.first,10)
        rows=other.list()
        self.assertEqual([(r['base'],r['port'],r['status']) for r in rows],[(a['base'],a['port'],'ready')])
        other.close(a['port']);a['proc'].wait(timeout=3)
        self.assertEqual(self.manager.list(),[])

    def test_concurrent_same_track_reserves_once(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _:self.manager.reserve('Same track'),range(6)))
        self.assertEqual(sum(created for _,created in results),1)
        self.assertEqual(len({id(row) for row,_ in results}),1)

    def test_closed_reservation_cannot_launch(self):
        row,_=self.manager.reserve('Cancelled')
        self.manager.close(row['port'])
        with self.assertRaises(RuntimeError):self.manager.launch(row,str(self.root/'closed.log'))

class SessionApiTests(unittest.TestCase):
    def test_double_open_queues_once_then_returns_existing_session(self):
        async def exercise():
            with tempfile.TemporaryDirectory() as temp:
                base = 'Test - Session'
                Path(temp, base).mkdir()
                manager = EditorSessions(temp, sys.executable, 19080)
                with patch.object(server, 'OUT', temp), patch.object(server, 'EDITORS', manager), patch.object(server, 'JOBS', {}), patch.object(server, 'QUEUE', asyncio.Queue()):
                    first, second = await asyncio.gather(server.api_timing_open(base), server.api_timing_open(base))
                    self.assertEqual(first['job']['id'], second['job']['id'])
                    self.assertEqual(server.QUEUE.qsize(), 1)
                    self.assertEqual(server.api_timing_sessions()[0]['status'], 'queued')
                    row, _ = manager.reserve(base)
                    reused = await server.api_timing_open(base)
                    self.assertEqual(reused['session']['port'], row['port'])
                    self.assertEqual(len(server.JOBS), 1)
                    closed = server.api_timing_close(row['port'])
                    self.assertEqual(closed['base'], base)
                    self.assertEqual(next(iter(server.JOBS.values())).status, 'cancelled')
                    self.assertEqual(server.api_timing_sessions(), [])
        asyncio.run(exercise())

if __name__=='__main__':unittest.main()
