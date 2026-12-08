import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_windows


class FakeArchive:
    def __init__(self, payloads):
        self.payloads = payloads
        self.toc = {name: () for name in payloads}

    def extract(self, name):
        return self.payloads[name]


class BuildWindowsTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows MSVC runtime check")
    def test_msvc_runtime_reads_real_system32_dlls(self):
        dlls = build_windows.msvc_runtime()
        self.assertEqual([dll.name for dll in dlls], list(build_windows.MSVC_RUNTIME_DLLS))
        for dll in dlls:
            version = build_windows.pe_file_version(path=dll)
            self.assertIsNotNone(version)
            self.assertGreaterEqual(version, build_windows.MIN_MSVC_RUNTIME)

    def test_msvc_runtime_rejects_old_or_missing_dlls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in build_windows.MSVC_RUNTIME_DLLS:
                (root / name).write_bytes(b"stub")

            def fake_version(*, path=None, data=None):
                if path.name == "MSVCP140.dll":
                    return (14, 29, 30139, 0)
                return (14, 50, 35719, 0)

            with patch.object(build_windows, "pe_file_version", side_effect=fake_version):
                with self.assertRaisesRegex(RuntimeError, r"MSVCP140\.dll 版本过低：14\.29\.30139\.0"):
                    build_windows.msvc_runtime(root)

        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaisesRegex(RuntimeError, r"MSVCP140\.dll 缺失"):
                build_windows.msvc_runtime(Path(empty))

    def test_verify_runtime_rejects_outdated_msvcp140_inside_executable(self):
        sp_binary = Path("sentencepiece.libs/vcomp140.dll")
        payloads = {
            "sentencepiece.libs/vcomp140.dll": b"sp",
            "MSVCP140.dll": b"old-msvcp",
            "VCRUNTIME140.dll": b"new-vc",
            "VCRUNTIME140_1.dll": b"new-vc1",
        }
        versions = {
            b"old-msvcp": (14, 29, 30139, 0),
            b"new-vc": (14, 50, 35719, 0),
            b"new-vc1": (14, 50, 35719, 0),
        }
        with patch("PyInstaller.archive.readers.CArchiveReader", return_value=FakeArchive(payloads)), \
                patch.object(build_windows, "pe_file_version", side_effect=lambda *, path=None, data=None: versions[data]):
            with self.assertRaisesRegex(RuntimeError, r"MSVCP140\.dll 版本过低：14\.29\.30139\.0"):
                build_windows.verify_runtime(Path("CET4Reader.exe"), [sp_binary])

        payloads["MSVCP140.dll"] = b"new-msvcp"
        versions[b"new-msvcp"] = (14, 50, 35719, 0)
        with patch("PyInstaller.archive.readers.CArchiveReader", return_value=FakeArchive(payloads)), \
                patch.object(build_windows, "pe_file_version", side_effect=lambda *, path=None, data=None: versions[data]):
            build_windows.verify_runtime(Path("CET4Reader.exe"), [sp_binary])


if __name__ == "__main__":
    unittest.main()
