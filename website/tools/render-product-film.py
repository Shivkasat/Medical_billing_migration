"""Render one review-only product film from the existing real billing recording.

Run from repo root with Python + Pillow + numpy. Output stays in ignored build/.
No website content is replaced. Music is synthesized here, not downloaded.
"""
from pathlib import Path
from functools import lru_cache
import math
import os
import shutil
import subprocess
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'backend/build/marketing-capture'
SOURCE = ROOT / 'website/tools/source-footage'
OUT = WORK / 'classic-sample-v2'
OUT.mkdir(exist_ok=True)
FF = Path(os.environ.get('FFMPEG_BIN') or shutil.which('ffmpeg') or str(WORK / 'node_modules/@ffmpeg-installer/win32-x64/ffmpeg.exe'))
W, H, FPS = 1920, 1080, 30
PAPER, INK, GREEN, SAGE = '#f4f1e8', '#173a30', '#12392f', '#cadca4'

@lru_cache(64)
def font(size, face='segoeui'):
    return ImageFont.truetype(f'C:/Windows/Fonts/{face}.ttf', size)

def smoother(t):
    t=max(0,min(1,t))
    return t*t*t*(t*(t*6-15)+10)

def ease(t):
    return 1 - (1 - max(0, min(1, t))) ** 4

def text(im, xy, value, size=28, color=INK, face='segoeui', alpha=1):
    layer = Image.new('RGBA', im.size)
    ImageDraw.Draw(layer).text(xy, value, font=font(size, face), fill=color)
    if alpha < 1:
        layer.putalpha(layer.getchannel('A').point(lambda x: round(x*max(0, alpha))))
    im.paste(layer, (0, 0), layer)

def base(dark=False):
    im = Image.new('RGB', (W,H), GREEN if dark else PAPER)
    d=ImageDraw.Draw(im)
    c = PAPER if dark else INK
    d.rounded_rectangle((104,66,151,113),radius=13,fill=SAGE if dark else GREEN)
    d.line([(116,99),(116,80),(128,92),(140,80),(140,99)],fill=GREEN if dark else PAPER,width=3)
    d.ellipse((139,72,144,77),fill=GREEN if dark else SAGE)
    text(im,(168,68),'Mediverese',31,c,'segoeuib')
    text(im,(1550,78),'THE PHARMACY, CONNECTED',16,'#c4d2c6' if dark else '#627266')
    d.line((104,141,W-104,141),fill='#ffffff25' if dark else '#d4d8cb',width=1)
    return im

LIGHT, DARK = base(), base(True)

@lru_cache(12)
def panel_shadow(w, h, radius):
    shadow=Image.new('RGBA',(w+120,h+120))
    ImageDraw.Draw(shadow).rounded_rectangle((60,70,w+60,h+70),radius=radius,fill=(9,35,24,36))
    return shadow.filter(ImageFilter.GaussianBlur(20))

def panel(im, source, box, radius=18):
    x,y,w,h = [round(v) for v in box]
    if w<1 or h<1: return
    shadow=panel_shadow(w,h,radius)
    im.paste(shadow,(x-60,y-48),shadow)
    tile=source.resize((w,h),Image.Resampling.LANCZOS)
    mask=Image.new('L',(w,h));ImageDraw.Draw(mask).rounded_rectangle((0,0,w,h),radius=radius,fill=255)
    im.paste(tile,(x,y),mask)

def footer(im, index, label, dark=False):
    c='#becdbf' if dark else '#677667'
    text(im,(105,1003),'PRODUCT STUDY  /  SAMPLE SHOP DATA',16,c)
    text(im,(1540,1003),label.upper(),16,c)
    d=ImageDraw.Draw(im)
    for i in range(5):
        d.rounded_rectangle((845+i*47,1014,877+i*47,1017),radius=2,fill=(SAGE if dark else GREEN) if i<=index else ('#496452' if dark else '#d2d8cb'))

def decode(a,b,frames):
    # Keep source actions genuine; retime their presentation without inventing app state.
    cmd=[str(FF),'-loglevel','error','-threads','1','-ss',str(a),'-i',str(SOURCE/'billing-original.webm'),
         '-vf',f'setpts=PTS*{frames/FPS/(b-a)},fps={FPS}', '-frames:v',str(frames),'-f','rawvideo','-pix_fmt','rgb24','-']
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE)
    try:
        for _ in range(frames):
            raw=proc.stdout.read(1280*900*3)
            if len(raw)!=1280*900*3: raise RuntimeError('Incomplete original recording frame')
            yield Image.frombytes('RGB',(1280,900),raw)
    finally:
        proc.stdout.close()
        if proc.wait(): raise RuntimeError('Source decode failed')

