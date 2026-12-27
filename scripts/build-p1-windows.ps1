# Build CompatibilizaBIM Studio P1 without modifying main, secrets or existing installations.
# Requires Windows x64, Python 3.12 x64, Node 22 and .NET SDK 8.
# Core is free by default; an Ed25519 PUBLIC key is only required by opt-in commercial mode.
[CmdletBinding()]
param(
  [switch]$SkipInstaller,
  [string]$IssuerPublicKeyPath = ""
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$integrated = Join-Path $root 'integrations\cbim-2.1.0'
$runtime = Join-Path $root 'runtime_min'
$stage = Join-Path $root '.p1-build'
$core = Join-Path $integrated 'compatibilizabim-core'
$sdk = Join-Path $integrated 'cbim-sdk\python'
$bridge = Join-Path $integrated 'dwg-acadsharp-bridge\CompatibilizaBIM.ACadSharpBridge.csproj'
$bridgeOut = Join-Path $runtime 'acadsharp'
$pythonOut = Join-Path $runtime 'python'

function Assert-Exit([string]$stageName) {
  if ($LASTEXITCODE -ne 0) { throw "Falha em $stageName (exit $LASTEXITCODE)" }
}
if (-not (Test-Path $bridge)) { throw "Ponte ACadSharp ausente: $bridge" }
New-Item -ItemType Directory -Force -Path @($stage, $bridgeOut, $pythonOut) | Out-Null

Push-Location $root
try {
  python -m pip install -e $sdk
  Assert-Exit 'CBIM SDK'
  python -m pip install -e $core
  # Sem as dependências: a lista do IfcTester traz o bcf-client, publicado como GPL.
  python -m pip install --no-deps 'ifctester==0.8.5'
  # Sem as dependências: o MeshPy que ele pede traz código AGPL e código que proíbe uso comercial.
  python -m pip install --no-deps 'structuralcodes==0.8.0'
  Assert-Exit 'CBIM Core com IfcOpenShell'
  python -m pip install -r (Join-Path $root 'modules\compatibilizabim-requirements.txt')
  Assert-Exit 'Dependências IFC do visualizador'
  python -m pip install 'pyinstaller==6.21.0'
  Assert-Exit 'PyInstaller'

  dotnet publish $bridge -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:DebugType=None --output $bridgeOut
  Assert-Exit 'ACadSharp self-contained'
  $bridgeExe = Join-Path $bridgeOut 'CompatibilizaBIM.ACadSharpBridge.exe'
  if (-not (Test-Path $bridgeExe)) { throw "ACadSharp .exe não foi produzido." }

  # A memória de cálculo mostra o commit que montou este programa.
  $commit = (git -C $root rev-parse HEAD)
  Assert-Exit 'Leitura do commit'
  $stamp = Join-Path $core 'src\compatibilizabim_core\_build.json'
  [IO.File]::WriteAllText($stamp, (@{ commit = $commit } | ConvertTo-Json -Compress))

  $script = Join-Path $root 'scripts\p1_runtime_entry.py'
  $dist = Join-Path $stage 'pyinstaller-dist'
  $pyArgs = @(
    '--noconfirm', '--clean', '--onedir', '--console', '--name', 'cbim-runtime',
    '--distpath', $dist, '--workpath', (Join-Path $stage 'pyinstaller-work'),
    '--specpath', $stage, '--additional-hooks-dir', (Join-Path $root 'scripts\pyinstaller-hooks'), '--paths', (Join-Path $root 'modules'),
    '--paths', (Join-Path $core 'src'), '--paths', (Join-Path $sdk 'src'),
    '--hidden-import', 'manifold3d', '--collect-data', 'trimesh',
    '--hidden-import', 'trimesh', '--hidden-import', 'networkx',
    '--collect-all', 'ifcopenshell', '--collect-all', 'shapely', '--collect-all', 'rapidfuzz',
    '--collect-all', 'ifctester', '--collect-all', 'xmlschema', '--collect-all', 'elementpath', '--collect-data', 'compatibilizabim_core',
    '--collect-all', 'wntr', '--collect-all', 'typst', '--collect-submodules', 'Pynite', '--copy-metadata', 'PyNiteFEA', '--copy-metadata', 'structuralcodes', '--exclude-module', 'meshpy',
    '--collect-all', 'ezdxf', '--collect-all', 'cryptography',
    '--collect-all', 'pydantic', '--collect-all', 'sympy', '--collect-all', 'mpmath', $script
  )
  python -m PyInstaller @pyArgs
  Assert-Exit 'Runtime Python autocontido'
  Copy-Item -Path (Join-Path $dist 'cbim-runtime\*') -Destination $pythonOut -Recurse -Force
  $runtimeExe = Join-Path $pythonOut 'cbim-runtime.exe'
  if (-not (Test-Path $runtimeExe)) { throw 'cbim-runtime.exe não foi produzido' }
  & $runtimeExe health
  Assert-Exit 'Smoke do runtime autocontido'
  $calc = (& $runtimeExe hydraulics --self-test) | Select-Object -Last 1 | ConvertFrom-Json
  Assert-Exit 'Cálculo de água e memória em PDF no runtime'
  if ($calc.pdf_bytes -lt 1000 -or $calc.check_difference_mca -gt 0.05) { throw 'O cálculo de água não fechou no runtime' }
  & $runtimeExe frame --self-test
  Assert-Exit 'Pórtico de teste no runtime'
  & $runtimeExe georef --self-test
  Assert-Exit 'Posição no mapa no runtime'
  & $runtimeExe concrete --self-test
  Assert-Exit 'Segunda conta de concreto no runtime'
  if ($calc.commit -ne $commit) { throw 'A memória não mostra o commit desta montagem' }

  if ($IssuerPublicKeyPath) {
    if (-not (Test-Path -LiteralPath $IssuerPublicKeyPath)) { throw 'Chave pública do emissor não encontrada' }
    $firstLine = (Get-Content -LiteralPath $IssuerPublicKeyPath -TotalCount 1)
    if ($firstLine -ne '-----BEGIN PUBLIC KEY-----') { throw 'Esperada chave pública PEM Ed25519 válida' }
    $licenseDir = Join-Path $root 'license'
    New-Item -ItemType Directory -Force -Path $licenseDir | Out-Null
    Copy-Item -LiteralPath $IssuerPublicKeyPath -Destination (Join-Path $licenseDir 'public.pem') -Force
  }

  if (-not $SkipInstaller) {
    Push-Location (Join-Path $root 'app')
    try {
      npm install --package-lock-only
      Assert-Exit 'sincronização package-lock'
      npm ci
      Assert-Exit 'npm ci'
      # Vite compila arquivos fora de app/ (storage/), por isso resolvemos
      # sql.js também a partir da raiz do repo, sem instalar pacote duplicado.
      $rootModules = Join-Path $root 'node_modules'
      if (-not (Test-Path -LiteralPath $rootModules)) {
        New-Item -ItemType Junction -Path $rootModules -Target (Join-Path $root 'app\node_modules') | Out-Null
      }
      # Para a montagem se entrar uma dependência GPL que ninguém avaliou.
      python (Join-Path $root 'scripts\third_party_notices.py') --out (Join-Path $root 'runtime_min\licencas\AVISOS-DE-TERCEIROS.txt')
      Assert-Exit 'avisos de licença de terceiros'
      npm run dist:p1:windows
      Assert-Exit 'electron-builder NSIS P1'
    } finally { Pop-Location }
  }
  Write-Host 'P1 runtime validado. Não foi publicado nem foi alterada instalação existente.'
} finally { Pop-Location }
