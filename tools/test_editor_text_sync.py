import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
import timing_server

class EditorTextSyncTests(unittest.TestCase):
    def test_saved_multiword_token_and_manual_syllables_stay_grouped(self):
        with tempfile.TemporaryDirectory() as temp:
            aligner=timing_server.Aligner.__new__(timing_server.Aligner)
            aligner.lock=threading.Lock()
            aligner.path=str(Path(temp,'corrections.json'))
            aligner.data={'corrected_segments':[]}
            Path(aligner.path).write_text(json.dumps(aligner.data))
            aligner._stamp=os.path.getmtime(aligner.path)
            word={'id':'phrase','text':"don't split me",'start':0,'end':3,'sf':'hand',
                  'syl':[{'text':"don't ",'start':0,'end':1},{'text':'split me','start':1,'end':3}]}
            aligner.save([{'text':"don't split me!",'start':0,'end':3,'words':[word]}],True)
            stored=json.loads(Path(aligner.path).read_text())['corrected_segments'][0]
            self.assertEqual(stored['text'],"don't split me!")
            self.assertEqual(len(stored['words']),1)
            reloaded=timing_server.page_word(stored['words'][0])
            self.assertEqual(reloaded['text'],word['text'])
            self.assertEqual(reloaded['syl'],word['syl'])
            self.assertEqual(reloaded['sf'],'hand')

    def test_authoritative_empty_save_really_deletes_all_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            aligner=timing_server.Aligner.__new__(timing_server.Aligner)
            aligner.lock=threading.Lock()
            aligner.path=str(Path(temp,'corrections.json'))
            aligner.data={'corrected_segments':[{'id':'line','text':'Old!','words':[{'id':'word','text':'Old','start_time':0,'end_time':1}]}]}
            Path(aligner.path).write_text(json.dumps(aligner.data))
            aligner._stamp=os.path.getmtime(aligner.path)
            result=aligner.save([],True)
            self.assertEqual(json.loads(Path(aligner.path).read_text())['corrected_segments'],[])
            self.assertTrue(list(Path(temp).glob('corrections.json.bak-*')))
            self.assertIn('backup',result)

    def test_rebuild_keeps_punctuation_only_in_line_and_manual_syllables(self):
        aligner=timing_server.Aligner.__new__(timing_server.Aligner)
        aligner.data={'corrected_segments':[{'id':'line','text':'Hello, singing!','singer':'lead','words':[]}]}
        syllables=[{'text':'ring','start':1,'end':2},{'text':'ing','start':2,'end':3}]
        aligner.rebuild([{'id':'line','text':'Hello, ringing!','words':[
            {'id':'hello','text':'Hello','start':0,'end':1},
            {'id':'sing','text':'ringing','start':1,'end':3,'syl':syllables,'sf':'hand'}]}])
        line=aligner.data['corrected_segments'][0]
        self.assertEqual(line['text'],'Hello, ringing!')
        self.assertEqual([w['text'] for w in line['words']],['Hello','ringing'])
        word=line['words'][1]
        self.assertEqual(word['syllables_from'],'hand')
        self.assertEqual([s['text'] for s in word['syllables']],['ring','ing'])
        self.assertEqual(word['syllables'][0]['end_time'],2)

    def test_new_syllables_and_edited_text_realign_use_current_browser_words(self):
        with tempfile.TemporaryDirectory() as temp:
            class FakeAligner:
                def realign(self,line,start,end,segment=None):
                    self.last=(line,start,end,segment)
                    return {'words':segment['words'],'window':[start,end]}
            aligner=FakeAligner()
            http=ThreadingHTTPServer(('127.0.0.1',0),timing_server.make_handler(aligner,temp))
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            def post(path,data):
                request=urllib.request.Request(f'http://127.0.0.1:{http.server_port}/api/{path}',json.dumps(data).encode(),{'Content-Type':'application/json'})
                with urllib.request.urlopen(request) as response:return json.load(response)
            try:
                words=[{'text':'singing','start':1,'end':3}]
                out=post('syllables',{'words':words})
                self.assertEqual(''.join(s['text'] for s in out['words'][0]['syl']),'singing')
                self.assertEqual(out['words'][0]['syl'][0]['start'],1)
                self.assertEqual(out['words'][0]['syl'][-1]['end'],3)
                self.assertEqual(out['words'][0]['sf'],'auto')
                segment={'text':'singing!','words':words}
                result=post('realign',{'line':9,'start':1,'end':3,'segment':segment})
                self.assertEqual(result['words'],words)
                self.assertEqual(aligner.last,(9,1,3,segment))
            finally:
                http.shutdown();http.server_close();thread.join()

if __name__=='__main__':unittest.main()
