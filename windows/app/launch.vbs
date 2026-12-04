Option Explicit
Dim fs, sh, root, current, version, action, re, exe, script
Set fs = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fs.GetParentFolderName(WScript.ScriptFullName)
Set current = fs.OpenTextFile(root & "\current.txt", 1)
version = current.ReadLine
current.Close
Set re = New RegExp
re.Pattern = "^[0-9A-Za-z][0-9A-Za-z.\-]+$"
If Not re.Test(version) Then WScript.Quit 1
exe = root & "\versions\" & version & "\app\Zhiji.exe"
sh.Run Chr(34) & exe & Chr(34), 1, False
