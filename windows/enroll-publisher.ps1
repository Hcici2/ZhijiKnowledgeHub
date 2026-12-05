# Run on the owner's signing workstation, with independent offline backup media attached.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$BackupDirectory,[Parameter(Mandatory)][string]$PublicDirectory,[switch]$CheckOnly)
$ErrorActionPreference='Stop'
if($PSVersionTable.PSEdition -ne 'Desktop' -or $PSVersionTable.PSVersion -lt [Version]'5.1'){throw '请使用 Windows PowerShell 5.1。'}
# Use the modules shipped with this Windows PowerShell host for both preflight and enrollment.
$env:PSModulePath = Join-Path $PSHOME 'Modules'
foreach($name in 'Microsoft.PowerShell.Security','PKI'){
    if(!(Get-Module -Name $name)){
        Import-Module (Join-Path $PSHOME "Modules\$name\$name.psd1") -ErrorAction Stop
    }
}
$null=Get-Command PKI\New-SelfSignedCertificate,PKI\Export-PfxCertificate -ErrorAction Stop
if(!(Get-PSDrive -Name Cert -PSProvider Certificate -ErrorAction SilentlyContinue) -or !(Test-Path -LiteralPath 'Cert:\CurrentUser\My')){throw '当前用户证书库不可用。'}
$subject='CN=Zhiji Release Publisher'
$mutex=[Threading.Mutex]::new($false,'Local\ZhijiPublisherEnrollment')
try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true}
if(!$held){$mutex.Dispose();throw '已有签名登记窗口正在运行。'}
try{
if(@(Get-ChildItem -LiteralPath 'Cert:\CurrentUser\My' | Where-Object Subject -eq $subject).Count){throw '当前用户库已有正式发布证书，请核对已有证书和备份。'}
$backup=(Resolve-Path -LiteralPath $BackupDirectory).Path
$public=(Resolve-Path -LiteralPath $PublicDirectory).Path
if([IO.Path]::GetPathRoot($backup) -eq [IO.Path]::GetPathRoot($public)){throw '请选择独立备份介质，公钥输出留在工作机。'}
$pfx=Join-Path $backup 'Zhiji-Publisher.pfx'
$cer=Join-Path $public 'Zhiji-Publisher.cer'
if((Test-Path $pfx) -or (Test-Path $cer)){throw '目标文件已经存在，已停止。'}
if($CheckOnly){Write-Output '证书库与文件冲突检查通过';return}
$password=Read-Host '请输入由你保管的非空备份口令' -AsSecureString
if($password.Length -lt 16){throw '请使用至少 16 个字符的独立口令。'}
$cert=PKI\New-SelfSignedCertificate -Type Custom -Subject $subject -KeyUsage DigitalSignature -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256 -KeyExportPolicy ExportableEncrypted -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddYears(8)
PKI\Export-PfxCertificate -Cert $cert -FilePath $pfx -Password $password -NoClobber -CryptoAlgorithmOption AES256_SHA256 | Out-Null
$t=[Security.Cryptography.X509Certificates.X509Certificate2]::new($pfx,$password,[Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)
try{
  $rsa=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($t)
  $pub=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($cert)
  $challenge=[guid]::NewGuid().ToByteArray()
  $proof=$rsa.SignData($challenge,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1)
  if(!$pub.VerifyData($challenge,$proof,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1)){throw '独立备份恢复签名验证失败'}
  [IO.File]::WriteAllBytes($cer,$cert.RawData)
  $actual=Get-FileHash -Algorithm SHA256 -LiteralPath $cer
  $sha=[Security.Cryptography.SHA256]::Create()
  try{$expected=[BitConverter]::ToString($sha.ComputeHash($t.RawData)).Replace('-','')}finally{$sha.Dispose()}
  if($actual.Hash -ne $expected){throw '恢复证书和正式公钥的 SHA-256 不一致'}
  Write-Host '加密备份恢复、签名验证及证书指纹核对通过。'
  Write-Host $actual.Hash
}finally{$t.Dispose();$password.Dispose()}

}finally{$mutex.ReleaseMutex();$mutex.Dispose()}
