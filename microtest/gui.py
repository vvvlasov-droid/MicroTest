import base64
import copy
import csv
import io
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from string import Template
from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QSize, QEvent, QStandardPaths, QSettings, QLockFile, QBuffer, QIODevice, QEventLoop, QThread, pyqtSignal
from PyQt6.QtGui import QPixmap, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
    QLineEdit,QDialog,QFormLayout,QDialogButtonBox,QMessageBox,QInputDialog,QListWidget,QListWidgetItem,QAbstractItemView,
    QSpinBox,QTextBrowser,QTextEdit,QFileDialog,QStackedWidget,QTableWidget,QTableWidgetItem,QHeaderView,QRadioButton,QButtonGroup,
    QScrollArea,QGridLayout,QFrame,QCheckBox,QSplashScreen,QProgressBar)
from .core import Store, UserError, uid, validate_question, parse_gift, correct_options, report_expiry, recommended_grade
from . import __version__, updater

REPORT_NOTICE = 'Отчёты автоматически удаляются из программы через 30 дней после теста. Срок хранения выгруженных файлов контролирует их владелец.'

ASSETS = Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent.parent))/'assets'
THEME_LABELS = {
    'ivory': 'Бежевый и слоновая кость',
    'emerald': 'Светло-зелёный и изумрудный',
    'blue': 'Светло-голубой и голубой',
    'dark': 'Тёмная тема',
    'system': 'Цвета системы',
}

STYLE_TEMPLATE = Template('''
QWidget { font-family: "DejaVu Sans", "Segoe UI"; font-size: 14px; color: $text; }
QMainWindow, QDialog { background: $window; }
QLabel#title { font-size: 29px; font-weight: 700; color: $title; }
QLabel#subtitle { color: $muted; font-size: 14px; }
QFrame#card, QWidget#examBody { background: $surface; border: 1px solid $border; border-radius: 12px; }
QWidget#studentReportPage { background: $surface; }
QPushButton { background: $accent; color: $on_accent; border: none; border-radius: 6px; padding: 11px 16px; }
QPushButton:hover { background: $hover; }
QPushButton#secondary { background: $secondary; color: $text; }
QPushButton#secondary:hover { background: $selection; }
QPushButton#gold { background: $selection; color: $text; font-weight: 700; }
QPushButton:disabled, QPushButton#secondary:disabled, QPushButton#gold:disabled {
    background: $alternate; color: $muted; border: 1px solid $border;
}
QLineEdit,QTextEdit,QComboBox,QSpinBox { background: $surface; border: 1px solid $border; border-radius: 5px; padding: 7px; }
QListWidget,QTableWidget,QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 6px; alternate-background-color: $alternate; }
QMenu,QToolTip { background: $surface; color: $text; border: 1px solid $border; }
QMenu::item:selected { background: $selection; }
QListWidget::item { padding: 10px; }
QListWidget::item:selected, QTableWidget::item:selected, QAbstractItemView::item:selected { background: $selection; color: $text; }
QHeaderView::section { background: $secondary; color: $text; border: none; padding: 10px; font-weight: 600; }
QRadioButton { spacing: 10px; padding: 12px; } QRadioButton::indicator { width: 20px; height: 20px; }
QScrollArea { border: none; } QCheckBox { padding: 5px; }
QProgressBar { background: $secondary; border: 1px solid $border; border-radius: 8px; min-height: 18px; text-align: center; }
QProgressBar::chunk { background: $progress; border-radius: 7px; }
''')

THEME_FIELDS = ('text', 'window', 'title', 'muted', 'surface', 'border', 'accent',
                'on_accent', 'hover', 'secondary', 'selection', 'alternate', 'progress')
THEME_COLORS = {
    'ivory': ('#392e24', '#f7f0e4', '#493424', '#6d5947', '#fffaf0', '#d5c1a8',
              '#654c35', '#fffaf0', '#785a40', '#eadbc6', '#e9d3af', '#f8f0e2', '#debf8a'),
    'emerald': ('#16382d', '#eaf6ed', '#104c39', '#456454', '#f8fdf9', '#b3cfbd',
                '#08654b', '#ffffff', '#14765a', '#d9eddf', '#bde5ce', '#eff8f1', '#86cfa9'),
    'blue': ('#1a3547', '#edf7fc', '#134968', '#476575', '#fbfdff', '#afcbdc',
             '#17658a', '#ffffff', '#2679a0', '#d9edf7', '#bddfee', '#eef7fb', '#8ec9e4'),
    'dark': ('#ebedf0', '#222429', '#fafafa', '#c0c5ce', '#2c2f36', '#525966',
             '#426483', '#ffffff', '#4c6f90', '#393e48', '#4a5261', '#323640', '#426784'),
}


def theme_style(theme):
    if theme == 'system':
        return ''
    colors = THEME_COLORS.get(theme, THEME_COLORS['ivory'])
    return STYLE_TEMPLATE.substitute(dict(zip(THEME_FIELDS, colors, strict=True)))


STYLE = theme_style('ivory')

BUTTON_TIPS = {
    'Помощь': 'Открыть иллюстрированное руководство (F1).',
    'Оформление…': 'Выбрать цветовую палитру программы.',
    'Сменить пользователя': 'Вернуться к выбору пользователя.',
    'Продолжить': 'Войти под выбранным пользователем.',
    'Добавить пользователя': 'Зарегистрировать преподавателя или студента.',
    'Создать предмет': 'Добавить предмет с собственным банком вопросов.',
    'Импорт банка': 'Открыть защищённый банк вопросов из файла .mtbank.',
    'Настройки…': 'Сменить пароль для банков или для разблокировки теста.',
    'Открыть предмет': 'Открыть темы и вопросы выбранного предмета.',
    'Удалить предмет…': 'Удалить выбранный предмет, его вопросы и результаты.',
    '← Мои предметы': 'Вернуться в кабинет преподавателя.',
    'Настройки': 'Изменить время, количество вопросов и число попыток.',
    'Экспорт банка': 'Сохранить банк в защищённый паролем файл .mtbank.',
    'Отчёты': 'Посмотреть результаты тестирования по этому предмету.',
    'Добавить тему': 'Создать тему в текущем предмете.',
    'Переименовать тему': 'Изменить название выбранной темы.',
    'Удалить тему': 'Удалить выбранную тему и её вопросы.',
    'Добавить вопрос': 'Открыть редактор нового вопроса.',
    'Изменить': 'Открыть редактор выбранного вопроса.',
    'Удалить': 'Удалить выделенные вопросы после подтверждения.',
    'GIFT → в тему': 'Импортировать вопросы из файла GIFT в выбранную тему.',
    'Дублировать вопрос': 'Создать копию выбранного вопроса в той же теме.',
    'Копировать': 'Запомнить выделенные вопросы для вставки в другую тему.',
    'Вставить в тему': 'Добавить копии вопросов в выбранную тему.',
    'Вставить из буфера': 'Вставить скопированное изображение из буфера обмена.',
    'Загрузить изображение с метками': 'Выбрать файл с размеченным изображением.',
    '← К предмету': 'Вернуться к темам и вопросам предмета.',
    'Подробнее': 'Открыть подробности проверки ответов выбранного студента.',
    'Изменить запись': 'Открыть редактирование выбранной записи отчёта.',
    'Удалить выбранные…': 'Удалить выделенные отчёты после подтверждения.',
    'Сохранить .mtreport': 'Выгрузить отчёты в защищённый файл .mtreport.',
    'Открыть .mtreport': 'Прочитать защищённый файл отчётов этого предмета.',
    'CSV': 'Сохранить таблицу результатов в файл CSV.',
    'Начать тест': 'Начать попытку по выбранным темам.',
    'Разблокировать': 'Ввести пароль разблокировки владельца предмета.',
    'Покинуть окно…': 'Свернуть окно с блокировкой теста после подтверждения.',
    'Увеличить изображение': 'Открыть рисунок в полном размере.',
    '← Назад': 'Перейти к предыдущему вопросу.',
    'Далее →': 'Перейти к следующему вопросу.',
    'Завершить тест': 'Открыть подтверждение завершения попытки.',
    'Закрыть изображение': 'Вернуться к вопросу.',
    'Отчёт для студента': 'Посмотреть вопросы, на которые дан неверный ответ.',
    'К выбору предмета': 'Вернуться к выбору предмета и тем.',
    'Закрыть': 'Закрыть текущее окно.',
}


def button(text, fn, secondary=False, *, tip=None):
    b=QPushButton(text); b.clicked.connect(lambda: guarded(fn));
    b.setToolTip(tip or BUTTON_TIPS[text])
    if secondary: b.setObjectName('secondary')
    return b

def guarded(fn):
    try: return fn()
    except (UserError, OSError, ValueError) as e: QMessageBox.warning(QApplication.activeWindow(),'МикроТест',str(e))
    except Exception:
        logging.exception('Ошибка операции')
        QMessageBox.warning(QApplication.activeWindow(),'МикроТест','Не удалось выполнить операцию. Подробности в microtest.log каталога данных.')

def ask_password(parent, title, label='Пароль:'):
    value,ok=QInputDialog.getText(parent,title,label,QLineEdit.EchoMode.Password)
    return value if ok else None