def opening(t):
    im=DARK.copy()
    a=ease(t/1.0)
    text(im,(110,235+round(22*(1-a))),'A little less friction.',112,PAPER,'georgia',a)
    b=ease((t-.45)/1.1)
    text(im,(110,378+round(25*(1-b))),'A better day.',142,SAGE,'georgiai',b)
    text(im,(117,641),'From the first customer to the finished invoice.',30,'#c7d4c8',alpha=ease((t-1)/.9))
    d=ImageDraw.Draw(im);d.line((118,744,118+round(220*ease((t-.8)/1.4)),744),fill=SAGE,width=2)
    text(im,(118,789),'BILLING  /  MEDIVERESE',19,'#c7d4c8',alpha=ease((t-1.4)/.6))
    footer(im,0,'One smooth flow',True)
    return im

def scene(which,t,duration,src):
    im=LIGHT.copy();d=ImageDraw.Draw(im);progress=ease(t/.65)
    if which=='overview':
        text(im,(110,194),'Meet your everyday workspace.',69,INK,'georgia')
        text(im,(114,292),'Everything you need. Right where it belongs.',25,'#627266')
        crop=src.crop((0,90,1280,695))
        # A real establishing view, moving once into place and then holding.
        footer(im,0,'01 / The counter')
    elif which=='customer':
        text(im,(111,283),'01 / START WITH THE CUSTOMER',18,'#627266')
        text(im,(106,352),'Make it',88,INK,'georgia')
        text(im,(106,455),'personal.',94,INK,'georgiai')
        text(im,(112,623),'Details entered once.',27,'#627266')
        text(im,(112,667),'A smoother sale from here.',27,'#627266')
        crop=src.crop((20,183,822,430))
        d.line((662,760,1805,760),fill='#cdd4c8',width=1)
        text(im,(665,793),'CUSTOMER  /  CONTACT  /  BILL DETAILS',18,'#627266')
        footer(im,1,'02 / Customer details')
    elif which=='items':
        text(im,(110,205),'Three scans.',88,INK,'georgia')
        text(im,(110,310),'One bill.',94,INK,'georgiai')
        text(im,(115,473),'Watch the line items',26,'#627266')
        text(im,(115,515),'fall into place.',26,'#627266')
        crop=src.crop((18,472,823,820))
        text(im,(655,832),'REAL SCREEN RECORDING  /  SAMPLE PHARMACY',17,'#627266')
        footer(im,2,'03 / Build the bill')
    elif which=='confirm':
        im=LIGHT.copy()
        text(im,(110,288),'Every detail.',94,INK,'georgia')
        text(im,(110,415),'Accounted for.',94,INK,'georgiai')
        text(im,(116,610),'Review the total.',29,'#627266')
        text(im,(116,658),'Finish with confidence.',29,'#627266')
        crop=src.crop((844,288,1258,627))
        footer(im,3,'04 / Confirm')
    elif which=='receipt':
        text(im,(110,288),'And just',94,INK,'georgia')
        text(im,(110,407),'like that.',108,INK,'georgiai')
        text(im,(116,618),'Your finished invoice.',29,'#627266')
        text(im,(116,665),'Ready to print or share.',29,'#627266')
        crop=src.crop((263,194,1017,790))
        footer(im,4,'05 / Ready to go')
    return im

def ending(t):
    im=DARK.copy();a=ease(t/.8)
    text(im,(110,243),'Less to manage.',112,PAPER,'georgia',a)
    text(im,(110,388),'More room to care.',123,SAGE,'georgiai',ease((t-.25)/.9))
    text(im,(118,637),'Mediverese',36,PAPER,'segoeuib',ease((t-.65)/.7))
    text(im,(118,702),'Your pharmacy. Beautifully connected.',28,'#c7d4c8',alpha=ease((t-.9)/.7))
    text(im,(118,850),'mediverese.pages.dev',24,SAGE,alpha=ease((t-1.3)/.5))
    footer(im,4,'A better day at the counter',True)
    return im

def audio(length, camera_times=None, click_times=None):
    rate=48000;ts=np.arange(round(rate*length))/rate;sound=np.zeros_like(ts)
    # Original quiet pentatonic score: soft electric-piano harmonics, no stock music.
    for at,freq in [(0,130.81),(3,164.81),(5.2,196),(8.3,261.63),(10.6,329.63),(13.3,196),(15.5,261.63),(18.5,130.81),(19.1,196),(19.7,261.63)]:
        t=np.maximum(ts-at,0);env=np.minimum(t/.035,1)*np.exp(-t/1.25)*(ts>=at)
        tone=(np.sin(2*np.pi*freq*t)+.22*np.sin(2*np.pi*2*freq*t)+.09*np.sin(2*np.pi*3*freq*t))*env
        sound+=tone*.09
    for at in ([6.1,6.35,6.6,9.5,10.5,11.7,14.6] if click_times is None else click_times):
        t=np.maximum(ts-at,0);sound+=np.sin(2*np.pi*920*t)*np.exp(-t/0.017)*(ts>=at)*.027
    # A quiet sustained harmonic bed connects the shots rather than punctuating each cut.
    pad=np.zeros_like(ts)
    for freq in [130.81,196.0,261.63,329.63]:
        pad+=np.sin(2*np.pi*freq*ts + .12*np.sin(2*np.pi*.17*ts))*.0038
    pad*=np.minimum(ts/1.8,1)*np.minimum((length-ts)/2.1,1)
    sound+=pad
    # Soft filtered air follows the actual camera travel, without loud trailer impacts.
    rng=np.random.default_rng(1213)
    noise=rng.standard_normal(len(ts))
    air=np.convolve(noise,np.ones(24)/24,mode='same')
    for at in ([3.0,5.2,8.3,13.3,15.5,18.5] if camera_times is None else camera_times):
        phase=(ts-at)/1.05
        envelope=np.where((phase>=0)&(phase<=1),np.sin(np.pi*np.clip(phase,0,1))**2,0)
        sound+=air*envelope*.022
    sound*=np.minimum(ts/.1,1)*np.minimum((length-ts)/.8,1)
    stereo=np.stack([sound,sound*.96],axis=1)
    target=OUT/'original-score.wav'
    with wave.open(str(target),'wb') as stream:
        stream.setparams((2,2,rate,0,'NONE',''));stream.writeframes((stereo.clip(-1,1)*32767).astype('<i2').tobytes())
    return target

