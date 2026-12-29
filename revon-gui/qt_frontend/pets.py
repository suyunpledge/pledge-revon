"""Desktop pets: pet packs, selection, persistence and the agent-state mood.

A pet pack is a folder holding ``pet.json`` plus its art::

    {
      "format": 1,
      "name": "像素小蟹",
      "size": 96,                      # display size in px (32-256), or [width, height]
      "smooth": true,                  # false keeps pixel art crisp when scaled
      "facing": "right",               # which way the art faces; mirrored when walking the other way
      "states": {
        "idle": "idle.svg",            # required
        "walk": {"sheet": "walk.png", "frames": 4, "fps": 8, "columns": 4},
        "sleep": "sleep.gif",          # GIFs play as they are
        "think": "think.png", "happy": "happy.png", "worried": "worried.png"
      }
    }

Only ``idle`` is required; a missing state shows the idle art. Built-in packs ship
in ``qt_frontend/pets/<id>``. User packs live in ``<home>/gui/qt/pets/<id>``; a user
pack with a built-in id replaces that pet's art, and a broken one falls back to
the built-in art. The selection, user-chosen names and window position live under
the ``"pets"`` key of the desktop settings file (``revon.compat.desktop_config``).
"""

import json
from pathlib import Path
import re
import shutil
import time
import uuid

from PySide6.QtCore import QLockFile, QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtCore import QPoint
from PySide6.QtGui import QCursor, QGuiApplication, QImageReader

from revon.compat import desktop_config

from .store import SessionStore

BUILTIN_ROOT = Path(__file__).resolve().parent / 'pets'
DEFAULT_PET = 'crab'
STATES = ('idle', 'walk', 'sleep', 'think', 'happy', 'worried')
INTERACTIONS = ('pat', 'belly', 'tail', 'feed', 'pickup', 'greet', 'celebrate')
AMBIENT = ('idle', 'walk', 'sleep')
MOODS = ('think', 'happy', 'worried')
PACK_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,31}')
ART_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.svg', '.gif'}
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ART_BYTES = 8 * 1024 * 1024
MAX_ART_SIDE = 4096
AURORA_OUTFITS = {'christmas': '圣诞铃音', 'lunar': '梅雪迎春'}
LUNAR_ACTIONS = ('bow', 'gift', 'lantern', 'startle', 'gold', 'drop')
LUNAR_CORE = ('left', 'right', 'pickup', 'kick', 'land', 'fall')
LUNAR_SHEETS = LUNAR_CORE + ('cheek', 'blink', 'pat', 'jump', 'sway')
MAX_NAME = 24
SIZE_RANGE = (32, 256)
HAPPY_MS = 4000
WORRIED_MS = 8000
COORD_LIMIT = 100_000


class PackError(ValueError):
    """A pet pack that cannot be shown; the message is user-facing (Chinese)."""


def _size(value):
    if type(value) is int:
        value = [value, value]
    if (not isinstance(value, list) or len(value) != 2
            or not all(type(v) is int and SIZE_RANGE[0] <= v <= SIZE_RANGE[1] for v in value)):
        raise PackError(f'size 需为 {SIZE_RANGE[0]}–{SIZE_RANGE[1]} 之间的整数或 [宽, 高]')
    return value


def _art(folder, name, state):
    if not isinstance(name, str) or not name or len(name) > 128:
        raise PackError(f'状态 {state} 的图片文件名无效')
    path = Path(name)
    if path.is_absolute() or path.drive or '..' in path.parts:
        raise PackError(f'状态 {state} 的图片必须放在宠物文件夹内')
    path = (folder / path).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise PackError(f'状态 {state} 的图片必须放在宠物文件夹内')
    if path.suffix.lower() not in ART_SUFFIXES:
        raise PackError(f'状态 {state} 的图片格式不受支持（{path.suffix or "无扩展名"}）')
    try:
        if not path.is_file():
            raise PackError(f'找不到状态 {state} 的图片 {name}')
        if path.stat().st_size > MAX_ART_BYTES:
            raise PackError(f'状态 {state} 的图片超过 8 MB')
    except OSError as exc:
        raise PackError(f'无法读取状态 {state} 的图片 {name}') from exc
    reader = QImageReader(str(path))
    size = reader.size()
    if not reader.canRead() or (size.isValid() and max(size.width(), size.height()) > MAX_ART_SIDE):
        raise PackError(f'状态 {state} 的图片无法解码或尺寸过大')
    return path


