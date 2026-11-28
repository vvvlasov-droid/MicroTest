import json, tempfile, time, unittest
from pathlib import Path
from microtest.core import Store, UserError, uid, parse_gift

class CoreTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.s=Store(self.tmp.name)
  self.t=self.s.create_user('Иванов Иван','teacher','BankPass1','UnlockPass1'); self.key=self.s.login(self.t,'BankPass1'); self.student=self.s.create_user('Петров Пётр','student')
  self.b=self.s.new_bank('Биология',self.t,self.key); self.b.update(topics=['Клетка'],count=3,attempts=2)
  self.q1={'id':uid(),'kind':'choice','topic':'Клетка','text':'СЕКРЕТНЫЙ_ВОПРОС','options':[{'id':'a','text':'Да'},{'id':'b','text':'Нет'}],'correct':'a'}
  self.q2={'id':uid(),'kind':'word','topic':'Клетка','text':'Станция клетки — ____','answers':['Митохондрия']}
  self.q3={'id':uid(),'kind':'images','topic':'Клетка','text':'Рисунок','options':[{'id':str(i),'image':'cGlj'} for i in range(4)],'correct':'2'}
  self.b['questions']=[self.q1,self.q2,self.q3]; self.s.save_bank(self.b,self.t,self.key)
 def tearDown(self):self.s.db.close(); self.tmp.cleanup()
 def test_auth_isolation_encryption(self):
  other=self.s.create_user('Другой','teacher','OtherPass1','OtherUnlock1'); key=self.s.login(other,'OtherPass1')
  with self.assertRaises(UserError):self.s.load_bank(self.b['id'],other,key)
  with self.assertRaises(UserError):self.s.save_bank(self.b,other,key)
  with self.assertRaises(UserError):self.s.login(self.t,'bad')
  self.assertTrue(self.s.unlock(self.t['id'],'UnlockPass1')); self.assertFalse(self.s.unlock(self.t['id'],'BankPass1'))
  self.assertNotIn(self.q1['text'].encode(),(Path(self.tmp.name)/'microtest.sqlite').read_bytes()); self.assertEqual([],self.s.banks(other['id']))
 def test_grading_idempotence(self):
  s=self.s.start_exam(self.student,self.b['id'],['Клетка']); s['answers']={self.q1['id']:'a',self.q2['id']:'  МИТОХОНДРИЯ  ',self.q3['id']:'2'}; self.s.save_session(s)
  self.assertEqual(100,self.s.finish_exam(s)['percent']); self.s.finish_exam(s)
  self.assertEqual(1,len(self.s.load_bank(self.b['id'],self.t,self.key)['reports'])); self.assertEqual(3,len(s['questions']))
 def test_attempts_recovery(self):
  s=self.s.start_exam(self.student,self.b['id'],['Клетка']); s['status']='locked'; self.s.save_session(s)
  with self.assertRaises(UserError):self.s.start_exam(self.student,self.b['id'],['Клетка'])
  reopened=Store(self.tmp.name); self.assertEqual('locked',reopened.sessions(self.student['id'])[0]['status']); reopened.db.close()
  self.s.finish_exam(s); self.s.finish_exam(self.s.start_exam(self.student,self.b['id'],['Клетка']))
  with self.assertRaises(UserError):self.s.start_exam(self.student,self.b['id'],['Клетка'])
 def test_topics_count(self):
  for topics in [[],['Неизвестная']]:
   with self.assertRaises(UserError):self.s.start_exam(self.student,self.b['id'],topics)
  self.b['count']=4; self.s.save_bank(self.b,self.t,self.key)
  with self.assertRaises(UserError):self.s.start_exam(self.student,self.b['id'],['Клетка'])
 def test_export_import(self):
  path=Path(self.tmp.name)/'bank.mtbank'; self.s.export_bank(self.b,path,'ExportPass1'); self.assertNotIn(self.q1['text'],path.read_text())
  with self.assertRaises(UserError):self.s.import_bank(path,'bad',self.t,self.key)
  b=self.s.import_bank(path,'ExportPass1',self.t,self.key); self.assertNotEqual(b['id'],self.b['id']); self.assertEqual([],b['reports']); self.assertEqual(3,len(b['questions']))
  pkg=json.loads(path.read_text()); pkg['data']=pkg['data'][:-5]+'AAAAA'; path.write_text(json.dumps(pkg))
  with self.assertRaises(UserError):self.s.import_bank(path,'ExportPass1',self.t,self.key)
 def test_gift(self):
  q=parse_gift('// comment\n$CATEGORY: Раздел/Тема\n::Название::Два плюс два? {=4 #Верно ~3 ~5}\nЛитерал \\{текст\\}? {~Нет =Да}')
  self.assertEqual(2,len(q)); self.assertEqual('Раздел/Тема',q[0]['topic']); self.assertIn('{текст}',q[1]['text'])
  for text in ['Вопрос {=Да =Нет}','Вопрос {TRUE}','Без скобок','Вопрос {=Да ~Нет']:
   with self.assertRaises(UserError,msg=text):parse_gift(text)
 def test_gift_weighted_options(self):
  from microtest.core import correct_options, review_answer

  multiple, single = parse_gift(
   '$CATEGORY: Раздел\n::Выбор::Выберите варианты {~%33.33333% А ~%-100% Б '
   '~%33.33333% В #Обратная связь ~%33.33334% Г ~%0% Д}\n'
   'Выберите один {~%100% Да ~%-50% Нет}'
  )
  self.assertEqual('multiple', multiple['kind'])
  self.assertEqual('Раздел', multiple['topic'])
  self.assertEqual('Выбор', multiple['title'])
  self.assertEqual(['А', 'Б', 'В', 'Г', 'Д'], [option['text'] for option in multiple['options']])
  selected = correct_options(multiple)
  self.assertEqual([multiple['options'][i]['id'] for i in (0, 2, 3)], selected)
  self.assertIsNone(review_answer(multiple, selected[::-1], 1))
  self.assertIsNotNone(review_answer(multiple, selected[:2], 1))
  self.assertIsNotNone(review_answer(multiple, [*selected, multiple['options'][1]['id']], 1))
  self.assertEqual('choice', single['kind'])
  self.assertEqual(single['options'][0]['id'], single['correct'])
  for body, message in [
   ('~%50 Да ~Нет', 'формате'),
   ('~%101% Да ~Нет', 'вес варианта'),
   ('~%0% Да ~%-50% Нет', 'хотя бы один'),
   ('=А -> Б =В -> Г', 'сопоставление'),
  ]:
   with self.assertRaisesRegex(UserError, message):
    parse_gift(f'Вопрос {{{body}}}')
 def test_timeout(self):
  s=self.s.start_exam(self.student,self.b['id'],['Клетка']); s['started']=time.time()-200; s['deadline']=time.time()-100; self.assertLessEqual(self.s.finish_exam(s)['seconds'],100)
 def test_password_rules(self):
  with self.assertRaises(UserError):self.s.create_user('Петров  Пётр','student')
  with self.assertRaises(UserError):self.s.create_user('Тест','teacher','samepass','samepass')
  with self.assertRaises(UserError):self.s.create_user('Тест','teacher','short','pass12345')

 def test_teacher_password_changes_preserve_existing_data(self):
  exam = self.s.start_exam(self.student, self.b['id'], ['Клетка'])
  self.s.finish_exam(exam)
  before = self.s.load_bank(self.b['id'], self.t, self.key)
  report_path = Path(self.tmp.name) / 'report.mtreport'
  self.s.export_report_file(before, report_path, self.t, self.key)
  for user, kind, current, new, error in (
   (self.student, 'bank', 'BankPass1', 'NewBankPass1', 'преподаватель'),
   (self.t, 'bank', 'WrongPass', 'NewBankPass1', 'Неверный пароль'),
   (self.t, 'unlock', 'BankPass1', 'NewUnlockPass1', 'Неверный текущий пароль'),
   (self.t, 'bank', 'BankPass1', 'UnlockPass1', 'должны различаться'),
   (self.t, 'unlock', 'UnlockPass1', 'BankPass1', 'должны различаться'),
   (self.t, 'bank', 'BankPass1', 'short', 'не менее 8'),
  ):
   with self.assertRaisesRegex(UserError, error):
    self.s.change_teacher_password(user, kind, current, new)
  self.s.change_teacher_password(self.t, 'bank', 'BankPass1', 'NewBankPass1')
  self.assertTrue(self.s.unlock(self.t['id'], 'UnlockPass1'))
  self.s.change_teacher_password(self.t, 'unlock', 'UnlockPass1', 'NewUnlockPass1')

  reopened = Store(self.tmp.name)
  try:
   with self.assertRaisesRegex(UserError, 'Неверный пароль'):
    reopened.login(self.t, 'BankPass1')
   key = reopened.login(self.t, 'NewBankPass1')
   self.assertEqual(key, self.key)
   self.assertFalse(reopened.unlock(self.t['id'], 'UnlockPass1'))
   self.assertTrue(reopened.unlock(self.t['id'], 'NewUnlockPass1'))
   self.assertEqual(reopened.load_bank(self.b['id'], self.t, key), before)
   self.assertEqual(reopened.read_report_file(report_path, before, self.t, key), before['reports'])
   self.assertEqual(len(reopened.start_exam(self.student, self.b['id'], ['Клетка'])['questions']), 3)
  finally:
   reopened.db.close()
 def test_protected_report_file(self):
  s=self.s.start_exam(self.student,self.b['id'],['Клетка']); self.s.finish_exam(s); b=self.s.load_bank(self.b['id'],self.t,self.key)
  path=Path(self.tmp.name)/'report.mtreport'; self.s.export_report_file(b,path,self.t,self.key)
  self.assertNotIn(self.student['name'],path.read_text()); self.assertEqual(1,len(self.s.read_report_file(path,b,self.t,self.key)))
  other=self.s.create_user('Чужой','teacher','OtherPass1','OtherUnlock1')
  with self.assertRaises(UserError):self.s.read_report_file(path,b,other,self.s.login(other,'OtherPass1'))

 def test_failed_export_preserves_destination(self):
  from unittest.mock import patch
  directory = Path(self.tmp.name)
  path = directory / 'Банк вопросов.mtbank'
  self.s.export_bank(self.b, path, 'ExportPass1')
  original = path.read_bytes()
  for target in (path, directory / 'Новый банк.mtbank'):
   with patch('microtest.core.os.fsync', side_effect=OSError('Ошибка записи')):
    with self.assertRaisesRegex(UserError, 'Не удалось сохранить банк'):
     self.s.export_bank(self.b, target, 'ExportPass1')
  self.assertEqual(path.read_bytes(), original)
  self.assertFalse((directory / 'Новый банк.mtbank').exists())
  self.assertEqual(list(directory.glob('.microtest-*.tmp')), [])

 def test_empty_bank_file_reports_clear_error(self):
  path = Path(self.tmp.name) / 'Пустой банк.mtbank'
  path.touch()
  with self.assertRaisesRegex(UserError, 'Файл банка пуст'):
   self.s.import_bank(path, 'ExportPass1', self.t, self.key)

 def test_multiple_answers_and_report_expiry(self):
  from unittest.mock import patch
  from microtest.core import validate_question

  question = {
   'id': uid(), 'kind': 'multiple', 'topic': 'Клетка', 'text': 'Выберите два ответа',
   'options': [{'id': value, 'text': value.upper()} for value in ('a', 'b', 'c')],
   'correct': ['a', 'b'],
  }
  with self.assertRaises(UserError):
   validate_question({**question, 'correct': ['a']})
  self.b.update(count=1, attempts=4, questions=[question])
  self.s.save_bank(self.b, self.t, self.key)
  attempts = []
  for answers, score in [(['b', 'a'], 100), (['a'], 0), (['b', 'a', 'c'], 0), ([], 0)]:
   session = self.s.start_exam(self.student, self.b['id'], ['Клетка'])
   session['answers'][question['id']] = answers
   report = self.s.finish_exam(session)
   attempts.append(report)
   self.assertEqual(report['percent'], score)
   if not score:
    mistake = report['mistakes'][0]
    self.assertEqual(mistake['text'], question['text'])
    self.assertEqual({item['text'] for item in mistake['expected']}, {'A', 'B'})
    self.assertEqual({item['text'] for item in mistake['given']}, {value.upper() for value in answers})
    self.assertEqual(mistake['unanswered'], not answers)
   else:
    self.assertEqual(report['mistakes'], [])
   self.assertNotIn('mistakes', self.s.sessions(self.student['id'])[-1]['result'])

  report_file = Path(self.tmp.name) / 'Отчёты.mtreport'
  bank = self.s.load_bank(self.b['id'], self.t, self.key)
  self.s.export_report_file(bank, report_file, self.t, self.key)
  with patch('microtest.core.time.time', return_value=max(r['expires_at'] for r in attempts) + 1):
   self.s.maintain_reports()
   self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM reports').fetchone()[0], 0)
   self.assertEqual(self.s.load_bank(self.b['id'], self.t, self.key)['reports'], [])
   self.assertEqual(self.s.read_report_file(report_file, bank, self.t, self.key), [])
   with self.assertRaisesRegex(UserError, 'Лимит попыток'):
    self.s.start_exam(self.student, self.b['id'], ['Клетка'])

 def test_legacy_reports_migrate_and_finished_attempt_is_compacted(self):
  from datetime import datetime
  from microtest.core import REPORT_RETENTION, seal

  session = self.s.start_exam(self.student, self.b['id'], ['Клетка'])
  session['status'] = 'finished'
  now = time.time()
  recent = {'id': session['id'], 'date': datetime.fromtimestamp(now - 60).astimezone().isoformat(),
            'student': 'Студент', 'seconds': 15, 'percent': 0, 'correct': 0, 'total': 3}
  expired = {**recent, 'id': uid(),
             'date': datetime.fromtimestamp(now - REPORT_RETENTION - 60).astimezone().isoformat()}
  session['result'] = recent
  self.s.save_session(session)
  old_bank = {**self.b, 'reports': [recent, expired]}
  with self.s.db:
   self.s.db.execute('UPDATE banks SET payload=? WHERE id=?',
                     (seal(self.key, old_bank, self.b['id']), self.b['id']))
  self.s.maintain_reports()
  self.s.maintain_reports()
  self.assertEqual(self.s.load_bank(self.b['id'], self.t, self.key)['reports'], [recent])
  self.assertNotIn('questions', self.s.sessions(self.student['id'])[0])
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM reports').fetchone()[0], 1)

 def test_delete_bank_requires_owner_and_bank_password_and_is_atomic(self):
  import sqlite3

  bank_id = self.b['id']
  other = self.s.create_user('Другой', 'teacher', 'OtherPass1', 'OtherUnlock1')
  other_key = self.s.login(other, 'OtherPass1')
  other_bank = self.s.new_bank('Другой предмет', other, other_key)
  finished = self.s.start_exam(self.student, bank_id, ['Клетка'])
  self.s.finish_exam(finished)
  self.s.start_exam(self.student, bank_id, ['Клетка'])

  def counts():
   return tuple(self.s.db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                for table in ('banks', 'reports', 'sessions', 'users'))

  before = counts()
  for user, password in [(self.t, 'UnlockPass1'), (other, 'OtherPass1'), (self.student, 'BankPass1')]:
   with self.assertRaises(UserError):
    self.s.delete_bank(bank_id, user, password)
   self.assertEqual(counts(), before)

  self.s.db.execute("CREATE TEMP TRIGGER stop_delete BEFORE DELETE ON banks "
                    "BEGIN SELECT RAISE(ABORT, 'test rollback'); END")
  with self.assertRaises(sqlite3.IntegrityError):
   self.s.delete_bank(bank_id, self.t, 'BankPass1')
  self.assertEqual(counts(), before)
  self.s.db.execute('DROP TRIGGER stop_delete')

  self.s.delete_bank(bank_id, self.t, 'BankPass1')
  self.assertEqual(counts(), (1, 0, 0, before[3]))
  self.assertEqual(self.s.load_bank(other_bank['id'], other, other_key)['name'], 'Другой предмет')
  self.assertEqual(self.s.sessions(self.student['id']), [])

 def test_grades_and_manual_report_deletion(self):
  from microtest.core import recommended_grade
  for percent, grade in [(0, 2), (50, 2), (50.01, 3), (66, 3), (66.01, 4), (85, 4), (85.01, 5), (100, 5)]:
   self.assertTrue(recommended_grade(percent).endswith(f'({grade})'))
  first = self.s.finish_exam(self.s.start_exam(self.student, self.b['id'], ['Клетка']))
  second = self.s.finish_exam(self.s.start_exam(self.student, self.b['id'], ['Клетка']))
  other = self.s.create_user('Другой', 'teacher', 'OtherPass1', 'OtherUnlock1')
  with self.assertRaises(UserError):
   self.s.delete_reports(self.b['id'], [first['id']], other)
  self.s.delete_reports(self.b['id'], [first['id'], second['id']], self.t)
  self.assertEqual(self.s.load_bank(self.b['id'], self.t, self.key)['reports'], [])
  with self.assertRaisesRegex(UserError, 'Лимит попыток'):
   self.s.start_exam(self.student, self.b['id'], ['Клетка'])

 def test_image_migration_storage_and_export(self):
  from microtest.core import b64, seal, open_seal, derive, unb64
  import copy
  import secrets
  image = b64(secrets.token_bytes(80_000))
  self.q3['options'] = [{**option, 'image': image} for option in self.q3['options']]
  self.b.update(questions=[self.q3, {**copy.deepcopy(self.q3), 'id': uid()}], count=2, student_report=True)
  with self.s.db:
   self.s.db.execute('DELETE FROM bank_images')
   self.s.db.execute('UPDATE banks SET payload=? WHERE id=?', (seal(self.key, self.b, self.b['id']), self.b['id']))
  database = Path(self.tmp.name) / 'microtest.sqlite'
  before = database.stat().st_size
  self.s.optimize_bank_images()
  self.s.optimize_bank_images()
  self.assertLess(database.stat().st_size, before)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM bank_images').fetchone()[0], 1)
  loaded = self.s.load_bank(self.b['id'], self.t, self.key)
  self.assertEqual(loaded['questions'], self.b['questions'])
  exam = self.s.start_exam(self.student, self.b['id'], ['Клетка'])
  self.assertTrue(exam['student_report'])
  self.assertEqual(exam['questions'][0]['options'][0]['image'], image)
  path = Path(self.tmp.name) / 'bank.mtbank'
  self.s.export_bank(loaded, path, 'ExportPass1')
  archive = json.loads(path.read_bytes())
  self.assertEqual(archive['version'], 3)
  payload = open_seal(derive('ExportPass1', unb64(archive['salt'])), archive['data'], 'microtest-export-v3')
  self.assertEqual(list(payload['images'].values()), [image])
  self.assertEqual(self.s.import_bank(path, 'ExportPass1', self.t, self.key)['questions'], loaded['questions'])
  loaded['questions'] = []
  self.s.save_bank(loaded, self.t, self.key)
  self.assertEqual(self.s.db.execute('SELECT COUNT(*) FROM bank_images WHERE bank=?', (loaded['id'],)).fetchone()[0], 0)
  self.assertEqual(self.s.sessions(self.student['id'])[0]['questions'][0]['options'][0]['image'], image)

 def test_legacy_profile_and_both_teacher_passwords_upgrade(self):
  from microtest.core import b64, derive, seal, STORE_PROFILE
  import secrets

  database_dir = Path(self.tmp.name)
  profile = database_dir / STORE_PROFILE
  legacy = database_dir / 'device.key'
  original_device = profile.read_bytes()
  profile.rename(legacy)
  salt, unlock_salt = secrets.token_bytes(16), secrets.token_bytes(16)
  wrapped = seal(derive('BankPass1', salt, legacy=True), b64(self.key), self.t['id'])
  unlock_hash = b64(derive('UnlockPass1', unlock_salt, legacy=True))
  with self.s.db:
   self.s.db.execute('UPDATE users SET salt=?,wrapped=?,unlock_salt=?,unlock_hash=? WHERE id=?',
                     (b64(salt), wrapped, b64(unlock_salt), unlock_hash, self.t['id']))
  self.s.db.close()

  self.s = Store(database_dir)
  self.assertEqual(profile.read_bytes(), original_device)
  self.assertFalse(legacy.exists())
  if __import__('os').name == 'posix':
   self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
  def salts():
   return self.s.db.execute('SELECT salt,unlock_salt FROM users WHERE id=?', (self.t['id'],)).fetchone()

  with self.assertRaises(UserError):
   self.s.login(self.t, 'WrongPassword')
  self.assertEqual(salts(), (b64(salt), b64(unlock_salt)))
  self.assertEqual(self.s.login(self.t, 'BankPass1'), self.key)
  login_salt, original_unlock = salts()
  self.assertTrue(login_salt.startswith('argon2id-v1:'))
  self.assertEqual(original_unlock, b64(unlock_salt))
  self.assertFalse(self.s.unlock(self.t['id'], 'WrongPassword'))
  self.assertEqual(salts()[1], original_unlock)
  self.assertTrue(self.s.unlock(self.t['id'], 'UnlockPass1'))
  self.assertTrue(salts()[1].startswith('argon2id-v1:'))
  self.assertEqual(self.s.login(self.t, 'BankPass1'), self.key)
  self.assertTrue(self.s.unlock(self.t['id'], 'UnlockPass1'))
  self.assertEqual(self.s.load_bank(self.b['id'], self.t, self.key)['questions'], self.b['questions'])
  self.assertEqual(self.s.start_exam(self.student, self.b['id'], ['Клетка'])['owner'], self.t['id'])

 def test_missing_profile_never_replaces_existing_key(self):
  from microtest.core import STORE_PROFILE

  profile = Path(self.tmp.name) / STORE_PROFILE
  backup = profile.with_suffix('.backup')
  profile.rename(backup)
  with self.assertRaisesRegex(UserError, 'Не найден служебный файл'):
   Store(self.tmp.name)
  self.assertFalse(profile.exists())

 def test_scrypt_exports_v1_and_v2_remain_importable(self):
  from microtest.core import b64, derive, seal
  import secrets

  path = Path(self.tmp.name) / 'legacy.mtbank'
  for version in (1, 2):
   payload = {name: self.b[name] for name in ('name', 'topics', 'questions', 'minutes', 'count', 'attempts')}
   salt = secrets.token_bytes(16)
   legacy_key = derive('ExportPass1', salt, legacy=True)
   if version == 2:
    payload['questions'], payload['images'] = self.s._pack_images(payload['questions'], legacy_key)
   path.write_text(json.dumps({
    'format': 'microtest-bank', 'version': version, 'salt': b64(salt),
    'data': seal(legacy_key, payload, f'microtest-export-v{version}'),
   }), encoding='utf-8')
   self.assertEqual(self.s.import_bank(path, 'ExportPass1', self.t, self.key)['questions'], self.b['questions'])