def main():
    silent=OUT/'sample-picture.mp4'
    encoder=subprocess.Popen([str(FF),'-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-an','-c:v','libx264','-threads','2','-preset','fast','-crf','18','-pix_fmt','yuv420p',str(silent)],stdin=subprocess.PIPE)
    last=None;count=0;proof=[]
    def send(frame,t,previous=None):
        nonlocal last,count
        if previous is not None and t<.9: frame=Image.blend(previous,frame,smoother(t/.9))
        encoder.stdin.write(frame.tobytes());last=frame;count+=1
    for i in range(round(3*FPS)):send(opening(i/FPS),i/FPS)
    segments=[('overview',2.2,.62,1.02),('customer',3.1,1.02,2.46),('items',5.0,2.50,6.83),('confirm',2.2,6.97,7.90),('receipt',3.0,7.90,10.45)]
    layouts={
        'overview': ((0,90,1280,695),(270,330,1380,652)),
        'customer': ((20,183,822,430),(660,337,1148,354)),
        'items': ((18,472,823,820),(650,289,1158,501)),
        'confirm': ((844,288,1258,627),(1090,240,660,540)),
        'receipt': ((263,194,1017,790),(850,203,870,688)),
    }
    prior_plate=last.copy();prior_layout=None
    for name,duration,a,b in segments:
        frames=round(duration*FPS);target_crop,target_box=layouts[name]
        previous_plate=prior_plate.copy()
        for i,src in enumerate(decode(a,b,frames)):
            t=i/FPS
            target_plate=scene(name,t,duration,src)
            travel=smoother(t/1.05)
            # Typography dissolves on the same canvas; the LIVE screen travels continuously.
            frame=Image.blend(previous_plate,target_plate,smoother(t/.85)) if t<.85 else target_plate.copy()
            if prior_layout:
                old_crop,old_box=prior_layout
                crop=tuple(u+(v-u)*travel for u,v in zip(old_crop,target_crop))
                box=tuple(u+(v-u)*travel for u,v in zip(old_box,target_box))
            else:
                crop=target_crop
                box=(target_box[0],target_box[1]+70*(1-travel),target_box[2],target_box[3])
            # A tiny optical settle, below 1%, replaces arbitrary zooming and rotation.
            settle=.006*math.sin(math.pi*min(1,t/duration))
            cx=(crop[0]+crop[2])/2;cy=(crop[1]+crop[3])/2
            cw=(crop[2]-crop[0])*(1-settle);ch=(crop[3]-crop[1])*(1-settle)
            focused=src.crop((round(cx-cw/2),round(cy-ch/2),round(cx+cw/2),round(cy+ch/2)))
            before=frame.copy() if prior_layout is None and t<1 else None
            panel(frame,focused,box)
            if before is not None:frame=Image.blend(before,frame,smoother(t/1.0))
            if i==round(frames*.7):
                frame.save(OUT/f'proof-{name}.jpg',quality=92);proof.append(frame.copy())
            send(frame,t)
        prior_plate=target_plate;prior_layout=layouts[name]
        print(name,'continuous camera rendered',flush=True)
    previous=last
    for i in range(round(3.5*FPS)):send(ending(i/FPS),i/FPS,previous)
    last.save(OUT/'poster.jpg',quality=93)
    encoder.stdin.close()
    if encoder.wait():raise RuntimeError('Video encoding failed')
    score=audio(count/FPS)
    subprocess.run([str(FF),'-loglevel','error','-y','-i',str(silent),'-i',str(score),'-c:v','copy','-c:a','aac','-b:a','160k','-movflags','+faststart','-shortest',str(OUT/'Mediverese-Classic-Sample.mp4')],check=True)
    sheet=Image.new('RGB',(960,540*3),PAPER)
    for n,im in enumerate([opening(2.8)]+proof):sheet.paste(im.resize((480,270)),((n%2)*480,(n//2)*270))
    sheet=sheet.crop((0,0,960,810));sheet.save(OUT/'contact-sheet.jpg',quality=92)
    print(f'Completed {count/FPS:.2f}s, 1920x1080, {FPS}fps: {OUT}',flush=True)

if __name__=='__main__':main()
