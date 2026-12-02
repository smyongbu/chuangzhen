$ErrorActionPreference = 'Stop'
$project = Join-Path $PSScriptRoot 'windows-host\WindowSettings.csproj'
$output = Join-Path $PSScriptRoot 'windows-host\bin\source-desktop'
dotnet build $project -c Release -o $output --nologo --verbosity quiet
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$exe = Join-Path $output '窗阵.exe'

if ($args.Count -eq 0) { Start-Process -FilePath $exe; exit 0 }
& $exe @args | Out-Null
exit $LASTEXITCODE
