"""Download and install releases of the packaged desktop application."""
import hashlib
import json
import ntpath
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__

REPOSITORY = 'vvvlasov-droid/MicroTest'
GITHUB = 'https://github.com'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
VERSIONS_DIR = '.microtest-versions'
ACTIVE_VERSION = 'active-version'
MAX_PACKAGE = 512 * 1024**2
GITHUB_HOSTS = {
    'github.com', 'api.github.com', 'release-assets.githubusercontent.com',
    'objects.githubusercontent.com',
}


class UpdateError(Exception):
    pass


class GithubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != 'https' or url.netloc not in GITHUB_HOSTS):
            raise UpdateError('GitHub перенаправил запрос на неожиданный адрес.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, *, timeout=15, method='GET'):
    return build_opener(GithubRedirect()).open(Request(url, method=method, headers={
        'User-Agent': f'MicroTest/{__version__}',
        'Accept': 'application/vnd.github+json' if url == LATEST else '*/*',
    }), timeout=timeout)


def online():
    try:
        with request(GITHUB, timeout=4, method='HEAD'):
            return True
    except HTTPError as response:
        response.close()
        return True
    except (OSError, UpdateError):
        return False


def version_parts(version):
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}(?:\.[0-9]{1,5})?', version):
        raise UpdateError('Не удалось прочитать номер версии GitHub.')
    parts = tuple(map(int, version.split('.')))
    return parts + (0,) * (3 - len(parts))


@dataclass(frozen=True)
class Download:
    version: str
    url: str
    size: int
    digest: str


@dataclass(frozen=True)
class Installation:
    path: Path
    windows: bool

    @property
    def executable(self):
        return self.path / 'MicroTest.exe' if self.windows else self.path


def installation():
    if os.name == 'nt' and os.environ.get('MICROTEST_PORTABLE_ROOT'):
        return Installation(Path(os.environ['MICROTEST_PORTABLE_ROOT']).resolve(), True)
    if sys.platform.startswith('linux') and platform.machine() in ('x86_64', 'amd64'):
        if image := os.environ.get('APPIMAGE'):
            path = Path(image).resolve()
            if path.is_file():
                return Installation(path, False)
    return None


def latest_release(target, current=__version__):
    with request(LATEST) as response:
        data = response.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise UpdateError('Ответ GitHub превышает ожидаемый размер.')
    release = json.loads(data)
    if not isinstance(release, dict) or release.get('draft') or release.get('prerelease'):
        raise UpdateError('GitHub вернул неподходящий релиз.')
    tag = release.get('tag_name')
    if not isinstance(tag, str):
        raise UpdateError('GitHub не указал тег релиза.')
    version = tag.removeprefix('v')
    if version_parts(version) <= version_parts(current):
        return None
    suffix = 'Windows-x64-Portable.zip' if target.windows else 'x86_64.AppImage'
    name = f'MicroTest-{version}-{suffix}'
    expected_url = f'{GITHUB}/{REPOSITORY}/releases/download/{tag}/{name}'
    for asset in release.get('assets', []):
        if asset.get('name') != name:
            continue
        digest = asset.get('digest') or ''
        size = asset.get('size')
        if (asset.get('state') != 'uploaded' or asset.get('browser_download_url') != expected_url
                or type(size) is not int or not 0 < size <= MAX_PACKAGE
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest)):
            raise UpdateError('GitHub не предоставил корректный размер или SHA-256 сборки обновления.')
        return Download(version, expected_url, size, digest.removeprefix('sha256:'))
    raise UpdateError('В новом релизе отсутствует сборка для вашей системы.')


def download_package(release, destination, progress):
    checksum = hashlib.sha256()
    received = 0
    last = -1
    with request(release.url) as response, destination.open('xb') as output:
        while chunk := response.read(256 * 1024):
            received += len(chunk)
            if received > release.size:
                raise UpdateError('Размер загруженного файла отличается от указанного на GitHub.')
            checksum.update(chunk)
            output.write(chunk)
            percent = received * 100 // release.size
            if percent != last:
                progress('Загружаем новую версию…', percent)
                last = percent
        output.flush()
        os.fsync(output.fileno())
    if received != release.size or checksum.hexdigest() != release.digest:
        raise UpdateError('Контрольная сумма SHA-256 или размер файла не совпадает.')


