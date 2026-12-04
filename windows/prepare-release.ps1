# Release operator tool. The default action only verifies publication inputs.
param(
  [Parameter(Mandatory)][string]$Directory,
  [Parameter(Mandatory)][string]$ApprovedCommit,
  [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$PublisherFingerprint,
  [switch]$CreateDraft
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security.Cryptography.Pkcs
$repo='Hcici2/ZhijiKnowledgeHub'
$exe=Get-Item -LiteralPath (Join-Path $Directory 'Zhiji-Setup-x64.exe')
$file=Get-Item -LiteralPath (Join-Path $Directory 'zhiji-release.p7m')
$cms=[Security.Cryptography.Pkcs.SignedCms]::new()
$cms.Decode([IO.File]::ReadAllBytes($file.FullName))
if($cms.SignerInfos.Count -ne 1){throw '需要唯一的正式发布签名'}
$signer=$cms.SignerInfos[0]
if($signer.DigestAlgorithm.Value -ne '2.16.840.1.101.3.4.2.1'){throw '签名摘要不匹配'}
$fp=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($signer.Certificate.RawData))
if($fp -ne $PublisherFingerprint -or $signer.Certificate.Subject -match 'Zhiji Disposable QA'){throw '必须使用已确认的正式发布证书'}
$approvedPin=(Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'publisher.sha256')).Trim()
if($fp -ne $approvedPin){throw '签名与正式构建信任根不一致'}
$cms.CheckSignature($true)
$m=[Text.Encoding]::UTF8.GetString($cms.ContentInfo.Content)|ConvertFrom-Json
if($m.version -notmatch '^\d+\.\d+\.\d+$' -or !$m.notes -or $m.size -ne $exe.Length -or $m.sha256 -ne (Get-FileHash $exe.FullName).Hash){throw '安装包与版本声明不符'}
$base='https://api.github.com/repos/'+$repo
$main=(Invoke-RestMethod "$base/branches/main" -Headers @{'User-Agent'='Zhiji-Release'}).commit.sha
if($main -ne $ApprovedCommit -or $main -ne (git -C $PSScriptRoot rev-parse HEAD)){throw '当前检出、验收提交与远端 main 必须一致'}
if(git -C $PSScriptRoot status --porcelain){throw '发布工作区必须干净'}
if(!$CreateDraft){Write-Output "已验证 $($m.version) · $main";return}
$notes=New-TemporaryFile
try{
  [IO.File]::WriteAllText($notes.FullName,$m.notes)
  gh release create "v$($m.version)" $exe.FullName $file.FullName --repo $repo --target $main --draft --title "知己 $($m.version)" --notes-file $notes.FullName
  if($LASTEXITCODE){throw '创建草稿失败'}
}finally{Remove-Item -LiteralPath $notes.FullName}
