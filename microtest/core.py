import base64
import hashlib
import hmac
import logging
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
import unicodedata
import uuid
from contextlib import suppress
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.exceptions import InvalidTag


REPORT_RETENTION = 30 * 24 * 60 * 60

MAX_BANK_FILE_MB = 900
MAX_BANK_FILE_SIZE = MAX_BANK_FILE_MB * 1024**2


def uid(): return str(uuid.uuid4())
def b64(v): return base64.b64encode(v).decode('ascii')
def unb64(v): return base64.b64decode(v, validate=True)
ARGON2_SALT_PREFIX = 'argon2id-v1:'
STORE_PROFILE = 'profile.dat'


def derive(password, salt, *, legacy=False):
    if len(salt) != 16:
        raise ValueError('Invalid password salt')
    if legacy:
        kdf = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1)
    else:
        kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=1, memory_cost=64 * 1024)
    return kdf.derive(password.encode('utf-8'))


def account_key(password, stored_salt):
    legacy = not stored_salt.startswith(ARGON2_SALT_PREFIX)
    salt = unb64(stored_salt.removeprefix(ARGON2_SALT_PREFIX))
    return derive(password, salt, legacy=legacy), legacy


def new_account_key(password):
    salt = secrets.token_bytes(16)
    return ARGON2_SALT_PREFIX + b64(salt), derive(password, salt)
def seal(key, value, context):
    nonce = secrets.token_bytes(12)
    return b64(nonce + AESGCM(key).encrypt(nonce, json.dumps(value, ensure_ascii=False).encode(), context.encode()))
def open_seal(key, value, context):
    raw = unb64(value)
    return json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], context.encode()))
def normalized(s): return ' '.join(unicodedata.normalize('NFKC', s).casefold().split())


class UserError(Exception): pass


def validate_question(q):
    if q.get('kind') not in ('choice', 'word', 'images', 'labeled', 'multiple'): raise UserError('Неизвестный тип вопроса.')
    if not str(q.get('text', '')).strip(): raise UserError('Введите текст вопроса.')
    if q['kind'] == 'labeled':
        try:
            image=unb64(q.get('image',''))
            if not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image)>32*1024*1024:raise ValueError()
        except Exception:raise UserError('Загрузите изображение с нанесёнными метками.') from None
    if q['kind'] == 'word':
        if not q.get('answers') or not all(isinstance(x, str) and x.strip() for x in q['answers']):
            raise UserError('Укажите хотя бы один правильный ответ.')
    else:
        opts = q.get('options', [])
        if not 2 <= len(opts) <= 12: raise UserError('Нужно от 2 до 12 вариантов.')
        if q['kind'] == 'images' and len(opts) != 4: raise UserError('Нужно ровно четыре рисунка.')
        ids = [x.get('id') for x in opts]
        if q['kind'] == 'multiple':
            correct = q.get('correct')
            if (not isinstance(correct, list) or len(set(correct)) != len(correct)
                    or len(correct) < 2 or not set(correct) <= set(ids) or len(set(ids)) != len(ids)):
                raise UserError('Отметьте не менее двух правильных вариантов.')
        elif len(set(ids)) != len(ids) or q.get('correct') not in ids:
            raise UserError('Выберите единственный правильный вариант.')
        if any(not x.get('image' if q['kind'] == 'images' else 'text') for x in opts):
            raise UserError('Заполните все варианты ответа.')
        if q['kind']=='labeled' and len({normalized(x['text']) for x in opts})!=len(opts):
            raise UserError('Метки должны различаться.')


def correct_options(question):
    return question['correct'] if question['kind'] == 'multiple' else [question['correct']]


def review_answer(question, answer, number):
    kind = question['kind']
    entry = {'number': number, 'text': question['text'], 'topic': question['topic'],
             'unanswered': not answer}
    if kind == 'word':
        if normalized(answer or '') in map(normalized, question['answers']):
            return None
        entry.update(given=[{'text': answer}] if answer else [],
                     expected=[{'text': value} for value in question['answers']])
    else:
        selected = (answer or []) if kind == 'multiple' else ([answer] if answer else [])
        expected = correct_options(question)
        if set(selected) == set(expected):
            return None
        options = [(option['id'], {key: option[key] for key in ('text', 'image') if key in option})
                   for option in question['options']]
        for index, (_, option) in enumerate(options, 1):
            if 'image' in option:
                option.setdefault('text', f'Рисунок {index}')
        entry.update(given=[option for oid, option in options if oid in selected],
                     expected=[option for oid, option in options if oid in expected])
        if kind == 'labeled':
            entry['image'] = question['image']
    return entry


