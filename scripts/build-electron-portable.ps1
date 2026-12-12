# Build and archive the complete Windows Electron app without an installer.
# Rebuild: .\scripts\build-electron-portable.ps1 -NoSign
# Archive an existing clean build: .\scripts\build-electron-portable.ps1 -AppDirectory .\dist\WorkSwarm-Electron
# Use -Format zip for systems without native 7z extraction.
# Pass -SevenZipPath with a local 7z.exe or 7za.exe for ZIP or 7z compression.

[CmdletBinding(DefaultParameterSetName = 'Build')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Archive')]
    [string]$AppDirectory,
    [string]$OutputDirectory,
    [ValidateSet('7z', 'zip')]
    [string]$Format = '7z',
    [string]$SevenZipPath,
    [Parameter(ParameterSetName = 'Build')]
    [switch]$ReuseBackend,
    [Parameter(ParameterSetName = 'Build')]
    [switch]$NoSign,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Tar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (-not (Test-Path -LiteralPath $Tar -PathType Leaf)) {
    throw 'Windows tar.exe is required to create the portable archive.'
}
if ($SevenZipPath) {
    if (-not (Test-Path -LiteralPath $SevenZipPath -PathType Leaf)) {
        throw "7-Zip executable not found at '$SevenZipPath'."
    }
    $SevenZipPath = (Resolve-Path -LiteralPath $SevenZipPath).ProviderPath
}

if ($PSCmdlet.ParameterSetName -eq 'Build') {
    $LastExitCode = 0
    & (Join-Path $PSScriptRoot 'build-electron-exe.ps1') -SkipInstaller -NoSign:$NoSign -ReuseBackend:$ReuseBackend
    if (-not $? -or $LastExitCode -ne 0) {
        throw "The Electron build failed (exit code $LastExitCode)."
    }
    $AppDirectory = Join-Path $ProjectRoot 'dist\WorkSwarm-Electron'
}

$AppDirectory = (Resolve-Path -LiteralPath $AppDirectory).ProviderPath
$ManifestPath = Join-Path $AppDirectory 'resources\app\package.json'
$AppManifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$ShellName = if ($AppManifest.productName) { [string]$AppManifest.productName } else { 'WorkSwarm' }
if ($ShellName.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0) {
    throw 'Invalid desktop shell name in the app manifest.'
}
$RequiredEntries = @(
    "$ShellName.exe",
    'resources/app/main.cjs',
    'resources/app/package.json',
    'resources/backend/workswarm.exe',
    'resources/backend/_internal/jiuwenswarm/channels/web/frontend/dist/index.html'
)
foreach ($Entry in $RequiredEntries) {
    if (-not (Test-Path -LiteralPath (Join-Path $AppDirectory $Entry) -PathType Leaf)) {
        throw "The full Electron build is missing $Entry in '$AppDirectory'."
    }
}

$Version = $AppManifest.version
if ($Version -isnot [string] -or $Version -notmatch '^[0-9][A-Za-z0-9.+-]*$') {
    throw "Invalid version in '$ManifestPath'."
}

if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $ProjectRoot 'dist'
}
$OutputDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$AppPrefix = $AppDirectory.TrimEnd('\', '/') + '\'
$OutputPrefix = $OutputDirectory.TrimEnd('\', '/') + '\'
if ($OutputPrefix.StartsWith($AppPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The archive output directory must be outside the app directory.'
}
$null = [IO.Directory]::CreateDirectory($OutputDirectory)

$Format = $Format.ToLowerInvariant()
$ArchiveBase = if ($AppManifest.portableBaseName) { $AppManifest.portableBaseName } else { "WorkSwarm-$Version-windows-portable" }
if ($ArchiveBase -notmatch '^[A-Za-z0-9.+-]+$') { throw 'Invalid portable archive name.' }
$ArchivePath = Join-Path $OutputDirectory "$ArchiveBase.$Format"
if (Test-Path -LiteralPath $ArchivePath) {
    if ((Test-Path -LiteralPath $ArchivePath -PathType Container) -or -not $Force) {
        throw "Output already exists at '$ArchivePath'. Choose a different directory or pass -Force to replace a file."
    }
}

if ($Format -eq '7z') {
    $ArchiveFormat = '7zip'
    $CompressionOptions = '7zip:compression=lzma2,7zip:compression-level=3'
} else {
    $ArchiveFormat = 'zip'
    $CompressionOptions = 'zip:compression=deflate,zip:compression-level=6,zip:hdrcharset=UTF-8'
}

$TemporaryPath = Join-Path $OutputDirectory ('.workswarm-portable-' + [guid]::NewGuid().ToString('N') + '.tmp')
try {
    Write-Host "Creating $Format archive from '$AppDirectory'..."
    if ($SevenZipPath) {
        Push-Location -LiteralPath $AppDirectory
        try {
            $FormatArguments = @("-t$Format")
            if ($Format -eq 'zip') { $FormatArguments += '-mcu=on' }
            & $SevenZipPath a @FormatArguments -mx=5 -mmt=4 -bsp0 $TemporaryPath .
        } finally {
            Pop-Location
        }
    } else {
        & $Tar -c --format $ArchiveFormat --options $CompressionOptions -f $TemporaryPath -C $AppDirectory .
    }
    if ($LastExitCode -ne 0) {
        throw "Could not create the $Format archive (exit code $LastExitCode)."
    }
    if ($Format -eq 'zip') {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $Archive = [System.IO.Compression.ZipFile]::OpenRead($TemporaryPath)
        try {
            $Entries = @($Archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') })
        } finally {
            $Archive.Dispose()
        }
        foreach ($Entry in $RequiredEntries) {
            if ("./$Entry" -notin $Entries -and $Entry -notin $Entries) {
                throw "The generated archive is missing $Entry."
            }
        }
    } else {
        # bsdtar reports unmatched members via its exit status, independently of console encoding.
        & $Tar -tf $TemporaryPath @RequiredEntries | Out-Null
        if ($LastExitCode -ne 0) {
            throw 'Windows tar could not verify all required files in the generated archive.'
        }
    }
    Move-Item -LiteralPath $TemporaryPath -Destination $ArchivePath -Force:$Force
} finally {
    if (Test-Path -LiteralPath $TemporaryPath -PathType Leaf) {
        Remove-Item -LiteralPath $TemporaryPath -Force
    }
}

$SizeMiB = (Get-Item -LiteralPath $ArchivePath).Length / 1MB
Write-Host ('Portable package: {0} ({1:N1} MiB)' -f $ArchivePath, $SizeMiB)
