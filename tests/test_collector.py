import importlib.util, pathlib, unittest
p=pathlib.Path(__file__).resolve().parents[1]/'scripts/pd_inspect.py'
s=importlib.util.spec_from_file_location('pd_inspect',p)
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

class CollectorTest(unittest.TestCase):
    def test_cpu_list(self):self.assertEqual(m.cpu_list('0-2,4,6-7'),[0,1,2,4,6,7])
    def test_status(self):self.assertEqual(m.parse_status('Name:\tfoo\nCpus_allowed_list:\t1-4')['Cpus_allowed_list'],'1-4')
    def test_current_process(self):
        import os
        x=m.process_info(os.getpid());self.assertEqual(x['pid'],os.getpid())
        rows=m.snapshot(os.getpid());self.assertTrue(any(r['tid']==os.getpid() for r in rows))
    def test_read_only_cli(self):self.assertTrue(m.hardware()['nodes'] is not None)
if __name__=='__main__':unittest.main()
