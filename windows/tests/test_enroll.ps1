# Read-only regression for Windows PowerShell 5.1, without prompting or enrolling a certificate.
$ErrorActionPreference='Stop'
$script=Join-Path $PSScriptRoot '../enroll-publisher.ps1'
$tokens=$null
$errors=$null
[void][Management.Automation.Language.Parser]::ParseFile((Resolve-Path $script),[ref]$tokens,[ref]$errors)
if($errors.Count){throw $errors[0]}
try{
  & $script -CheckOnly -BackupDirectory $PSScriptRoot -PublicDirectory $PSScriptRoot
}catch{
  if($_.Exception.Message -match '独立备份介质|已有正式发布证书|已有签名登记窗口'){Write-Output 'PASS safe refusal';return}
  throw
}
throw 'Expected enrollment preflight to refuse.'