def recommended_grade(percent):
    percent = round(percent, 2)
    if percent <= 50:
        return 'неудовлетворительно (2)'
    if percent <= 66:
        return 'удовлетворительно (3)'
    if percent <= 85:
        return 'хорошо (4)'
    return 'отлично (5)'


def map_question_images(questions, transform):
    """Copy the question containers and transform image fields only."""
    mapped = []
    for question in questions:
        item = transform(question.copy())
        if 'options' in item:
            item['options'] = [transform(option.copy()) for option in item['options']]
        mapped.append(item)
    return mapped


def report_expiry(report):
    if 'expires_at' in report:
        return float(report['expires_at'])
    return datetime.fromisoformat(report['date']).timestamp() + report['seconds'] + REPORT_RETENTION


def parse_gift(text):
    """Import GIFT choice questions, mapping positive weights to correct options."""
    text = text.lstrip('\ufeff')
    text = re.sub(r'(?m)^\s*//.*$', '', text)
    category = 'Импорт GIFT'
    result = []
    # Scan blocks without treating escaped braces as delimiters.
    pos = 0
    while pos < len(text):
        while pos < len(text) and text[pos].isspace(): pos += 1
        if pos >= len(text): break
        if text.startswith('$CATEGORY:', pos):
            end = text.find('\n', pos)
            if end < 0: end = len(text)
            category = text[pos + 10:end].strip() or 'Импорт GIFT'
            pos = end
            continue
        start = pos
        def find_delim(char, offset):
            escaped = False
            for i in range(offset, len(text)):
                if escaped: escaped = False; continue
                if text[i] == '\\': escaped = True; continue
                if text[i] == char: return i
            return -1
        left = find_delim('{', pos)
        right = find_delim('}', left + 1) if left >= 0 else -1
        if left < 0 or right < 0: raise UserError('GIFT: не найдены парные фигурные скобки.')
        head, body = text[start:left].strip(), text[left+1:right]
        pos = right + 1
        title = ''
        if head.startswith('::'):
            end = head.find('::', 2)
            if end < 0: raise UserError('GIFT: не закрыто название вопроса ::...::.')
            title, head = head[2:end], head[end+2:].strip()
        head = re.sub(r'^\[(?:plain|html|markdown|moodle)\]', '', head).strip()
        if '<' in head and '>' in head: raise UserError('GIFT: HTML не поддерживается; используйте обычный текст.')
        tokens = re.split(r'(?<!\\)([=~])', body)
        if tokens[0].strip() or len(tokens) < 5:
            raise UserError('GIFT: поддерживаются вопросы с выбором из нескольких вариантов.')
        opts, correct = [], []
        for i in range(1, len(tokens), 2):
            mark, answer = tokens[i], tokens[i+1]
            answer = re.split(r'(?<!\\)#', answer, maxsplit=1)[0].strip()
            if '->' in answer:
                raise UserError('GIFT: вопросы на сопоставление не поддерживаются.')
            is_correct = mark == '='
            if answer.startswith('%'):
                weight = re.match(r'%([+-]?[0-9]+(?:\.[0-9]+)?)%', answer)
                if weight is None:
                    raise UserError('GIFT: укажите вес ответа в формате %50% или %-50%.')
                percent = Decimal(weight[1])
                if not -100 <= percent <= 100:
                    raise UserError('GIFT: вес варианта ответа должен быть от −100 до 100%.')
                is_correct = percent > 0
                answer = answer[weight.end():].strip()
            answer = re.sub(r'\\([~=#{}:\\])', r'\1', answer)
            oid = uid(); opts.append({'id': oid, 'text': answer})
            if is_correct: correct.append(oid)
        if '~' not in tokens[1::2]:
            raise UserError('GIFT: вопросы с кратким ответом не поддерживаются.')
        if not correct:
            raise UserError('GIFT: укажите хотя бы один верный вариант знаком = или положительным весом.')
        multiple = len(correct) > 1
        q = {'id': uid(), 'kind': 'multiple' if multiple else 'choice',
             'text': re.sub(r'\\([~=#{}:\\])', r'\1', head), 'title': title,
             'options': opts, 'correct': correct if multiple else correct[0], 'topic': category}
        validate_question(q); result.append(q)
    if not result: raise UserError('В файле нет вопросов GIFT.')
    return result


