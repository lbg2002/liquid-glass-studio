import os,pathlib,subprocess,sys,tempfile,time,unittest
from l2_calibration_fixture import L2Evidence,_read

class Evidence(unittest.TestCase):
    def setUp(self):
        self.base={'default':'original','data':'base','dns':'original'}
        self.ev=L2Evidence(self.base,10)
    def test_nominal_never_certifies(self):
        for seq,kind,val in ((1,'capture_start',True),(2,'data_link',10),(3,'group',{'ifindex':10,'role':'client','wpa':'COMPLETED'}),
                             (4,'default_route','original'),(5,'go_witness',{'ra':False,'dhcp':False,'isolated':True}),
                             (6,'restore',self.base),(7,'capture_end',True)):
            self.ev.event(seq,kind,val)
        r=self.ev.report()
        self.assertTrue(r['same_data_iface'] and r['restored'] and r['p2p_client'])
        self.assertTrue(r['continuous'] and r['no_ra'] and r['no_dhcp'])
        self.assertFalse(r['production_certified'])
    def test_missing_capture_or_go_witness_does_not_claim_silence(self):
        self.ev.event(1,'capture_start',True)
        self.ev.event(2,'capture_end',True)
        r=self.ev.report()
        self.assertTrue(r['continuous'])
        self.assertFalse(r['no_ra']);self.assertFalse(r['no_dhcp'])
    def test_negative_evidence(self):
        for seq,k,v in ((2,'data_link',11),(3,'default_route','other'),(4,'ra_ingress',None),
                        (5,'dhcp_packet',None),(6,'restore',{'bad':True})):
            self.ev.event(seq,k,v)
        r=self.ev.report()
        self.assertFalse(any(r[x] for x in ('continuous','same_data_iface','default_unchanged','no_ra','no_dhcp','restored')))

class Lifecycle(unittest.TestCase):
    def run_fixture(self,mode,kill=False):
        with tempfile.TemporaryDirectory(prefix='l2fixture-') as d:
            p=pathlib.Path(d)
            parent=subprocess.Popen([sys.executable,'-B',str(pathlib.Path(__file__).with_name('l2_calibration_fixture.py')),
                 'parent',str(p),mode],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                end=time.monotonic()+4
                while not (p/'parent-ready').exists() and time.monotonic()<end:time.sleep(.02)
                self.assertTrue((p/'parent-ready').exists())
                if kill:parent.kill();parent.wait(timeout=2)
                end=time.monotonic()+5
                while not (p/'result').exists() and time.monotonic()<end:time.sleep(.02)
                self.assertTrue((p/'result').exists())
                result=_read(p/'result'); state=_read(p/'state'); plan=_read(p/'plan')
                if mode!='foreign':self.assertEqual(state,plan['baseline'])
                else:self.assertEqual(state['default'],'fixture-foreign')
                return result
            finally:
                if parent.poll() is None:parent.terminate();parent.wait(timeout=3)
    def test_parent_sigkill_cleanup(self):
        r=self.run_fixture('kill',True)
        self.assertEqual(r['reason'],'parent_death');self.assertTrue(r['restored'])
    def test_independent_deadline(self):
        r=self.run_fixture('timeout')
        self.assertEqual(r['reason'],'deadline');self.assertTrue(r['restored'])
    def test_normal(self):
        r=self.run_fixture('normal')
        self.assertEqual(r['reason'],'normal');self.assertTrue(r['restored'])
    def test_foreign_drift_preserved(self):
        r=self.run_fixture('foreign',True)
        self.assertEqual(r['reason'],'parent_death');self.assertFalse(r['restored'])
