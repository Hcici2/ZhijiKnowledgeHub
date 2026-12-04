# Run on the owner's signing workstation, with independent offline backup media attached.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$BackupDirectory,[Parameter(Mandatory)][string]$PublicDirectory)
$ErrorActionPreference='Stop'
$backup=(Resolve-Path -LiteralPath $BackupDirectory).Path
$public=(Resolve-Path -LiteralPath $PublicDirectory).Path
if([IO.Path]::GetPathRoot($backup) -eq [IO.Path]::GetPathRoot($public)){throw '请选择独立备份介质，公钥输出留在工作机。'}
$pfx=Join-Path $backup 'Zhiji-Publisher.pfx'
$cer=Join-Path $public 'Zhiji-Publisher.cer'
if((Test-Path $pfx) -or (Test-Path $cer)){throw '目标文件已经存在，已停止。'}
$password=Read-Host '请输入由你保管的非空备份口令' -AsSecureString
if($password.Length -lt 16){throw '请使用至少 16 个字符的独立口令。'}
$cert=New-SelfSignedCertificate -Type Custom -Subject 'CN=Zhiji Release Publisher' -KeyUsage DigitalSignature -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256 -KeyExportPolicy ExportableEncrypted -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddYears(8)
Export-PfxCertificate -Cert $cert -FilePath $pfx -Password $password -CryptoAlgorithmOption AES256_SHA256 | Out-Null
$t=[Security.Cryptography.X509Certificates.X509Certificate2]::new($pfx,$password,[Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)
try{
  $rsa=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($t)
  $pub=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($cert)
  $challenge=[guid]::NewGuid().ToByteArray()
  $proof=$rsa.SignData($challenge,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1)
  if(!$pub.VerifyData($challenge,$proof,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1)){throw '独立备份恢复签名验证失败'}
  [IO.File]::WriteAllBytes($cer,$cert.RawData)
  Get-FileHash -Algorithm SHA256 -LiteralPath $cer
}finally{$t.Dispose();$password.Dispose()}