class Store:
    def __init__(self, directory):
        self.path = Path(directory); self.path.mkdir(parents=True, exist_ok=True)
        try: self.path.chmod(0o700)
        except OSError: pass
        database = self.path / 'microtest.sqlite'
        secret = self.path / STORE_PROFILE
        legacy = self.path / 'device.key'
        if not secret.exists():
            if legacy.exists():
                if legacy.stat().st_size != 32:
                    raise UserError('Служебный файл прежней версии повреждён. Восстановите папку данных из резервной копии.')
                legacy.replace(secret)
            elif database.exists() and database.stat().st_size:
                raise UserError('Не найден служебный файл хранилища. Восстановите папку данных из резервной копии.')
            else:
                fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as file:
                    file.write(secrets.token_bytes(32))
        if secret.stat().st_size != 32:
            raise UserError('Служебный файл хранилища повреждён. Восстановите папку данных из резервной копии.')
        if os.name == 'posix':
            secret.chmod(0o600)
        self.device = secret.read_bytes()
        self.db = sqlite3.connect(database)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, salt TEXT, wrapped TEXT, runtime TEXT, unlock_salt TEXT, unlock_hash TEXT);
        CREATE TABLE IF NOT EXISTS banks(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id), public TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, student TEXT NOT NULL REFERENCES users(id), bank TEXT NOT NULL REFERENCES banks(id), state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reports(bank TEXT NOT NULL REFERENCES banks(id), id TEXT NOT NULL, expires REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(bank,id));
        CREATE INDEX IF NOT EXISTS reports_expiry ON reports(expires);
        CREATE TABLE IF NOT EXISTS bank_images(
            bank TEXT NOT NULL REFERENCES banks(id) ON DELETE CASCADE,
            digest TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(bank,digest)
        );
        CREATE TABLE IF NOT EXISTS maintenance(name TEXT PRIMARY KEY);
        ''')
        self.db.commit()
    def purge_reports(self):
        with self.db:
            self.db.execute('DELETE FROM reports WHERE expires <= ?', (time.time(),))

    def maintain_reports(self, progress=None):
        self.purge_reports()
        if self.db.execute("SELECT 1 FROM maintenance WHERE name='reports-v1'").fetchone():
            return
        bank_ids = self.db.execute('SELECT id,owner FROM banks').fetchall()
        for bank_id, owner in bank_ids:
            if progress:
                progress('Проверяем сроки хранения прежних отчётов…', -1)
            key = self._runtime_key(owner)
            row = self.db.execute('SELECT payload FROM banks WHERE id=?', (bank_id,)).fetchone()
            bank = open_seal(key, row[0], bank_id)
            legacy = bank.pop('reports', [])
            if legacy:
                with self.db:
                    self._write_reports(bank_id, legacy, key)
                    self.db.execute('UPDATE banks SET payload=? WHERE id=?',
                                    (seal(key, bank, bank_id), bank_id))
        for (session_id,) in self.db.execute('SELECT id FROM sessions').fetchall():
            row = self.db.execute('SELECT id,state FROM sessions WHERE id=?', (session_id,)).fetchone()
            session = self._read_session(row)
            if session['status'] == 'finished' and 'questions' in session:
                with self.db:
                    self.db.execute('UPDATE sessions SET state=? WHERE id=?',
                                    (seal(self.device, self._finished_session(session, session['result']), session_id), session_id))
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO maintenance VALUES('reports-v1')")

    @staticmethod
    def _finished_session(session, report):
        return {**{key: session[key] for key in ('id', 'student', 'bank')},
                'status': 'finished',
                'result': {key: report[key] for key in ('seconds', 'percent', 'correct', 'total')}}

    def _active_reports(self, reports):
        now = time.time()
        return [report for report in reports if report_expiry(report) > now]

    def _write_reports(self, bank_id, reports, key):
        self.db.executemany(
            'INSERT OR REPLACE INTO reports(bank,id,expires,payload) VALUES(?,?,?,?)',
            ((bank_id, report['id'], report_expiry(report), seal(key, report, 'report:'+bank_id))
             for report in self._active_reports(reports)),
        )

    def replace_reports(self, bank, reports, user, key):
        if user['role'] != 'teacher' or bank['owner'] != user['id']:
            raise UserError('Нет доступа.')
        with self.db:
            self.db.execute('DELETE FROM reports WHERE bank=?', (bank['id'],))
            self._write_reports(bank['id'], reports, key)

    @staticmethod
    def _pack_images(questions, image_key):
        images = {}
        digests = {}

        def pack(item):
            item.pop('image_ref', None)
            if 'image' in item:
                data = item.pop('image')
                digest = digests.get(data)
                if digest is None:
                    digest = hmac.digest(image_key, data.encode('ascii'), 'sha256').hex()
                    digests[data] = digest
                    images[digest] = data
                item['image_ref'] = digest
            return item

        return map_question_images(questions, pack), images

    @staticmethod
    def _unpack_images(questions, read_image):
        images = {}

        def unpack(item):
            if 'image_ref' in item:
                digest = item.pop('image_ref')
                if digest not in images:
                    images[digest] = read_image(digest)
                item['image'] = images[digest]
            return item

        return map_question_images(questions, unpack)

    def _load_images(self, bank_id, questions, key):
        def read_image(digest):
            row = self.db.execute('SELECT payload FROM bank_images WHERE bank=? AND digest=?',
                                  (bank_id, digest)).fetchone()
            if not row:
                raise UserError('В банке отсутствует рисунок.')
            return open_seal(key, row[0], f'image:{bank_id}:{digest}')
        return self._unpack_images(questions, read_image)

    def _write_images(self, bank_id, images, key):
        existing = {digest for (digest,) in self.db.execute(
            'SELECT digest FROM bank_images WHERE bank=?', (bank_id,))}
        self.db.executemany('INSERT INTO bank_images VALUES(?,?,?)', (
            (bank_id, digest, seal(key, data, f'image:{bank_id}:{digest}'))
            for digest, data in images.items() if digest not in existing
        ))
        self.db.executemany('DELETE FROM bank_images WHERE bank=? AND digest=?',
                            ((bank_id, digest) for digest in existing - images.keys()))

    def optimize_bank_images(self, progress=None):
        if self.db.execute("SELECT 1 FROM maintenance WHERE name='bank-images-v1'").fetchone():
            return
        for bank_id, owner in self.db.execute('SELECT id,owner FROM banks').fetchall():
            if progress:
                progress('Оптимизируем хранение рисунков…', -1)
            key = self._runtime_key(owner)
            row = self.db.execute('SELECT payload FROM banks WHERE id=?', (bank_id,)).fetchone()
            bank = open_seal(key, row[0], bank_id)
            if bank.get('image_storage') == 1:
                continue
            questions, images = self._pack_images(bank['questions'], key)
            with self.db:
                self._write_images(bank_id, images, key)
                bank.update(questions=questions, image_storage=1)
                self.db.execute('UPDATE banks SET payload=? WHERE id=?',
                                (seal(key, bank, bank_id), bank_id))
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO maintenance VALUES('bank-images-v1')")
        if self.db.execute('PRAGMA freelist_count').fetchone()[0] > 0:
            if progress:
                progress('Освобождаем место в файле базы…', -1)
            try:
                self.db.execute('VACUUM')
            except sqlite3.OperationalError:
                # SQLite can reuse freed pages even when the file cannot be compacted.
                logging.warning('Не удалось уменьшить размер файла базы', exc_info=True)

    def delete_reports(self, bank_id, report_ids, user):
        owner = self.db.execute('SELECT owner FROM banks WHERE id=?', (bank_id,)).fetchone()
        if user['role'] != 'teacher' or owner != (user['id'],):
            raise UserError('Удалить отчёты может только владелец предмета.')
        self.maintain_reports()
        with self.db:
            self.db.executemany('DELETE FROM reports WHERE bank=? AND id=?',
                                ((bank_id, report_id) for report_id in report_ids))

    def users(self): return [dict(zip(('id','name','role'), r)) for r in self.db.execute('SELECT id,name,role FROM users ORDER BY name')]
    def create_user(self, name, role, password='', unlock=''):
        name = ' '.join(name.split())
        if not name: raise UserError('Введите Ф.И.О.')
        if any(normalized(u['name']) == normalized(name) for u in self.users()): raise UserError('Пользователь с таким Ф.И.О. уже существует.')
        if role not in ('teacher','student'): raise UserError('Неизвестная роль.')
        id = uid()
        if role == 'teacher' and (len(password) < 8 or len(unlock) < 8): raise UserError('Каждый пароль должен содержать не менее 8 символов.')
        if role == 'teacher' and password == unlock: raise UserError('Используйте два разных пароля.')
        salt = wrapped = runtime = unlock_salt = unlock_hash = None
        if role == 'teacher':
            bank_key = b64(secrets.token_bytes(32))
            salt, password_key = new_account_key(password)
            unlock_salt, unlock_key = new_account_key(unlock)
            wrapped = seal(password_key, bank_key, id)
            runtime = seal(self.device, bank_key, id)
            unlock_hash = b64(unlock_key)
        with self.db:
            self.db.execute('INSERT INTO users VALUES(?,?,?,?,?,?,?,?)',
                            (id, name, role, salt, wrapped, runtime, unlock_salt, unlock_hash))
        return {'id':id,'name':name,'role':role}
    def login(self, user, password):
        row = self.db.execute('SELECT salt,wrapped,role FROM users WHERE id=?',(user['id'],)).fetchone()
        if not row or row[2] != 'teacher': raise UserError('Требуется преподаватель.')
        bank_key, legacy = self._unwrap_bank_key(user['id'], password, row[0], row[1])
        if legacy:
            salt, password_key = new_account_key(password)
            wrapped = seal(password_key, b64(bank_key), user['id'])
            with self.db:
                self.db.execute('UPDATE users SET salt=?,wrapped=? WHERE id=? AND salt=? AND wrapped=?',
                                (salt, wrapped, user['id'], row[0], row[1]))
        return bank_key

    @staticmethod
    def _unwrap_bank_key(owner, password, salt, wrapped):
        try:
            password_key, legacy = account_key(password, salt)
            return unb64(open_seal(password_key, wrapped, owner)), legacy
        except (InvalidTag, ValueError, TypeError):
            raise UserError('Неверный пароль.') from None

    @staticmethod
    def _verify_unlock_password(password, salt, stored_hash):
        unlock_key, legacy = account_key(password, salt)
        return hmac.compare_digest(unlock_key, unb64(stored_hash)), legacy

    def unlock(self, owner, password):
        row = self.db.execute("SELECT unlock_salt,unlock_hash FROM users WHERE id=? AND role='teacher'",
                              (owner,)).fetchone()
        if not row:
            return False
        valid, legacy = self._verify_unlock_password(password, *row)
        if not valid:
            return False
        if legacy:
            salt, unlock_key = new_account_key(password)
            with self.db:
                self.db.execute('UPDATE users SET unlock_salt=?,unlock_hash=? WHERE id=? AND unlock_salt=? AND unlock_hash=?',
                                (salt, b64(unlock_key), owner, *row))
        return True

    def change_teacher_password(self, user, kind, current, new):
        if user['role'] != 'teacher':
            raise UserError('Требуется преподаватель.')
        if kind not in ('bank', 'unlock'):
            raise UserError('Выберите пароль для смены.')
        if len(new) < 8:
            raise UserError('Новый пароль должен содержать не менее 8 символов.')
        owner = user['id']
        row = self.db.execute(
            "SELECT salt,wrapped,unlock_salt,unlock_hash FROM users WHERE id=? AND role='teacher'",
            (owner,)
        ).fetchone()
        if row is None:
            raise UserError('Требуется преподаватель.')
        salt, wrapped, unlock_salt, unlock_hash = row
        if kind == 'bank':
            bank_key, _ = self._unwrap_bank_key(owner, current, salt, wrapped)
            matches_other, _ = self._verify_unlock_password(new, unlock_salt, unlock_hash)
        else:
            valid, _ = self._verify_unlock_password(current, unlock_salt, unlock_hash)
            if not valid:
                raise UserError('Неверный текущий пароль разблокировки.')
            try:
                self._unwrap_bank_key(owner, new, salt, wrapped)
            except UserError:
                matches_other = False
            else:
                matches_other = True
        if new == current:
            raise UserError('Новый пароль должен отличаться от текущего.')
        if matches_other:
            raise UserError('Пароли для банков и разблокировки должны различаться.')

        new_salt, password_key = new_account_key(new)
        if kind == 'bank':
            salt = new_salt
            wrapped = seal(password_key, b64(bank_key), owner)
        else:
            unlock_salt, unlock_hash = new_salt, b64(password_key)
        with self.db:
            updated = self.db.execute(
                """UPDATE users SET salt=?,wrapped=?,unlock_salt=?,unlock_hash=?
                   WHERE id=? AND role='teacher' AND salt=? AND wrapped=? AND unlock_salt=? AND unlock_hash=?""",
                (salt, wrapped, unlock_salt, unlock_hash, owner, *row)
            )
            if updated.rowcount != 1:
                raise UserError('Пароли уже изменились. Повторите действие с текущим паролем.')

    def _runtime_key(self, owner):
        row = self.db.execute('SELECT runtime FROM users WHERE id=?',(owner,)).fetchone()
        return unb64(open_seal(self.device,row[0],owner))
    def banks(self, owner=None):
        rows = self.db.execute('SELECT id,owner,public FROM banks' + (' WHERE owner=?' if owner else ''), (owner,) if owner else ())
        return [{'id':id,'owner':own,**json.loads(pub)} for id,own,pub in rows]
    def load_bank(self, id, user, key):
        row = self.db.execute('SELECT owner,payload FROM banks WHERE id=?',(id,)).fetchone()
        if not row or row[0] != user['id'] or user['role'] != 'teacher': raise UserError('Нет доступа к чужому банку вопросов.')
        try:
            bank = open_seal(key, row[1], id)
            bank['questions'] = self._load_images(id, bank['questions'], key)
            self.purge_reports()
            reports = {
                report['id']: report for report in self._active_reports(bank.get('reports', []))
            }
            for (payload,) in self.db.execute('SELECT payload FROM reports WHERE bank=? ORDER BY rowid', (id,)):
                report = open_seal(key, payload, 'report:'+id)
                reports[report['id']] = report
            bank['reports'] = list(reports.values())
            return bank
        except Exception: raise UserError('Банк не удалось расшифровать.') from None
    def save_bank(self, bank, user, key):
        if user['role'] != 'teacher' or bank['owner'] != user['id']: raise UserError('Нет доступа.')
        exists = self.db.execute('SELECT owner FROM banks WHERE id=?',(bank['id'],)).fetchone()
        if exists and exists[0] != user['id']: raise UserError('Нет доступа.')
        for q in bank['questions']: validate_question(q)
        if not bank['name'].strip(): raise UserError('Введите название предмета.')
        if not 1 <= bank['minutes'] <= 600 or not 1 <= bank['count'] <= 500 or not 1 <= bank['attempts'] <= 100:
            raise UserError('Недопустимые настройки теста.')
        if len(set(bank['topics'])) != len(bank['topics']): raise UserError('Названия тем должны различаться.')
        if any(q['topic'] not in bank['topics'] for q in bank['questions']): raise UserError('У вопроса указана несуществующая тема.')
        public = {k:bank[k] for k in ('name','topics','minutes','count','attempts')}
        legacy = []
        if exists and not self.db.execute("SELECT 1 FROM maintenance WHERE name='reports-v1'").fetchone():
            stored = self.db.execute('SELECT payload FROM banks WHERE id=?', (bank['id'],)).fetchone()
            legacy = open_seal(key, stored[0], bank['id']).get('reports', [])
        questions, images = self._pack_images(bank['questions'], key)
        payload = {name: value for name, value in bank.items() if name != 'reports'}
        payload.update(questions=questions, image_storage=1)
        with self.db:
            self.db.execute('INSERT INTO banks VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET public=excluded.public,payload=excluded.payload',
                (bank['id'],user['id'],json.dumps(public,ensure_ascii=False),seal(key,payload,bank['id'])))
            self._write_images(bank['id'], images, key)
            self._write_reports(bank['id'], legacy, key)
    def new_bank(self, name, user, key):
        bank = {'id':uid(),'owner':user['id'],'name':name,'topics':[], 'questions':[], 'reports':[], 'minutes':20,'count':10,'attempts':1}
        self.save_bank(bank,user,key); return bank

    def delete_bank(self, bank_id, user, password):
        owner = self.db.execute(
            "SELECT banks.owner FROM banks JOIN users ON users.id=banks.owner "
            "WHERE banks.id=? AND users.role='teacher'", (bank_id,)
        ).fetchone()
        if owner is None or owner[0] != user['id']:
            raise UserError('Удалить предмет может только его владелец.')
        self.login(user, password)
        with self.db:
            self.db.execute('DELETE FROM reports WHERE bank=?', (bank_id,))
            self.db.execute('DELETE FROM sessions WHERE bank=?', (bank_id,))
            self.db.execute('DELETE FROM banks WHERE id=? AND owner=?', (bank_id, user['id']))

    def export_bank(self, bank, path, password, progress=None):
        if len(password) < 8:
            raise UserError('Пароль экспорта должен содержать не менее 8 символов.')
        if progress:
            progress('Шифруем вопросы и изображения…', -1)
        payload = {key: bank[key] for key in ('name', 'topics', 'questions', 'minutes', 'count', 'attempts')}
        payload['student_report'] = bank.get('student_report', False)
        salt = secrets.token_bytes(16)
        export_key = derive(password, salt)
        questions, images = self._pack_images(payload['questions'], export_key)
        version = 3
        if images:
            payload.update(questions=questions, images=images)
        encrypted = seal(export_key, payload, f'microtest-export-v{version}')
        header = json.dumps({'format': 'microtest-bank', 'version': version, 'salt': b64(salt)})
        prefix = (header[:-1] + ', "data": "').encode('ascii')
        suffix = b'"}'
        if len(prefix) + len(encrypted) + len(suffix) > MAX_BANK_FILE_SIZE:
            raise UserError(f'Банк превышает предел {MAX_BANK_FILE_MB} МБ. Разделите вопросы на несколько банков.')

        path = Path(path)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.microtest-', suffix='.tmp', delete=False) as output:
                temporary = Path(output.name)
                output.write(prefix)
                chunk_size = 1024**2
                last_percent = -1
                for offset in range(0, len(encrypted), chunk_size):
                    chunk = encrypted[offset:offset + chunk_size]
                    output.write(chunk.encode('ascii'))
                    percent = 100 * (offset + len(chunk)) // len(encrypted)
                    if progress and percent != last_percent:
                        progress('Записываем файл банка…', percent)
                        last_percent = percent
                output.write(suffix)
                if progress:
                    progress('Завершаем сохранение…', -1)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
            temporary = None
        except OSError as error:
            raise UserError(f'Не удалось сохранить банк в «{path}». {error.strerror or error}') from error
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)

    def import_bank(self, path, password, user, key, progress=None):
        path = Path(path)
        if progress:
            progress('Читаем файл банка…', -1)
        with path.open('rb') as source:
            size = os.fstat(source.fileno()).st_size
            if size > MAX_BANK_FILE_SIZE:
                raise UserError(f'Файл слишком большой (максимум {MAX_BANK_FILE_MB} МБ).')
            raw = source.read(size + 1)
        if len(raw) != size:
            raise UserError('Файл банка изменился во время чтения. Повторите импорт.')
        if not raw:
            raise UserError('Файл банка пуст. Повторите экспорт из исходной программы.')
        try:
            package = json.loads(raw)
            del raw
            version = package['version']
            if package['format'] != 'microtest-bank' or version not in (1, 2, 3):
                raise ValueError()
            if progress:
                progress('Расшифровываем банк…', -1)
            salt = unb64(package['salt'])
            export_key = derive(password, salt, legacy=version < 3)
            payload = open_seal(export_key, package['data'], f'microtest-export-v{version}')
            del package
            if not isinstance(payload, dict):
                raise ValueError()
            if version == 2 or (version == 3 and 'images' in payload):
                images = payload.pop('images')
                payload['questions'] = self._unpack_images(payload['questions'], images.__getitem__)
        except (ValueError, KeyError, TypeError, InvalidTag):
            raise UserError('Неверный пароль или повреждённый файл банка.') from None

        bank = {**payload, 'id': uid(), 'owner': user['id'], 'reports': []}
        if progress:
            progress('Проверяем и сохраняем банк…', -1)
        self.save_bank(bank, user, key)
        return bank
    def export_report_file(self, bank, path, user, key):
        if bank['owner'] != user['id'] or user['role'] != 'teacher': raise UserError('Нет доступа.')
        package={'format':'microtest-report','version':1,'owner':user['id'],'bank':bank['id'],
                 'data':seal(key,self._active_reports(bank['reports']),'report:'+bank['id'])}
        Path(path).write_text(json.dumps(package,ensure_ascii=False),encoding='utf-8')
    def read_report_file(self, path, bank, user, key):
        try:
            if Path(path).stat().st_size>100*1024*1024: raise ValueError()
            package=json.loads(Path(path).read_text(encoding='utf-8'))
            if package['format']!='microtest-report' or package['version']!=1: raise ValueError()
            if user['role']!='teacher' or package['owner']!=user['id'] or package['bank']!=bank['id']: raise UserError('Файл принадлежит другому владельцу или предмету.')
            reports=open_seal(key,package['data'],'report:'+bank['id'])
            if not isinstance(reports,list):raise ValueError()
            return self._active_reports(reports)
        except UserError:raise
        except Exception:raise UserError('Не удалось прочитать защищённый отчёт.') from None
    def _read_session(self, row): return open_seal(self.device,row[1],row[0])
    def sessions(self, student=None):
        rows = self.db.execute('SELECT id,state FROM sessions' + (' WHERE student=?' if student else ''),(student,) if student else ())
        return [self._read_session(r) for r in rows]
    def save_session(self, s):
        with self.db:
            self.db.execute('INSERT INTO sessions VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state',
                (s['id'],s['student'],s['bank'],seal(self.device,s,s['id'])))
    def start_exam(self, student, bankid, topics):
        if student['role'] != 'student': raise UserError('Тест доступен студенту.')
        if any(s['status']!='finished' for s in self.sessions(student['id'])): raise UserError('Сначала завершите начатый тест.')
        row=self.db.execute('SELECT owner,payload FROM banks WHERE id=?',(bankid,)).fetchone()
        if not row: raise UserError('Предмет не найден.')
        key = self._runtime_key(row[0])
        bank=open_seal(key,row[1],bankid)
        attempts=sum(s['bank']==bankid for s in self.sessions(student['id']))
        if attempts>=bank['attempts']: raise UserError('Лимит попыток исчерпан. Обратитесь к преподавателю.')
        if not topics or not set(topics)<=set(bank['topics']): raise UserError('Выберите одну или несколько тем.')
        pool=[q for q in bank['questions'] if q['topic'] in topics]
        if len(pool)<bank['count']: raise UserError(f'В выбранных темах {len(pool)} вопросов, требуется {bank["count"]}.')
        questions=self._load_images(bankid, secrets.SystemRandom().sample(pool,bank['count']), key)
        for q in questions:
            if 'options' in q: secrets.SystemRandom().shuffle(q['options'])
        now=time.time()
        s={'id':uid(),'student':student['id'],'student_name':student['name'],'bank':bankid,'owner':row[0], 'subject':bank['name'],
           'student_report':bank.get('student_report', False), 'topics':topics,'started':now,'deadline':now+bank['minutes']*60,'questions':questions,'answers':{},'status':'active','index':0,'events':[]}
        self.save_session(s); return s
    def finish_exam(self, s):
        # Reload persistent state: finishing twice must never append another report.
        row=self.db.execute('SELECT id,state FROM sessions WHERE id=?',(s['id'],)).fetchone()
        saved=self._read_session(row)
        if saved['status']=='finished': return saved['result']
        mistakes = []
        for number, question in enumerate(s['questions'], 1):
            mistake = review_answer(question, s['answers'].get(question['id']), number)
            if mistake is not None:
                mistakes.append(mistake)
        score = len(s['questions']) - len(mistakes)
        end=min(time.time(),s['deadline'])
        report={'id':s['id'],'student':s['student_name'],'date':datetime.fromtimestamp(s['started']).astimezone().isoformat(timespec='seconds'),
                'seconds':max(0,int(end-s['started'])),'percent':round(100*score/len(s['questions']),2),'correct':score,'total':len(s['questions']),
                'topics':s['topics'],'events':s['events'],'note':'', 'mistakes':mistakes,
                'expires_at':end + REPORT_RETENTION}
        key = self._runtime_key(s['owner'])
        with self.db:
            self._write_reports(s['bank'], [report], key)
            finished = self._finished_session(s, report)
            self.db.execute('UPDATE sessions SET state=? WHERE id=?',
                            (seal(self.device, finished, s['id']), s['id']))
        s['status'] = 'finished'
        return report
