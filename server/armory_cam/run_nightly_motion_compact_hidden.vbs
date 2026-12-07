Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
py = "C:\Python314\python.exe"
script = dir & "\nightly_motion_compactor.py"
logFile = "S:\ArmoryCam\logs\nightly_motion_compact.log"
cmd = "cmd.exe /c """"" & py & """ """ & script & """ --date all-past >> """ & logFile & """ 2>&1"""
rc = sh.Run(cmd, 0, True)
WScript.Quit rc