def _state(folder, state, value):
    if isinstance(value, str):
        path = _art(folder, value, state)
        kind = 'animated' if path.suffix.lower() == '.gif' else 'image'
        return {'source': QUrl.fromLocalFile(str(path)).toString(), 'kind': kind,
                'frames': 1, 'fps': 1, 'columns': 1}
    if not isinstance(value, dict):
        raise PackError(f'状态 {state} 需为图片文件名或精灵图对象')
    path = _art(folder, value.get('sheet'), state)
    if path.suffix.lower() == '.gif':
        raise PackError(f'状态 {state} 的精灵图不能是 GIF')
    frames, fps = value.get('frames'), value.get('fps', 8)
    columns = value.get('columns', frames)
    if type(frames) is not int or not 1 <= frames <= 64:
        raise PackError(f'状态 {state} 的 frames 需为 1–64')
    if type(fps) is not int or not 1 <= fps <= 30:
        raise PackError(f'状态 {state} 的 fps 需为 1–30')
    if type(columns) is not int or not 1 <= columns <= frames:
        raise PackError(f'状态 {state} 的 columns 需为 1–frames')
    return {'source': QUrl.fromLocalFile(str(path)).toString(), 'kind': 'sheet',
            'frames': frames, 'fps': fps, 'columns': columns}