def confirm(parent, text):
    return QMessageBox.question(parent,'Подтверждение',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

def label(text, name=None):
    w=QLabel(text); w.setWordWrap(True); w.setTextFormat(Qt.TextFormat.PlainText)
    if name: w.setObjectName(name)
    return w

def dialog_buttons(d, layout):
    bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
    bb.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить')
    bb.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    bb.button(QDialogButtonBox.StandardButton.Save).setToolTip('Сохранить данные из этой формы.')
    bb.button(QDialogButtonBox.StandardButton.Cancel).setToolTip('Закрыть форму без сохранения.')
    bb.accepted.connect(lambda: guarded(d.validate_accept)); bb.rejected.connect(d.reject); layout.addWidget(bb)


class NewUser(QDialog):
    def __init__(self,parent):
        super().__init__(parent); self.setWindowTitle('Новый пользователь'); self.setMinimumWidth(520)
        lay=QVBoxLayout(self); lay.addWidget(label('Новый пользователь','title')); form=QFormLayout(); lay.addLayout(form)
        self.name=QLineEdit(); self.name.setPlaceholderText('Фамилия Имя Отчество'); form.addRow('Ф.И.О.',self.name)
        self.role=QComboBox(); self.role.addItem('Студент','student'); self.role.addItem('Преподаватель','teacher'); form.addRow('Роль',self.role)
        self.p1=QLineEdit(); self.p2=QLineEdit(); self.u1=QLineEdit(); self.u2=QLineEdit()
        for title,w in [('Пароль банков',self.p1),('Повтор пароля банков',self.p2),('Пароль разблокировки',self.u1),('Повтор разблокировки',self.u2)]:
            w.setEchoMode(QLineEdit.EchoMode.Password); form.addRow(title,w)
        self.tip=label('Для преподавателя нужны два разных пароля, от 8 символов. Сохраните их: восстановления нет.','subtitle'); lay.addWidget(self.tip)
        self.role.currentIndexChanged.connect(self.toggle); self.toggle(); dialog_buttons(self,lay)
    def toggle(self):
        for w in (self.p1,self.p2,self.u1,self.u2): w.setEnabled(self.role.currentData()=='teacher')
    def validate_accept(self):
        if not self.name.text().strip(): raise UserError('Введите Ф.И.О.')
        if self.role.currentData()=='teacher':
            if self.p1.text()!=self.p2.text() or self.u1.text()!=self.u2.text(): raise UserError('Повторные пароли не совпадают.')
            if min(len(self.p1.text()),len(self.u1.text()))<8: raise UserError('Пароли должны содержать не менее 8 символов.')
            if self.p1.text()==self.u1.text(): raise UserError('Пароли должны различаться.')
        self.accept()


class Settings(QDialog):
    def __init__(self,parent,bank):
        super().__init__(parent); self.setWindowTitle('Настройки предмета'); self.setMinimumWidth(480)
        lay=QVBoxLayout(self); form=QFormLayout(); lay.addLayout(form)
        self.name=QLineEdit(bank['name']); form.addRow('Название',self.name)
        self.minutes=QSpinBox(); self.minutes.setRange(1,600); self.minutes.setValue(bank['minutes']); form.addRow('Время, минут',self.minutes)
        self.count=QSpinBox(); self.count.setRange(1,500); self.count.setValue(bank['count']); form.addRow('Количество вопросов',self.count)
        self.attempts=QSpinBox(); self.attempts.setRange(1,100); self.attempts.setValue(bank['attempts']); form.addRow('Попыток на студента',self.attempts)
        self.student_report = QCheckBox('Показывать кнопку «Отчёт для студента» после теста')
        self.student_report.setChecked(bank.get('student_report', False))
        form.addRow(self.student_report)
        lay.addWidget(label('Начатая попытка учитывается даже после закрытия программы. Новые настройки применяются к следующим тестам.','subtitle')); dialog_buttons(self,lay)
    def validate_accept(self):
        if not self.name.text().strip(): raise UserError('Введите название.')
        self.accept()


class TeacherSettings(QDialog):
    def __init__(self, parent, store, user):
        super().__init__(parent)
        self.store, self.user = store, user
        self.setWindowTitle('Настройки преподавателя')
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.addWidget(label('Смена пароля', 'title'))
        form = QFormLayout()
        layout.addLayout(form)
        self.kind = QComboBox()
        self.kind.addItem('Для входа и работы с банками', 'bank')
        self.kind.addItem('Для разблокировки теста', 'unlock')
        form.addRow('Какой пароль сменить', self.kind)
        self.current, self.new, self.repeat = QLineEdit(), QLineEdit(), QLineEdit()
        for title, field in (
            ('Текущий пароль', self.current),
            ('Новый пароль', self.new),
            ('Повтор нового пароля', self.repeat),
        ):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(title, field)
        layout.addWidget(label('Новый пароль должен содержать не менее 8 символов.', 'subtitle'))
        self.kind.currentIndexChanged.connect(self.clear_passwords)
        self.finished.connect(self.clear_passwords)
        self.current.setFocus()
        dialog_buttons(self, layout)

    def clear_passwords(self):
        for field in (self.current, self.new, self.repeat):
            field.clear()

    def validate_accept(self):
        if self.new.text() != self.repeat.text():
            raise UserError('Новый пароль и его повтор не совпадают.')
        self.store.change_teacher_password(self.user, self.kind.currentData(),
                                           self.current.text(), self.new.text())
        self.accept()


class QuestionEditor(QDialog):
    def __init__(self,parent,topics,q=None):
        super().__init__(parent); self.setWindowTitle('Редактор вопроса'); self.resize(780,680)
        self.original=q; self.images=['']*4; self.marked_image=''
        lay=QVBoxLayout(self); form=QFormLayout(); lay.addLayout(form)
        self.topic=QComboBox(); self.topic.addItems(topics); form.addRow('Тема',self.topic)
        self.kind=QComboBox()
        for text,k in [('Один правильный вариант','choice'),('Пропущенное слово','word'),('Четыре рисунка','images'),('Маркированное изображение (Labeled image)','labeled'),('Множественный выбор','multiple')]: self.kind.addItem(text,k)
        form.addRow('Тип',self.kind)
        self.text=QTextEdit(); self.text.setAcceptRichText(False); self.text.setMaximumHeight(130); self.text.setPlaceholderText('Текст вопроса; пропуск можно обозначить ____'); form.addRow('Вопрос',self.text)
        self.pages=QStackedWidget(); lay.addWidget(self.pages)
        page=QWidget(); f=QFormLayout(page); self.options=[]
        self.correct=QComboBox()
        for i in range(6):
            w=QLineEdit(); self.options.append(w); f.addRow(f'Вариант {i+1}',w); self.correct.addItem(str(i+1),i)
        f.addRow('Правильный вариант',self.correct); f.addRow(label('Минимум два варианта. Пустые строки пропускаются.','subtitle')); self.pages.addWidget(page)
        page=QWidget(); f=QVBoxLayout(page); f.addWidget(label('Допустимые ответы — по одному на строке. Регистр и лишние пробелы не учитываются.'))
        self.answers=QTextEdit(); self.answers.setAcceptRichText(False); f.addWidget(self.answers); self.pages.addWidget(page)
        page=QWidget(); grid=QGridLayout(page); self.image_labels=[]; self.image_correct=QComboBox()
        for i in range(4):
            box=QVBoxLayout(); preview=QLabel('Рисунок не выбран'); preview.setAlignment(Qt.AlignmentFlag.AlignCenter); preview.setMinimumHeight(100)
            self.image_labels.append(preview)
            box.addWidget(preview)
            actions=QHBoxLayout()
            actions.addWidget(button(f'Выбрать рисунок {i+1}', lambda i=i:self.pick_image(i), True,
                                     tip=f'Загрузить изображение для варианта {i+1}.'))
            actions.addWidget(button('Вставить из буфера',lambda i=i:self.paste_image(i),True))
            box.addLayout(actions)
            grid.addLayout(box,i//2,i%2)
            self.image_correct.addItem(str(i+1),i)
        grid.addWidget(label('Правильный рисунок'),2,0); grid.addWidget(self.image_correct,2,1); self.pages.addWidget(page)
        page=QScrollArea(); page.setWidgetResizable(True); body=QWidget(); f=QFormLayout(body)
        f.addRow(label('Загрузите рисунок, на котором уже нанесены метки (например, А, Б, В или 1, 2, 3). Введите метки в список ниже.','subtitle'))
        self.marked_preview=QLabel('Изображение не выбрано'); self.marked_preview.setAlignment(Qt.AlignmentFlag.AlignCenter); f.addRow(self.marked_preview)
        actions=QHBoxLayout()
        actions.addWidget(button('Загрузить изображение с метками',self.pick_marked_image,True))
        actions.addWidget(button('Вставить из буфера',self.paste_image,True))
        f.addRow(actions)
        self.marked_options=[]; self.marked_correct=QComboBox()
        for i in range(12):
            w=QLineEdit(); w.setPlaceholderText('Например: А'); self.marked_options.append(w); f.addRow(f'Метка {i+1}',w); self.marked_correct.addItem(f'Метка {i+1}',i)
        f.addRow('Правильная метка',self.marked_correct); f.addRow(label('От 2 до 12 меток. Пустые строки пропускаются. Порядок ответов у студента будет случайным.','subtitle'))
        page.setWidget(body); self.pages.addWidget(page)
        multiple_page = QScrollArea()
        multiple_page.setWidgetResizable(True)
        multiple_body = QWidget()
        multiple_form = QFormLayout(multiple_body)
        multiple_form.addRow(label('Заполните варианты и отметьте все правильные галочками. Нужно не менее двух правильных вариантов.', 'subtitle'))
        self.multiple_options = []
        for index in range(12):
            field = QLineEdit()
            checkbox = QCheckBox('Правильный')
            row = QHBoxLayout()
            row.addWidget(field)
            row.addWidget(checkbox)
            multiple_form.addRow(f'Вариант {index + 1}', row)
            self.multiple_options.append((field, checkbox))
        multiple_page.setWidget(multiple_body)
        self.pages.addWidget(multiple_page)
        self.kind.currentIndexChanged.connect(self.pages.setCurrentIndex)
        if q:
            self.topic.setCurrentText(q['topic']); self.kind.setCurrentIndex(self.kind.findData(q['kind'])); self.text.setPlainText(q['text'])
            if q['kind']=='word': self.answers.setPlainText('\n'.join(q['answers']))
            elif q['kind']=='multiple':
                for (field, checkbox), option in zip(self.multiple_options, q['options']):
                    field.setText(option['text'])
                    checkbox.setChecked(option['id'] in q['correct'])
            elif q['kind']=='labeled':
                self.marked_image=q['image']; self.show_marked_image()
                for i,o in enumerate(q['options']):
                    self.marked_options[i].setText(o['text'])
                    if o['id']==q['correct']:self.marked_correct.setCurrentIndex(i)
            else:
                if q['kind']=='choice' and len(q['options'])>6:
                    for i in range(6,len(q['options'])):
                        w=QLineEdit(); self.options.append(w); self.pages.widget(0).layout().insertRow(i,f'Вариант {i+1}',w); self.correct.addItem(str(i+1),i)
                for i,o in enumerate(q['options']):
                    if q['kind']=='choice': self.options[i].setText(o['text'])
                    else: self.images[i]=o['image']; self.show_image(i)
                    if o['id']==q['correct']: (self.correct if q['kind']=='choice' else self.image_correct).setCurrentIndex(i)
        dialog_buttons(self,lay)
    def pick_image(self,i):
        path,_=QFileDialog.getOpenFileName(self,'Выбор рисунка','','Рисунки (*.png *.jpg *.jpeg *.webp *.bmp)')
        if not path:return
        pix=QPixmap(path)
        if pix.isNull():raise UserError('Не удалось прочитать рисунок.')
        if Path(path).stat().st_size>8*1024*1024:raise UserError('Рисунок должен быть меньше 8 МБ.')
        self.set_question_image(pix,i)
    def pick_marked_image(self):
        path,_=QFileDialog.getOpenFileName(self,'Изображение с нанесёнными метками','','Рисунки (*.png *.jpg *.jpeg *.webp *.bmp)')
        if not path:return
        if Path(path).stat().st_size>8*1024*1024:raise UserError('Рисунок должен быть меньше 8 МБ.')
        pix=QPixmap(path)
        if pix.isNull():raise UserError('Не удалось прочитать рисунок.')
        self.set_question_image(pix)
    def paste_image(self, index=None):
        pixmap=QApplication.clipboard().pixmap()
        if pixmap.isNull():
            raise UserError('В буфере обмена нет изображения. Скопируйте рисунок или снимок экрана.')
        self.set_question_image(pixmap,index)
    def set_question_image(self, pixmap, index=None):
        # File uploads and clipboard images share the same stored PNG format.
        max_size=2400 if index is None else 1200
        if index is not None or max(pixmap.width(),pixmap.height())>max_size:
            pixmap=pixmap.scaled(max_size,max_size,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        buffer=QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not pixmap.save(buffer,'PNG'):
            raise UserError('Не удалось сохранить изображение.')
        encoded_image=base64.b64encode(bytes(buffer.data())).decode('ascii')
        if index is None:
            self.marked_image=encoded_image
            self.show_marked_image()
        else:
            self.images[index]=encoded_image
            self.show_image(index)
    def show_marked_image(self):
        pix=QPixmap(); pix.loadFromData(base64.b64decode(self.marked_image))
        self.marked_preview.setPixmap(pix.scaled(580,230,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    def show_image(self,i):
        pix=QPixmap(); pix.loadFromData(base64.b64decode(self.images[i])); self.image_labels[i].setPixmap(pix.scaled(260,135,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    @staticmethod
    def question_content(question):
        options = question.get('options', [])
        return (
            question['kind'], question['topic'], question['text'].strip(),
            tuple(answer.strip() for answer in question.get('answers', [])),
            question.get('image'),
            tuple((option.get('text', '').strip(), option.get('image'),
                   option['id'] in correct_options(question)) for option in options),
        )

    def validate_accept(self):
        kind=self.kind.currentData(); q={'id':self.original['id'] if self.original else uid(),'topic':self.topic.currentText(),'kind':kind,'text':self.text.toPlainText().strip()}
        if kind=='word': q['answers']=[x.strip() for x in self.answers.toPlainText().splitlines() if x.strip()]
        elif kind == 'multiple':
            q['options'] = []
            q['correct'] = []
            for field, checkbox in self.multiple_options:
                value = field.text().strip()
                if not value:
                    if checkbox.isChecked():
                        raise UserError('Заполните текст отмеченного варианта.')
                    continue
                option_id = uid()
                q['options'].append({'id': option_id, 'text': value})
                if checkbox.isChecked():
                    q['correct'].append(option_id)
        elif kind=='labeled':
            q['image']=self.marked_image; q['options']=[]
            for i,w in enumerate(self.marked_options):
                value=w.text().strip()
                if not value:continue
                o={'id':uid(),'text':value}; q['options'].append(o)
                if i==self.marked_correct.currentIndex():q['correct']=o['id']
        else:
            q['options']=[]; correct=(self.correct if kind=='choice' else self.image_correct).currentIndex()
            for i,value in enumerate([w.text().strip() for w in self.options] if kind=='choice' else self.images):
                if not value:continue
                o={'id':uid(), 'text' if kind=='choice' else 'image':value}; q['options'].append(o)
                if i==correct:q['correct']=o['id']
        validate_question(q)
        if self.original and self.original.get('is_copy'):
            if self.question_content(q) == self.question_content(self.original):
                q = self.original
        self.result_question = q
        self.accept()


class BackgroundOperation(QThread):
    progress = pyqtSignal(str, int)

    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation(self.progress.emit)
        except Exception as error:
            self.error = error


class OperationProgress(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle('МикроТест')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label(title, 'title'))
        self.detail = label('Подготавливаем данные…', 'subtitle')
        layout.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)

    def update_progress(self, stage, percent):
        self.detail.setText(stage)
        self.bar.setRange(0, 0 if percent < 0 else 100)
        if percent >= 0:
            self.bar.setValue(percent)

    def reject(self):
        # An operation must finish before the user can close this window.
        pass


class ReportDetailsDialog(QDialog):
    def __init__(self, parent, expires_at):
        super().__init__(parent)
        self.expires_at = expires_at
        self.expiry_timer = QTimer(self)
        self.expiry_timer.setInterval(1000)
        self.expiry_timer.timeout.connect(self.check_expiry)
        self.finished.connect(self.expiry_timer.stop)

    def check_expiry(self):
        if time.time() >= self.expires_at:
            self.reject()

    def exec(self):
        self.expiry_timer.start()
        try:
            return super().exec()
        finally:
            self.expiry_timer.stop()


class HelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Помощь — МикроТест')
        self.setMinimumSize(940, 520)
        self.resize(1060, 760)
        directory = ASSETS / 'help'
        guide = (directory / 'guide.html').read_text(encoding='utf-8')
        self.sections = re.findall(r'<h1>([^<]+)</h1>(.*?)(?=<h1>|\Z)', guide, re.DOTALL)
        if not self.sections:
            raise UserError('Руководство не содержит разделов.')

        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row, 1)
        navigation = QListWidget()
        navigation.setAccessibleName('Разделы помощи')
        navigation.setFixedWidth(236)
        navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        navigation.setWordWrap(True)
        navigation.addItems([title for title, _ in self.sections])
        row.addWidget(navigation)
        self.reader = QTextBrowser()
        self.reader.setAccessibleName('Текст руководства')
        self.reader.setSearchPaths([str(directory)])
        self.reader.setOpenLinks(False)
        row.addWidget(self.reader, 1)
        layout.addWidget(button('Закрыть', self.accept, True), alignment=Qt.AlignmentFlag.AlignRight)
        navigation.currentRowChanged.connect(self.show_section)
        navigation.setCurrentRow(0)
        navigation.setFocus()

    def show_section(self, index):
        if index >= 0:
            title, body = self.sections[index]
            self.reader.setHtml(f'<h1>{title}</h1>{body}')
            self.reader.verticalScrollBar().setValue(0)


class MainWindow(QMainWindow):
    def __init__(self,store):
        super().__init__(); self.store=store; self.user=None; self.key=None; self.bank=None; self.exam=None; self.locked=False; self.rendering=False; self.unlock_dialog=False
        self.setWindowTitle('МикроТест — система тестирования студентов'); self.setWindowIcon(QIcon(str(ASSETS/'icon.png'))); self.resize(1200,800); self.setMinimumSize(940,680)
        self.timer=QTimer(self); self.timer.setInterval(500); self.timer.timeout.connect(lambda:guarded(self.tick))
        QApplication.instance().applicationStateChanged.connect(self.app_state)
        QApplication.instance().installEventFilter(self)
        self.operation_active = False
        self.help_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F1), self)
        self.help_shortcut.activated.connect(lambda: guarded(self.show_help))
        self.appearance = QSettings(str(store.path / 'appearance.ini'), QSettings.Format.IniFormat)
        self.setStyleSheet(theme_style(self.appearance.value('theme', 'ivory')))
        self.login_screen()

    def run_bank_operation(self, title, operation):
        def work(progress):
            store = Store(self.store.path)
            try:
                return operation(store, progress)
            finally:
                store.db.close()
        return self.run_operation(title, work)

    def run_operation(self, title, operation):
        worker = BackgroundOperation(operation, self)
        dialog = OperationProgress(self, title) if title else None
        delay = QTimer(self)
        loop = QEventLoop()
        if dialog:
            delay.setSingleShot(True)
            delay.timeout.connect(dialog.show)
            worker.progress.connect(dialog.update_progress)
        worker.finished.connect(loop.quit)
        self.operation_active = True
        self.setEnabled(False)
        try:
            if dialog:
                delay.start(350)
            worker.start()
            loop.exec()
        finally:
            delay.stop()
            worker.wait()
            delay.deleteLater()
            if dialog:
                dialog.hide()
                dialog.deleteLater()
            self.setEnabled(True)
            self.operation_active = False
            worker.deleteLater()
        if worker.error is not None:
            raise worker.error
        return worker.result

    def startup_update(self):
        try:
            target = updater.installation()
            if target is None or not self.run_operation(None, lambda _: updater.online()):
                return False
            settings = QSettings(str(self.store.path / 'updates.ini'), QSettings.Format.IniFormat)
            if not settings.value('automatic', False, type=bool):
                dialog = QMessageBox(self)
                dialog.setWindowTitle('Обновление МикроТест')
                dialog.setText('Проверить наличие обновления на GitHub?')
                yes = dialog.addButton('Да', QMessageBox.ButtonRole.AcceptRole)
                later = dialog.addButton('Позже', QMessageBox.ButtonRole.RejectRole)
                automatic = dialog.addButton('Проверять и устанавливать обновления автоматически',
                                             QMessageBox.ButtonRole.ActionRole)
                yes.setToolTip('Проверить и установить доступное обновление.')
                later.setToolTip('Отложить проверку до следующего запуска.')
                automatic.setToolTip('Сохранить автоматическую проверку и установку при запуске.')
                dialog.setDefaultButton(later)
                dialog.setEscapeButton(later)
                dialog.exec()
                choice = dialog.clickedButton()
                dialog.deleteLater()
                if choice == automatic:
                    settings.setValue('automatic', True)
                    settings.sync()
                    if settings.status() != QSettings.Status.NoError:
                        raise updater.UpdateError('Не удалось сохранить режим автообновления.')
                elif choice != yes:
                    return False

            def update(progress):
                progress('Проверяем версии на GitHub…', -1)
                release = updater.latest_release(target)
                if release:
                    updater.install_release(target, release, progress)
                return release

            release = self.run_operation('Обновление МикроТест', update)
        except updater.UpdateError as error:
            QMessageBox.warning(self, 'Обновление МикроТест', str(error))
            return False
        except Exception:
            logging.exception('Ошибка обновления МикроТест')
            QMessageBox.warning(self, 'Обновление МикроТест',
                                'Не удалось проверить или установить обновление. Подробности в microtest.log.')
            return False
        if release is None:
            QMessageBox.information(self, 'Обновление МикроТест', 'У вас установлена последняя версия.')
            return False
        return True
    def base(self,title,subtitle='',back=None):
        w=QWidget(); lay=QVBoxLayout(w); lay.setContentsMargins(30,24,30,24); lay.setSpacing(16)
        header=QHBoxLayout(); ico=QLabel(); ico.setPixmap(QPixmap(str(ASSETS/'icon.png')).scaled(48,48,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); header.addWidget(ico)
        col=QVBoxLayout(); col.addWidget(label(title,'title')); col.addWidget(label(subtitle,'subtitle')); header.addLayout(col,1)
        if self.exam is None:
            header.addWidget(button('Помощь', self.show_help, True))
            header.addWidget(button('Оформление…', self.choose_theme, True))
        if back: header.addWidget(button('Сменить пользователя',back,True))
        lay.addLayout(header); self.setCentralWidget(w); return lay

    def show_help(self):
        if self.exam or self.operation_active:
            return
        dialog = HelpDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def choose_theme(self):
        theme = self.appearance.value('theme', 'ivory')
        identifiers = list(THEME_LABELS)
        current = identifiers.index(theme) if theme in identifiers else 0
        name, accepted = QInputDialog.getItem(
            self, 'Оформление', 'Цветовая палитра', list(THEME_LABELS.values()), current, False
        )
        if not accepted:
            return
        theme = next(key for key, value in THEME_LABELS.items() if value == name)
        self.appearance.setValue('theme', theme)
        self.appearance.sync()
        # Keep live restyling within this window and its dialogs. Restyling the
        # application would also visit Qt's cache of widgets from closed pages.
        self.setStyleSheet(theme_style(theme))

    def login_screen(self):
        self.user=None; self.key=None; self.bank=None; self.exam=None
        self.copied_questions = []
        lay=self.base('Добро пожаловать в МикроТест','Приднестровский государственный университет им. Т. Г. Шевченко')
        row=QHBoxLayout(); hero=QLabel(); hero.setAlignment(Qt.AlignmentFlag.AlignCenter); hero.setPixmap(QPixmap(str(ASSETS/'splash.png')).scaled(650,590,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); row.addWidget(hero,3)
        card=QFrame(); card.setObjectName('card'); form=QVBoxLayout(card); form.setContentsMargins(28,30,28,30); form.addStretch(); form.addWidget(label('Вход в систему','title')); form.addWidget(label('Выберите пользователя или создайте новый профиль.','subtitle'))
        self.user_combo=QComboBox()
        for u in self.store.users():self.user_combo.addItem(f'{u["name"]} · {"преподаватель" if u["role"]=="teacher" else "студент"}',u)
        form.addWidget(self.user_combo); form.addWidget(button('Продолжить',self.login)); form.addWidget(button('Добавить пользователя',self.add_user,True)); form.addStretch(); row.addWidget(card,2); lay.addLayout(row)
        lay.addWidget(label('Автономная система • Банки вопросов • Защищённые отчёты','subtitle'))
    def add_user(self):
        d=NewUser(self)
        if d.exec():
            u=self.store.create_user(d.name.text(),d.role.currentData(),d.p1.text(),d.u1.text()); self.login_screen()
            for i in range(self.user_combo.count()):
                if self.user_combo.itemData(i)['id']==u['id']:self.user_combo.setCurrentIndex(i)
    def login(self):
        user=self.user_combo.currentData()
        if not user:raise UserError('Сначала добавьте пользователя.')
        key=None
        if user['role']=='teacher':
            p=ask_password(self,'Доступ преподавателя','Пароль для работы с банками:')
            if p is None:return
            key=self.store.login(user,p)
        self.user=user; self.key=key
        if user['role']=='teacher':self.teacher_screen()
        else:
            pending=[s for s in self.store.sessions(user['id']) if s['status']!='finished']
            if pending:
                self.exam=pending[0]; self.lock_exam('Повторный запуск незавершённого теста'); self.show_exam(); self.showFullScreen(); self.timer.start()
            else:self.student_screen()
    def teacher_screen(self):
        self.bank=None; lay=self.base('Кабинет преподавателя',self.user['name']+' · доступны только ваши предметы',self.login_screen)
        bar=QHBoxLayout(); bar.addWidget(button('Создать предмет',self.new_subject)); bar.addWidget(button('Импорт банка',self.import_bank,True))
        bar.addWidget(button('Настройки…', self.teacher_settings, True))
        bar.addStretch(); lay.addLayout(bar)
        self.bank_list=QListWidget(); self.bank_list.itemDoubleClicked.connect(lambda _:guarded(self.open_subject))
        for b in self.store.banks(self.user['id']):
            item=QListWidgetItem(f'{b["name"]}\n{len(b["topics"])} тем · {b["count"]} вопросов · {b["minutes"]} мин · попыток: {b["attempts"]}'); item.setData(Qt.ItemDataRole.UserRole,b['id'])
            item.setData(Qt.ItemDataRole.UserRole + 1, b['name'])
            self.bank_list.addItem(item)
        lay.addWidget(self.bank_list)
        actions = QHBoxLayout()
        actions.addWidget(button('Открыть предмет', self.open_subject))
        delete = button('Удалить предмет…', self.delete_subject, True)
        delete.setEnabled(False)
        self.bank_list.currentItemChanged.connect(lambda current, _: delete.setEnabled(current is not None))
        actions.addWidget(delete)
        lay.addLayout(actions)

    def teacher_settings(self):
        dialog = TeacherSettings(self, self.store, self.user)
        accepted = dialog.exec()
        dialog.deleteLater()
        if accepted:
            QMessageBox.information(self, 'Настройки преподавателя', 'Пароль изменён.')

    def delete_subject(self):
        item = self.bank_list.currentItem()
        if item is None:
            return
        bank_id = item.data(Qt.ItemDataRole.UserRole)
        name = item.data(Qt.ItemDataRole.UserRole + 1)
        if not confirm(self, f'Удалить предмет «{name}»?\n\n'
                       'Будут удалены все темы, вопросы, отчёты и попытки по этому предмету, '
                       'включая незавершённые. Отменить удаление нельзя.'):
            return
        password = ask_password(self, 'Удаление предмета', 'Пароль для работы с банками:')
        if password is None:
            return
        self.run_bank_operation(
            'Удаляем предмет', lambda store, _: store.delete_bank(bank_id, self.user, password)
        )
        self.copied_questions.clear()
        self.teacher_screen()
        self.statusBar().showMessage(f'Предмет «{name}» удалён.', 5000)

    def new_subject(self):
        name,ok=QInputDialog.getText(self,'Новый предмет','Название предмета:')
        if ok:self.bank=self.store.new_bank(name,self.user,self.key); self.subject_screen()
    def open_subject(self):
        item=self.bank_list.currentItem()
        if item:
            bank_id = item.data(Qt.ItemDataRole.UserRole)
            self.bank = self.run_bank_operation(
                'Открываем банк', lambda store, _: store.load_bank(bank_id, self.user, self.key)
            )
            self.subject_screen()
    def import_bank(self):
        path,_=QFileDialog.getOpenFileName(self,'Импорт банка','','Банк МикроТест (*.mtbank)')
        if not path:return
        p=ask_password(self,'Импорт банка','Пароль файла банка:')
        if p is not None:
            self.bank = self.run_bank_operation(
                'Импорт банка', lambda store, progress: store.import_bank(path, p, self.user, self.key, progress)
            )
            self.subject_screen()

    def persist(self, bank=None):
        bank = self.bank if bank is None else bank
        self.run_bank_operation('Сохраняем банк', lambda store, _: store.save_bank(bank, self.user, self.key))
        self.bank = bank
    def subject_screen(self):
        lay=self.base(self.bank['name'],f'{self.user["name"]} · {len(self.bank["questions"])} вопросов · {self.bank["minutes"]} мин · {self.bank["count"]} в тесте')
        bar=QHBoxLayout()
        for title,fn in [('← Мои предметы',self.teacher_screen),('Настройки',self.settings),('Экспорт банка',self.export_bank),('Отчёты',self.reports)]:bar.addWidget(button(title,fn,True))
        bar.addStretch(); lay.addLayout(bar)
        row=QHBoxLayout(); left=QVBoxLayout(); left.addWidget(label('Темы','title')); self.topic_list=QListWidget(); self.topic_list.addItem('Все темы'); self.topic_list.addItems(self.bank['topics']); self.topic_list.setCurrentRow(0); self.topic_list.currentRowChanged.connect(self.refresh_questions); left.addWidget(self.topic_list)
        left.addWidget(button('Добавить тему',self.add_topic,True)); left.addWidget(button('Переименовать тему',self.rename_topic,True)); left.addWidget(button('Удалить тему',self.delete_topic,True)); row.addLayout(left,1)
        right=QVBoxLayout(); self.question_list=QListWidget(); self.question_list.itemDoubleClicked.connect(lambda _:guarded(self.edit_question)); right.addWidget(self.question_list)
        self.question_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.question_list.setToolTip('Ctrl — выделить отдельные вопросы. Shift — выделить диапазон.')
        bar=QHBoxLayout()
        for title,fn in [('Добавить вопрос',self.add_question),('Изменить',self.edit_question),('Удалить',self.delete_question),('GIFT → в тему',self.import_gift)]:bar.addWidget(button(title,fn,True))
        right.addLayout(bar)
        copy_bar = QHBoxLayout()
        copy_bar.addWidget(button('Дублировать вопрос', self.duplicate_question, True))
        copy_bar.addWidget(button('Копировать', self.copy_questions, True))
        copy_bar.addWidget(button('Вставить в тему', self.paste_question, True))
        copy_bar.addStretch()
        right.addLayout(copy_bar)
        row.addLayout(right,3); lay.addLayout(row); self.refresh_questions()
    def refresh_questions(self,*_):
        if not hasattr(self,'question_list'):return
        self.question_list.clear(); selected=self.topic_list.currentItem(); topic=selected.text() if selected and self.topic_list.currentRow()>0 else None
        names={'choice':'Выбор ответа','word':'Пропущенное слово','images':'Рисунки','labeled':'Маркированное изображение','multiple':'Множественный выбор'}
        for q in self.bank['questions']:
            if topic and q['topic']!=topic:continue
            marker = ' · Копия' if q.get('is_copy') else ''
            item=QListWidgetItem(f'{q["text"][:160]}\n{q["topic"]} · {names[q["kind"]]}{marker}'); item.setData(Qt.ItemDataRole.UserRole,q['id']); self.question_list.addItem(item)
    def settings(self):
        d=Settings(self,self.bank)
        if d.exec():
            for k,v in [('name',d.name.text().strip()),('minutes',d.minutes.value()),('count',d.count.value()),('attempts',d.attempts.value()),('student_report',d.student_report.isChecked())]:self.bank[k]=v
            self.persist(); self.subject_screen()
    def add_topic(self):
        name,ok=QInputDialog.getText(self,'Новая тема','Название темы:'); name=name.strip()
        if ok and name:
            if name in self.bank['topics']:raise UserError('Такая тема уже есть.')
            self.bank['topics'].append(name); self.persist(); self.subject_screen()
    def selected_topic(self):
        i=self.topic_list.currentRow()
        if i<=0:raise UserError('Выберите конкретную тему.')
        return self.topic_list.currentItem().text()
    def rename_topic(self):
        old=self.selected_topic(); name,ok=QInputDialog.getText(self,'Переименование','Название:',text=old); name=name.strip()
        if ok and name and name!=old:
            if name in self.bank['topics']:raise UserError('Такая тема уже есть.')
            self.bank['topics'][self.bank['topics'].index(old)]=name
            for q in self.bank['questions']:
                if q['topic']==old:q['topic']=name
            self.persist(); self.subject_screen()
    def delete_topic(self):
        topic=self.selected_topic()
        if confirm(self,f'Удалить тему «{topic}» и все её вопросы?'):
            self.bank['topics'].remove(topic); self.bank['questions']=[q for q in self.bank['questions'] if q['topic']!=topic]; self.persist(); self.subject_screen()
    def add_question(self):
        if not self.bank['topics']:raise UserError('Сначала добавьте тему.')
        d=QuestionEditor(self,self.bank['topics'])
        if self.topic_list.currentRow()>0:d.topic.setCurrentText(self.topic_list.currentItem().text())
        if d.exec():self.bank['questions'].append(d.result_question); self.persist(); self.refresh_questions()
    def selected_question(self):
        item=self.question_list.currentItem()
        return next((q for q in self.bank['questions'] if item and q['id']==item.data(Qt.ItemDataRole.UserRole)),None)

    def selected_questions(self):
        selected_ids = {
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.question_list.selectedItems()
        }
        return [question for question in self.bank['questions'] if question['id'] in selected_ids]

    def duplicate_question(self):
        question = self.selected_question()
        if question is None:
            raise UserError('Выберите вопрос для дублирования.')
        self.insert_question_copies([question], question['topic'])

    def copy_questions(self):
        questions = self.selected_questions()
        if not questions:
            raise UserError('Выберите вопросы для копирования.')
        self.copied_questions = copy.deepcopy(questions)
        self.statusBar().showMessage(
            f'Вопросов в буфере — {len(questions)}. Выберите тему и нажмите «Вставить в тему».',
            5000,
        )

    def paste_question(self):
        if not self.copied_questions:
            raise UserError('Сначала скопируйте вопросы.')
        self.insert_question_copies(self.copied_questions, self.selected_topic())

    def save_questions(self, questions):
        self.persist({**self.bank, 'questions': questions})

    def insert_question_copies(self, questions, topic):
        duplicates = copy.deepcopy(questions)
        for duplicate in duplicates:
            duplicate.update(id=uid(), topic=topic, is_copy=True)
        self.save_questions([*self.bank['questions'], *duplicates])
        self.refresh_questions()
        self.question_list.setCurrentRow(self.question_list.count() - 1)

    def edit_question(self):
        q=self.selected_question()
        if not q:return
        d=QuestionEditor(self,self.bank['topics'],q)
        if d.exec():
            questions = self.bank['questions'].copy()
            questions[questions.index(q)] = d.result_question
            self.save_questions(questions)
            self.refresh_questions()
    def delete_question(self):
        questions = self.selected_questions()
        if not questions:
            return
        message = 'Удалить выбранный вопрос?' if len(questions) == 1 else f'Удалить выбранные вопросы ({len(questions)})?'
        if not confirm(self, message):
            return
        deleted_ids = {question['id'] for question in questions}
        self.save_questions([
            question for question in self.bank['questions']
            if question['id'] not in deleted_ids
        ])
        self.refresh_questions()
    def import_gift(self):
        topic=self.selected_topic()
        path,_=QFileDialog.getOpenFileName(self,f'Импорт GIFT в тему «{topic}» (UTF-8)','','Текст GIFT (*.gift *.txt)')
        if not path:return
        if Path(path).stat().st_size>10*1024*1024:raise UserError('Файл больше 10 МБ.')
        questions = self.run_bank_operation(
            'Читаем вопросы GIFT', lambda store, _: parse_gift(Path(path).read_text(encoding='utf-8-sig'))
        )
        message = (
            f'Импортировать {len(questions)} вопросов в тему «{topic}»? '
            'Все вопросы попадут в выбранную тему независимо от категорий GIFT.'
        )
        multiple_count = sum(q['kind'] == 'multiple' for q in questions)
        if multiple_count:
            message += (
                f'\n\nВопросов с множественным выбором — {multiple_count}. '
                'Балл начисляется за точный набор верных ответов.'
            )
        if not confirm(self, message):return
        for q in questions:q['topic']=topic
        self.persist({
            **self.bank,
            'questions': [*self.bank['questions'], *questions],
        })
        self.subject_screen()
        self.topic_list.setCurrentRow(self.bank['topics'].index(topic)+1)
    def export_bank(self):
        path,_=QFileDialog.getSaveFileName(self,'Экспорт банка',self.bank['name']+'.mtbank','Банк МикроТест (*.mtbank)')
        if not path:return
        p=ask_password(self,'Защита экспорта','Задайте пароль файла, минимум 8 символов:')
        if p is None:return
        again=ask_password(self,'Защита экспорта','Повторите пароль файла:')
        if p!=again:raise UserError('Пароли не совпадают.')
        self.run_bank_operation(
            'Экспорт банка', lambda store, progress: store.export_bank(self.bank, path, p, progress)
        )
        QMessageBox.information(self, 'Экспорт', f'Банк сохранён в «{path}».')
    def reports(self):
        # Refresh to include newly completed exams.
        self.bank = self.run_bank_operation(
            'Открываем отчёты', lambda store, _: store.load_bank(self.bank['id'], self.user, self.key)
        )
        lay=self.base('Отчёты',self.bank['name']+' · зашифрованы в хранилище владельца')
        bar=QHBoxLayout(); bar.addWidget(button('← К предмету',self.subject_screen,True)); bar.addWidget(button('Подробнее',self.report_details,True)); bar.addWidget(button('Изменить запись',self.edit_report,True)); bar.addWidget(button('Удалить выбранные…',self.delete_selected_reports,True)); bar.addWidget(button('Сохранить .mtreport',self.save_report_file,True)); bar.addWidget(button('Открыть .mtreport',self.open_report_file,True)); bar.addWidget(button('CSV',self.export_reports,True)); bar.addStretch(); lay.addLayout(bar)
        self.report_table=QTableWidget(0,7); self.report_table.setHorizontalHeaderLabels(['Ф.И.О.','Дата','Время, сек.','Правильно, %','Верно / всего','Рекомендуемая оценка','Примечание']); self.report_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.report_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.report_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.report_table.setAlternatingRowColors(True); lay.addWidget(self.report_table)
        self.report_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.report_table.cellDoubleClicked.connect(lambda *_: guarded(self.report_details))
        for r in self.bank['reports']:
            i=self.report_table.rowCount(); self.report_table.insertRow(i)
            for j,x in enumerate([r['student'],r['date'],r['seconds'],r['percent'],f'{r["correct"]} / {r["total"]}',recommended_grade(r['percent']),r.get('note','')]):self.report_table.setItem(i,j,QTableWidgetItem(str(x)))
        lay.addWidget(label(REPORT_NOTICE, 'subtitle'))
        lay.addWidget(label('CSV — открытая копия отчёта: после экспорта файл может изменить любой, у кого есть доступ к нему. Защищённый оригинал остаётся в программе.','subtitle'))
    def delete_selected_reports(self):
        rows = self.report_table.selectionModel().selectedRows()
        if not rows:
            raise UserError('Выберите один или несколько отчётов.')
        report_ids = [self.bank['reports'][row.row()]['id'] for row in rows]
        if not confirm(self, f'Удалить выбранные отчёты ({len(report_ids)})? Использованные попытки останутся учтёнными.'):
            return
        self.run_bank_operation('Удаляем отчёты', lambda store, _: store.delete_reports(
            self.bank['id'], report_ids, self.user
        ))
        self.reports()

    def selected_report(self):
        rows = self.report_table.selectionModel().selectedRows()
        if len(rows) != 1:
            return None
        row = rows[0].row()
        report = self.bank['reports'][row]
        if report_expiry(report) <= time.time():
            self.reports()
            raise UserError('Срок хранения выбранного отчёта истёк.')
        return report

    def report_details(self):
        report = self.selected_report()
        if report is None:
            return
        expires_at = report_expiry(report)
        dialog = ReportDetailsDialog(self, expires_at)
        dialog.setWindowTitle('Подробный отчёт')
        dialog.resize(780, 640)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(report['student'], 'title'))
        layout.addWidget(label(f'Рекомендуемая оценка: {recommended_grade(report["percent"])}'))
        expiry = datetime.fromtimestamp(expires_at).strftime('%d.%m.%Y %H:%M')
        layout.addWidget(label(f'Верно {report["correct"]} из {report["total"]} · Хранится до {expiry}', 'subtitle'))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        content = QVBoxLayout(page)

        def add_image(data):
            image = QPixmap()
            image.loadFromData(base64.b64decode(data))
            if not image.isNull():
                preview = QLabel()
                preview.setPixmap(image.scaled(560, 360, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
                content.addWidget(preview)

        mistakes = report.get('mistakes')
        if mistakes is None:
            content.addWidget(label('Этот отчёт создан до появления подробной проверки ответов.'))
        elif not mistakes:
            content.addWidget(label('Все ответы верны.'))
        else:
            unanswered = sum(mistake['unanswered'] for mistake in mistakes)
            content.addWidget(label(f'Ошибок {len(mistakes) - unanswered} · Пропущено {unanswered}', 'subtitle'))
        for mistake in mistakes or []:
            content.addWidget(label(f'{mistake["number"]}. {mistake["text"]}'))
            content.addWidget(label(mistake['topic'], 'subtitle'))
            if 'image' in mistake:
                add_image(mistake['image'])
            for heading, options in [('Ответ студента', mistake['given']), ('Правильный ответ', mistake['expected'])]:
                content.addWidget(label(heading, 'subtitle'))
                if not options:
                    content.addWidget(label('Ответ пропущен'))
                for option in options:
                    content.addWidget(label(option.get('text', '')))
                    if 'image' in option:
                        add_image(option['image'])
        content.addStretch()
        scroll.setWidget(page)
        layout.addWidget(scroll)
        close = button('Закрыть', dialog.accept, True)
        layout.addWidget(close)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def edit_report(self):
        r = self.selected_report()
        if r is None:
            return
        d=QDialog(self); d.setWindowTitle('Редактирование отчёта'); lay=QVBoxLayout(d); form=QFormLayout(); lay.addLayout(form); fields={}
        for k,t in [('student','Ф.И.О.'),('date','Дата (ISO 8601)'),('seconds','Время, секунд'),('percent','Правильно, %'),('note','Примечание')]:
            w=QLineEdit(str(r.get(k,''))); fields[k]=w; form.addRow(t,w)
        def save():
            seconds=int(fields['seconds'].text()); percent=float(fields['percent'].text().replace(',','.')); datetime.fromisoformat(fields['date'].text())
            if seconds<0 or not 0<=percent<=100:raise UserError('Проверьте время и процент.')
            if not fields['student'].text().strip():raise UserError('Введите Ф.И.О.')
            expiry = report_expiry(r)
            if expiry <= time.time():
                raise UserError('Срок хранения выбранного отчёта истёк.')
            change = {'at': datetime.now().astimezone().isoformat(), 'before': {k:r.get(k) for k in fields}}
            updated = {**r, **{k:w.text() for k,w in fields.items()},
                       'seconds': seconds, 'percent': percent, 'expires_at': expiry,
                       'edits': [*r.get('edits', []), change]}
            self.persist_reports([updated if report is r else report for report in self.bank['reports']])
            d.accept()
        d.validate_accept=save; dialog_buttons(d,lay)
        if d.exec():self.reports()
    def save_report_file(self):
        path,_=QFileDialog.getSaveFileName(self,'Зашифрованный отчёт',self.bank['name']+'.mtreport','Защищённый отчёт (*.mtreport)')
        if path:
            self.run_bank_operation(
                'Сохраняем отчёт', lambda store, _: store.export_report_file(self.bank, path, self.user, self.key)
            )
    def open_report_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Открыть зашифрованный отчёт','','Защищённый отчёт (*.mtreport)')
        if not path:return
        reports = self.run_bank_operation(
            'Читаем отчёт', lambda store, _: store.read_report_file(path, self.bank, self.user, self.key)
        )
        if not reports:
            raise UserError('В файле нет отчётов с действующим сроком хранения.')
        if not confirm(self,'Заменить текущие отчёты предмета записями из файла? Сначала сохраните текущие отчёты, если они нужны.'):return
        self.persist_reports(reports)
        self.reports()

    def persist_reports(self, reports):
        self.run_bank_operation(
            'Сохраняем отчёты', lambda store, _: store.replace_reports(self.bank, reports, self.user, self.key)
        )
        self.bank['reports'] = reports
    def export_reports(self):
        path,_=QFileDialog.getSaveFileName(self,'Экспорт открытой копии отчётов','Отчёт.csv','CSV (*.csv)')
        if not path:return
        with open(path,'w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f,delimiter=';'); w.writerow(['Ф.И.О.','Дата','Затрачено секунд','Правильных ответов, %','Рекомендуемая оценка','Примечание'])
            for r in self.bank['reports']:
                if report_expiry(r) <= time.time():
                    continue
                # Protect spreadsheet users against formula injection in exported names/notes.
                safe=lambda x: "'"+str(x) if str(x).lstrip().startswith(('=','+','-','@')) else str(x)
                w.writerow([safe(r['student']),r['date'],r['seconds'],r['percent'],recommended_grade(r['percent']),safe(r.get('note',''))])
    def student_screen(self):
        self.exam=None; self.locked=False; self.showNormal(); lay=self.base('Выбор тестирования',self.user['name'],self.login_screen)
        row=QHBoxLayout(); col=QVBoxLayout(); col.addWidget(label('Предмет','title')); self.subjects=QListWidget(); self.public_banks=self.store.banks()
        users={u['id']:u['name'] for u in self.store.users()}
        for b in self.public_banks:
            item=QListWidgetItem(f'{b["name"]}\nПреподаватель: {users.get(b["owner"], "")}'); item.setData(Qt.ItemDataRole.UserRole,b); self.subjects.addItem(item)
        col.addWidget(self.subjects); row.addLayout(col,1); col=QVBoxLayout(); col.addWidget(label('Темы тестирования','title')); self.student_topics=QListWidget(); self.student_topics.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection); col.addWidget(self.student_topics); col.addWidget(label('Ctrl+A — выделить все темы или снять выделение.', 'subtitle')); self.exam_info=label('Выберите предмет.'); col.addWidget(self.exam_info); col.addWidget(button('Начать тест',self.begin_exam)); row.addLayout(col,1); lay.addLayout(row)
        lay.addWidget(label('Во время теста копирование отключено. Потеря фокуса блокирует тест до ввода пароля преподавателя. Время при блокировке продолжает идти.','subtitle'))
        self.subjects.currentRowChanged.connect(self.select_subject)
        if self.subjects.count():self.subjects.setCurrentRow(0)
    def select_subject(self,i):
        self.student_topics.clear()
        if i<0:return
        b=self.public_banks[i]; self.student_topics.addItems(b['topics']); self.student_topics.selectAll()
        used=sum(s['bank']==b['id'] for s in self.store.sessions(self.user['id']))
        self.exam_info.setText(f'{b["minutes"]} минут • {b["count"]} вопросов\nПопыток использовано: {used} из {b["attempts"]}\nМожно выбрать несколько тем.')
    def begin_exam(self):
        item=self.subjects.currentItem()
        if not item:raise UserError('Выберите предмет.')
        topics=[x.text() for x in self.student_topics.selectedItems()]
        if not topics:raise UserError('Выберите темы.')
        if not confirm(self,'Начать тест? Попытка будет учтена сразу. При переключении приложения потребуется пароль преподавателя. Подробный отчёт хранится 30 дней.'):return
        self.exam=self.store.start_exam(self.user,item.data(Qt.ItemDataRole.UserRole)['id'],topics); self.locked=False; self.showFullScreen(); self.show_exam(); self.timer.start()
    def show_exam(self):
        if not self.exam:return
        self.rendering=True
        if self.exam['status']=='locked':self.locked=True
        if self.locked:
            lay=self.base('Тест заблокирован',self.exam['subject']); lay.addStretch(); lay.addWidget(label('Окно тестирования потеряло фокус.\nДля продолжения пригласите преподавателя.','title')); lay.addWidget(label('Таймер продолжает отсчёт. Ответы сохранены.','subtitle')); self.clock=label('','title'); lay.addWidget(self.clock); lay.addWidget(button('Разблокировать',self.unlock_exam)); lay.addStretch(); self.rendering=False; self.tick(); return
        s=self.exam; q=s['questions'][s['index']]; lay=self.base(s['subject'],f'{s["student_name"]} · вопрос {s["index"]+1} из {len(s["questions"])} · {q["topic"]}')
        bar=QHBoxLayout(); self.clock=label('','title'); bar.addWidget(self.clock); bar.addStretch(); bar.addWidget(button('Покинуть окно…',self.leave_exam,True)); lay.addLayout(bar)
        area=QScrollArea(); area.setWidgetResizable(True); body=QWidget(); body.setObjectName('examBody'); content=QVBoxLayout(body); content.setSpacing(14)
        text=label(q['text'],'title'); text.setTextFormat(Qt.TextFormat.PlainText); text.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction); content.addWidget(text)
        if q['kind']=='labeled':
            image=QLabel(); image.setObjectName('labeledQuestionImage'); pix=QPixmap(); pix.loadFromData(base64.b64decode(q['image']))
            image.setPixmap(pix.scaled(900,520,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); image.setAlignment(Qt.AlignmentFlag.AlignCenter); content.addWidget(image)
            content.addWidget(button('Увеличить изображение',lambda:self.enlarge_image(q['image']),True))
            content.addWidget(label('Выберите правильную метку:','subtitle'))
        if q['kind']=='word':
            self.word=QLineEdit(s['answers'].get(q['id'],'')); self.word.setPlaceholderText('Введите пропущенное слово'); self.word.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu); self.word.textEdited.connect(lambda value:self.answer(q['id'],value)); content.addWidget(self.word)
        elif q['kind'] == 'multiple':
            content.addWidget(label('Отметьте все правильные варианты.', 'subtitle'))
            checks = []
            selected = s['answers'].get(q['id'], [])
            for option in q['options']:
                checkbox = QCheckBox(option['text'].replace('&', '&&'))
                checkbox.setChecked(option['id'] in selected)
                checks.append((option['id'], checkbox))
                content.addWidget(checkbox)

            def update_selection():
                self.answer(q['id'], [option_id for option_id, checkbox in checks if checkbox.isChecked()])

            for _, checkbox in checks:
                checkbox.toggled.connect(update_selection)
        else:
            group=QButtonGroup(body); self.answer_group=group; grid=QGridLayout()
            for i,o in enumerate(q['options']):
                radio=QRadioButton(o.get('text',f'Рисунок {i+1}')); radio.setChecked(s['answers'].get(q['id'])==o['id']); group.addButton(radio)
                radio.toggled.connect(lambda checked,oid=o['id']:self.answer(q['id'],oid) if checked else None)
                if q['kind']=='images':
                    box=QVBoxLayout(); image=QLabel(); pix=QPixmap(); pix.loadFromData(base64.b64decode(o['image'])); image.setPixmap(pix.scaled(420,230,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); image.setAlignment(Qt.AlignmentFlag.AlignCenter); box.addWidget(image); box.addWidget(radio); grid.addLayout(box,i//2,i%2)
                else:grid.addWidget(radio,i,0)
            content.addLayout(grid)
        content.addStretch(); area.setWidget(body); lay.addWidget(area)
        bar=QHBoxLayout(); prev=button('← Назад',lambda:self.navigate(-1),True); prev.setEnabled(s['index']>0); bar.addWidget(prev); bar.addStretch(); self.answer_count=label(f'Отвечено: {len(s["answers"])} / {len(s["questions"])}','subtitle'); bar.addWidget(self.answer_count)
        if s['index']<len(s['questions'])-1:bar.addWidget(button('Далее →',lambda:self.navigate(1)))
        bar.addWidget(button('Завершить тест',self.finish_confirm)); lay.addLayout(bar); self.rendering=False; self.tick()
    def enlarge_image(self,data):
        d=QDialog(self); d.setWindowTitle('Изображение с метками'); d.resize(1000,750); lay=QVBoxLayout(d)
        area=QScrollArea(); image=QLabel(); pix=QPixmap(); pix.loadFromData(base64.b64decode(data)); image.setPixmap(pix); area.setWidget(image); lay.addWidget(area)
        lay.addWidget(button('Закрыть изображение',d.accept)); self.image_dialog=d
        try:d.exec()
        finally:self.image_dialog=None
    def answer(self,id,value):
        if not self.exam or self.locked:return
        if time.time()>=self.exam['deadline']:self.tick(); return
        if value:self.exam['answers'][id]=value
        else:self.exam['answers'].pop(id,None)
        self.store.save_session(self.exam)
        self.answer_count.setText(f'Отвечено: {len(self.exam["answers"])} / {len(self.exam["questions"])}')
    def navigate(self,delta):
        self.exam['index']+=delta; self.store.save_session(self.exam); self.show_exam()
    def tick(self):
        if not self.exam:return
        remaining=max(0,int(self.exam['deadline']-time.time()))
        if remaining<=0:self.finish_exam(); return
        if hasattr(self,'clock'):self.clock.setText(f'Осталось {remaining//60:02d}:{remaining%60:02d}')
    def finish_confirm(self):
        if confirm(self,f'Завершить тест? Ответов: {len(self.exam["answers"])} из {len(self.exam["questions"])}.'):self.finish_exam()
    def finish_exam(self):
        if not self.exam:return
        if getattr(self,'image_dialog',None):self.image_dialog.reject()
        self.timer.stop()
        show_report = self.exam.get('student_report', False)
        result = self.store.finish_exam(self.exam)
        self.exam = None
        self.locked = False
        self.showNormal()
        lay = self.base('Тест завершён', self.user['name'])
        lay.addStretch()
        percent = f'{result["percent"]:.2f}'.replace('.', ',')
        lay.addWidget(label(f'{percent}% правильных ответов', 'title'))
        lay.addWidget(label(f'Рекомендуемая оценка: {recommended_grade(result["percent"])}'))
        lay.addWidget(label(
            'Шкала оценок\n'
            '0,00–50,00% — неудовлетворительно (2)\n'
            '50,01–66,00% — удовлетворительно (3)\n'
            '66,01–85,00% — хорошо (4)\n'
            '85,01–100,00% — отлично (5)', 'subtitle'
        ))
        lay.addWidget(label(f'Верно: {result["correct"]} из {result["total"]}\n'
                            f'Затрачено: {result["seconds"]//60} мин {result["seconds"]%60} сек\n'
                            'Преподавателю доступен отчёт в течение 30 дней.'))
        if show_report:
            questions = tuple(mistake['text'] for mistake in result.get('mistakes', [])
                              if not mistake['unanswered'])
            lay.addWidget(button('Отчёт для студента', lambda: self.student_report(questions), True))
        lay.addWidget(button('К выбору предмета', self.student_screen))
        lay.addStretch()

    def student_report(self, questions):
        dialog = QDialog(self)
        dialog.setWindowTitle('Отчёт для студента')
        dialog.resize(690, 480)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        page.setObjectName('studentReportPage')
        content = QVBoxLayout(page)
        if not questions:
            content.addWidget(label('Нет вопросов с неправильными ответами.'))
        for number, question in enumerate(questions, 1):
            content.addWidget(label(f'{number}. {question}'))
        content.addStretch()
        scroll.setWidget(page)
        layout.addWidget(scroll)
        close = button('Закрыть', dialog.accept)
        layout.addWidget(close)
        dialog.exec()
        dialog.deleteLater()

    def lock_exam(self,reason):
        if not self.exam or self.exam['status']=='finished':return
        if not self.locked:
            if getattr(self,'image_dialog',None):self.image_dialog.reject()
            self.exam['events'].append({'at':time.time(),'reason':reason}); self.exam['status']='locked'; self.locked=True; self.store.save_session(self.exam)
    def app_state(self,state):
        if self.exam and not self.rendering and state!=Qt.ApplicationState.ApplicationActive:
            self.lock_exam('Переключение приложения / потеря фокуса'); QTimer.singleShot(0,self.show_exam)
    def leave_exam(self):
        if confirm(self,'Если покинуть окно тестирования, тест будет заблокирован. Для продолжения потребуется преподаватель. Продолжить?'):
            self.lock_exam('Подтверждённый выход из окна'); self.show_exam(); self.showMinimized()
    def unlock_exam(self):
        self.unlock_dialog=True
        try:
            p=ask_password(self,'Разблокировка','Пароль разблокировки владельца предмета:')
            if p is None or not self.exam:return
            if not self.store.unlock(self.exam['owner'],p):raise UserError('Неверный пароль разблокировки.')
            if time.time()>=self.exam['deadline']:self.finish_exam(); return
            self.exam['events'].append({'at':time.time(),'reason':'Разблокировано преподавателем'}); self.exam['status']='active'; self.locked=False; self.store.save_session(self.exam); self.show_exam(); self.activateWindow()
        finally:self.unlock_dialog=False
    def is_select_all_topics(self, event):
        if event.modifiers() != Qt.KeyboardModifier.ControlModifier:
            return False
        if event.key() in (Qt.Key.Key_A, ord('Ф'), ord('ф')):
            return True
        # Qt reports set-1 scan codes on Windows and XKB keycodes on X11/Wayland.
        platform = QApplication.platformName()
        scan_code = event.nativeScanCode()
        return ((platform == 'windows' and scan_code == 30)
                or (platform in ('xcb', 'wayland', 'wayland-egl') and scan_code == 38))

    def eventFilter(self,obj,event):
        if (event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and self.user and self.user['role'] == 'student' and not self.exam
                and self.is_select_all_topics(event)):
            topics = getattr(self, 'student_topics', None)
            page = self.centralWidget()
            if (topics is not None and not sip.isdeleted(topics) and page is not None
                    and page.isAncestorOf(topics) and isinstance(obj, QWidget)
                    and (obj is self or page is obj or page.isAncestorOf(obj))
                    and not QApplication.activeModalWidget()):
                if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    if len(topics.selectedItems()) == topics.count():
                        topics.clearSelection()
                    else:
                        topics.selectAll()
                event.accept()
                return True
        if self.exam:
            if event.type()==QEvent.Type.ContextMenu:return True
            if event.type()==QEvent.Type.KeyPress:
                if any(event.matches(k) for k in [QKeySequence.StandardKey.Copy,QKeySequence.StandardKey.Cut,QKeySequence.StandardKey.Paste,QKeySequence.StandardKey.SelectAll]):return True
                if event.key()==Qt.Key.Key_Escape:
                    guarded(self.leave_exam); return True
        return super().eventFilter(obj,event)
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.Type.WindowStateChange and self.exam and self.isMinimized():
            self.lock_exam('Сворачивание окна'); QTimer.singleShot(0,self.show_exam)
    def closeEvent(self,event):
        if self.operation_active:
            event.ignore()
            return
        if self.exam:
            event.ignore()
            if self.locked:
                QMessageBox.information(self,'Тест заблокирован','Пригласите преподавателя для разблокировки.'); return
            if confirm(self,'Закрыть программу? Тест будет заблокирован, попытка сохранится, время продолжит идти.'):
                if self.exam:self.lock_exam('Закрытие программы')
                self.timer.stop(); event.accept()
        else:event.accept()



class StartupSplash(QSplashScreen):
    def mousePressEvent(self,event):
        # Keep the full two-second display even if the user clicks the artwork.
        event.ignore()


def show_startup(window):
    pix=QPixmap(str(ASSETS/'splash.png'))
    screen=QApplication.primaryScreen().availableGeometry()
    pix=pix.scaled(min(900,int(screen.width()*0.85)),min(675,int(screen.height()*0.85)),
                   Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    splash=StartupSplash(pix)
    splash.setWindowIcon(window.windowIcon()); splash.show()
    timer=QTimer(splash); timer.setSingleShot(True); timer.setTimerType(Qt.TimerType.PreciseTimer)
    def finish():
        window.show(); splash.finish(window)
    timer.timeout.connect(finish); timer.start(2000)
    return splash


def run():
    app=QApplication(sys.argv); app.setApplicationName('МикроТест'); app.setOrganizationName('MicroTest')
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ASSETS / 'icon.png')))
    app.setDesktopFileName('microtest')
    from PyQt6.QtCore import QTranslator, QLibraryInfo, QLocale
    translation=QTranslator(app)
    if translation.load(QLocale('ru_RU'),'qtbase','_',QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):app.installTranslator(translation)
    probe = next((arg for arg in sys.argv if arg.startswith('--update-probe=')), None)
    if probe:
        directory = os.environ.get('MICROTEST_UPDATE_PROBE_DIR')
        if not directory or probe.split('=', 1)[1] != __version__:
            return 1
        store = Store(directory)
        try:
            window = MainWindow(store)
            window.show()
            app.processEvents()
            window.close()
        finally:
            store.db.close()
        return 0
    if os.environ.get('MICROTEST_DATA_DIR'):path=Path(os.environ['MICROTEST_DATA_DIR'])
    elif os.name=='nt':path=Path(sys.executable).resolve().parent/'data'
    else:path=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    path.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=path/'microtest.log',level=logging.ERROR,encoding='utf-8')
    lock=QLockFile(str(path/'application.lock')); lock.setStaleLockTime(30000)
    after_update = '--after-update' in sys.argv
    if not lock.tryLock(15000 if after_update else 0):QMessageBox.warning(None,'МикроТест','Программа уже запущена для этого хранилища.'); return 1
    try:
        store = Store(path)
    except (UserError, OSError) as error:
        logging.exception('Не удалось открыть хранилище')
        QMessageBox.critical(None, 'МикроТест', str(error))
        return 1
    window = MainWindow(store)
    splash = show_startup(window)

    def maintain_reports():
        if window.operation_active or window.exam or QApplication.activeModalWidget():
            QTimer.singleShot(30_000, maintain_reports)
            return
        guarded(lambda: window.run_bank_operation(
            'Проверяем срок хранения отчётов', lambda store, progress: store.maintain_reports(progress)
        ))
        table = getattr(window, 'report_table', None)
        if table is not None and not sip.isdeleted(table) and window.bank and any(
            report_expiry(report) <= time.time() for report in window.bank['reports']
        ) and window.centralWidget().isAncestorOf(table):
            guarded(window.reports)
        QTimer.singleShot(60_000, maintain_reports)

    def prepare_storage():
        if window.operation_active or window.exam or QApplication.activeModalWidget():
            QTimer.singleShot(1000, prepare_storage)
            return
        guarded(lambda: window.run_bank_operation(
            'Подготавливаем банки', lambda store, progress: store.optimize_bank_images(progress)
        ))
        maintain_reports()

    def startup_tasks():
        if not after_update and '--smoke-test' not in sys.argv and window.startup_update():
            app.quit()
        else:
            prepare_storage()

    QTimer.singleShot(2100, startup_tasks)
    if '--smoke-test' in sys.argv:QTimer.singleShot(2800,app.quit)
    try:
        return app.exec()
    finally:
        store.db.close()
        lock.unlock()
