"""Route desktop questions to the answering worker while the Qt event loop stays free."""
import copy
import threading
import uuid

from PySide6.QtCore import QObject, Property, QTimer, Qt, Signal, Slot

from config_model import load_user_layer, save_user_layer
from revon.decisions import USER_ANSWER_TIMED_OUT, decision_mode


class DecisionDialogs(QObject):
    modeChanged = Signal()
    pendingChanged = Signal()
    errorChanged = Signal()
    timeoutPolicyChanged = Signal()
    _incoming = Signal(object)
    _finished = Signal(str)

    def __init__(self, home, parent, *, demo=False):
        super().__init__(parent)
        self._home, self._demo = home, demo
        self._mode, self._error = 'auto', ''
        self._pending = {}
        self._closed = threading.Event()
        self._continue_unanswered = False
        self._approvals_pending = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(5 * 60 * 1000)
        self._timer_key = ''
        self._timer.timeout.connect(self._unanswered)
        self.pendingChanged.connect(self._schedule)
        self._incoming.connect(self._queue)
        self._finished.connect(self._remove)
        self.refresh()

    mode = Property(str, lambda s: s._mode, notify=modeChanged)
    modeLabel = Property(str, lambda s: {'auto': '自主决策', 'user': '用户决策'}.get(s._mode, '请设置'), notify=modeChanged)
    error = Property(str, lambda s: s._error, notify=errorChanged)
    count = Property(int, lambda s: len(s._pending), notify=pendingChanged)
    current = Property('QVariantMap', lambda s: next(
        (entry['view'] for entry in s._pending.values()), {}), notify=pendingChanged)

    continueUnanswered = Property(bool, lambda s: s._continue_unanswered, notify=timeoutPolicyChanged)

    @Slot(bool)
    def setContinueUnanswered(self, enabled):
        if self._continue_unanswered != enabled:
            self._continue_unanswered = enabled
            self._schedule()
            self.timeoutPolicyChanged.emit()

    @Slot(bool)
    def setApprovalsPending(self, pending):
        if self._approvals_pending != pending:
            self._approvals_pending = pending
            self._schedule()

    def _schedule(self):
        # Only the first question is presented. Give the next user its own five minutes.
        active = self._continue_unanswered and not self._approvals_pending and not self._closed.is_set()
        key = next(iter(self._pending), '') if active else ''
        if key == self._timer_key:
            return
        self._timer.stop()
        self._timer_key = key
        if key:
            self._timer.start()

    def _unanswered(self):
        if self._timer_key and self._continue_unanswered and not self._closed.is_set():
            self._resolve(self._timer_key, USER_ANSWER_TIMED_OUT)

    def _set_error(self, message):
        if self._error != message:
            self._error = message
            self.errorChanged.emit()

    def _set_mode(self, mode):
        if mode != self._mode:
            self._mode = mode
            self.modeChanged.emit()

    @Slot()
    def refresh(self):
        if not self._demo:
            try:
                self._set_mode(decision_mode(load_user_layer(self._home)))
                self._set_error('')
            except (ValueError, OSError) as exc:
                self._set_mode('')
                self._set_error(str(exc))

    @Slot(str, result=bool)
    def setMode(self, mode):
        if mode not in ('auto', 'user'):
            return False
        try:
            if not self._demo:
                latest = load_user_layer(self._home)
                rows = copy.deepcopy(latest)
                row = next((r for r in rows if r['id'] == 'planning'), None)
                if row is None:
                    row = {'id': 'planning', 'name': 'planning:settings', 'config': {}}
                    rows.append(row)
                if row.get('config', {}).get('decisionMode', 'auto') != mode:
                    row.setdefault('config', {})['decisionMode'] = mode
                    save_user_layer(self._home, rows, expected_rows=latest)
            self._set_mode(mode)
            self._set_error('')
            return True
        except (ValueError, OSError) as exc:
            self._set_error(str(exc))
            return False

    def ask(self, question, options, cancel=None, *, context=''):
        """Wait on the calling worker; only the GUI thread owns the visible queue."""
        if self._closed.is_set() or cancel is not None and cancel.is_set():
            return None
        key = 'local:' + uuid.uuid4().hex
        done = threading.Event()
        entry = {'view': {'id': key, 'question': question, 'options': list(options), 'context': context},
                 'done': done, 'answer': None}
        self._incoming.emit(entry)
        try:
            while not done.wait(.1):
                if self._closed.is_set() or cancel is not None and cancel.is_set():
                    return None
            return None if self._closed.is_set() or cancel is not None and cancel.is_set() else entry['answer']
        finally:
            done.set()
            self._finished.emit(key)

    @Slot(object)
    def _queue(self, entry):
        key = entry['view']['id']
        if self._closed.is_set() or key in self._pending or entry.get('done') and entry['done'].is_set():
            return
        self._pending[key] = entry
        self.pendingChanged.emit()

    @Slot(str)
    def _remove(self, key):
        if self._pending.pop(key, None) is not None:
            self.pendingChanged.emit()

    def from_host(self, row):
        identifier = row['id']
        self._queue({'remote': identifier, 'view': {
            'id': 'host:' + identifier, 'context': row.get('context') or 'Code',
            'question': row['question'], 'options': row.get('options') or []}})

    def finish_host(self, identifier):
        self._remove('host:' + identifier)

    def clear_host(self):
        for entry in list(self._pending.values()):
            if 'remote' in entry:
                self._remove(entry['view']['id'])

    def _resolve(self, key, answer):
        entry = self._pending.get(key)
        if entry is None:
            return
        self._remove(key)
        if 'remote' in entry:
            message = {'command': 'decision_answer', 'id': entry['remote'], 'answer': answer}
            if answer is USER_ANSWER_TIMED_OUT:
                message.update(answer='', timed_out=True)
            self.parent()._send(message)
        else:
            entry['answer'] = answer
            entry['done'].set()

    @Slot(str, result=int)
    def answerLength(self, text):
        return len(text.strip())

    @Slot(str, str)
    def answer(self, key, text):
        text = text.strip()
        if 0 < len(text) <= 4000:
            self._resolve(key, text)

    @Slot(str)
    def cancel(self, key):
        self._resolve(key, None)

    def shutdown(self):
        self._closed.set()
        for key in list(self._pending):
            self.cancel(key)
