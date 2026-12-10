' Silent launcher for lit-warmup.ps1 (no console window).
' Register it with a daily trigger, e.g. 02:55, before the literature run.
Dim fso, sh, here, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\lit-warmup.ps1"""
sh.Run cmd, 0, False
