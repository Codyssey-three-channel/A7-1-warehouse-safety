from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from resource_guard import sufficient


class ResourceGuardTests(unittest.TestCase):
    def test_requires_ram_commit_and_gpu_together(self):
        healthy = dict(available_ram_gb=13, available_commit_gb=16, free_gpu_gb=5)
        self.assertTrue(sufficient(healthy))
        for field, low in [('available_ram_gb', 3), ('available_commit_gb', 2), ('free_gpu_gb', 1)]:
            self.assertFalse(sufficient(dict(healthy, **{field: low})))

    def test_unknown_gpu_blocks_start_but_host_only_check_is_supported(self):
        host = dict(available_ram_gb=13, available_commit_gb=16, free_gpu_gb=None)
        self.assertFalse(sufficient(host))
        self.assertTrue(sufficient(host, ram=4, commit=6, gpu=0))

    def test_profiled_gpu_start_budget_does_not_relax_host_memory(self):
        resources = dict(available_ram_gb=13, available_commit_gb=16, free_gpu_gb=3.75)
        self.assertTrue(sufficient(resources, gpu=3.5))
        self.assertFalse(sufficient(dict(resources, available_ram_gb=8), gpu=3.5))


if __name__ == '__main__':
    unittest.main()
