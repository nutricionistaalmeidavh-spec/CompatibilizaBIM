# Instala o programa como um usuário instalaria, abre, confere e desinstala.
# O caminho de busca fica só com o Windows: se faltar algo dentro do instalador, aparece aqui.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$setup = @(Get-ChildItem (Join-Path $root 'app\dist-installers') -Filter '*.exe')
if ($setup.Count -ne 1) { throw "Esperado um instalador, encontrei $($setup.Count)" }
Write-Host ("Instalador: {0} ({1:N0} MB)" -f $setup[0].Name, ($setup[0].Length / 1MB))

$run = Start-Process -FilePath $setup[0].FullName -ArgumentList '/S' -PassThru -Wait
if ($run.ExitCode -ne 0) { throw "O instalador terminou com código $($run.ExitCode)" }
$entry = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
  Where-Object { $_.PSObject.Properties['DisplayName'] -and $_.DisplayName -like 'CompatibilizaBIM Studio*' } | Select-Object -First 1
if (-not $entry) { throw 'O programa não aparece em Aplicativos instalados' }
$uninstaller = ([regex]'"([^"]+\.exe)"').Match($entry.UninstallString).Groups[1].Value
$folder = Split-Path $uninstaller
$exe = Join-Path $folder 'CompatibilizaBIM Studio.exe'
$notices = Join-Path $folder 'resources\licencas\AVISOS-DE-TERCEIROS.txt'
foreach ($needed in @($exe, $notices, (Join-Path $folder 'LICENSES.chromium.html'),
    (Join-Path $folder 'resources\runtime\_internal\ifcopenshell\__init__.py'), (Join-Path $folder 'resources\runtime\_internal\ifctester\ids.py'))) {
  if (-not (Test-Path -LiteralPath $needed)) { throw "Faltou no programa instalado: $needed" }
}
foreach ($place in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  if (-not (Get-ChildItem $place -Filter 'CompatibilizaBIM Studio.lnk' -Recurse)) { throw "Faltou o atalho em $place" }
}

$before = $env:PATH
Get-ChildItem env: | Where-Object { $_.Name -match '^(PYTHON|NODE|DOTNET|npm_)' } | ForEach-Object { Remove-Item "env:$($_.Name)" }
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$app = $null
try {
  if (Get-Command python, node, dotnet -ErrorAction SilentlyContinue) { throw 'O teste ainda enxerga Python, Node ou .NET' }
  $runtime = Join-Path $folder 'resources\runtime\cbim-runtime.exe'
  $health = (& $runtime health) | Select-Object -Last 1 | ConvertFrom-Json
  if (-not $health.healthy) { throw 'O motor instalado não responde' }
  $calc = (& $runtime hydraulics --self-test) | Select-Object -Last 1 | ConvertFrom-Json
  if (-not $calc.ok) { throw 'O cálculo instalado não responde' }

  $app = Start-Process -FilePath $exe -PassThru
  $title = ''
  for ($i = 0; $i -lt 60 -and -not $title; $i++) {
    Start-Sleep -Seconds 1
    if ($app.HasExited) { throw "O programa fechou sozinho com código $($app.ExitCode)" }
    $app.Refresh(); $title = $app.MainWindowTitle
  }
  if (-not $title) { throw 'A janela não abriu em 60 segundos' }
  Start-Sleep -Seconds 5
  $app.Refresh()
  if ($app.HasExited -or -not $app.Responding) { throw 'A janela abriu e parou de responder' }
  Write-Host "Janela aberta: $title"
  try {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $area = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = New-Object System.Drawing.Bitmap $area.Width, $area.Height
    [System.Drawing.Graphics]::FromImage($picture).CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size)
    $out = Join-Path $root '.p1-build\f0-smoke'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $picture.Save((Join-Path $out 'janela-instalada.png'))
  } catch { Write-Host "Sem foto da janela: $_" }
} finally {
  if ($app -and -not $app.HasExited) { $null = $app.CloseMainWindow(); if (-not $app.WaitForExit(15000)) { $app.Kill($true) } }
  $env:PATH = $before
}
$database = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Engenharia360'
if (-not (Test-Path -LiteralPath $database)) { throw 'O programa aberto não criou a pasta de dados' }

$run = Start-Process -FilePath $uninstaller -ArgumentList '/S', "_?=$folder" -PassThru -Wait
if ($run.ExitCode -ne 0) { throw "A desinstalação terminou com código $($run.ExitCode)" }
if (Test-Path -LiteralPath $exe) { throw 'A desinstalação deixou o programa para trás' }
if (-not (Test-Path -LiteralPath $database)) { throw 'A desinstalação apagou os dados do usuário' }
Write-Host 'Instalou, abriu, calculou e desinstalou sem depender de outro programa.'
exit 0
