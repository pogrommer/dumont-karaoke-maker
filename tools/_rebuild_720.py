"""Rebuild both deliveries at 720p, aimed at 20 MB.

Deep Six moves to the softest purple and keeps no glow; its title card now carries the
artist in that same purple. KILL4ME keeps the look already agreed and only changes size -
its waiting bars are already drawn in the text colours, so nothing there needs restyling.

Both are rebuilt from the burn rather than squeezed from the finished file, so the
delivery is one generation of compression instead of two. Everything replaced is moved
into archive/ first; nothing is deleted.
"""
import json
import os
import shutil
import subprocess

OUT = ('/home/dimit/karaoke-gen/output').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))
GEN = ('/home/dimit/karaoke-gen').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))
PY = f'{GEN}/.venv/bin/python'
STAMP = '20260822 перед пересборкой в 720p'


def archive(base, names):
    dest = os.path.join(OUT, base, 'archive', STAMP)
    os.makedirs(dest, exist_ok=True)
    for n in names:
        src = os.path.join(OUT, base, n)
        if os.path.exists(src):
            shutil.move(src, os.path.join(dest, os.path.basename(n)))
            print(f'  в архив: {os.path.basename(n)}')


def run(cmd, env=None):
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    print(r.stdout.strip()[-2000:])
    if r.returncode:
        print(r.stderr.strip()[-2000:])
        raise SystemExit(f'вернуло {r.returncode}')


# --- Deep Six: variant A, no glow --------------------------------------------------
DS = 'Marilyn Manson - Deep Six'
sung, unsung, outline = '200, 162, 219, 255', '244, 237, 247, 255', '101, 68, 117, 255'
style = json.load(open(f'{GEN}/styles/deepsix.json', encoding='utf-8'))
k = style['karaoke']
k['primary_color'], k['secondary_color'], k['outline_color'] = sung, unsung, outline
for n in ('1', '2'):
    k['singers'][n]['primary_color'] = sung
    k['singers'][n]['secondary_color'] = unsung
    k['singers'][n]['outline_color'] = outline
json.dump(style, open(f'{GEN}/styles/deepsix.json', 'w', encoding='utf-8'),
          indent=2, ensure_ascii=False)
print(f'=== {DS} ===')
print(f'  вариант A: спетый {sung} | неспетый {unsung} | обводка {outline}')

stem = f'{OUT}/{DS}/stems/{DS} (Vocals model_bs_roformer_ep_317_sdr_12.9755.ckpt).flac'
env = dict(os.environ, KARAOKE_HIGHLIGHT='word', KARAOKE_FILL='wipe',
           KARAOKE_PAGE_GROUPS='6,4,4,5,4,5,4,5,5,4,4,4,7,4,4',
           KARAOKE_VOCALS_FOR_SECTIONS=stem)
run([PY, f'{GEN}/tools/gen_ass.py', DS, f'{GEN}/styles/deepsix.json',
     f'{OUT}/{DS}/lyrics'], env=env)

archive(DS, [f'{DS} (Final Karaoke Lossy 1080p).mp4',
             f'{DS} (With Vocals).mp4',
             f'_build_cache/{DS} (with vocals full).mkv',
             f'_build_cache/{DS} (karaoke full).mkv'])
run([PY, f'{GEN}/tools/build_final.py', DS,
     '--style', f'{GEN}/styles/deepsix.json',
     '--title-card', f'{GEN}/assets/deepsix_title.png',
     '--end-card', f'{GEN}/assets/bowie_promo_endcard.png',
     '--instrumental', f'{DS} (Instrumental with backing even).flac',
     '--lyrics-end', '247.07',
     '--fx', f'{OUT}/{DS}/_build_cache/zones_full_v2.mp4',
     '--scale', '1280x720', '--target-mb', '20'])

# --- KILL4ME: same look, smaller delivery, waiting bars now present ------------------
K = 'Marilyn Manson - KILL4ME'
print(f'=== {K} ===')
archive(K, [f'{K} (Final Karaoke Lossy 1080p).mp4',
            f'{K} (With Vocals).mp4',
            f'_build_cache/{K} (with vocals full).mkv',
            f'_build_cache/{K} (karaoke full).mkv'])
run([PY, f'{GEN}/tools/build_final.py', K,
     '--style', f'{GEN}/styles/kill4me.json',
     '--title-card', f'{GEN}/assets/kill4me_title.png',
     '--end-card', f'{GEN}/assets/bowie_promo_endcard.png',
     '--instrumental', f'{K} (Instrumental model_bs_roformer_ep_317_sdr_12.9755.ckpt).flac',
     '--lyrics-end', '236.90',
     '--fx', f'{OUT}/{K}/_build_cache/neon_full.mp4',
     '--glow-sigma', '16', '--glow-gain', '1.2', '--glow-colour', '255,230,140',
     '--scale', '1280x720', '--target-mb', '20'])

print()
for base in (DS, K):
    f = f'{OUT}/{base}/{base} (Final Karaoke Lossy 1080p).mp4'
    if os.path.exists(f):
        print(f'{base}: {os.path.getsize(f)/1048576:.1f} МБ')
