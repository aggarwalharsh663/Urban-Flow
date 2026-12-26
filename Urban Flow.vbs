' Urban Flow - Adaptive Traffic Signal System
' Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
'
' Original Author & Sole Intellectual Property Owner: Urban Flow
' Any additions, modifications, or contributed files to this project automatically
' and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
strCurDir = FSO.GetParentFolderName(WScript.ScriptFullName)

' Locate Python executable
strPython = ""
If FSO.FileExists(strCurDir & "\backend\python\pythonw.exe") Then
    strPython = strCurDir & "\backend\python\pythonw.exe"
ElseIf FSO.FileExists(strCurDir & "\backend\python\python.exe") Then
    strPython = strCurDir & "\backend\python\python.exe"
ElseIf FSO.FileExists(strCurDir & "\backend\.venv\Scripts\pythonw.exe") Then
    strPython = strCurDir & "\backend\.venv\Scripts\pythonw.exe"
ElseIf FSO.FileExists(strCurDir & "\backend\.venv\Scripts\python.exe") Then
    strPython = strCurDir & "\backend\.venv\Scripts\python.exe"
End If

' Run unified desktop launcher
If strPython <> "" And FSO.FileExists(strCurDir & "\launch_app.py") Then
    WshShell.CurrentDirectory = strCurDir
    WshShell.Run """" & strPython & """ """ & strCurDir & "\launch_app.py""", 0, False
ElseIf FSO.FileExists(strCurDir & "\Run Urban Flow.bat") Then
    WshShell.Run """" & strCurDir & "\Run Urban Flow.bat""", 1, False
Else
    MsgBox "Urban Flow runtime was not found. Please verify that backend\python\python.exe exists.", 16, "Urban Flow Launch Error"
End If
