# WScript.Shell handles the target and icon but does not expose AppUserModelID.
param([Parameter(Mandatory)][string]$ShortcutPath)
$ErrorActionPreference = 'Stop'
if (-not ('Revon.ShortcutIdentity' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

namespace Revon {
    public static class ShortcutIdentity {
        [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
        private class ShellLink {}

        [StructLayout(LayoutKind.Sequential)]
        private struct PropertyKey { public Guid Format; public uint Id; }

        [StructLayout(LayoutKind.Explicit, Size = 24)]
        private struct PropVariant {
            [FieldOffset(0)] public ushort Type;
            [FieldOffset(8)] public IntPtr Text;
        }

        [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"),
         InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IPropertyStore {
            void GetCount(out uint count);
            void GetAt(uint index, out PropertyKey key);
            void GetValue(ref PropertyKey key, out PropVariant value);
            void SetValue(ref PropertyKey key, ref PropVariant value);
            void Commit();
        }

        public static void Set(string path, string appId) {
            var link = new ShellLink();
            var value = new PropVariant { Type = 31, Text = Marshal.StringToCoTaskMemUni(appId) };
            try {
                var file = (IPersistFile)link;
                file.Load(path, 2);
                var key = new PropertyKey { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Id = 5 };
                ((IPropertyStore)link).SetValue(ref key, ref value);
                file.Save(path, true);
            } finally {
                Marshal.FreeCoTaskMem(value.Text);
                Marshal.FinalReleaseComObject(link);
            }
        }
    }
}
'@
}
[Revon.ShortcutIdentity]::Set((Get-Item -LiteralPath $ShortcutPath).FullName, 'Pledge.Revon.Desktop')
