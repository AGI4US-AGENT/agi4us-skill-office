"""Host upload queue tests: fake worker, no physical serial/Flash access."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from PIL import Image
from unittest.mock import Mock,patch
import album
import upload_jobs as jobs

class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'state'
        photo=self.root/'photo.png';Image.new('RGB',(160,80),'red').save(photo)
        self.manifest=album.prepare([photo],self.root/'bundle',profile='photo')
    def submit(self):return jobs.enqueue(self.manifest,'COM4',state=self.state)
    def test_success_is_claimed_once_and_recorded(self):
        job_id=self.submit();calls=[]
        def fake(request,ident,state,progress):
            jobs._validate(request,ident);calls.append(ident);progress('fake write')
            return {'written_pages':100,'verification':'sample'}
        jobs.work(self.state,fake);jobs.work(self.state,fake)
        self.assertEqual(calls,[job_id])
        result=jobs.status(job_id,self.state)
        self.assertTrue(result['success']);self.assertEqual(result['state'],'result')
    def test_failure_does_not_retry_erase(self):
        job_id=self.submit();executor=Mock(side_effect=RuntimeError('fake serial failure'))
        jobs.work(self.state,executor);jobs.work(self.state,executor)
        self.assertEqual(executor.call_count,1)
        result=jobs.status(job_id,self.state)
        self.assertFalse(result['success']);self.assertFalse(result['automatic_retry'])
    def test_changed_manifest_rejected_before_device_use(self):
        job_id=self.submit();request=jobs.status(job_id,self.state)
        data=json.loads(self.manifest.read_text());data['fit']='contain';self.manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):jobs._validate(request,job_id)
    def test_expired_or_arbitrary_operation_rejected(self):
        job_id=self.submit();request=jobs.status(job_id,self.state)
        request['operation']='run-command'
        with self.assertRaises(ValueError):jobs._validate(request,job_id)
        request['operation']='flash-album';request['created']=time.time()-3601
        with self.assertRaises(ValueError):jobs._validate(request,job_id)
    def test_posix_tty_port_is_accepted(self):
        job_id=jobs.enqueue(self.manifest,'/dev/ttyACM0',state=self.state)
        request=json.loads((self.state/'uploads'/f'{job_id}.queued.json').read_text())
        self.assertEqual(request['port'],'/dev/ttyACM0')

    def test_invalid_port_cannot_address_other_files(self):
        with self.assertRaises(ValueError):jobs.enqueue(self.manifest,r'C:\arbitrary',state=self.state)
    def test_unfinished_running_job_is_not_retried(self):
        job_id=self.submit();folder=self.state/'uploads'
        (folder/f'{job_id}.queued.json').rename(folder/f'{job_id}.running.json')
        executor=Mock();jobs.work(self.state,executor)
        executor.assert_not_called();self.assertEqual(jobs.status(job_id,self.state)['state'],'running')
    def test_hook_dispatches_background_worker_once_per_latch(self):
        self.submit()
        with patch('scripts.launch._spawn_wmi',return_value=True) as spawn:
            jobs.dispatch(state=self.state);jobs.dispatch(state=self.state)
            self.assertEqual(spawn.call_count,1)
            self.assertIn('upload_jobs.py',spawn.call_args.args[0])
            self.assertTrue(spawn.call_args.args[0].endswith('worker'))

    def test_dispatch_is_noop_without_a_queue(self):
        with patch('scripts.launch._spawn_wmi') as spawn:
            jobs.dispatch(state=self.state);spawn.assert_not_called()

if __name__=='__main__':unittest.main()