def load_pack(folder, *, builtin=False):
    """Validate ``folder/pet.json`` and return the pack; raises PackError."""
    folder = Path(folder)
    pack_id = folder.name
    if not PACK_ID.fullmatch(pack_id):
        raise PackError('文件夹名只能用小写字母、数字、- 和 _')
    manifest = folder / 'pet.json'
    try:
        if manifest.stat().st_size > MAX_MANIFEST_BYTES:
            raise PackError('pet.json 过大')
    except OSError as exc:
        raise PackError('缺少 pet.json') from exc
    data = SessionStore.read(manifest, None)
    if not isinstance(data, dict):
        raise PackError('pet.json 不是有效的 JSON 对象')
    if data.get('format', 1) != 1:
        raise PackError('不支持的 pet.json 格式版本')
    name = data.get('name', pack_id)
    if not isinstance(name, str) or not name.strip():
        raise PackError('name 需为非空文字')
    width, height = _size(data.get('size', 96))
    states = data.get('states')
    if not isinstance(states, dict) or 'idle' not in states:
        raise PackError('states 必须至少包含 idle')
    smooth, facing = data.get('smooth', True), data.get('facing', 'right')
    if type(smooth) is not bool:
        raise PackError('smooth 需为 true 或 false')
    if facing not in ('left', 'right'):
        raise PackError('facing 需为 "left" 或 "right"')
    unknown = sorted(set(states) - set(STATES))
    if unknown:
        raise PackError('未知的状态：' + '、'.join(map(str, unknown)))
    faces = data.get('faces', {})
    if not isinstance(faces, dict):
        raise PackError('faces 需为 {状态: 图片} 对象')
    unknown = sorted(set(faces) - set(STATES))
    if unknown:
        raise PackError('faces 里有未知的状态：' + '、'.join(map(str, unknown)))
    interactions = data.get('interactions', {})
    if not isinstance(interactions, dict):
        raise PackError('interactions 需为 {动作: 图片} 对象')
    unknown = sorted(set(interactions) - set(INTERACTIONS))
    if unknown:
        raise PackError('interactions 里有未知的动作：' + '、'.join(map(str, unknown)))
    # Animation code is bundled with Revon. No QML or scripts from user packs.
    motion, mini, winter_mini, lunar_mini = {}, {}, {}, {}
    outfits = []
    lunar_actions, lunar_sheets = {}, {}
    if builtin and pack_id == 'aurora' and data.get('motion') == 'aurora-01':
        for atlas in ('idle', 'steps', 'views', 'poses', 'leap'):
            sheet = _art(folder, atlas+'.png', atlas)
            size = QImageReader(str(sheet)).size()
            if (size.width(), size.height()) != (1536, 1024):
                raise PackError('雪狐动作图集尺寸不符。')
            motion[atlas] = QUrl.fromLocalFile(str(sheet)).toString()
        # Each seasonal rig uses its own source coordinates. Treat an
        # absent drawing as a missing option, independent of the other sets.
        outfits.append({'id': 'classic', 'name': '极光原装', 'source': motion['idle']})
        for outfit_id, title in AURORA_OUTFITS.items():
            try:
                drawing = _art(folder, outfit_id+'.png', outfit_id)
                if QImageReader(str(drawing)).size().toTuple() == (1585, 992):
                    outfits.append({'id': outfit_id, 'name': title,
                                    'source': QUrl.fromLocalFile(str(drawing)).toString()})
            except PackError:
                pass
        present = {choice['id'] for choice in outfits}
        if 'lunar' in present:
            # Keep the gesture set self-contained. A missing optional
            # reaction may only use other drawings from this costume.
            for key in LUNAR_SHEETS:
                size = (1774, 887) if key in ('left', 'right') else (1254, 1254)
                try:
                    board = _art(folder, f'lunar_q_{key}.png', key)
                    if QImageReader(str(board)).size().toTuple() == size:
                        lunar_sheets[key] = QUrl.fromLocalFile(str(board)).toString()
                except PackError:
                    pass
            if all(key in lunar_sheets for key in LUNAR_CORE):
                # The existing public mini.lunar entry is the fall sheet.
                lunar_mini['lunar'] = lunar_sheets['fall']
            else:
                lunar_sheets.clear()
            for action in LUNAR_ACTIONS:
                if action in ('lantern', 'drop'):
                    if lunar_mini:
                        lunar_actions[action] = lunar_sheets['left' if action == 'lantern' else 'pickup']
                    continue
                try:
                    board = _art(folder, f'lunar_{action}.png', action)
                    sheet_width = 1705 if action == 'startle' else 1706
                    if QImageReader(str(board)).size().toTuple() == (sheet_width, 922):
                        lunar_actions[action] = QUrl.fromLocalFile(str(board)).toString()
                except PackError:
                    pass
        if 'christmas' in present:
            # Never borrow the other outfit's frames if a sheet is missing.
            # The second fall sequence is optional on partial installations.
            for action in ('left', 'right', 'pickup', 'struggle', 'land', 'fall', 'fall_alt'):
                size = (1774, 887) if action in ('left', 'right') else (1254, 1254)
                try:
                    board = _art(folder, f'christmas_{action}.png', action)
                    if QImageReader(str(board)).size().toTuple() == size:
                        winter_mini[action] = QUrl.fromLocalFile(str(board)).toString()
                except PackError:
                    pass
            if not {'left', 'right', 'pickup', 'struggle', 'land', 'fall'} <= winter_mini.keys():
                winter_mini.clear()
        # The extra head-pat sheets are optional. A partial local update
        # must leave the original pet, taps and Q-mode interactions usable.
        for atlas in ('pat_soft', 'pat_cheer', 'pat_laugh'):
            try:
                board = _art(folder, atlas+'.png', atlas)
                size = QImageReader(str(board)).size()
                if (size.width(), size.height()) == (1774, 887):
                    motion[atlas] = QUrl.fromLocalFile(str(board)).toString()
            except PackError:
                pass
        # The two optional source boards are sampled at their original pixel
        # coordinates. A missing/old board leaves the regular actor intact.
        for atlas, expected in (('overview', (2200,3318)), ('reactions', (1536,1024))):
            try:
                board = _art(folder, atlas+'.png', atlas)
                size = QImageReader(str(board)).size()
                if (size.width(), size.height()) == expected:
                    mini[atlas] = QUrl.fromLocalFile(str(board)).toString()
            except PackError:
                pass
    return {'id': pack_id, 'name': name.strip()[:MAX_NAME], 'builtin': builtin, 'motion': motion,
            'mini': mini if len(mini) == 2 else {}, 'winter_mini': winter_mini,
            'lunar_mini': lunar_mini, 'lunar_sheets': lunar_sheets,
            'lunar_actions': lunar_actions, 'outfits': outfits,
            'folder': str(folder), 'width': width, 'height': height, 'smooth': smooth, 'facing': facing,
            'states': {state: _state(folder, state, value) for state, value in states.items()},
            'faces': {state: QUrl.fromLocalFile(str(_art(folder, value, state))).toString()
                      for state, value in faces.items()},
            'interactions': {act: QUrl.fromLocalFile(str(_art(folder, value, act))).toString()
                             for act, value in interactions.items()}}


