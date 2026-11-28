import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from microtest import updater


class UpdaterTests(unittest.TestCase):
    def test_latest_uses_numeric_version_platform_and_github_digest(self):
        name = 'MicroTest-2.10-x86_64.AppImage'
        asset = {'name': name, 'state': 'uploaded', 'size': 100, 'digest': 'sha256:' + 'a' * 64,
                 'browser_download_url': f'{updater.GITHUB}/{updater.REPOSITORY}/releases/download/v2.10/{name}'}
        release = {'tag_name': 'v2.10', 'assets': [asset]}
        target = updater.Installation(Path('MicroTest.AppImage'), False)

        def latest(current, target=target):
            with patch.object(updater, 'request', return_value=io.BytesIO(json.dumps(release).encode())):
                return updater.latest_release(target, current=current)

        self.assertEqual(latest('2.9').version, '2.10')
        self.assertIsNone(latest('2.10.0'))
        self.assertIsNone(latest('3.0'))
        with self.assertRaisesRegex(updater.UpdateError, 'отсутствует сборка'):
            latest('2.9', updater.Installation(Path('MicroTest'), True))
        asset['digest'] = None
        with self.assertRaisesRegex(updater.UpdateError, 'SHA-256'):
            latest('2.9')

    def test_bad_download_leaves_installed_file_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / 'МикроТест.AppImage'
            exe.write_bytes(b'old')
            release = updater.Download('2.1', 'https://github.com/asset', 3, '0' * 64)
            with patch.object(updater, 'request', return_value=io.BytesIO(b'new')):
                with self.assertRaisesRegex(updater.UpdateError, 'Контрольная сумма'):
                    updater.install_release(updater.Installation(exe, False), release, lambda *_: None)
            self.assertEqual(exe.read_bytes(), b'old')
            self.assertEqual(list(exe.parent.iterdir()), [exe])

    def test_appimage_replacement_and_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / 'МикроТест.AppImage'
            exe.write_bytes(b'old')
            exe.chmod(0o755)
            candidate = b'\x7fELFexample'
            release = updater.Download('2.1', 'https://github.com/asset', len(candidate),
                                       hashlib.sha256(candidate).hexdigest())
            target = updater.Installation(exe, False)
            with patch.object(updater, 'request', side_effect=lambda *_: io.BytesIO(candidate)), \
                 patch.object(updater, 'probe') as probe, patch.object(updater, 'restart') as restart:
                probe.side_effect = subprocess.CalledProcessError(1, 'AppImage')
                with self.assertRaises(subprocess.CalledProcessError):
                    updater.install_release(target, release, lambda *_: None)
                self.assertEqual(exe.read_bytes(), b'old')
                restart.assert_not_called()

                probe.side_effect = None
                restart.side_effect = OSError('launch')
                with self.assertRaises(OSError):
                    updater.install_release(target, release, lambda *_: None)
                self.assertEqual(exe.read_bytes(), b'old')

                restart.side_effect = None
                updater.install_release(target, release, lambda *_: None)
                self.assertEqual(exe.read_bytes(), candidate)
                restart.assert_called_with(exe, False)
                if os.name == 'posix':
                    self.assertTrue(exe.stat().st_mode & 0o100)

    def test_portable_activation_preserves_data_and_previous_version_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            database = root / 'data' / 'microtest.sqlite'
            database.write_bytes(b'working data')
            base_exe = root / 'MicroTest.exe'
            base_exe.write_bytes(b'launcher')
            for version, fail in (('2.1', False), ('2.2', True)):
                with tempfile.TemporaryDirectory(dir=root) as stage:
                    candidate = Path(stage) / 'portable'
                    candidate.mkdir()
                    (candidate / 'MicroTest.exe').write_bytes(version.encode())
                    with patch.object(updater, 'restart', side_effect=OSError('launch') if fail else None):
                        if fail:
                            with self.assertRaises(OSError):
                                updater.install_portable(root, version, candidate)
                        else:
                            updater.install_portable(root, version, candidate)
                    self.assertEqual(updater.active_portable(root).read_bytes(), b'2.1')
                    self.assertEqual(database.read_bytes(), b'working data')
                    self.assertEqual(base_exe.read_bytes(), b'launcher')

    def test_portable_zip_rejects_paths_and_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / 'update.zip'
            for invalid in ('MicroTest/../escape', 'MicroTest/data/profile.dat',
                            'MicroTest/APP/name:stream', 'MicroTest/App/CON.txt'):
                with zipfile.ZipFile(package, 'w') as archive:
                    archive.writestr(invalid, 'data')
                with self.assertRaisesRegex(updater.UpdateError, 'недопустимый путь'):
                    updater.unpack_portable(package, root / 'portable')
            with zipfile.ZipFile(package, 'w') as archive:
                for name in ('data/', 'MicroTest.exe', 'runtime/pythonw.exe', 'app/portable_main.py'):
                    archive.writestr(f'MicroTest/{name}', '' if name.endswith('/') else name)
            updater.unpack_portable(package, root / 'portable')
            self.assertFalse((root / 'portable/data').exists())
            self.assertEqual((root / 'portable/MicroTest.exe').read_text(), 'MicroTest.exe')
