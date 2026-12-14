"""Prepare and explicitly program native MSU2_MINI album assets.

Offline animation: pages 0..3599, 36 x 160x80 RGB565 frames, 100 ms/frame.
Photo page: pages 3926..4025, one 160x80 RGB565 frame (vendor photo screen).
No write command can address fonts, clock background or firmware partitions.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import time
import uuid
from PIL import Image, ImageOps
from lifecycle import native_processes, atomic_json, same_process
from msu2link import MSU2, LinkError, image_to_rgb565

WIDTH, HEIGHT = 160, 80
FRAME_BYTES = WIDTH * HEIGHT * 2
PROFILES = {'offline': {'frames':36,'start_page':0,'pages':3600,'frame_ms':100},
            'photo': {'frames':1,'start_page':3926,'pages':100,'frame_ms':None}}
STATE = Path.home() / '.agent-screen-monitor'


ORIENTATIONS = {'landscape': (160,80), 'portrait-cw': (80,160), 'portrait-ccw': (80,160)}


def _source_frames(inputs):
    """Pillow composes GIF/APNG/WebP disposal frames when seeking in order."""
    import re
    files=[]
    for path in map(Path,inputs):
        if path.is_dir():
            key=lambda p:[int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)',p.name)]
            files.extend(sorted((p for p in path.iterdir() if p.suffix.lower() in
                          ('.png','.jpg','.jpeg','.bmp','.gif','.webp','.apng')),key=key))
        else: files.append(path)
    if not files: raise ValueError('no source photos/animation frames found')
    frames=[];durations=[]
    for source in files:
        with Image.open(source) as opened:
            for index in range(getattr(opened,'n_frames',1)):
                opened.seek(index)
                frame=ImageOps.exif_transpose(opened).convert('RGBA')
                opaque=Image.new('RGBA',frame.size,'black');opaque.alpha_composite(frame)
                frames.append(opaque.convert('RGB'))
                durations.append(max(10,int(opened.info.get('duration') or 100)))
    return frames,durations


def prepare(inputs, output, profile='offline', fit='crop', orientation='landscape'):
    spec=PROFILES[profile]
    if orientation not in ORIENTATIONS: raise ValueError('unknown screen orientation')
    if fit not in ('crop','contain'): raise ValueError('fit must be crop or contain')
    images,durations=_source_frames(inputs)
    if profile=='photo' and len(images)!=1:
        raise ValueError('photo profile needs one static image; use offline for animation')
    viewport=ORIENTATIONS[orientation];normalized=[]
    for image in images:
        if fit=='crop': image=ImageOps.fit(image,viewport,method=Image.Resampling.LANCZOS)
        else: image=ImageOps.pad(image,viewport,method=Image.Resampling.LANCZOS,color='black')
        normalized.append(image)
    cumulative=[];total=0
    for duration in durations: total+=duration;cumulative.append(total)
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    stream=bytearray();sheet=Image.new('RGB',(viewport[0]*6,viewport[1]*6),'black');preview=[]
    import bisect
    for i in range(spec['frames']):
        source_index=min(len(images)-1,bisect.bisect_right(cumulative,i*total/spec['frames']))
        upright=normalized[source_index];preview.append(upright)
        upright.save(output/f'preview-{i:02}.png')
        # Physical clockwise rotation needs counterclockwise pixel encoding.
        encoded=(upright.transpose(Image.Transpose.ROTATE_90) if orientation=='portrait-cw'
                 else upright.transpose(Image.Transpose.ROTATE_270) if orientation=='portrait-ccw'
                 else upright)
        encoded.save(output/f'A{i}.png')
        stream.extend(image_to_rgb565(encoded))
        sheet.paste(upright,((i%6)*viewport[0],(i//6)*viewport[1]))
    payload=bytes(stream);(output/'album.rgb565').write_bytes(payload)
    sheet.save(output/'contact-sheet.png')
    preview[0].save(output/'preview.gif',save_all=True,append_images=preview[1:],
                    duration=100,loop=0,optimize=False,disposal=2)
    manifest={'format':'msu2-mini-album-v1','profile':profile,'width':WIDTH,'height':HEIGHT,
              **spec,'sha256':hashlib.sha256(payload).hexdigest(),'payload':'album.rgb565',
              'bytes':len(payload),'source_count':len(images),'source_duration_ms':total,
              'fit':fit,'orientation':orientation,'display_width':viewport[0],'display_height':viewport[1]}
    atomic_json(output/'manifest.json',manifest)
    return output/'manifest.json'


def load_bundle(manifest_path):
    path=Path(manifest_path);manifest=json.loads(path.read_text(encoding='utf-8'))
    profile=manifest.get('profile');spec=PROFILES.get(profile)
    if spec is None or manifest.get('format')!='msu2-mini-album-v1':
        raise ValueError('unknown album bundle/profile')
    orientation=manifest.get('orientation','landscape')
    if orientation not in ORIENTATIONS: raise ValueError('unknown bundle orientation')
    viewport=ORIENTATIONS[orientation]
    if (manifest.get('display_width',viewport[0]),manifest.get('display_height',viewport[1]))!=viewport:
        raise ValueError('display size does not match orientation')
    if manifest.get('width')!=WIDTH or manifest.get('height')!=HEIGHT:
        raise ValueError('bundle resolution must be 160x80')
    if any(manifest.get(k)!=v for k,v in spec.items()):
        raise ValueError('bundle does not match the fixed vendor flash partition')
    if manifest.get('payload')!='album.rgb565':
        raise ValueError('unexpected payload path')
    payload=(path.parent/'album.rgb565').read_bytes()
    if len(payload)!=spec['frames']*FRAME_BYTES or len(payload)!=manifest.get('bytes'):
        raise ValueError('album payload has wrong size')
    if hashlib.sha256(payload).hexdigest()!=manifest.get('sha256'):
        raise ValueError('album payload checksum mismatch')
    return manifest,payload


def maintenance_request(directory=STATE):
    path=directory/'device-maintenance.json'
    try:
        request=json.loads(path.read_text())
        if request.get('expires',0)>time.time() and same_process(native_processes(),request["owner"]):
            return request
    except FileNotFoundError:
        pass
    except (OSError,ValueError,KeyError) as exc:
        # Never let an invalid/stale control record hold the display forever.
        raise RuntimeError(f'invalid device maintenance request: {path}') from exc
    return None


def acknowledge_maintenance(directory,request):
    path=directory/'device-maintenance-ack.json'
    try:
        if json.loads(path.read_text()).get('token')==request['token']: return
    except FileNotFoundError: pass
    atomic_json(path,{'token':request['token'],'released':time.time()})


@contextmanager
def reserve_device(directory=STATE):
    from hooks.state_hook import _locked
    backend=native_processes();token=uuid.uuid4().hex
    with _locked(directory/'album-writer',timeout=5):
        request={'token':token,'owner':backend.describe(os.getpid()),'expires':time.time()+3600}
        atomic_json(directory/'device-maintenance.json',request)
        try:
            try:
                monitor=json.loads((directory/'monitor-process.json').read_text())
                monitor_running=same_process(backend,monitor)
            except FileNotFoundError: monitor_running=False
            except OSError: monitor_running=True  # require monitor ACK when process query is restricted
            if monitor_running:
                deadline=time.monotonic()+8
                while True:
                    try: ack=json.loads((directory/'device-maintenance-ack.json').read_text())
                    except FileNotFoundError: ack={}
                    if ack.get('token')==token: break
                    if time.monotonic()>deadline:
                        raise TimeoutError('monitor did not release the screen; load updated monitor or close its hosts first')
                    time.sleep(.1)
            yield
        finally:
            path=directory/'device-maintenance.json'
            try:
                if json.loads(path.read_text()).get('token')==token: path.unlink()
            except FileNotFoundError: pass


def program(link,manifest,payload,verify='sample',progress=print):
    spec=PROFILES[manifest['profile']]
    # Validate again at the device boundary, even for callers bypassing CLI.
    if any(manifest.get(k)!=v for k,v in spec.items()) or len(payload)!=spec['frames']*FRAME_BYTES:
        raise ValueError('invalid album range or payload')
    if link.device_type!=1:
        raise ValueError(f'expected MSU2_MINI type 01; got {link.device_type!r}')
    if verify not in ('sample','full'):
        raise ValueError('verification must be sample or full')
    start,count=spec['start_page'],spec['pages']
    link.erase_flash_pages(start,count)
    for offset in range(count):
        chunk=payload[offset*256:(offset+1)*256]
        link.write_flash_page(start+offset,chunk)
        positions=range(256) if verify=='full' else (0,85,170,255)
        for byte in positions:
            address=(start+offset)*256+byte
            if link.read_flash_byte(address)!=chunk[byte]:
                raise LinkError(f'flash verification failed at byte {address}; write incomplete')
        if offset%100==0 or offset==count-1:
            progress(f'flash {offset+1}/{count} pages, verification={verify}')
    return {'profile':manifest['profile'],'written_pages':count,'verification':verify,
            'sha256':hashlib.sha256(payload).hexdigest(),'completed':time.time()}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest='command',required=True)
    prep=subs.add_parser('prepare');prep.add_argument('images',nargs='+',type=Path)
    prep.add_argument('--output',required=True,type=Path)
    prep.add_argument('--profile',choices=PROFILES,default='offline')
    prep.add_argument('--fit',choices=('crop','contain'),default='crop')
    prep.add_argument('--orientation',choices=ORIENTATIONS,default='landscape')
    plan=subs.add_parser('plan');plan.add_argument('manifest',type=Path)
    flash=subs.add_parser('flash');flash.add_argument('manifest',type=Path)
    flash.add_argument('--port');flash.add_argument('--write',action='store_true')
    flash.add_argument('--verify',choices=('sample','full'),default='sample')
    args=parser.parse_args()
    if args.command=='prepare':
        print(prepare(args.images,args.output,args.profile,args.fit,args.orientation));return
    manifest,payload=load_bundle(args.manifest)
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    if args.command=='plan': return
    if not args.write:
        parser.error('flash requires --write after reviewing the contact sheet and page range; existing album images will be replaced')
    with reserve_device():
        link=MSU2(args.port) if args.port else MSU2.find()
        if link is None: raise LinkError('no screen found')
        try: result=program(link,manifest,payload,verify=args.verify)
        finally: link.close()
    atomic_json(args.manifest.parent/'flash-result.json',result)
    print('Done. The device can play offline animation when the host releases it.')

if __name__=='__main__': main()