def art_for(pack, state):
    """The art to show for an animation state; undeclared states use the idle art."""
    return pack['states'].get(state) or pack['states']['idle']


# Filename keywords for importing a folder of images, best match first per state.
IMPORT_KEYWORDS = {
    'idle': ('default', 'idle', 'normal', 'neutral', '默认', '待机', '普通'),
    'think': ('serious', 'think', 'focus', '认真', '思考'),
    'happy': ('happy', 'smile', 'joy', 'success', 'laugh', '开心', '高兴'),
    'worried': ('confused', 'puzzled', 'worried', 'worry', 'sad', 'error', 'surprised', '困惑', '担心', '疑惑', '惊讶'),
    'sleep': ('sleep', 'tired', 'rest', '睡'),
    'walk': ('walk', 'move', '走'),
}
BODY_KEYWORDS = ('sprite', 'body', 'full', 'character', '立绘', '全身', '角色')
FACE_FOLDERS = ('expressions', 'expression', 'faces', 'face', '表情')
MAX_IMPORT_FILES = 64


def _images(folder):
    try:
        return sorted(p for p in folder.iterdir()
                      if p.is_file() and p.suffix.lower() in ART_SUFFIXES and p.stat().st_size <= MAX_ART_BYTES)
    except OSError:
        return []


def _match(files):
    """Map image files to states by filename keyword; unmatched files are ignored."""
    chosen = {}
    for state, words in IMPORT_KEYWORDS.items():
        for word in words:
            hit = next((f for f in files if word in f.stem.lower() and f not in chosen.values()), None)
            if hit is not None:
                chosen[state] = hit
                break
    return chosen


def _fit(path, longest):
    """Display size keeping the image's aspect, with the longer side at ``longest``."""
    size = QImageReader(str(path)).size()
    if not size.isValid() or size.isEmpty():
        return [96, 96]
    scale = longest / max(size.width(), size.height())
    return [max(SIZE_RANGE[0], min(SIZE_RANGE[1], round(v * scale))) for v in (size.width(), size.height())]


def plan_import(source):
    """Work out a pack from a folder of images; returns (manifest, {relative path: source file}).

    Two layouts are understood: a folder of expression images (``happy.png`` ...)
    that each become a state; or a body image (``*sprite*`` / ``*body*`` / the only
    top-level image) plus an ``expressions/`` (or ``faces/``) subfolder, where the
    body is the pet and the expressions pop up as a face next to it.
    """
    source = Path(source)
    top = _images(source)
    sub = next((source / n for n in FACE_FOLDERS if (source / n).is_dir()), None)
    faces = _match(_images(sub)) if sub is not None else {}
    body = next((f for w in BODY_KEYWORDS for f in top if w in f.stem.lower()), None)
    if body is None and faces and len(top) == 1:
        body = top[0]
    if body is not None and faces:
        files = {body.name: body, **{f'faces/{f.name}': f for f in faces.values()}}
        return ({'size': _fit(body, 220), 'states': {'idle': body.name},
                 'faces': {state: f'faces/{f.name}' for state, f in faces.items()}}, files)
    images = top or (_images(sub) if sub is not None else [])
    states = _match(images)
    if 'idle' not in states and images:
        states['idle'] = next((f for f in images if f not in states.values()), images[0])
    if not states:
        raise PackError('文件夹里没有可用的图片（支持 png / jpg / webp / bmp / gif / svg）')
    return ({'size': _fit(states['idle'], 128), 'states': {s: f.name for s, f in states.items()}},
            {f.name: f for f in states.values()})


