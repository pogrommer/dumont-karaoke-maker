"""English syllables cut the way linguists do it: on the sounds, then carried to the letters.

CMU gives the phonemes; the maximal onset rule says where one syllable ends (a consonant
goes to the next syllable when a syllable may start with it - that is the open syllable a
singer makes: a-ny-one, sa-tis-fac-tion, to-ge-ther); an alignment of letters to phonemes
puts that cut into the spelling. Returns None when the sounds cannot be carried over, and
the caller falls back to the dictionaries.
"""
import functools

_GRAPHEMES = {k: set(v.split()) for k, v in {
    'AA': 'a o au aw ah ow al', 'AE': 'a ai au', 'AH': 'a e i o u ou io ia oo ai eo',
    'AO': 'a o au aw oa ou oo al augh ough or', 'AW': 'ou ow ough',
    'AY': 'i y ie igh ye ai ei uy eye', 'EH': 'e ea a ai ie ue ay',
    'ER': 'er ir ur or ar ear our re yr err urr', 'EY': 'a ai ay ei ey ea eigh e ae',
    'IH': 'i e y ui a ie ee', 'IY': 'e ee ea y ie i ey ei eo ae',
    'OW': 'o oa ow oe ou ough ew eau', 'OY': 'oi oy', 'UH': 'oo u ou o',
    'UW': 'oo u ou ue ew o ui oe ough',
    'B': 'b bb', 'CH': 'ch tch t c', 'D': 'd dd', 'DH': 'th', 'F': 'f ff ph gh',
    'G': 'g gg gh gu', 'HH': 'h wh', 'JH': 'j g dg dge ge d', 'K': 'k c ck ch q cc qu x',
    'L': 'l ll', 'M': 'm mm mb mn', 'N': 'n nn', 'NG': 'n ng', 'P': 'p pp', 'R': 'r rr wr rh',
    'S': 's ss c sc ce se', 'SH': 'sh ti ci si ch ss s', 'T': 't tt th', 'TH': 'th',
    'V': 'v vv f', 'W': 'w u wh o', 'Y': 'y i u', 'Z': 'z zz s ss x se', 'ZH': 's g si ge',
}.items()}
_PAIRS = {('K', 'S'): {'x', 'cs', 'ks'}, ('G', 'Z'): {'x'}, ('Y', 'UW'): {'u', 'eu', 'ew', 'ue'},
          ('Y', 'AH'): {'u'}, ('K', 'W'): {'qu'}, ('Y', 'UH'): {'u'}}
# Inside a word s + stop is not an onset: the s stays behind (sis-ter, whis-per).
_ONSETS = {tuple(x.split()) for x in (
    'P R|P L|B R|B L|T R|D R|K R|K L|G R|G L|F R|F L|V R|TH R|SH R|S W|K W|'
    'P Y|B Y|K Y|F Y|M Y|V Y|HH Y').split('|')}


def _is_vowel(ph):
    return ph[-1].isdigit()


def _align(word, phones):
    """{phoneme index: letter index where it starts}; silent letters are skipped."""
    n, m = len(word), len(phones)

    @functools.lru_cache(None)
    def best(i, j):
        if j == m:
            return (n - i) * 1.0, ()
        res = (1e9, ())
        if i < n:
            c, t = best(i + 1, j)
            res = min(res, (c + (1.0 if word[i] in "eh'’gkwbu" else 3.0), t), key=lambda x: x[0])
        for size in (1, 2, 3, 4):
            if i + size > n:
                break
            g = word[i:i + size]
            if (g in _GRAPHEMES.get(phones[j], ())
                    or (i == 0 and phones[j] == 'N' and g in ('kn', 'gn', 'pn'))
                    or (i + size == n and phones[j] in 'DT' and g == 'ed')):
                c, t = best(i + size, j + 1)
                res = min(res, (c - 0.1 * (size - 1), ((i, j),) + t), key=lambda x: x[0])
            if j + 1 < m and g in _PAIRS.get((phones[j], phones[j + 1]), ()):
                c, t = best(i + size, j + 2)
                res = min(res, (c, ((i, j),) + t), key=lambda x: x[0])
        if i < n:  # no table entry: an expensive one-to-one
            c, t = best(i + 1, j + 1)
            res = min(res, (c + 4.0, ((i, j),) + t), key=lambda x: x[0])
        return res

    return {j: i for i, j in best(0, 0)[1]}


def _phone_cuts(pron, phones):
    """Index of the phoneme that starts every syllable after the first."""
    vowels = [k for k, x in enumerate(pron) if _is_vowel(x)]
    cuts = []
    for a, b in zip(vowels, vowels[1:]):
        cluster, k = phones[a + 1:b], b
        for s in range(len(cluster)):
            onset = tuple(cluster[s:])
            if (len(onset) == 1 and onset[0] != 'NG') or onset in _ONSETS:
                k = a + 1 + s
                break
        cuts.append(k)
    return cuts


def phonetic_syllables(low, pron, dictionary_cuts=()):
    """low: the lowercase word; pron: its CMU phonemes; dictionary_cuts: letter positions
    a hyphenation dictionary cuts at. Returns the pieces, or None to fall back."""
    ph = []
    for k, x in enumerate(pron):
        # a-round: CMU writes ER before a vowel, but that r starts the next syllable
        if x.startswith('ER') and k + 1 < len(pron) and _is_vowel(pron[k + 1]):
            ph += ['AH' + x[-1], 'R']
        else:
            ph.append(x)
    phones = [p.rstrip('012') for p in ph]
    at = _align(low, tuple(phones))
    parts, prev = [], 0
    for k in _phone_cuts(ph, phones):
        j = k
        while j not in at and j < len(ph):
            j += 1
        if j not in at:
            return None
        c = at[j]
        # hap-py: a doubled consonant is cut in the middle
        if c + 1 < len(low) and low[c] == low[c + 1] and low[c] not in 'aeiou':
            c += 1
        # lis-ten, cas-tle: a silent t leaves the s behind
        elif low[c:c + 2] == 'st' and phones[k] == 'S' and phones[k + 1:k + 2] != ['T']:
            c += 1
        # rock-star, de-stroy: the s of a real prefix or compound seam goes forward
        elif low[c - 1:c] == 's' and low[c:c + 1] in ('p', 't', 'k', 'c') and c - 1 in dictionary_cuts:
            c -= 1
        if c <= prev:
            return None
        parts.append(low[prev:c])
        prev = c
    parts.append(low[prev:])
    # our, didn't: CMU hears a syllable that no vowel letter carries
    if any(not set(x) & set('aeiouy') for x in parts):
        return None
    return parts
