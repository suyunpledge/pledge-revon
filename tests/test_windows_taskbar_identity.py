"""The desktop and its shortcuts must share one Windows taskbar group."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


GUI = Path(__file__).resolve().parents[1] / 'revon-gui'
sys.path.insert(0, str(GUI))
from desktop.windows_identity import APP_USER_MODEL_ID


class TaskbarIdentityTests(unittest.TestCase):
    def test_installer_assigns_the_same_id_to_both_shortcuts(self):
        installer = (GUI / 'desktop/installer/revon.iss').read_text(encoding='utf-8-sig')
        self.assertIn(f'#define TaskbarAppId "{APP_USER_MODEL_ID}"', installer)
        links = installer.split('[Icons]', 1)[1].split('[Registry]', 1)[0]
        for folder in ('autoprograms', 'autodesktop'):
            line, = [line for line in links.splitlines() if '{' + folder + '}' in line]
            self.assertIn('AppUserModelID: "{#TaskbarAppId}"', line)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows Shell properties')
    def test_source_shortcut_and_running_process_agree(self):
        from textwrap import dedent

        probe = dedent("""
            import ctypes
            from desktop.windows_identity import set_taskbar_identity
            set_taskbar_identity()
            value = ctypes.c_void_p()
            ctypes.OleDLL('shell32').GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value))
            try:
                print(ctypes.wstring_at(value))
            finally:
                ctypes.windll.ole32.CoTaskMemFree(value)
        """)
        process_id = subprocess.check_output([sys.executable, '-c', probe], cwd=GUI, text=True).strip()
        self.assertEqual(process_id, APP_USER_MODEL_ID)
        with tempfile.TemporaryDirectory() as tmp:
            script = """
                $ErrorActionPreference = 'Stop'
                $path = Join-Path $env:REVON_QA_LINK_DIR 'Revon.lnk'
                $w = New-Object -ComObject WScript.Shell
                $link = $w.CreateShortcut($path)
                $link.TargetPath = $env:ComSpec
                $link.Arguments = '/?'
                $link.Save()
                & ./desktop/set-shortcut-identity.ps1 -ShortcutPath $path
                $link = $w.CreateShortcut($path)
                if ($link.TargetPath -ne $env:ComSpec -or $link.Arguments -ne '/?') { throw 'Link changed' }
                $s = New-Object -ComObject Shell.Application
                $s.NameSpace($env:REVON_QA_LINK_DIR).ParseName('Revon.lnk').ExtendedProperty('System.AppUserModel.ID')
            """
            shortcut_id = subprocess.check_output(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script],
                cwd=GUI, env={**os.environ, 'REVON_QA_LINK_DIR': tmp}, text=True,
            ).strip()
            self.assertEqual(shortcut_id, process_id)
