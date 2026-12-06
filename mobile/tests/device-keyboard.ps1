param([Parameter(Mandatory)][string]$Adb, [Parameter(Mandatory)][string]$OutputFile)
$ErrorActionPreference='Stop'
# Run only with one authorized test phone connected. Read UI state; keep no keyboard text or device identifier.
$devices=@(& $Adb devices | Where-Object {$_ -match '\sdevice$'})
if($devices.Count -ne 1){throw '请仅连接一台已授权的测试手机。'}
$package=& $Adb shell dumpsys package com.zhiji.knowledgehub.test
if(-not ($package -match 'versionCode=4\b')){throw '请先覆盖安装 0.1.3-test。'}
$cases=@(
    @('标题','在测试笔记点标题，打开中文键盘', $true),
    @('正文','点正文输入多段中文，将光标移至长文末尾，核对顶部保存仍可见', $true),
    @('分类','打开分类面板，在搜索框输入中文', $true),
    @('标签','关闭分类，点加标签并输入中文', $true),
    @('返回','按一次系统返回，确认键盘收起且仍在编辑器', $false)
)
$results=foreach($case in $cases){
    Read-Host ($case[1]+'；保持手机界面，在电脑按 Enter 取样') | Out-Null
    $keyboard=(& $Adb shell dumpsys input_method) -join "`n"
    $window=(& $Adb shell dumpsys window) -join "`n"
    $focused=$window -match 'mCurrentFocus[^\r\n]*com\.zhiji\.knowledgehub\.test'
    $match=[regex]::Match($keyboard,'\bmInputShown=(true|false)\b')
    $shown=if($match.Success){$match.Groups[1].Value -eq 'true'}else{$null}
    $visual=Read-Host '亲眼确认无覆盖、焦点和内容正确时输入 OK；否则输入问题现象'
    [pscustomobject]@{Case=$case[0];AppFocused=$focused;ImeVisible=$shown;Expected=$case[2];Observation=$visual;Pass=($focused -and $null -ne $shown -and $shown -eq $case[2] -and $visual -eq 'OK')}
}
$results | Export-Csv -NoTypeInformation -LiteralPath $OutputFile -Encoding utf8
$results | Format-Table
