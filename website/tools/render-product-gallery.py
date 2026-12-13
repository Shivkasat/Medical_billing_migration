"""Module-specific films using the approved continuous-camera design.

python website/tools/render-product-gallery.py dashboard inventory
Inputs, honest cut points and output constraints are kept alongside this script.
"""
import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('approved_film',HERE/'render-product-film.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
CUTS=json.loads((HERE/'film-cuts.json').read_text(encoding='utf-8'))
OUTPUT=f.WORK/'locked-gallery'
OUTPUT.mkdir(exist_ok=True)
COPY={
 'dashboard':('A clearer view.','Of every day.','Today, this week and the month.','Know the numbers.','See the bigger picture.'),
 'inventory':('Every shelf.','In clearer focus.','Medicine search, stock and low-stock review.','Know your stock.','Stay one step ahead.'),
 'purchases':('Stock comes in.','Details stay together.','Supplier reference, medicine, batch and expiry.','Every purchase.','A clearer record.'),
 'reports':('Your numbers.','A clearer story.','Move from sales periods to the cash-closing screen.','See the pattern.','Plan your next move.'),
 'print':('Several invoices.','One smooth print job.','Choose the bills. Review them together.','Select. Preview.','Ready to print.'),
 'history':('A past sale.','Just a search away.','Find the invoice and open the saved bill.','Find the sale.','See the details.'),
 'ledger':('Every customer.','A clearer account.','Search an account and review balances by invoice.','Know what is due.','Keep accounts clear.'),
 'expenses':('Small expenses.','Clearly recorded.','Enter the purpose and review the amount.','Every expense.','In its place.'),
 'reminders':('Follow-ups.','With a little more care.','Review balances and choose reminder timing.','A thoughtful','follow-up.'),
 'website':('Your pharmacy.','Beyond the counter.','Choose a storefront theme and preview each screen size.','A familiar shop.','A new front door.'),
}

def wrap(value,width,size,face='georgia'):
 d=ImageDraw.Draw(Image.new('RGB',(1,1)));lines=['']
 for word in value.split():
  candidate=(lines[-1]+' '+word).strip()
  if lines[-1] and d.textlength(candidate,font=f.font(size,face))>width:lines.append(word)
  else:lines[-1]=candidate
 return lines

def write_lines(im,value,x,y,width,size,color,face='georgia',leading=1.13,alpha=1):
 for line in wrap(value,width,size,face):
  f.text(im,(x,y),line,size,color,face,alpha);y+=round(size*leading)
 return y

def title_card(id,t,closing=False):
 im=f.DARK.copy();a,b,detail,end_a,end_b=COPY[id]
 top,bottom=(end_a,end_b) if closing else (a,b)
 # Fit titles explicitly; no clipped headlines or arbitrary text scaling per frame.
 size=104 if max(len(top),len(bottom))<25 else 88
 write_lines(im,top,110,250,1690,size,f.PAPER,alpha=f.ease(t/.85))
 write_lines(im,bottom,110,400,1690,size+5,f.SAGE,'georgiai',alpha=f.ease((t-.22)/.95))
 f.text(im,(116,652),('Mediverese / '+id.title()) if closing else detail,28,'#c7d4c8',alpha=f.ease((t-.55)/.8))
 if closing:f.text(im,(116,804),'mediverese.pages.dev',24,f.SAGE,alpha=f.ease((t-.85)/.65))
 f.footer(im,4 if closing else 0,id.title()+' / '+('Mediverese' if closing else 'Product film'),True)
 return im

def destination(crop,wide):
 left,top,right,bottom=crop;sw=right-left;sh=bottom-top
 area=(245,365,1430,580) if wide else (750,220,1060,690)
 x,y,w,h=area;scale=min(w/sw,h/sh)
 width,height=sw*scale,sh*scale
 return (x+(w-width)/2,y+(h-height)/2,width,height)

def plate(id,index,shot):
 a,b,hold,layout,box,title,detail=shot
 crop=list(box)
 # Retain context around narrow controls, rather than showing isolated slivers of UI.
 if crop[3]-crop[1]<220:
  mid=(crop[1]+crop[3])/2;crop[1]=max(0,mid-110);crop[3]=min(900,crop[1]+220)
 wide=index==0 or crop[2]-crop[0]>1100
 im=f.LIGHT.copy()
 if wide:
  f.text(im,(110,196),title,62,f.INK,'georgia')
  f.text(im,(115,289),detail,26,'#627266')
 else:
  f.text(im,(112,260),f'{index+1:02d} / {id.upper()}',18,'#627266')
  end=write_lines(im,title,106,340,560,76,f.INK)
  write_lines(im,detail,113,max(610,end+45),540,27,'#627266','segoeui',1.5)
 f.footer(im,min(index,4),f'{index+1:02d} / '+id.title())
 return im,tuple(crop),destination(crop,wide)

def source_frames(source,a,b,duration):
 frames=round(duration*f.FPS);hold=.72;speed=(duration-hold)/(b-a)
 proc=subprocess.Popen([str(f.FF),'-loglevel','error','-threads','1','-ss',str(a),'-t',str(b-a),'-i',str(source),
  '-vf',f'setpts=PTS*{speed},tpad=start_mode=clone:start_duration={hold},fps={f.FPS}',
  '-frames:v',str(frames),'-f','rawvideo','-pix_fmt','rgb24','-'],stdout=subprocess.PIPE)
 image=None
 try:
  for _ in range(frames):
   raw=proc.stdout.read(1280*900*3)
   if len(raw)==1280*900*3:image=Image.frombytes('RGB',(1280,900),raw)
   elif image is None:raise RuntimeError('Missing source frames')
   yield image
 finally:
  proc.stdout.close()
  if proc.wait():raise RuntimeError('Source decode failed')

def render(id):
 if id not in CUTS or id not in COPY:raise ValueError(id)
 source=HERE/'source-footage'/f'{id}-raw.webm'
 # Reject a mismatched capture size rather than distorting it to fit our assumed geometry.
 info=subprocess.run([str(f.FF),'-hide_banner','-i',str(source)],capture_output=True,text=True).stderr
 if '1280x900' not in info:raise RuntimeError('Review source dimensions for '+id)
 folder=OUTPUT/id;folder.mkdir(exist_ok=True);f.OUT=folder
 silent=folder/'picture.mp4';final=folder/f'{id}.mp4'
 encoder=subprocess.Popen([str(f.FF),'-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{f.W}x{f.H}','-r',str(f.FPS),'-i','-','-an','-c:v','libx264','-threads','2','-preset','fast','-crf','18','-pix_fmt','yuv420p',str(silent)],stdin=subprocess.PIPE)
 count=0;last=None;proof=[]
 def send(im):
  nonlocal count,last
  encoder.stdin.write(im.tobytes());count+=1;last=im
 for i in range(round(2.35*f.FPS)):send(title_card(id,i/f.FPS))
 previous_plate=last.copy();previous_layout=None
 for index,shot in enumerate(CUTS[id]):
  a,b,hold,*_=shot;duration=max(3.35,b-a+1.0)
  target_plate,target_crop,target_box=plate(id,index,shot)
  for n,src in enumerate(source_frames(source,a,b,duration)):
   t=n/f.FPS;travel=f.smoother(t/1.05)
   im=Image.blend(previous_plate,target_plate,f.smoother(t/.85)) if t<.85 else target_plate.copy()
   if previous_layout:
    old_crop,old_box=previous_layout
    crop=tuple(u+(v-u)*travel for u,v in zip(old_crop,target_crop))
    box=tuple(u+(v-u)*travel for u,v in zip(old_box,target_box))
   else:crop=target_crop;box=(target_box[0],target_box[1]+55*(1-travel),*target_box[2:])
   focus=src.crop(tuple(round(x) for x in crop))
   before=im.copy() if previous_layout is None and t<1 else None
   f.panel(im,focus,box)
   if before is not None:im=Image.blend(before,im,f.smoother(t))
   if n==round(duration*f.FPS*.72):
    im.save(folder/f'shot-{index}.jpg',quality=93);proof.append(im.copy())
   send(im)
  previous_plate=target_plate;previous_layout=(target_crop,target_box)
  print(f'{id}: shot {index+1}/{len(CUTS[id])}',flush=True)
 previous=last
 for i in range(round(2.65*f.FPS)):
  t=i/f.FPS;im=title_card(id,t,True)
  send(Image.blend(previous,im,f.smoother(t/.9)) if t<.9 else im)
 last.save(folder/f'{id}.jpg',quality=92)
 encoder.stdin.close()
 if encoder.wait():raise RuntimeError('Encoder failed: '+id)
 camera_times=[2.35]
 for shot in CUTS[id]:camera_times.append(camera_times[-1]+max(3.35,shot[1]-shot[0]+1.0))
 track=f.audio(count/f.FPS,camera_times=camera_times,click_times=[])
 subprocess.run([str(f.FF),'-v','error','-y','-i',str(silent),'-i',str(track),'-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart','-shortest',str(final)],check=True)
 sheet=Image.new('RGB',(960,270*math.ceil(len(proof)/2)),f.PAPER)
 for i,im in enumerate(proof):sheet.paste(im.resize((480,270)),((i%2)*480,(i//2)*270))
 sheet.save(folder/'contact-sheet.jpg',quality=93)
 (folder/'report.json').write_text(json.dumps({'id':id,'duration':count/f.FPS,'width':f.W,'height':f.H,'fps':f.FPS,'source':str(source.relative_to(f.ROOT)),'file':final.name},indent=2)+'\n')
 print(f'{id}: FINISHED {count/f.FPS:.2f}s',flush=True)

if __name__=='__main__':
 for name in sys.argv[1:]:render(name)