def unpack_portable(package, destination):
    seen = set()
    size = 0
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            parts = item.filename.removesuffix('/').split('/')
            if parts == ['MicroTest', 'data'] and item.is_dir():
                continue
            if (len(parts) < 2 or parts[0] != 'MicroTest' or parts[1].casefold() == 'data'
                    or any(part in ('', '.', '..') or '\\' in part or ntpath.isreserved(part)
                           for part in parts)
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise UpdateError('В архиве обновления найден недопустимый путь.')
            key = tuple(part.casefold() for part in parts)
            size += item.file_size
            if key in seen or size > 2 * 1024**3:
                raise UpdateError('Некорректная структура архива обновления.')
            seen.add(key)
            path = destination.joinpath(*parts[1:])
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, path.open('xb') as output:
                    shutil.copyfileobj(source, output)
    if not all((destination / name).is_file() for name in (
        'MicroTest.exe', 'runtime/pythonw.exe', 'app/portable_main.py',
    )):
        raise UpdateError('В архиве обновления отсутствуют файлы запуска Windows.')


def active_portable(root):
    marker = root / VERSIONS_DIR / ACTIVE_VERSION
    try:
        version = marker.read_text(encoding='ascii').strip()
        version_parts(version)
    except (OSError, UnicodeError, UpdateError):
        return None
    exe = marker.parent / version / 'MicroTest.exe'
    return exe if exe.is_file() else None


def launch_args(exe, windows, *args):
    # The AppImage extraction mode works on systems both with and without FUSE.
    return [str(exe), *([] if windows else ['--appimage-extract-and-run']), *args]


def launch_env(windows):
    env = os.environ.copy()
    if not windows:
        for name in ('APPIMAGE', 'APPDIR', 'ARGV0', 'OWD', 'PYTHONHOME', 'PYTHONPATH',
                     'QT_PLUGIN_PATH', 'FONTCONFIG_FILE'):
            env.pop(name, None)
    return env


def probe(exe, windows, version, scratch):
    env = launch_env(windows)
    env['MICROTEST_UPDATE_PROBE_DIR'] = str(scratch)
    env['QT_QPA_PLATFORM'] = 'offscreen'
    subprocess.run(launch_args(exe, windows, f'--update-probe={version}'),
                   env=env, cwd=exe.parent, check=True, timeout=120,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def restart(exe, windows):
    subprocess.Popen(launch_args(exe, windows, '--after-update'),
                     env=launch_env(windows), cwd=exe.parent,
                     start_new_session=not windows)


def install_release(target, release, progress):
    parent = target.path if target.windows else target.path.parent
    with tempfile.TemporaryDirectory(prefix='.microtest-update-', dir=parent, ignore_cleanup_errors=True) as directory:
        stage = Path(directory)
        package = stage / ('update.zip' if target.windows else 'MicroTest.AppImage')
        download_package(release, package, progress)
        progress('Проверяем запуск новой версии…', -1)
        if target.windows:
            portable = stage / 'portable'
            unpack_portable(package, portable)
            probe(portable / 'MicroTest.exe', True, release.version, stage / 'probe')
            install_portable(target.path, release.version, portable)
        else:
            with package.open('rb') as stream:
                if stream.read(4) != b'\x7fELF':
                    raise UpdateError('Загруженный файл не является исполняемой сборкой AppImage.')
            package.chmod(stat.S_IMODE(target.path.stat().st_mode) & 0o777)
            probe(package, False, release.version, stage / 'probe')
            install_appimage(target.path, package)


def install_appimage(exe, package):
    backup = package.with_name('previous.AppImage')
    try:
        os.link(exe, backup)
    except OSError:
        shutil.copy2(exe, backup)
    package.replace(exe)
    try:
        restart(exe, False)
    except OSError:
        backup.replace(exe)
        raise


def install_portable(root, version, portable):
    versions = root / VERSIONS_DIR
    versions.mkdir(exist_ok=True)
    destination = versions / version
    marker = versions / ACTIVE_VERSION
    previous = marker.read_bytes() if marker.exists() else None
    if destination.exists():
        raise UpdateError('Папка этой версии уже существует. Запустите программу через основной файл MicroTest.exe.')
    portable.replace(destination)
    pending = portable.with_name('active-version.tmp')
    try:
        pending.write_text(version + '\n', encoding='ascii')
        pending.replace(marker)
        try:
            restart(destination / 'MicroTest.exe', True)
        except OSError:
            if previous is None:
                marker.unlink()
            else:
                pending.write_bytes(previous)
                pending.replace(marker)
            raise
    except OSError:
        with suppress(OSError):
            shutil.rmtree(destination)
        raise
