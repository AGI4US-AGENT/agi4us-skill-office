"""Album and device-loop tests. All serial/flash operations use fake devices."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch,Mock
from PIL import Image
import album
import msu2link
from billing import Billing

class FakeFlash:
    device_type=1
    def __init__(self): self.pages={};self.erased=[]
    def erase_flash_pages(self,start,count): self.erased.append((start,count))
    def write_flash_page(self,page,data): self.pages[page]=data
    def read_flash_byte(self,address): return self.pages[address//256][address%256]

class AlbumTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source.png'
        Image.new('RGB',(320,160),'red').save(self.source)
    def bundle(self,profile='offline'):
        return album.prepare([self.source],self.root/profile,profile)
    def test_offline_bundle_dimensions_storage_and_loop(self):
        manifest,payload=album.load_bundle(self.bundle())
        self.assertEqual(len(payload),921600)
        self.assertEqual(manifest['pages'],3600)
        with Image.open(self.root/'offline/A35.png') as frame: self.assertEqual(frame.size,(160,80))
        self.assertEqual(payload[:256],b'\xf8\x00'*128)
        self.assertEqual(payload[:25600],payload[-25600:])
    def test_bundle_tamper_and_partition_changes_rejected(self):
        path=self.bundle('photo');manifest=json.loads(path.read_text())
        manifest['start_page']=0;path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError): album.load_bundle(path)
        manifest['start_page']=3926;path.write_text(json.dumps(manifest))
        (path.parent/'album.rgb565').write_bytes(b'changed')
        with self.assertRaises(ValueError): album.load_bundle(path)
    def test_photo_write_range_and_sample_verification(self):
        manifest,payload=album.load_bundle(self.bundle('photo'));link=FakeFlash()
        result=album.program(link,manifest,payload,progress=lambda _:None)
        self.assertEqual(link.erased,[(3926,100)])
        self.assertEqual((min(link.pages),max(link.pages)),(3926,4025))
        self.assertEqual(result['verification'],'sample')
    def test_offline_write_preserves_reserved_region(self):
        manifest,payload=album.load_bundle(self.bundle());link=FakeFlash()
        album.program(link,manifest,payload,progress=lambda _:None)
        self.assertEqual(link.erased,[(0,3600)])
        self.assertEqual(max(link.pages),3599)
    def test_device_and_range_rejected_before_erase(self):
        manifest,payload=album.load_bundle(self.bundle('photo'));link=FakeFlash();link.device_type=2
        with self.assertRaises(ValueError): album.program(link,manifest,payload)
        self.assertEqual(link.erased,[])
        link.device_type=1;manifest['pages']=101
        with self.assertRaises(ValueError): album.program(link,manifest,payload)
        self.assertEqual(link.erased,[])
    def test_readback_failure_stops_write(self):
        manifest,payload=album.load_bundle(self.bundle('photo'));link=FakeFlash()
        link.read_flash_byte=lambda address:0
        with self.assertRaises(msu2link.LinkError): album.program(link,manifest,payload,progress=lambda _:None)
        self.assertEqual(len(link.pages),1)
    def test_two_source_images_are_held_not_flashed_alternately(self):
        second=self.root/'blue.png';Image.new('RGB',(160,80),'blue').save(second)
        path=album.prepare([self.source,second],self.root/'two')
        manifest,payload=album.load_bundle(path)
        self.assertEqual(payload[:25600],payload[17*25600:18*25600])
        self.assertNotEqual(payload[:25600],payload[18*25600:19*25600])

    def test_maintenance_lease_ack_and_cleanup(self):
        import os
        identity=dict(pid=os.getpid(),created=1,image='python.exe')
        backend=Mock();backend.describe.return_value=identity
        with patch.object(album,'native_processes',return_value=backend):
            with album.reserve_device(self.root):
                request=album.maintenance_request(self.root)
                self.assertIsNotNone(request)
                album.acknowledge_maintenance(self.root,request)
                ack=json.loads((self.root/'device-maintenance-ack.json').read_text())
                self.assertEqual(ack['token'],request['token'])
            self.assertFalse((self.root/'device-maintenance.json').exists())

    def test_gif_timing_is_resampled_to_36_frames(self):
        red=Image.new('RGB',(160,80),'red');blue=Image.new('RGB',(160,80),'blue')
        gif=self.root/'input.gif'
        red.save(gif,save_all=True,append_images=[blue],duration=[200,400],loop=0)
        path=album.prepare([gif],self.root/'animated')
        manifest,payload=album.load_bundle(path)
        self.assertEqual(manifest['source_duration_ms'],600)
        self.assertEqual(manifest['source_count'],2)
        self.assertEqual(payload[:25600],payload[11*25600:12*25600])
        self.assertNotEqual(payload[:25600],payload[12*25600:13*25600])
        with Image.open(path.parent/'preview.gif') as preview:
            duration=0
            for index in range(preview.n_frames):
                preview.seek(index);duration+=preview.info['duration']
            self.assertEqual(duration,3600)

    def test_portrait_clockwise_physical_rotation_is_upright(self):
        image=Image.new('RGB',(80,160),'red')
        image.paste(Image.new('RGB',(80,80),'blue'),(0,80))
        source=self.root/'portrait.png';image.save(source)
        path=album.prepare([source],self.root/'portrait',orientation='portrait-cw')
        manifest,payload=album.load_bundle(path)
        self.assertEqual((manifest['display_width'],manifest['display_height']),(80,160))
        with Image.open(path.parent/'A0.png') as encoded:
            self.assertEqual(encoded.size,(160,80))
            self.assertEqual(encoded.transpose(Image.Transpose.ROTATE_270).tobytes(),image.tobytes())

    def test_photo_profile_rejects_animation(self):
        gif=self.root/'animated.gif'
        Image.new('RGB',(160,80),'red').save(gif,save_all=True,
            append_images=[Image.new('RGB',(160,80),'blue')],duration=100)
        with self.assertRaises(ValueError):album.prepare([gif],self.root/'bad-photo',profile='photo')

    def test_existing_bundle_not_overwritten(self):
        self.bundle()
        with self.assertRaises(FileExistsError): self.bundle()

class Serial:
    is_open=True
    def __init__(self): self.writes=[];self.reply=bytearray()
    @property
    def in_waiting(self): return len(self.reply)
    def read(self,count):
        value=bytes(self.reply[:count]);del self.reply[:count];return value
    def write(self,data):
        self.writes.append(data)
        if len(data)==6 and data[0]==3:
            self.reply.extend(data[:5]+b'\xab' if data[1]==0 else data)
    def close(self): self.is_open=False

class TransportTests(unittest.TestCase):
    def test_vendor_flash_command_encoding(self):
        link=msu2link.MSU2();link.ser=Serial()
        link.erase_flash_pages(3926,100)
        self.assertEqual(link.ser.writes[-1],bytes.fromhex('03 02 0f 56 00 64'))
        link.write_flash_page(3926,bytes(range(256)))
        self.assertEqual(link.ser.writes[-1],bytes.fromhex('03 03 00 0f 56 01'))
        self.assertEqual(link.ser.writes[-3][:6],bytes.fromhex('04 00 00 01 02 03'))
        self.assertEqual(link.read_flash_byte(3926*256),0xab)
        self.assertEqual(link.ser.writes[-1],bytes.fromhex('03 00 0f 56 00 00'))
    def test_handshake_only_probe_is_recognized(self):
        from types import SimpleNamespace
        class Probe:
            def __init__(self,*a,**k): self.buf=b''
            def __enter__(self): return self
            def __exit__(self,*a): pass
            @property
            def in_waiting(self): return len(self.buf)
            def read(self,n): value=self.buf[:n];self.buf=self.buf[n:];return value
            def write(self,data): self.buf=b'\x00MSNCN'
        with patch.object(msu2link.serial,'Serial',Probe),patch.object(
             msu2link.serial.tools.list_ports,'comports',return_value=[SimpleNamespace(device='COM4')]):
            self.assertEqual(msu2link.scan_ports(timeout=.01,port='COM4'),[('COM4',1)])

    def test_auto_scan_skips_platform_uarts_and_foreign_adapters(self):
        from types import SimpleNamespace
        ports=[SimpleNamespace(device='/dev/ttyS0',vid=None),
               SimpleNamespace(device='/dev/ttyUSB0',vid=0x0403)]
        with patch.object(msu2link.serial,'Serial') as serial_cls,patch.object(
             msu2link.serial.tools.list_ports,'comports',return_value=ports):
            self.assertEqual(msu2link.scan_ports(timeout=.01),[])
        serial_cls.assert_not_called()

    def test_flash_bounds(self):
        link=msu2link.MSU2()
        for start,count in [(-1,1),(4095,2),(0,0)]:
            with self.assertRaises(ValueError): link.erase_flash_pages(start,count)

class MonitorTests(unittest.TestCase):
    def test_network_refresh_never_blocks_poll_loop(self):
        billing=Billing();started=threading.Event();finish=threading.Event();calls=[]
        def blocked(): calls.append(1);started.set();finish.wait(3)
        with patch.object(billing,'_poll_once',side_effect=blocked):
            begin=time.monotonic();billing.poll()
            self.assertLess(time.monotonic()-begin,.5)
            self.assertTrue(started.wait(1));billing.poll();self.assertEqual(len(calls),1)
            finish.set();billing._worker.join(timeout=2)
    def test_failed_link_is_closed_immediately(self):
        import main as mon
        device=Mock(port='TEST')
        guard=Mock();guard.alive.side_effect=[True,False]
        with patch.object(mon,'Guard',return_value=guard),patch.object(mon,'Billing'), \
             patch.object(mon,'maintenance_request',return_value=None), \
             patch.object(mon.MSU2,'find',return_value=device), \
             patch.object(mon,'render',return_value=Image.new('RGB',(160,80))), \
             patch.object(mon,'_push_diff',side_effect=msu2link.LinkError('reset')), \
             patch.object(mon.time,'sleep'),patch.object(mon,'_log'):
            mon.run_device([],None)
        device.close.assert_called_once()

if __name__=='__main__': unittest.main()
