import tempfile, unittest
from PyQt6.QtWidgets import QApplication
from microtest.core import Store, uid
from microtest.gui import MainWindow, QuestionEditor
app=QApplication.instance() or QApplication([])
class GuiTests(unittest.TestCase):
 def tearDown(self):
  from PyQt6 import sip
  for w in app.topLevelWidgets():
   if not sip.isdeleted(w):sip.delete(w)
  app.processEvents()
 def test_teacher_student_lock_reports(self):
  with tempfile.TemporaryDirectory() as td:
   store=Store(td); t=store.create_user('Преподаватель','teacher','BankPass1','UnlockPass1'); student=store.create_user('Студент','student'); key=store.login(t,'BankPass1')
   b=store.new_bank('Ботаника',t,key); b.update(topics=['Растения'],count=1)
   q={'id':uid(),'kind':'choice','topic':'Растения','text':'Что изучает ботаника?','options':[{'id':'yes','text':'Растения'},{'id':'no','text':'Животных'}],'correct':'yes'}; b['questions']=[q]; store.save_bank(b,t,key)
   w=MainWindow(store); w.user=t; w.key=key; w.teacher_screen(); w.bank=b; w.subject_screen(); self.assertEqual(1,w.question_list.count()); w.reports(); self.assertEqual(0,w.report_table.rowCount())
   w.user=student; w.key=None; w.student_screen(); self.assertEqual(1,w.student_topics.count()); w.exam=store.start_exam(student,b['id'],['Растения']); w.show_exam(); w.answer(q['id'],'yes'); self.assertEqual('Отвечено: 1 / 1',w.answer_count.text()); w.lock_exam('Потеря фокуса'); w.show_exam(); self.assertTrue(w.locked)
   w.locked=False; w.exam['status']='active'; w.show_exam(); w.finish_exam(); self.assertIsNone(w.exam); w.user=t; w.key=key; w.bank=b; w.reports(); self.assertEqual(1,w.report_table.rowCount()); w.close(); store.db.close()
 def test_editors(self):
  d=QuestionEditor(None,['Тема']); d.text.setPlainText('Вопрос'); d.options[0].setText('Да'); d.options[1].setText('Нет'); d.validate_accept(); self.assertEqual('choice',d.result_question['kind'])
  d=QuestionEditor(None,['Тема']); d.kind.setCurrentIndex(1); d.text.setPlainText('Пропуск'); d.answers.setPlainText('Ответ\nВариант'); d.validate_accept(); self.assertEqual(2,len(d.result_question['answers']))
  d=QuestionEditor(None,['Тема']); d.kind.setCurrentIndex(2); d.text.setPlainText('Рисунки'); d.images=['cGlj']*4; d.validate_accept(); self.assertEqual(4,len(d.result_question['options']))
 def test_gift_import_into_selected_topic(self):
  from pathlib import Path
  from unittest.mock import patch
  from microtest.core import UserError
  with tempfile.TemporaryDirectory() as td:
   store=Store(td); t=store.create_user('Преподаватель','teacher','BankPass1','UnlockPass1'); key=store.login(t,'BankPass1')
   b=store.new_bank('Биология',t,key); b['topics']=['Первая','Выбранная']; store.save_bank(b,t,key)
   path=Path(td)/'questions.gift'
   path.write_text(
    '$CATEGORY: Чужая категория\nВопрос один? {=Да ~Нет}\n\n'
    '$CATEGORY: Ещё категория\nВопрос два? {~%50% А ~%-50% Б ~%50% В}',
    encoding='utf-8'
   )
   w=MainWindow(store); w.user=t; w.key=key; w.bank=b; w.subject_screen()
   with patch('microtest.gui.QFileDialog.getOpenFileName') as choose:
    with self.assertRaises(UserError):w.import_gift()
    choose.assert_not_called()
   w.topic_list.setCurrentRow(2)
   with patch('microtest.gui.QFileDialog.getOpenFileName',return_value=(str(path),'')), patch('microtest.gui.confirm',return_value=False):w.import_gift()
   self.assertEqual([],w.bank['questions'])
   with patch('microtest.gui.QFileDialog.getOpenFileName',return_value=(str(path),'')), patch('microtest.gui.confirm',return_value=True) as confirm:
    w.import_gift()
    self.assertIn('Вопросов с множественным выбором — 1', confirm.call_args.args[1])
   saved=store.load_bank(b['id'],t,key)
   self.assertEqual(['Первая','Выбранная'],saved['topics']); self.assertEqual(['Выбранная','Выбранная'],[q['topic'] for q in saved['questions']])
   self.assertEqual(['choice', 'multiple'], [q['kind'] for q in saved['questions']])
   self.assertEqual('Выбранная',w.selected_topic()); self.assertEqual(2,w.question_list.count()); w.close(); store.db.close()
 def test_labeled_image_editor_exam_and_transfer(self):
  import base64
  from pathlib import Path
  from unittest.mock import patch
  from microtest.core import UserError,validate_question
  from microtest.gui import ASSETS
  with tempfile.TemporaryDirectory() as td:
   d=QuestionEditor(None,['Анатомия']); d.kind.setCurrentIndex(d.kind.findData('labeled')); d.text.setPlainText('Какая метка обозначает нужную часть?')
   d.marked_options[0].setText('А'); d.marked_options[2].setText('Б'); d.marked_correct.setCurrentIndex(2)
   with self.assertRaises(UserError):d.validate_accept()
   with patch('microtest.gui.QFileDialog.getOpenFileName',return_value=(str(ASSETS/'icon.png'),'')):d.pick_marked_image()
   self.assertFalse(d.marked_preview.pixmap().isNull()); d.validate_accept(); q=d.result_question
   self.assertEqual('Б',next(o['text'] for o in q['options'] if o['id']==q['correct']))
   edited=QuestionEditor(None,['Анатомия'],q); self.assertEqual('labeled',edited.kind.currentData()); self.assertEqual(q['image'],edited.marked_image)
   edited.text.setPlainText('Изменённый вопрос'); edited.validate_accept(); q=edited.result_question
   self.assertEqual('Б',next(o['text'] for o in q['options'] if o['id']==q['correct']))
   bad={**q,'options':[{'id':'a','text':'А'},{'id':'b','text':' а '}],'correct':'a'}
   with self.assertRaises(UserError):validate_question(bad)
   store=Store(td); teacher=store.create_user('Преподаватель','teacher','BankPass1','UnlockPass1'); key=store.login(teacher,'BankPass1'); student=store.create_user('Студент','student')
   bank=store.new_bank('Анатомия',teacher,key); bank.update(topics=['Анатомия'],questions=[q],count=1,attempts=2); store.save_bank(bank,teacher,key)
   file=Path(td)/'labeled.mtbank'; store.export_bank(bank,file,'ExportPass1'); imported=store.import_bank(file,'ExportPass1',teacher,key)
   self.assertEqual(q,imported['questions'][0]); self.assertNotIn(q['image'],file.read_text())
   w=MainWindow(store); w.user=student; w.exam=store.start_exam(student,bank['id'],['Анатомия']); w.show_exam()
   image=w.findChild(__import__('PyQt6.QtWidgets',fromlist=['QLabel']).QLabel,'labeledQuestionImage'); self.assertFalse(image.pixmap().isNull())
   from PyQt6.QtCore import QTimer
   QTimer.singleShot(0,lambda:w.lock_exam('Потеря фокуса при увеличении'))
   w.enlarge_image(q['image']); self.assertTrue(w.locked); self.assertIsNone(w.image_dialog)
   w.locked=False; w.exam['status']='active'; w.show_exam()
   correct=next(b for b in w.answer_group.buttons() if b.text()=='Б'); correct.click(); self.assertEqual(q['correct'],w.exam['answers'][q['id']])
   w.show_exam(); self.assertEqual(['Б'],[b.text() for b in w.answer_group.buttons() if b.isChecked()]); w.finish_exam()
   self.assertEqual(100,store.load_bank(bank['id'],teacher,key)['reports'][0]['percent'])
   w.exam=store.start_exam(student,bank['id'],['Анатомия']); w.exam['answers'][q['id']]=next(o['id'] for o in q['options'] if o['id']!=q['correct'])
   self.assertEqual(0,store.finish_exam(w.exam)['percent']); w.exam=None; w.close(); store.db.close()
 def test_startup_splash_two_seconds(self):
  from PyQt6.QtTest import QTest
  from PyQt6.QtCore import Qt
  from microtest.gui import show_startup
  with tempfile.TemporaryDirectory() as td:
   store=Store(td); w=MainWindow(store); splash=show_startup(w); app.processEvents()
   self.assertTrue(splash.isVisible()); self.assertFalse(w.isVisible())
   QTest.mouseClick(splash,Qt.MouseButton.LeftButton); QTest.qWait(1800)
   self.assertTrue(splash.isVisible()); self.assertFalse(w.isVisible())
   QTest.qWait(400); self.assertFalse(splash.isVisible()); self.assertTrue(w.isVisible())
   w.close(); store.db.close()

 def test_paste_images_into_question_editor(self):
  import base64
  from unittest.mock import patch
  from PyQt6.QtGui import QColor, QImage
  from PyQt6.QtWidgets import QPushButton

  clipboard = app.clipboard()
  self.addCleanup(clipboard.clear)
  editor = QuestionEditor(None, ['Тема'])
  editor.text.setPlainText('Выберите рисунок')
  editor.kind.setCurrentIndex(editor.kind.findData('images'))
  paste_buttons = [
   button for button in editor.pages.currentWidget().findChildren(QPushButton)
   if button.text() == 'Вставить из буфера'
  ]
  self.assertEqual(len(paste_buttons), 4)
  colors = ['red', 'green', 'blue', 'yellow']
  for color, paste in zip(colors, paste_buttons):
   image = QImage(32, 24, QImage.Format.Format_RGB32)
   image.fill(QColor(color))
   clipboard.setImage(image)
   paste.click()

  clipboard.setText('В буфере только текст')
  with patch('microtest.gui.QMessageBox.warning') as warning:
   paste_buttons[0].click()
  warning.assert_called_once()

  editor.validate_accept()
  for option, color in zip(editor.result_question['options'], colors):
   image = QImage.fromData(base64.b64decode(option['image']), 'PNG')
   self.assertEqual(image.pixelColor(0, 0), QColor(color))

  editor = QuestionEditor(None, ['Тема'])
  editor.text.setPlainText('Выберите метку')
  editor.kind.setCurrentIndex(editor.kind.findData('labeled'))
  editor.marked_options[0].setText('А')
  editor.marked_options[1].setText('Б')
  clipboard.setImage(image)
  paste = next(
   button for button in editor.pages.currentWidget().findChildren(QPushButton)
   if button.text() == 'Вставить из буфера'
  )
  paste.click()
  editor.validate_accept()
  clipboard.clear()
  reopened = QuestionEditor(None, ['Тема'], editor.result_question)
  self.assertEqual(reopened.marked_preview.pixmap().toImage().pixelColor(0, 0), QColor('yellow'))

 def test_duplicate_and_paste_questions(self):
  from unittest.mock import patch
  from PyQt6.QtWidgets import QPushButton
  from microtest.core import UserError

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   key = store.login(teacher, 'BankPass1')
   bank = store.new_bank('Биология', teacher, key)
   original = {
    'id': uid(), 'kind': 'choice', 'topic': 'Первая', 'text': 'Исходный вопрос?',
    'options': [{'id': 'yes', 'text': 'Да'}, {'id': 'no', 'text': 'Нет'}], 'correct': 'yes',
   }
   bank.update(topics=['Первая', 'Вторая'], questions=[original])
   store.save_bank(bank, teacher, key)
   window = MainWindow(store)
   window.user, window.key, window.bank = teacher, key, bank
   window.subject_screen()

   def click(text):
    button = next(button for button in window.findChildren(QPushButton) if button.text() == text)
    button.click()

   window.topic_list.setCurrentRow(1)
   window.question_list.setCurrentRow(0)
   click('Дублировать вопрос')
   duplicate = window.selected_question()
   self.assertNotEqual(duplicate['id'], original['id'])
   self.assertEqual(duplicate['topic'], 'Первая')
   self.assertIn('Копия', window.question_list.currentItem().text())
   self.assertTrue(store.load_bank(bank['id'], teacher, key)['questions'][1]['is_copy'])

   def accept(editor):
    editor.validate_accept()
    return editor.result()

   with patch.object(QuestionEditor, 'exec', accept):
    window.edit_question()
   self.assertTrue(window.bank['questions'][1]['is_copy'])

   def edit_correct_answer(editor):
    editor.correct.setCurrentIndex(1)
    return accept(editor)

   window.question_list.setCurrentRow(1)
   with patch.object(QuestionEditor, 'exec', edit_correct_answer):
    window.edit_question()
   saved = store.load_bank(bank['id'], teacher, key)['questions']
   self.assertFalse(saved[1].get('is_copy'))
   self.assertEqual(saved[1]['correct'], saved[1]['options'][1]['id'])
   self.assertEqual(saved[0], original)

   window.question_list.setCurrentRow(0)
   click('Копировать')
   window.topic_list.setCurrentRow(0)
   with self.assertRaises(UserError):
    window.paste_question()
   window.topic_list.setCurrentRow(2)
   click('Вставить в тему')
   pasted = window.selected_question()
   self.assertEqual(pasted['topic'], 'Вторая')
   self.assertEqual(pasted['options'], original['options'])
   self.assertEqual(pasted['correct'], original['correct'])
   self.assertNotIn(pasted['id'], {original['id'], duplicate['id']})
   self.assertIn('Копия', window.question_list.currentItem().text())
   self.assertEqual(store.load_bank(bank['id'], teacher, key)['questions'][-1], pasted)
   window.login_screen()
   self.assertEqual(window.copied_questions, [])
   window.close()
   store.db.close()

 def test_copy_and_delete_selected_questions_in_bulk(self):
  from unittest.mock import patch
  from PyQt6.QtCore import Qt
  from PyQt6.QtTest import QTest
  from PyQt6.QtWidgets import QPushButton

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   key = store.login(teacher, 'BankPass1')
   bank = store.new_bank('Биология', teacher, key)
   questions = [
    {'id': uid(), 'kind': 'word', 'topic': 'Первая', 'text': f'Вопрос {number}', 'answers': [str(number)]}
    for number in range(3)
   ]
   bank.update(topics=['Первая', 'Вторая'], questions=questions)
   store.save_bank(bank, teacher, key)
   window = MainWindow(store)
   window.user, window.key, window.bank = teacher, key, bank
   window.subject_screen()
   window.show()
   app.processEvents()
   window.topic_list.setCurrentRow(1)
   question_list = window.question_list

   def select(row, modifier=Qt.KeyboardModifier.NoModifier):
    position = question_list.visualItemRect(question_list.item(row)).center()
    QTest.mouseClick(question_list.viewport(), Qt.MouseButton.LeftButton, modifier, position)

   def click(text):
    next(button for button in window.findChildren(QPushButton) if button.text() == text).click()

   select(0)
   select(2, Qt.KeyboardModifier.ControlModifier)
   self.assertEqual(len(question_list.selectedItems()), 2)
   click('Копировать')
   window.topic_list.setCurrentRow(2)
   click('Вставить в тему')
   saved = store.load_bank(bank['id'], teacher, key)['questions']
   self.assertEqual(saved[:3], questions)
   self.assertEqual(len(saved), 5)
   for pasted, original in zip(saved[3:], (questions[0], questions[2])):
    self.assertNotEqual(pasted['id'], original['id'])
    self.assertEqual(pasted['topic'], 'Вторая')
    self.assertEqual(pasted['answers'], original['answers'])
    self.assertTrue(pasted['is_copy'])

   window.topic_list.setCurrentRow(1)
   select(0)
   select(2, Qt.KeyboardModifier.ControlModifier)
   with patch('microtest.gui.confirm', return_value=False) as confirm_delete:
    click('Удалить')
   confirm_delete.assert_called_once_with(window, 'Удалить выбранные вопросы (2)?')
   self.assertEqual(store.load_bank(bank['id'], teacher, key)['questions'], saved)
   with patch('microtest.gui.confirm', return_value=True) as confirm_delete:
    click('Удалить')
   confirm_delete.assert_called_once()
   self.assertEqual(store.load_bank(bank['id'], teacher, key)['questions'], [questions[1], *saved[3:]])
   window.close()
   store.db.close()

 def test_delayed_bank_progress_and_error_restore_window(self):
  import time
  from PyQt6.QtCore import QTimer
  from microtest.core import UserError
  from microtest.gui import OperationProgress

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   window = MainWindow(store)
   window.show()
   observed = []

   def inspect_progress():
    dialog = window.findChild(OperationProgress)
    observed.append((dialog.isVisible(), dialog.bar.value(), window.isEnabled()))

   def slow_operation(worker_store, progress):
    progress('Записываем файл банка…', 60)
    time.sleep(0.65)
    return worker_store.users()

   QTimer.singleShot(450, inspect_progress)
   self.assertEqual(window.run_bank_operation('Экспорт банка', slow_operation), [])
   self.assertEqual(observed, [(True, 60, False)])
   self.assertTrue(window.isEnabled())

   def failing_operation(worker_store, progress):
    raise UserError('Ошибка записи')

   with self.assertRaisesRegex(UserError, 'Ошибка записи'):
    window.run_bank_operation('Экспорт банка', failing_operation)
   self.assertTrue(window.isEnabled())
   self.assertFalse(window.operation_active)
   window.close()
   store.db.close()

 def test_multiple_choice_editor_checkboxes_and_error_report(self):
  from unittest.mock import patch
  from PyQt6.QtCore import QTimer
  from PyQt6.QtWidgets import QCheckBox, QDialog, QLabel

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   student = store.create_user('Студент', 'student')
   key = store.login(teacher, 'BankPass1')
   bank = store.new_bank('Предмет', teacher, key)
   editor = QuestionEditor(None, ['Тема'])
   editor.kind.setCurrentIndex(editor.kind.findData('multiple'))
   editor.text.setPlainText('Какие варианты подходят?')
   for (field, checkbox), value in zip(editor.multiple_options, ('Первый', 'Второй', 'Третий')):
    field.setText(value)
    checkbox.setChecked(value != 'Третий')
   editor.validate_accept()
   question = editor.result_question
   reopened = QuestionEditor(None, ['Тема'], question)
   self.assertEqual([check.isChecked() for _, check in reopened.multiple_options[:3]], [True, True, False])
   bank.update(topics=['Тема'], count=1, questions=[question])
   store.save_bank(bank, teacher, key)
   window = MainWindow(store)
   window.user = student
   window.exam = store.start_exam(student, bank['id'], ['Тема'])
   window.show_exam()
   for checkbox in window.findChildren(QCheckBox):
    if checkbox.text() in ('Первый', 'Третий'):
     checkbox.click()
   window.show_exam()
   self.assertEqual({box.text() for box in window.centralWidget().findChildren(QCheckBox) if box.isChecked()},
                    {'Первый', 'Третий'})
   window.finish_exam()
   window.user, window.key, window.bank = teacher, key, bank
   window.reports()
   window.report_table.selectRow(0)
   shown = []
   def capture(dialog):
    shown.extend(item.text() for item in dialog.findChildren(QLabel))
    return QDialog.DialogCode.Accepted
   with patch.object(QDialog, 'exec', capture):
    window.report_details()
   self.assertIn('1. Какие варианты подходят?', shown)
   self.assertIn('Третий', shown)
   self.assertIn('Второй', shown)
   window.close()
   store.db.close()

 def test_delete_subject_confirmation_and_password(self):
  from unittest.mock import patch
  from PyQt6.QtWidgets import QPushButton

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   key = store.login(teacher, 'BankPass1')
   bank = store.new_bank('Мой предмет', teacher, key)
   window = MainWindow(store)
   window.user, window.key = teacher, key
   window.teacher_screen()
   delete = next(button for button in window.findChildren(QPushButton)
                 if button.text() == 'Удалить предмет…')
   self.assertFalse(delete.isEnabled())
   window.bank_list.setCurrentRow(0)
   self.assertTrue(delete.isEnabled())

   with patch('microtest.gui.confirm', return_value=False), patch('microtest.gui.ask_password') as password:
    delete.click()
    password.assert_not_called()

   with patch('microtest.gui.confirm', return_value=True) as confirmation:
    with patch('microtest.gui.ask_password', return_value=None):
     delete.click()
    self.assertIn('Мой предмет', confirmation.call_args.args[1])
    self.assertEqual(store.banks(teacher['id'])[0]['id'], bank['id'])
    with patch('microtest.gui.ask_password', return_value='UnlockPass1'):
     with patch('microtest.gui.QMessageBox.warning') as warning:
      delete.click()
     warning.assert_called_once()
    self.assertEqual(window.bank_list.count(), 1)
    with patch('microtest.gui.ask_password', return_value='BankPass1') as password:
     delete.click()
    self.assertEqual(password.call_args.args[2], 'Пароль для работы с банками:')
   self.assertEqual(window.bank_list.count(), 0)
   self.assertEqual(store.banks(teacher['id']), [])
   window.close()
   store.db.close()

 def test_report_timer_stops_when_dialog_closes(self):
  from unittest.mock import patch
  from PyQt6.QtCore import QTimer
  from PyQt6.QtWidgets import QDialog
  from microtest.gui import ReportDetailsDialog

  dialog = ReportDetailsDialog(None, 2_000_000_000)
  observed = []

  def close_dialog():
   observed.append(dialog.expiry_timer.isActive())
   dialog.accept()

  QTimer.singleShot(0, close_dialog)
  self.assertEqual(dialog.exec(), QDialog.DialogCode.Accepted)
  self.assertEqual(observed, [True])
  self.assertFalse(dialog.expiry_timer.isActive())

  with patch('microtest.gui.time.time', return_value=dialog.expires_at):
   QTimer.singleShot(0, dialog.check_expiry)
   self.assertEqual(dialog.exec(), QDialog.DialogCode.Rejected)
  self.assertFalse(dialog.expiry_timer.isActive())

 def test_student_topic_shortcut_and_transient_report(self):
  from PyQt6.QtCore import Qt, QEvent
  from PyQt6.QtGui import QKeyEvent
  from PyQt6.QtWidgets import QPushButton
  from unittest.mock import patch

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   key = store.login(teacher, 'BankPass1')
   bank = store.new_bank('Предмет', teacher, key)
   student = store.create_user('Студент', 'student')
   question = {'id': uid(), 'kind': 'word', 'topic': 'Первая', 'text': 'Формулировка', 'answers': ['Секрет']}
   bank.update(topics=['Первая', 'Вторая'], count=1, questions=[question], student_report=True)
   store.save_bank(bank, teacher, key)
   window = MainWindow(store)
   window.user = student
   window.student_screen()
   topics = window.student_topics
   for key_code, count in [(Qt.Key.Key_A, 0), (ord('Ф'), 2)]:
    event = QKeyEvent(QEvent.Type.KeyPress, key_code, Qt.KeyboardModifier.ControlModifier)
    QApplication.sendEvent(topics, event)
    self.assertEqual(len(topics.selectedItems()), count)
   for platform, scan_code, count in [('xcb', 38, 0), ('wayland', 38, 2), ('windows', 30, 0)]:
    with patch.object(QApplication, 'platformName', return_value=platform):
     event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_unknown, Qt.KeyboardModifier.ControlModifier,
                       scan_code, 0, 0)
     QApplication.sendEvent(topics, event)
    self.assertEqual(len(topics.selectedItems()), count)
   window.exam = store.start_exam(student, bank['id'], ['Первая'])
   window.exam['answers'][question['id']] = 'Неверно'
   window.finish_exam()
   with patch.object(window, 'student_report') as show:
    next(b for b in window.findChildren(QPushButton) if b.text() == 'Отчёт для студента').click()
    show.assert_called_once_with(('Формулировка',))
   self.assertNotIn('mistakes', store.sessions(student['id'])[0]['result'])
   window.close()
   store.db.close()

 def test_theme_switch_after_login_with_real_dialog(self):
  from PyQt6.QtCore import QCoreApplication, QEvent, QSettings, QTimer
  from PyQt6.QtWidgets import QComboBox, QInputDialog, QPushButton
  from microtest.gui import THEME_LABELS, theme_style

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   window = MainWindow(store)
   window.show()
   app.processEvents()
   window.user, window.key = teacher, store.login(teacher, 'BankPass1')
   window.teacher_screen()
   QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
   app.processEvents()
   appearance = next(b for b in window.centralWidget().findChildren(QPushButton)
                     if b.text() == 'Оформление…')
   global_style = app.styleSheet()

   timeout = QTimer(window)
   timeout.setSingleShot(True)
   def reject_if_open():
    dialog = app.activeModalWidget()
    if isinstance(dialog, QInputDialog):
     dialog.reject()
   timeout.timeout.connect(reject_if_open)

   for theme in ('emerald', 'blue', 'dark', 'ivory', 'system', 'dark', 'system'):
    chosen = []
    def select_theme():
     dialog = app.activeModalWidget()
     if isinstance(dialog, QInputDialog):
      combo = dialog.findChild(QComboBox)
      combo.setCurrentText(THEME_LABELS[theme])
      chosen.append(combo.currentText())
      dialog.accept()
    QTimer.singleShot(0, select_theme)
    timeout.start(1000)
    appearance.click()
    timeout.stop()
    self.assertEqual(chosen, [THEME_LABELS[theme]])
    settings = QSettings(str(store.path / 'appearance.ini'), QSettings.Format.IniFormat)
    self.assertEqual(settings.value('theme'), theme)
    self.assertEqual(window.styleSheet(), theme_style(theme))
    self.assertEqual(app.styleSheet(), global_style)
    self.assertEqual(window.user, teacher)
   window.close()
   reopened = MainWindow(store)
   self.assertEqual(reopened.styleSheet(), '')
   reopened.close()
   store.db.close()

 def test_dark_student_report_uses_readable_page_colors(self):
  from PyQt6.QtCore import QTimer
  from PyQt6.QtGui import QPalette
  from PyQt6.QtWidgets import QDialog, QLabel, QScrollArea
  from microtest.gui import THEME_COLORS, THEME_FIELDS, theme_style

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   window = MainWindow(store)
   window.setStyleSheet(theme_style('dark'))
   window.show()
   rendered = []

   def inspect_report():
    dialog = app.activeModalWidget()
    if isinstance(dialog, QDialog):
     page = dialog.findChild(QScrollArea).widget()
     question = page.findChild(QLabel)
     rendered.append((
      page.grab().toImage().pixelColor(2, 2).name(),
      question.palette().color(QPalette.ColorRole.WindowText).name(),
      question.text(),
     ))
     dialog.accept()

   QTimer.singleShot(0, inspect_report)
   window.student_report(('Формулировка вопроса',))
   colors = dict(zip(THEME_FIELDS, THEME_COLORS['dark']))
   self.assertEqual(rendered, [(colors['surface'], colors['text'], '1. Формулировка вопроса')])
   window.close()
   store.db.close()

 def test_teacher_can_change_unlock_password_in_settings(self):
  from PyQt6.QtCore import QTimer
  from PyQt6.QtWidgets import QDialogButtonBox, QLineEdit, QPushButton
  from unittest.mock import patch
  from microtest.gui import TeacherSettings

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   teacher = store.create_user('Преподаватель', 'teacher', 'BankPass1', 'UnlockPass1')
   window = MainWindow(store)
   window.user, window.key = teacher, store.login(teacher, 'BankPass1')
   window.teacher_screen()
   window.show()
   masked = []

   def fill_settings():
    dialog = app.activeModalWidget()
    if isinstance(dialog, TeacherSettings):
     dialog.kind.setCurrentIndex(dialog.kind.findData('unlock'))
     for field, value in (
      (dialog.current, 'UnlockPass1'), (dialog.new, 'NewUnlockPass1'),
      (dialog.repeat, 'Mismatch'),
     ):
      masked.append(field.echoMode())
      field.setText(value)
     save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
     save.click()
     dialog.repeat.setText('NewUnlockPass1')
     save.click()
     if dialog.isVisible():
      dialog.reject()

   with patch('microtest.gui.QMessageBox.warning') as warning, patch('microtest.gui.QMessageBox.information') as info:
    QTimer.singleShot(0, fill_settings)
    next(b for b in window.centralWidget().findChildren(QPushButton) if b.text() == 'Настройки…').click()
   self.assertEqual(masked, [QLineEdit.EchoMode.Password] * 3)
   warning.assert_called_once()
   self.assertIn('не совпадают', warning.call_args.args[2])
   info.assert_called_once()
   self.assertFalse(store.unlock(teacher['id'], 'UnlockPass1'))
   self.assertTrue(store.unlock(teacher['id'], 'NewUnlockPass1'))
   self.assertEqual(window.key, store.login(teacher, 'BankPass1'))
   window.close()
   store.db.close()

 def test_update_startup_choices_and_notifications(self):
  from pathlib import Path
  from unittest.mock import patch
  from PyQt6.QtCore import QTimer
  from PyQt6.QtWidgets import QMessageBox
  from microtest import updater

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   window = MainWindow(store)
   window.show()
   target = updater.Installation(Path(directory) / 'MicroTest.AppImage', False)

   def choose(text):
    def click():
     dialog = QApplication.activeModalWidget()
     if isinstance(dialog, QMessageBox):
      next(button for button in dialog.buttons() if button.text() == text).click()
    QTimer.singleShot(0, click)

   with patch.object(updater, 'installation', return_value=target), \
        patch.object(updater, 'online', return_value=False) as online, \
        patch.object(updater, 'latest_release', return_value=None) as latest, \
        patch.object(updater, 'install_release') as install, \
        patch.object(QMessageBox, 'information') as info, \
        patch.object(QMessageBox, 'warning') as warn, \
        patch.object(window, 'run_operation', side_effect=lambda _, action: action(lambda *_: None)):
    self.assertFalse(window.startup_update())
    latest.assert_not_called()
    online.return_value = True
    choose('Позже')
    self.assertFalse(window.startup_update())
    latest.assert_not_called()
    choose('Да')
    self.assertFalse(window.startup_update())
    latest.assert_called_once_with(target)
    self.assertIn('последняя версия', info.call_args.args[2])

    choose('Проверять и устанавливать обновления автоматически')
    self.assertFalse(window.startup_update())
    self.assertEqual(latest.call_count, 2)

    latest.side_effect = updater.UpdateError('Ошибка тестового обновления')
    self.assertFalse(window.startup_update())
    self.assertIn('Ошибка тестового обновления', warn.call_args.args[2])
    install.assert_not_called()

    latest.side_effect = None
    latest.return_value = updater.Download('2.1', 'https://github.com/asset', 100, 'a' * 64)
    self.assertTrue(window.startup_update())
    install.assert_called_once()
   window.close()
   store.db.close()

 def test_help_opens_with_local_illustrations_and_hover_tip(self):
  from PyQt6.QtCore import QEvent, QTimer, QUrl
  from PyQt6.QtGui import QHelpEvent, QTextDocument
  from PyQt6.QtWidgets import QListWidget, QPushButton, QToolTip
  from microtest.gui import HelpDialog

  with tempfile.TemporaryDirectory() as directory:
   store = Store(directory)
   window = MainWindow(store)
   window.show()
   help_button = next(button for button in window.centralWidget().findChildren(QPushButton)
                      if button.text() == 'Помощь')
   point = help_button.rect().center()
   QApplication.sendEvent(help_button, QHelpEvent(QEvent.Type.ToolTip, point, help_button.mapToGlobal(point)))
   self.assertEqual(QToolTip.text(), help_button.toolTip())
   QToolTip.hideText()

   visited = []
   def read_help():
    dialog = app.activeModalWidget()
    if isinstance(dialog, HelpDialog):
     try:
      navigation = dialog.findChild(QListWidget)
      for index in range(navigation.count()):
       navigation.setCurrentRow(index)
       visited.append(dialog.reader.toPlainText().splitlines()[0])
      navigation.setCurrentRow(0)
      illustration = dialog.reader.document().resource(QTextDocument.ResourceType.ImageResource,
                                                       QUrl('image1.png'))
      visited.append(illustration is not None and not illustration.isNull())
     finally:
      dialog.accept()

   QTimer.singleShot(0, read_help)
   help_button.click()
   self.assertEqual(visited, ['Вход и регистрация', 'Кабинет преподавателя',
                              'Темы и настройки теста', 'Типы вопросов', 'Правка и импорт вопросов',
                              'Прохождение теста', True])
   window.exam = {'status': 'active'}
   window.base('Тест')
   self.assertNotIn('Помощь', [button.text() for button in window.centralWidget().findChildren(QPushButton)])
   window.show_help()
   self.assertIsNone(app.activeModalWidget())
   window.exam = None
   window.close()
   store.db.close()
