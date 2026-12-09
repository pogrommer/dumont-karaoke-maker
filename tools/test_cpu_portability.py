"""CPU distribution: hand editing must work without loading an acoustic model."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from timing_server import Aligner


class CpuEditorTest(unittest.TestCase):
    def test_manual_edit_save_and_snap_do_not_load_mms(self):
        with tempfile.TemporaryDirectory() as temp:
            track = Path(temp)
            (track / 'stems').mkdir()
            (track / 'lyrics').mkdir()
            with wave.open(str(track / 'stems/Test (Vocals).wav'), 'wb') as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b'\x00\x00' * 16000)
            path = track / 'lyrics/Test (Lyrics Corrections).json'
            data = {'corrected_segments': [{'id': 'l', 'text': 'test', 'start_time': 0,
                    'end_time': 1, 'words': [{'id': 'w', 'text': 'test', 'start_time': 0,
                                             'end_time': 1}]}]}
            path.write_text(json.dumps(data))
            with patch('torchaudio.pipelines.MMS_FA.get_model', side_effect=RuntimeError('model requested')) as model:
                editor = Aligner(str(track), 'Test')
                self.assertIsNone(editor.emission)
                moved = editor.set_words(0, [{'text': 'test', 'start': .1, 'end': .8}])
                self.assertEqual(len(moved), 1)
                self.assertEqual(len(editor.snap([.1, .8])), 2)
                editor.save([{'id': 'l', 'text': 'test', 'words': [
                    {'id': 'w', 'text': 'test', 'start': .1, 'end': .8}]}], authoritative=True)
                self.assertEqual(json.loads(path.read_text())['corrected_segments'][0]['words'][0]['start_time'], .1)
                model.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, 'model requested'):
                    editor.realign(0, 0, 1)
                model.assert_called_once()


if __name__ == '__main__':
    unittest.main()
