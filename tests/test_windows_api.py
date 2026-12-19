"""Real Windows checks - run by CI on windows-latest (skipped everywhere else).
They call the actual Win32 / PowerShell code that the Linux logic tests can only stub."""
import os
import unittest

import test_hq  # noqa: F401  (environment)

WINDOWS = os.name == "nt"


@unittest.skipUnless(WINDOWS, "needs Windows")
class WindowsApiTests(unittest.TestCase):
    def test_win32_wrappers(self):
        from hq import winapi
        w, h = winapi.primary_size()
        self.assertTrue(w > 0 and h > 0)
        self.assertIsInstance(winapi.screen_locked(), bool)
        self.assertIsInstance(winapi.is_admin(), bool)
        self.assertEqual(winapi.safe_boot_mode(), 0)
        self.assertIsInstance(winapi.app_windows(), list)
        self.assertIn(type(winapi.foreground()), (dict, type(None)))
        self.assertIsInstance(winapi.usb_devices(), dict)
        self.assertTrue(winapi.known_folder("downloads").name)
        winapi.trim_memory()

    def test_single_instance_mutex(self):
        from hq import winapi
        self.assertTrue(winapi.single_instance("Local\\PCHeadquartersTest", 0))
        self.assertFalse(winapi.single_instance("Local\\PCHeadquartersTest", 0))

    def test_sendinput_structure_size(self):
        import ctypes
        from hq import inputctl
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(inputctl._INPUT), expected)

    def test_known_folders_and_disks(self):
        from hq import sysinfo
        self.assertTrue(sysinfo.disks())
        self.assertGreater(sysinfo.uptime(), 0)

    def test_powershell_app_scan_returns_valid_json(self):
        from hq import appcatalog
        raw = appcatalog._scan_raw()
        self.assertIn("apps", raw)
        self.assertIsInstance(appcatalog.build(raw), list)

    def test_debug_bundle_builds(self):
        from hq import diagnostics
        self.assertGreater(len(diagnostics.build_bundle()), 200)


if __name__ == "__main__":
    unittest.main()
