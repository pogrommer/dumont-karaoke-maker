import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup
import lyricdown


class LyricDownTests(unittest.TestCase):
    def test_artist_catalog_filter_and_dedup(self):
        soup = BeautifulSoup('<main><a href="/lyrics/test-first-10">First</a><a href="/lrc/test-first-10">First</a><a href="/lyrics/test-other-20">Other</a><a href="/lyrics/a/">A</a></main>', "html.parser")
        rows = lyricdown.catalog(soup, "Test", "First")
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["synced"])

    def test_real_lrc_extraction_shape(self):
        soup = BeautifulSoup('<pre class="lrc-box">[00:01.00]First line\n[00:02.00]Second line</pre>', "html.parser")
        with patch.object(lyricdown, "page", return_value=soup):
            data = lyricdown.lyrics("/lyrics/test-first-10")
        self.assertEqual(data["plain"], "First line\nSecond line")
        self.assertTrue(data["synced"])

    def test_plain_fallback_and_path_rejection(self):
        empty = BeautifulSoup('<main>No LRC</main>', "html.parser")
        plain = BeautifulSoup('<div class="lyrics-container"><p class="lyric-line">A line</p></div>', "html.parser")
        with patch.object(lyricdown, "page", side_effect=[empty, plain]):
            self.assertEqual(lyricdown.lyrics("/lyrics/test-first-10")["plain"], "A line")
        with self.assertRaises(ValueError):
            lyricdown.lyrics("https://example.com/secret")
