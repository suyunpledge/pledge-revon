"""Visible human checks halt input. No classification of challenge contents or answers."""

from __future__ import annotations

import re
import unicodedata
from collections import deque

# OCR may mix simplified and traditional glyphs in the same word.
_GLYPHS = str.maketrans(
    "請機驗證確認類進後繼續們統檢測計網絡發異從來", "请机验证确认类进后继续们统检测计网络发异从来"
)
_REQUEST_CLAUSE = re.compile(r"[,;:!?.。]\s*(?=please\b|请)")


def _fragments(parts):
    for value in parts:
        if not isinstance(value, str):
            continue
        text = unicodedata.normalize("NFKC", value[:512]).casefold()
        if not text.isascii():
            text = text.translate(_GLYPHS)
        # Split only before a polite request. Either side may contain the
        # prompt, and its continuation may wrap onto the next line.
        clauses = _REQUEST_CLAUSE.split(text) if "please" in text or "请" in text else (text,)
        for clause in clauses:
            yield "".join(c for c in clause if c.isalnum())


# Only prompt-like phrases. An ordinary search for CAPTCHA, an SMS field, a
# privacy footer or a help article about reCAPTCHA must not suspend input.
_PROMPT = re.compile(
    r"(?:please)?(?:ia?mnotarobot|(?:verify|confirm|prove)(?:that)?you(?:are|re)"
    r"(?:a?human|notarobot)|complete(?:the)?(?:recaptcha|captcha)|humanverificationrequired)"
    r"(?:tocontinue(?:browsing)?)?"
    r"|(?:请先?)?(?:我不是机器人|(?:完成|进行)?人机验证|"
    r"(?:验证|确认|证明)[您你](?:是(?:真人|人类)|不是机器人))(?:后继续)?"
)
# Missing an initial vertical stroke or one glyph in a short verb is common
# in low-contrast OCR. Restrict this tolerance to an otherwise complete prompt.
_OCR_PROMPT = re.compile(
    r"mnotarobot|请[确认验证][您你](?:是(?:真人|人类)|不是机器人)"
    r"|请(?:完成|进行)人机[验证](?:后继续)?"
)
_TRAFFIC = (
    "oursystemshavedetectedunusualtrafficfromyourcomputernetwork",
    "我们的系统检测到您的计算机网络发出了不寻常的流量",
    "我们的系统检测到您的计算机网络存在异常流量",
    "我们的系统检测到来自您的计算机网络的异常流量",
    "从您的计算机网络检测到异常流量",
)


def _matches(parts, *, ocr=False):
    # Only combine short adjacent fragments, never a whole page of unrelated prose.
    recent = deque(maxlen=4)
    for word in _fragments(parts):
        if not word:
            continue
        if word.startswith(_TRAFFIC):
            return True
        if len(word) > 80:
            recent.clear()
            continue
        recent.append(word)
        candidate = ""
        for fragment in reversed(recent):
            candidate = fragment + candidate
            if (
                _PROMPT.fullmatch(candidate)
                or candidate.startswith(_TRAFFIC)
                or (ocr and _OCR_PROMPT.fullmatch(candidate))
            ):
                return True
    return False


def from_controls(controls):
    def visible_labels():
        for item in controls:
            kind = (item.get("control_type") or "").casefold()
            if kind in ("edit", "combobox", "tab_item", "title_bar", "window"):
                continue
            if kind == "checkbox" and item.get("toggle_state") == "on":
                continue
            yield item.get("name")
            if kind in ("button", "checkbox") and item.get("help_text"):
                yield item["help_text"]

    return _matches(visible_labels())


def from_lines(lines):
    return _matches((line.get("text") for line in lines or ()), ocr=True)