def import_folder(home, source, pack_id, name):
    """Copy a folder of images into ``<home>/gui/qt/pets/<pack_id>`` as a validated pack.

    Only a folder made by an earlier import is replaced; a hand-made pack is left alone.
    """
    if not PACK_ID.fullmatch(pack_id):
        raise PackError('宠物包名称无效')
    manifest, files = plan_import(source)
    if len(files) > MAX_IMPORT_FILES:
        raise PackError('图片太多')
    target = Path(home) / 'gui' / 'qt' / 'pets' / pack_id
    if target.exists():
        previous = SessionStore.read(target / 'pet.json', None)
        if not (isinstance(previous, dict) and previous.get('imported') is True):
            raise PackError(f'已有手工制作的宠物包「{pack_id}」，请先把它移出宠物包文件夹')
    # Stage under a valid but unused id, validate, then swap in.
    staging = target.with_name(f'{pack_id[:20]}-import-{uuid.uuid4().hex[:8]}')
    try:
        for relative, path in files.items():
            (staging / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, staging / relative)
        manifest = {'format': 1, 'name': (name or '').strip()[:MAX_NAME] or pack_id, 'imported': True,
                    'source': str(source), **manifest}
        (staging / 'pet.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        load_pack(staging)
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
    except OSError as exc:
        raise PackError('无法写入宠物包文件夹') from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return load_pack(target)


def new_pack_id(home, source):
    """A free folder name for a pack imported from ``source``."""
    source = Path(source)
    stem = source.parent.name if source.name.lower() in ('assets', 'images', 'img', 'art') + FACE_FOLDERS \
        else source.name
    base = re.sub(r'[^a-z0-9_-]+', '-', stem.lower()).strip('-_')[:24]
    base = base if PACK_ID.fullmatch(base or '') else 'my-pet'
    taken = {p.name for p in BUILTIN_ROOT.iterdir()} if BUILTIN_ROOT.is_dir() else set()
    folder = Path(home) / 'gui' / 'qt' / 'pets'
    candidate, n = base, 2
    while candidate in taken or (folder / candidate).exists():
        candidate, n = f'{base}-{n}', n + 1
    return candidate


def animation_state(mood, ambient):
    """Map the agent mood and the pet's own ambient activity to an animation state.

    An agent mood (thinking, happy, worried) always wins over what the pet was
    doing on its own (idle, walking, sleeping).
    """
    if mood in MOODS:
        return mood
    return ambient if ambient in AMBIENT else 'idle'


def scan_packs(home):
    """Built-in packs overlaid by valid user packs; returns (packs by id, error messages)."""
    packs, errors = {}, []
    for folder in sorted(BUILTIN_ROOT.iterdir()) if BUILTIN_ROOT.is_dir() else []:
        if folder.is_dir():
            try:
                packs[folder.name] = load_pack(folder, builtin=True)
            except PackError as exc:
                errors.append(f'内置宠物 {folder.name} 无效：{exc}')
    user = Path(home) / 'gui' / 'qt' / 'pets'
    try:
        folders = sorted(p for p in user.iterdir() if p.is_dir() and not p.name.startswith('.'))
    except OSError:
        folders = []
    for folder in folders[:64]:
        try:
            pack = load_pack(folder)
        except PackError as exc:
            fallback = '，已改用内置形象' if folder.name in packs else ''
            errors.append(f'宠物包「{folder.name}」无效：{exc}{fallback}')
            continue
        if folder.name in packs:
            pack['builtin'] = True  # replaced art for a built-in pet
            pack['custom'] = True
        packs[pack['id']] = pack
    return packs, errors


class MoodTracker:
    """Derive the pet's mood from the agent: thinking, a short happy/worried flash, or nothing."""

    def __init__(self):
        self._busy = False
        self._error = ''
        self._flash = ''
        self._until = 0.0

    def update(self, *, busy, error, approvals, stopped, now):
        error = error or ''
        if self._busy and not busy and not error and not stopped:
            self._flash, self._until = 'happy', now + HAPPY_MS / 1000
        if error and error != self._error:
            self._flash, self._until = 'worried', now + WORRIED_MS / 1000
        self._busy, self._error = bool(busy), error
        return self.mood(approvals=approvals, now=now)

    def mood(self, *, approvals, now):
        flash = self._flash if now < self._until else ''
        if approvals or flash == 'worried':
            return 'worried'
        if self._busy:
            return 'think'
        return flash

    def remaining_ms(self, now):
        return max(0, int((self._until - now) * 1000)) if self._flash and now < self._until else 0


class PetController(QObject):
    changed = Signal()
    moodChanged = Signal()
    playRequested = Signal(str)

    def __init__(self, home, parent=None, *, clock=time.monotonic):
        super().__init__(parent)
        self.home = Path(home)
        self.folder = self.home / 'gui' / 'qt' / 'pets'
        self._clock = clock
        self._packs, self._errors = {}, []
        self._enabled = False
        self._current = DEFAULT_PET
        self._names = {}
        self._position = None
        self._error = ''
        self._tracker = MoodTracker()
        self._mood = ''
        self._agent = None
        self._expiry = QTimer(self, singleShot=True)
        self._expiry.timeout.connect(self._observe)
        self._load_settings()
        self._scan()

    # ------------------------------------------------------------- settings

    def _load_settings(self):
        settings = SessionStore.read(desktop_config(self.home), {})
        data = settings.get('pets') if isinstance(settings, dict) else None
        data = data if isinstance(data, dict) else {}
        self._enabled = data.get('enabled') is True
        self._roaming = data.get('roaming', True) is not False
        self._chibi = data.get('chibi', True) is not False
        outfit = data.get('auroraOutfit')
        self._outfit = outfit if isinstance(outfit, str) and outfit in AURORA_OUTFITS else 'classic'
        current = data.get('current')
        self._current = current if isinstance(current, str) and PACK_ID.fullmatch(current) else DEFAULT_PET
        names = data.get('names')
        self._names = {k: v.strip()[:MAX_NAME] for k, v in (names.items() if isinstance(names, dict) else ())
                       if isinstance(k, str) and PACK_ID.fullmatch(k) and isinstance(v, str) and v.strip()}
        position = data.get('position')
        if (isinstance(position, list) and len(position) == 2
                and all(type(v) is int and abs(v) <= COORD_LIMIT for v in position)):
            self._position = position

    def _save(self, *, outfit=None):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.folder / '.lock'))
            if not lock.tryLock(2000):
                return '另一个 revon 窗口正在保存宠物设置，请稍后重试。'
            try:
                path = desktop_config(self.home)
                settings = SessionStore.read(path, {})
                settings = settings if isinstance(settings, dict) else {}
                prior = settings.get('pets')
                prior = prior if isinstance(prior, dict) else {}
                if outfit is not None:
                    # An outfit change is independent of the name, anchor,
                    # companion selection and visibility in other windows.
                    preferences = dict(prior)
                    preferences.pop('auroraOutfit', None)
                else:
                    outfit = prior.get('auroraOutfit')
                    preferences = {'enabled': self._enabled, 'current': self._current,
                                   'names': self._names, 'position': self._position}
                    if not self._chibi:
                        preferences['chibi'] = False
                    if not self._roaming:
                        preferences['roaming'] = False
                if isinstance(outfit, str) and outfit in AURORA_OUTFITS:
                    preferences['auroraOutfit'] = outfit
                settings['pets'] = preferences
                SessionStore.atomic(path, settings)
            finally:
                lock.unlock()
        except OSError:
            return '无法保存宠物设置。'
        return ''

    def _persist(self):
        error = self._save()
        if error:
            self._error = error
        self.changed.emit()

    def _scan(self):
        self._packs, self._errors = scan_packs(self.home)
        if self._current not in self._packs:
            if self._packs:
                missing = self._current
                self._current = DEFAULT_PET if DEFAULT_PET in self._packs else next(iter(self._packs))
                if missing != DEFAULT_PET:
                    self._errors.append(f'找不到宠物「{missing}」，已改用{self._display(self._current)}。')
        self._error = '\n'.join(self._errors)

    def _display(self, pack_id):
        pack = self._packs.get(pack_id)
        return self._names.get(pack_id) or (pack['name'] if pack else pack_id)

    # ------------------------------------------------------------ properties

    def _outfit_source(self, pack):
        if self._outfit == 'classic':
            return ''
        for choice in pack.get('outfits', []):
            if choice['id'] == self._outfit:
                return choice['source']
        return ''

    def _current_map(self):
        pack = self._packs.get(self._current)
        if pack is None:
            return {}
        source = self._outfit_source(pack)
        outfit = self._outfit if source else 'classic'
        mini_key = {'christmas': 'winter_mini', 'lunar': 'lunar_mini'}.get(outfit, 'mini')
        mini = pack.get(mini_key, {})
        return {'id': pack['id'], 'name': self._display(pack['id']), 'width': pack['width'],
                'outfits': pack.get('outfits', []), 'outfit': outfit, 'outfitSource': source,
                'height': pack['height'], 'smooth': pack['smooth'], 'facing': pack['facing'],
                'motion': pack.get('motion', {}),
                'mini': mini,
                'lunarSheets': pack.get('lunar_sheets', {}) if outfit == 'lunar' and mini else {},
                'lunarActions': pack.get('lunar_actions', {}) if outfit == 'lunar' else {},
                'faces': pack.get('faces', {}), 'interactions': pack.get('interactions', {}),
                'states': {s: art_for(pack, s) for s in STATES}}

    def _rows(self):
        return [{'id': pack['id'], 'name': self._display(pack['id']), 'defaultName': pack['name'],
                 'builtin': pack['builtin'], 'custom': bool(pack.get('custom')),
                 'outfitSource': self._outfit_source(pack),
                 'outfit': self._outfit if pack.get('outfits') else 'classic',
                 'motion': bool(pack.get('motion')), 'preview': pack['states']['idle']['source'], 'kind': pack['states']['idle']['kind'],
                 'frames': pack['states']['idle']['frames'], 'columns': pack['states']['idle']['columns']}
                for pack in sorted(self._packs.values(), key=lambda p: (not p['builtin'], p['id']))]

    enabled = Property(bool, lambda s: s._enabled and bool(s._packs), notify=changed)
    currentId = Property(str, lambda s: s._current if s._current in s._packs else '', notify=changed)
    current = Property('QVariantMap', _current_map, notify=changed)
    packs = Property('QVariantList', _rows, notify=changed)
    error = Property(str, lambda s: s._error, notify=changed)
    hasPosition = Property(bool, lambda s: s._position is not None, notify=changed)
    posX = Property(int, lambda s: s._position[0] if s._position else 0, notify=changed)
    posY = Property(int, lambda s: s._position[1] if s._position else 0, notify=changed)
    folderPath = Property(str, lambda s: str(s.folder), constant=True)
    mood = Property(str, lambda s: s._mood, notify=moodChanged)
    roaming = Property(bool, lambda s: s._roaming, notify=changed)

    chibi = Property(bool, lambda s: s._chibi, notify=changed)

    @Slot(str)
    def setOutfit(self, outfit):
        choices = self._packs.get(self._current, {}).get('outfits', [])
        if outfit == self._outfit or not any(row['id'] == outfit for row in choices):
            return
        error = self._save(outfit=outfit)
        if not error:
            self._outfit = outfit
        self._error = error or '\n'.join(self._errors)
        self.changed.emit()

    @Slot(bool)
    def setChibi(self, value):
        if self._chibi != value:
            self._chibi = value
            self._persist()

    @Slot(bool)
    def setRoaming(self, value):
        if self._roaming != value:
            self._roaming = value
            self._persist()

    @Slot(str)
    def play(self, action):
        if self.enabled and self._packs.get(self._current, {}).get('motion'):
            self.playRequested.emit(action)

    @Slot(int, int, result='QVariantMap')
    def workArea(self, x, y):
        screen = QGuiApplication.screenAt(QPoint(x,y)) or QGuiApplication.primaryScreen()
        r = screen.availableGeometry()
        return dict(left=r.x(), top=r.y(), right=r.x()+r.width(), bottom=r.y()+r.height())

    @Slot(int, int, int, result=int)
    def attention(self, x, y, width):
        # A local bearing, never a screen capture, hook or history of pointer coordinates.
        if not self.enabled or not self._packs.get(self._current, {}).get('motion'):
            return -1
        pos = QCursor.pos()
        dx, dy = pos.x()-x, pos.y()-y
        if dx*dx+dy*dy > (width*1.15)**2:
            return -1
        if abs(dx) < width*.12:
            return 0
        angle = 1 if abs(dx) < width*.48 else 2
        return angle if dx > 0 else 8-angle

    # ----------------------------------------------------------------- slots

    @Slot(bool)
    def setEnabled(self, value):
        if self._enabled != bool(value):
            self._enabled = bool(value)
            self._persist()

    @Slot()
    def toggle(self):
        self.setEnabled(not self._enabled)

    @Slot(str)
    def select(self, pack_id):
        if pack_id in self._packs and pack_id != self._current:
            self._current = pack_id
            self._persist()

    @Slot(str, str)
    def rename(self, pack_id, name):
        if pack_id not in self._packs:
            return
        name = (name or '').strip()[:MAX_NAME]
        if name and name != self._packs[pack_id]['name']:
            self._names[pack_id] = name
        else:
            self._names.pop(pack_id, None)
        self._persist()

    @Slot(int, int)
    def savePosition(self, x, y):
        position = [max(-COORD_LIMIT, min(COORD_LIMIT, int(x))), max(-COORD_LIMIT, min(COORD_LIMIT, int(y)))]
        if position != self._position:
            self._position = position
            error = self._save()
            if error:
                self._error = error
                self.changed.emit()

    @Slot(result=QUrl)
    def packFolder(self):
        """The user pack folder, created on demand so it can be opened in the file manager."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return QUrl.fromLocalFile(str(self.folder))

    @Slot(QUrl, bool, result=str)
    def importFolder(self, url, replace_current):
        """Make a pet pack from a folder of the user's own images; returns an error message or ''."""
        source = Path(url.toLocalFile()) if url.isLocalFile() else None
        if source is None or not source.is_dir():
            return '请选择一个图片文件夹。'
        if replace_current:
            pack_id, name = self._current, self._display(self._current)
        else:
            pack_id = new_pack_id(self.home, source)
            name = (source.parent if source.name.lower() in ('assets', 'expressions') else source).name
        try:
            import_folder(self.home, source, pack_id, name)
        except PackError as exc:
            self._error = f'导入失败：{exc}'
            self.changed.emit()
            return self._error
        self._scan()
        if pack_id in self._packs:
            self._current = pack_id
        self._persist()
        return ''

    @Slot()
    def reload(self):
        self._scan()
        self.changed.emit()

    @Slot(str, str, result=str)
    def animationState(self, mood, ambient):
        return animation_state(mood, ambient)

    # ------------------------------------------------------------ agent mood

    def bind(self, controller, workbench=None):
        """Follow the chat controller (busy / error / status) and pending approvals."""
        self._agent = (controller, workbench)
        controller.changed.connect(self._observe)
        if workbench is not None:
            workbench.changed.connect(self._observe)
            if hasattr(workbench, 'codingChanged'):
                workbench.codingChanged.connect(self._observe)
        self._observe()

    def observe(self, *, busy, error, approvals, stopped=False):
        now = self._clock()
        self._set_mood(self._tracker.update(busy=busy, error=error, approvals=approvals,
                                            stopped=stopped, now=now))
        remaining = self._tracker.remaining_ms(now)
        if remaining:
            self._expiry.start(remaining + 20)

    @Slot()
    def _observe(self):
        if self._agent is None:
            self._set_mood(self._tracker.mood(approvals=0, now=self._clock()))
            return
        controller, workbench = self._agent
        approvals = len(workbench.property('approvals') or []) if workbench is not None else 0
        coding = (workbench.property('coding') or {}) if workbench is not None else {}
        active = controller.property('anyBusy') or controller.property('busy') or coding.get('taskRunning')
        self.observe(busy=bool(active), error=controller.property('error') or '',
                     approvals=approvals, stopped=controller.property('status') == '已停止')

    def _set_mood(self, mood):
        if mood != self._mood:
            self._mood = mood
            self.moodChanged.emit()
