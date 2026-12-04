Option Explicit
Dim fs, sh, root, current, version, action, re, exe, script
Set fs = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fs.GetParentFolderName(WScript.ScriptFullName)
Dim repair, previous, candidate, quote, result
Set re = New RegExp
re.Pattern = "^[0-9A-Za-z][0-9A-Za-z.\-]+$"
quote = Chr(34)
If fs.FileExists(root & "\repair.txt") Then
  Set repair = fs.OpenTextFile(root & "\repair.txt", 1)
  previous = repair.ReadLine
  candidate = repair.ReadLine
  repair.Close
  If Not re.Test(previous) Or Not re.Test(candidate) Then WScript.Quit 1
  If LCase(fs.GetFileName(root)) = "program" Then sh.Environment("Process")("ZHIJI_N1_SANDBOX") = fs.GetParentFolderName(root)
  exe = root & "\versions\" & previous & "\runtime\python.exe"
  script = root & "\versions\" & candidate & "\app\provision.py"
  result = sh.Run(quote & exe & quote & " -B " & quote & script & quote & " --repair", 0, True)
  If result <> 0 Then
    MsgBox "Recovery is busy or unavailable. Close Zhiji and retry.", 48, "Zhiji"
    WScript.Quit 1
  End If
End If
If WScript.Arguments.Named.Exists("repair-only") Then WScript.Quit 0
Set current = fs.OpenTextFile(root & "\current.txt", 1)
version = current.ReadLine
current.Close
Set re = New RegExp
re.Pattern = "^[0-9A-Za-z][0-9A-Za-z.\-]+$"
If Not re.Test(version) Then WScript.Quit 1
exe = root & "\versions\" & version & "\app\Zhiji.exe"
sh.Run Chr(34) & exe & Chr(34), 1, False
