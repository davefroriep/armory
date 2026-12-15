Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
py = "C:\Python314\python.exe"
script = dir & "\nightly_clip_audit.py"
logFile = "S:\ArmoryCam\logs\nightly_clip_audit.log"
cmd = "cmd.exe /c """"" & py & """ """ & script & """ --auto-queue --stage-backfills --hybrid-model yolo11m-pose.pt >> """ & logFile & """ 2>&1"""
rc = sh.Run(cmd, 0, True)
WScript.Quit rc
