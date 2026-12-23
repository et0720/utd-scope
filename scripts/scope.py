"""Local Windows UNI-T UTD2102CEX reader. No DUT control or BLE dependencies."""
import argparse
import csv
import ctypes as c
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import struct
import sys
import time
from contextlib import contextmanager

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
ADDRESS = '[C:DSO][D:DSO-X][T:USB][PID:0x5537][VID:0x4348][EI:0x82][EO:0x2][CFG:1][I:0]'
HASHES = {
    'libusb0.dll': '3a0e278d24254f9add7d17ea3073e98c5efb0ac714897e161eff22f178b4d4a4',
    'uci.dll': 'a3684ea97ca87ee83e06fc29f402e0f3c9eafb0f3823f26004f5b8317db426eb',
}
STATES = ['STOP','ARMED','READY','TRIGGERED','AUTO','SCAN','OVER','RESET']

def require(cond, why):
    if not cond:
        raise RuntimeError(why)

def emit(**fields):
    print(json.dumps(fields, ensure_ascii=False, allow_nan=False), flush=True)

def save(path, fields):
    path.write_text(json.dumps(fields, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')

def encoded(text):
    return text.encode('utf-16le') + bytes(8)

@contextmanager
def session():
    require(sys.platform == 'win32' and c.sizeof(c.c_void_p)==8, 'Use 64-bit Windows Python')
    for name, expected in HASHES.items():
        require(hashlib.sha256((ASSETS/name).read_bytes()).hexdigest()==expected, 'Unexpected library: '+name)
    lib = c.WinDLL(str(ASSETS/'uci.dll'))
    lib.uci_Open.argtypes = [c.c_char_p, c.POINTER(c.c_uint32), c.c_uint32]
    lib.uci_Close.argtypes = [c.c_uint32]
    lib.uci_ReadX.argtypes = lib.uci_WriteX.argtypes = [c.c_uint32,c.c_char_p,c.c_uint32,c.c_void_p,c.c_uint32]
    handle = c.c_uint32()
    rc = lib.uci_Open(encoded(ADDRESS), c.byref(handle), 3500)
    require(rc>=0, f'USB open failed ({rc}). Check CH375 driver, connection and exclusive access.')
    fast = False
    try:
        fast = c.windll.winmm.timeBeginPeriod(1) == 0
        scope = Scope(lib,handle)
        ident = scope.read('IDN?',64,1200).replace(b'\0',b'')
        model = re.search(rb'UTD[0-9A-Za-z]+',ident.upper())
        require(not ident or (model and model.group()==b'UTD2102CEX'), 'Unexpected scope model')
        if not ident:
            # Local CEX returns 64 zero bytes. The adapter checks both USB IDs and endpoints.
            require(len(scope.read('mea:all?;'))==192 and len(scope.read('CH:0@TB;'))==8,
                    'Unrecognized USB scope protocol')
        scope.identity = 'UTD2102CEX' if model else 'USB 4348:5537, CEX protocol, blank IDN'
        yield scope
    finally:
        if fast:
            c.windll.winmm.timeEndPeriod(1)
        lib.uci_Close(handle)

class Scope:
    def __init__(self, lib, handle):
        self.lib, self.handle = lib,handle

    def read(self, cmd, size=1024, timeout=3500):
        buf = c.create_string_buffer(size)
        n = self.lib.uci_ReadX(self.handle,encoded(cmd),timeout,buf,size)
        require(0<n<=size, f'{cmd} returned {n}')
        return buf.raw[:n]

    def set(self, cmd):
        n = self.lib.uci_WriteX(self.handle,encoded(cmd),5000,None,0)
        require(n>=0, f'{cmd} failed ({n})')
        time.sleep(.16)

    def rp(self, n, fmt='h'):
        return struct.unpack_from('<'+fmt, self.read(f'RP@CH:0@ADDR:{n};',64,800))

    def state(self):
        code = self.rp(4)[0]
        require(0<=code<len(STATES),f'Unknown scope state {code}')
        return STATES[code]

    def config(self):
        def ch(key):
            return self.read('CH:0@'+key+';')
        def number(key):
            return round(struct.unpack('<d',ch(key))[0],6)
        def text(key):
            return ch(key).decode('utf-16le').strip('\0').upper()
        trig = self.rp(901,'5h')
        pos,level = self.rp(311,'hxxf')
        return dict(identity=self.identity, source=1+struct.unpack_from('<H',self.read('mea@src;'))[0],
                    ch1_enabled=bool(ch('EN')[0]),coupling=text('CP'), probe=text('Probe'),
                    inverted=text('Invert'), v_div=number('VB'), us_div=number('TB'),
                    hp=self.rp(313)[0],vp=self.rp(305)[0],edge=list(trig),
                    trigger_steps=pos,trigger_V=round(level,5),acquisition=self.rp(851)[0],state=self.state())

    def measure(self):
        start = time.perf_counter()
        b = self.read('mea:all?;')
        require(len(b)>=80 and len(b)%8==0,'Invalid measurement block')
        out = {}
        for i,key in [(7,'mean_V'),(0,'max_V'),(1,'min_V'),(5,'pp_V')]:
            v,unit,scale,valid,flag = struct.unpack_from('<f4B',b,8*i)
            if unit!=6 or valid!=1 or flag!=1 or scale not in (0,255,254) or not math.isfinite(v):
                raise ValueError(f'Invalid {key} measurement (flags {unit,scale,valid,flag})')
            out[key]=round(v*{0:1,255:.001,254:.000001}[scale],7)
        require(out['min_V']<=out['mean_V']<=out['max_V'] and
                abs(out['max_V']-out['min_V']-out['pp_V'])<.05,'Inconsistent voltage block')
        out['read_ms']=round(1000*(time.perf_counter()-start),2)
        return out

    def screen(self,path):
        b=self.read('PrtScn:bmp;',387072,9000)
        require(len(b)>=54 and b[:2]==b'BM','Invalid BMP')
        # The CEX header may declare 96000 bytes for an 800 x 480 x 8-bpp bitmap.
        offset=struct.unpack_from('<I',b,10)[0]
        header,w,h,planes,bits,compression=struct.unpack_from('<IiiHHI',b,14)
        require(header>=40 and w>0 and h and planes==1 and bits in (1,4,8,16,24,32)
                and compression==0 and offset>=14+header,'Unsupported BMP format')
        pixels=((w*bits+31)//32)*4*abs(h)
        end=offset+pixels
        require(end<=len(b),'Incomplete USB screenshot data')
        image=bytearray(b[:end])
        struct.pack_into('<I',image,2,end)
        struct.pack_into('<I',image,34,pixels)
        path.write_bytes(image)

def channels_ok(cfg):
    require(cfg['ch1_enabled'] and cfg['source']==1, 'Choose CH1 and measurement source CH1 on the scope')
    require(cfg['us_div']>0 and cfg['v_div']>0,'Invalid timebase or scale')

def save_wave(scope, out, cfg):
    channels_ok(cfg)
    save(out/'scope.json',cfg)
    raw=scope.read('capture wave:.bin@CH:0@DT:vol;',4194304,9000)
    (out/'ch1-vol.bin').write_bytes(raw)
    if cfg['state']=='STOP':
        try:
            ad=scope.read('capture wave:.bin@CH:0@DT:ad;',4194304,9000)
            require(len(ad)*2==len(raw),'AD size mismatch')
            (out/'ch1-ad.bin').write_bytes(ad)
        except Exception as exc:
            emit(ad_warning=str(exc))
    try:
        scope.screen(out/'scope.bmp')
    except Exception as exc:
        emit(screenshot_warning=str(exc))
    actual=scope.config()
    for k in ('us_div','v_div','hp','vp','probe','source','acquisition'):
        require(cfg[k]==actual[k],'Settings changed during capture: '+k)
    if cfg['state']=='STOP':
        require(actual['state']=='STOP','Scope restarted during capture')

def scale_command(key,value):
    table = {'TB':[(1e6,'s'),(1000,'ms'),(1,'us'),(.001,'ns')],
             'VB':[(1,'V'),(.001,'mV')]}
    for scale, unit in table[key]:
        mul=value/scale
        if mul>=1 and math.isclose(mul,round(mul),abs_tol=1e-7):
            return f'CH:0@{key}:{round(mul)}{unit};'
    raise ValueError(f'Unsupported {key} {value}')

def restore(scope,old,out):
    errors=[]
    for cmd in ('trig@mode:a;',scale_command('TB',old['us_div']),scale_command('VB',old['v_div']),
                f"trig@pos:{old['trigger_steps']};",'proc:run;'):
        try:
            scope.set(cmd)
        except Exception as e:
            errors.append(str(e))
    time.sleep(.65)
    found=scope.config()
    save(out/'restored.json',found)
    changed=[k for k in old if k!='state' and old[k]!=found[k]]
    if found['state']=='STOP':
        changed.append('state')
    require(not errors and not changed, f'Check scope restoration: {changed}, {errors}')
    emit(restored=True,state=found['state'])

def single(scope,old,out,args):
    channels_ok(old)
    require(old['state']!='STOP' and old['edge']==[0]*5, 'Need running CH1 rising DC edge, AUTO mode')
    require(old['coupling']=='D' and old['inverted']=='0' and old['probe']=='1','Single preset requires CH1 DC, non-inverted, 1x')
    require(old['hp']==350 and old['vp']==128,'Center horizontal and CH1 positions before single capture')
    vb=args.v_div or old['v_div']
    tb=round(args.ms_div*1000,6) if args.ms_div else old['us_div']
    steps=round(25*args.trigger_v/vb)
    require(-95<=steps<=95,'Trigger must fit inside screen')
    for key,value in [('VB',old['v_div']),('TB',old['us_div']),('VB',vb),('TB',tb)]:
        scale_command(key,value)
    save(out/'before.json',old)
    try:
        if tb!=old['us_div']:
            scope.set(scale_command('TB',tb))
        if vb!=old['v_div']:
            scope.set(scale_command('VB',vb))
        scope.set(f'trig@pos:{steps};')
        scope.set('trig@mode:s;')
        scope.set('proc:run;')
        time.sleep(1.1)
        arm=scope.config()
        save(out/'armed.json',arm)
        require(arm['edge']==[0,0,2,0,0] and arm['trigger_steps']==steps and
                arm['us_div']==tb and arm['v_div']==vb and arm['hp']==350 and arm['vp']==128
                and arm['state']=='READY' and scope.state()=='READY','Not armed or premature trigger')
        save(out/'ready.json',{'ready':True,'utc':dt.datetime.now(dt.timezone.utc).isoformat(),'timeout_s':args.timeout})
        emit(status='READY',trigger_V=arm['trigger_V'],out=str(out))
        deadline=time.monotonic()+args.timeout
        while time.monotonic()<deadline:
            if scope.state()=='STOP':
                (out/'ready.json').unlink(missing_ok=True)
                stopped=scope.config()
                require(stopped['state']=='STOP' and all(stopped[k]==arm[k] for k in arm if k!='state'),'Scope settings changed')
                save_wave(scope,out,stopped)
                return
            time.sleep(.10)
        raise TimeoutError('No trigger. No automatic retry.')
    finally:
        try:
            (out/'ready.json').unlink(missing_ok=True)
        finally:
            restore(scope,old,out)

def export(out,binary,cfg):
    data=binary.read_bytes()
    require(len(data)>0 and len(data)%4==0, 'Invalid voltage data length')
    volts=[v for v, in struct.iter_unpack('<f',data)]
    require(all(map(math.isfinite,volts)),'Non-finite waveform')
    n=len(volts)
    timed=n==7000 and cfg['hp']==350
    step=cfg['us_div']*14/n if timed else None
    stats=dict(points=n,min_V=round(min(volts),6),max_V=round(max(volts),6),
               mean_V=round(statistics.fmean(volts),6),peak_index=volts.index(max(volts)),
               estimated_grid_us=step,acquisition=cfg.get('acquisition'))
    with (out/'wave.csv').open('x',encoding='utf-8-sig',newline='') as h:
        wr=csv.writer(h)
        wr.writerow(['index','from_center_ms','CH1_V'])
        for i,v in enumerate(volts):
            wr.writerow([i,round((i-n//2)*step/1000,9) if timed else '',round(v,8)])
    save(out/'stats.json',stats)
    emit(out=str(out),**stats)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='mode',required=True)
    sub.add_parser('status')
    p=sub.add_parser('read')
    p.add_argument('--count',type=int,choices=range(1,101),default=1,metavar='1..100')
    for name in ['screen','wave','single','export']:
        p=sub.add_parser(name)
        p.add_argument('--out',type=Path,required=True,help='New folder')
        if name=='single':
            p.add_argument('--trigger-v',type=float,required=True)
            p.add_argument('--ms-div',type=float,choices=[1,2,5,10,20,50])
            p.add_argument('--v-div',type=float,choices=[.1,.2,.5,1,2,5,10])
            p.add_argument('--timeout',type=int,default=45,metavar='2..300')
        if name=='export':
            p.add_argument('--vol',type=Path,required=True)
            p.add_argument('--ms-div',type=float,required=True)
            p.add_argument('--hp',type=int,required=True)
    a=parser.parse_args()
    if hasattr(a,'out'):
        out=a.out.resolve()
        out.mkdir(parents=True,exist_ok=False)
    if a.mode=='export':
        require(math.isfinite(a.ms_div) and a.ms_div>0,'Invalid timebase')
        export(out,a.vol,dict(us_div=a.ms_div*1000,hp=a.hp))
        return
    if a.mode=='single':
        require(2<=a.timeout<=300 and math.isfinite(a.trigger_v),'Check timeout or trigger')
    with session() as scope:
        if a.mode=='screen':
            scope.screen(out/'scope.bmp')
            emit(out=str(out))
            return
        cfg=scope.config()
        emit(**cfg)
        if a.mode=='status':
            return
        if a.mode=='read':
            channels_ok(cfg)
            for _ in range(a.count):
                emit(**scope.measure())
            return
        if a.mode=='wave':
            save_wave(scope,out,cfg)
        else:
            single(scope,cfg,out,a)
    export(out,out/'ch1-vol.bin',json.loads((out/'scope.json').read_text(encoding='utf8')))

if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        emit(error=str(exc))
        raise SystemExit(1)
