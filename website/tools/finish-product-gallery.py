"""Remix, verify and install the reviewed module films into website public assets.

Run only after reviewing the contact sheets in locked-gallery. Keeps the old public
films in the workspace backup folder. This script does not deploy the website.
"""
from pathlib import Path
import importlib.util
import json
import shutil
import subprocess
from datetime import datetime

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('film',HERE/'render-product-film.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
CUTS=json.loads((HERE/'film-cuts.json').read_text(encoding='utf-8'))
gallery=f.WORK/'locked-gallery'
public=f.ROOT/'website/public/product/films'
backup=f.ROOT.parent/'Mediverese-Test-Backups'/('marketing-films-'+datetime.now().strftime('%Y%m%d-%H%M%S'))

def run():
    # Check every required render before replacing any public media.
    approved=f.WORK/'classic-sample-v2/Mediverese-Classic-Sample-Final.mp4'
    if not approved.is_file():raise RuntimeError('Approved final billing film missing')
    for id in CUTS:
        for name in ['picture.mp4','report.json','shot-1.jpg']:
            if not (gallery/id/name).is_file():raise RuntimeError(f'Missing reviewed render: {id}/{name}')
    reports=[]
    for id,shots in CUTS.items():
        folder=gallery/id;f.OUT=folder
        report=json.loads((folder/'report.json').read_text())
        times=[2.35]
        for shot in shots:times.append(times[-1]+max(3.35,shot[1]-shot[0]+1.0))
        audio=f.audio(report['duration'],camera_times=times,click_times=[])
        final=folder/f'{id}.mp4'
        subprocess.run([str(f.FF),'-v','error','-y','-i',str(folder/'picture.mp4'),'-i',str(audio),'-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart','-shortest',str(final)],check=True)
        subprocess.run([str(f.FF),'-v','error','-i',str(final),'-f','null','-'],check=True)
        reports.append(report)
        print(id+': sound aligned with camera; full decode passed',flush=True)
    subprocess.run([str(f.FF),'-v','error','-i',str(approved),'-f','null','-'],check=True)
    shutil.copytree(public,backup)
    for id in CUTS:
        shutil.copy2(gallery/id/f'{id}.mp4',public/f'{id}.mp4')
        shutil.copy2(gallery/id/'shot-1.jpg',public/f'{id}.jpg')
    for id in ['counter','billing']:
        shutil.copy2(approved,public/f'{id}.mp4')
        shutil.copy2(f.WORK/'classic-sample-v2/poster.jpg',public/f'{id}.jpg')
    # Both legacy URLs work; the homepage lists the approved billing film only once.
    (gallery/'gallery-report.json').write_text(json.dumps({'edition':'classic-20261213','billing_duration':22,'billing_fps':30,'modules':reports,'old_media_backup':str(backup)},indent=2)+'\n')
    print('Reviewed media installed; previous films backed up to '+str(backup),flush=True)

if __name__=='__main__':run()
