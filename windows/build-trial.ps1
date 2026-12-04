param([Parameter(Mandatory)][string]$Output,[Parameter(Mandatory)][string]$Python,[Parameter(Mandatory)][string]$Sdk)
$ErrorActionPreference='Stop'
$out=(Resolve-Path $Output).Path
$env:ZHIJI_WEBVIEW2_NUPKG=(Resolve-Path $Sdk).Path
$rsa=[Security.Cryptography.RSA]::Create(3072)
try{
  $req=[Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=Zhiji Disposable QA',$rsa,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
  $cert=$req.CreateSelfSigned((Get-Date).AddDays(-1),(Get-Date).AddDays(3))
  $public=Join-Path $out 'test.cer'
  [IO.File]::WriteAllBytes($public,$cert.RawData)
  foreach($i in 0,1){
    $dir=Join-Path $out ('v'+($i+1))
    & $Python "$PSScriptRoot/build.py" $dir --version "0.3.$i" --certificate $public --isolated-only
    if($LASTEXITCODE -ne 0){throw '构建失败'}
    & "$PSScriptRoot/sign-release.ps1" -Directory $dir -Version "0.3.$i" -Notes "知己独立窗口和安全更新隔离验收 $i" -Certificate $cert
  }
}finally{$rsa.Dispose()}
