# 只调用系统防护扫描，不添加排除、不放行或恢复文件。
param([Parameter(Mandatory=$true)][string]$Target, [ValidateSet('窗位.exe', '窗阵.exe')][string]$Executable='窗位.exe')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$root=(Resolve-Path -LiteralPath $Target).Path.TrimEnd('\')
$status=Get-MpComputerStatus
if(-not $status.AntivirusEnabled -or -not $status.RealTimeProtectionEnabled){throw '系统Defender未启用，不能给出本机扫描验证。'}
Start-MpScan -ScanType CustomScan -ScanPath $root
$hits=@(Get-MpThreatDetection | Where-Object {
 $match=$false
 foreach($resource in $_.Resources){if($resource.IndexOf($root,[StringComparison]::OrdinalIgnoreCase) -ge 0){$match=$true}}
 $match
})
if($hits.Count){throw 'Defender记录了该构建目录的检测，停止启动和交付；不执行放行。'}
$exe=Join-Path $root $Executable
if(-not(Test-Path -LiteralPath $exe)){throw '扫描后启动文件缺失，停止交付。'}
$sha=[System.Security.Cryptography.SHA256]::Create()
$stream=[System.IO.File]::OpenRead($exe)
try {$digest=[BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','')} finally {$stream.Dispose();$sha.Dispose()}
@{engine=$status.AMEngineVersion;signature=$status.AntivirusSignatureVersion;sha256=$digest;result='本机当前Defender扫描未产生此目录的检测记录，不代表微软复核结论'} | ConvertTo-Json -Compress
