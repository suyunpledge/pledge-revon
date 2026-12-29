"""Local, opt-in Mandarin speech. Only plain text goes down the pipe."""
import os
from pathlib import Path
import subprocess
from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

# Windows PowerShell has the .NET Framework System.Speech bindings. Speak(string)
# consumes plain text, not SSML. No lesson text is interpolated into the script.
_SCRIPT = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$voice=[System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voice.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female,
      [System.Speech.Synthesis.VoiceAge]::Adult,0,[Globalization.CultureInfo]::GetCultureInfo('zh-CN'))
    $voice.Rate=[int]$env:REVON_TUTOR_RATE
    $inputReader=[IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
    $text=$inputReader.ReadToEnd()
    $voice.Speak($text)
} finally { $voice.Dispose() }
"""


def launch(text,rate):
    exe=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    env={key:os.environ[key] for key in ('SystemRoot','WINDIR','ProgramFiles','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA') if key in os.environ}
    env.update(PATH=str(exe.parent)+os.pathsep+str(exe.parents[2]),REVON_TUTOR_RATE=str(rate))
    proc=subprocess.Popen([str(exe),'-NoProfile','-NonInteractive','-Command',_SCRIPT],stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,
                          cwd=exe.parent,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        proc.stdin.write(text[:800].encode('utf8'))
        proc.stdin.close()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    return proc


class LocalVoice(QObject):
    changed=Signal()
    ended=Signal()
    def __init__(self,parent):
        super().__init__(parent)
        self._process=None
        self._error=''
        self._timer=QTimer(self)
        self._timer.setInterval(110)
        self._timer.timeout.connect(self._poll)

    talking=Property(bool,lambda self:self._process is not None,notify=changed)
    error=Property(str,lambda self:self._error,notify=changed)

    @Slot(str,int)
    def speak(self,text,speed):
        self.stop()
        if not text or not self.parent().host.enabled:
            return
        self._error=''
        try:
            self._process=launch(text, max(-3,min(4,speed)))
            self._timer.start()
        except (OSError,ValueError):
            self._error='本机朗读不可用，可继续看板书。'
        self.changed.emit()

    def _poll(self):
        if self._process is None or self._process.poll() is None:
            return
        code=self._process.returncode
        self._process=None
        self._timer.stop()
        self._error='未能使用本机语音，已切换为静音。' if code else ''
        self.changed.emit()
        self.ended.emit()

    @Slot()
    def stop(self):
        self._timer.stop()
        proc,self._process=self._process,None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=1)
            except (OSError,subprocess.TimeoutExpired):
                pass
            self.changed.emit()
