param(
    [Parameter(Mandatory)] [string]$Directory,
    [Parameter(Mandatory)] [version]$Version,
    [Parameter(Mandatory)] [string]$Notes,
    [Parameter(Mandatory)] [System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security.Cryptography.Pkcs
$exe=Get-Item -LiteralPath (Join-Path $Directory 'Zhiji-Setup-x64.exe')
$manifest=[ordered]@{version=$Version.ToString();notes=$Notes;sha256=(Get-FileHash $exe.FullName).Hash.ToLowerInvariant();size=$exe.Length}
$content=[Security.Cryptography.Pkcs.ContentInfo]::new([Text.Encoding]::UTF8.GetBytes(($manifest|ConvertTo-Json -Compress)))
$cms=[Security.Cryptography.Pkcs.SignedCms]::new($content)
$signer=[Security.Cryptography.Pkcs.CmsSigner]::new($Certificate)
$signer.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
$cms.ComputeSignature($signer)
[IO.File]::WriteAllBytes((Join-Path $exe.DirectoryName 'zhiji-release.p7m'),$cms.Encode())
