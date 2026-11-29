' Urban Flow - Adaptive Traffic Signal System
' Copyright (c) 2026 Harsh Aggarwal <aggarwalharsh663@gmail.com>. All rights reserved.
'
' Original Author & Sole Intellectual Property Owner: Harsh Aggarwal
' Any additions, modifications, or contributed files to this project automatically
' and irrevocably vest all copyright and intellectual property rights solely in Harsh Aggarwal.

Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
strCurDir = FSO.GetParentFolderName(WScript.ScriptFullName)

pythonExe = strCurDir & "\backend\python\python.exe"
runWeb = strCurDir & "\run_web.py"

If FSO.FileExists(pythonExe) And FSO.FileExists(runWeb) Then
    WshShell.CurrentDirectory = strCurDir
    WshShell.Run """" & pythonExe & """ """ & runWeb & """", 0, False
Else
    MsgBox "Urban Flow Python runtime or web runner not found.", 16, "Urban Flow Launch Error"
End If
