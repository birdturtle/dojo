import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from release_licenses import collect_cmake_notices, collect_linux_notices


class ReleaseNoticesTest(unittest.TestCase):
    def test_cmake_notices_survive_documentation_trimming(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / 'toolchain/_downloads'
            downloads.mkdir(parents=True)
            archive = downloads / 'cmake.tar.gz'
            with tarfile.open(archive, 'w:gz') as stream:
                for name in ('Copyright.txt', 'cmcurl/COPYING', 'cmzstd/LICENSE', 'manual.html'):
                    data = b'publisher notice'
                    info = tarfile.TarInfo('cmake/doc/cmake/' + name)
                    info.size = len(data)
                    stream.addfile(info, io.BytesIO(data))
            package = [('CMake', 'https://example.test/cmake.tar.gz', hashlib.sha256(archive.read_bytes()).hexdigest(), 'cmake', 'cmake')]
            with patch('release_licenses.LINUX_PACKAGES', package), patch('release_licenses.PACKAGES', package):
                collect_cmake_notices(root / 'toolchain', root / 'notices', root / 'cache')
            self.assertEqual((root / 'notices/Copyright.txt').read_bytes(), b'publisher notice')
            self.assertTrue((root / 'notices/cmcurl/COPYING').exists())
            self.assertTrue((root / 'notices/cmzstd/LICENSE').exists())
            self.assertFalse((root / 'notices/manual.html').exists())

    def test_cached_publisher_notice_is_hash_checked_and_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / 'cache'
            cache.mkdir()
            data = b'tcl/tk publisher notice'
            digest = hashlib.sha256(data).hexdigest()
            (cache / (digest + '-LICENSE.txt')).write_bytes(data)
            pin = [('python/LICENSE.txt', 'https://example.test/LICENSE.txt', digest)]
            with patch('release_licenses.LINUX_RELEASE_NOTICES', pin):
                collect_linux_notices(root / 'notices', cache)
            self.assertEqual((root / 'notices/python/LICENSE.txt').read_bytes(), data)

    def test_windows_zip_cmake_notices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / 'toolchain/_downloads'
            downloads.mkdir(parents=True)
            archive = downloads / 'cmake.zip'
            with zipfile.ZipFile(archive, 'w') as stream:
                stream.writestr('cmake/doc/cmake/Copyright.txt', 'cmake notice')
                stream.writestr('cmake/doc/cmake/cmcurl/COPYING', 'curl notice')
            package = [('CMake', 'https://example.test/cmake.zip', hashlib.sha256(archive.read_bytes()).hexdigest(), 'cmake', 'cmake')]
            with patch('release_licenses.PACKAGES', package), patch('release_licenses.LINUX_PACKAGES', package):
                collect_cmake_notices(root / 'toolchain', root / 'notices', root / 'cache')
            self.assertEqual((root / 'notices/cmcurl/COPYING').read_text(), 'curl notice')


if __name__ == '__main__':
    unittest.main()
