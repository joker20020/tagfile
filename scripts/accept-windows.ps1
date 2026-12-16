<#
.SYNOPSIS
Build or inspect one Tagfile Windows release candidate and record acceptance evidence.

.DESCRIPTION
Run once per IPC mode. An existing installer can be recorded on a clean test PC without
development tools. -Install requires a disposable Windows 11 x64 test account, performs
a silent installation under the output directory, and removes it at the end. -Interactive
keeps the app open for the two-device exercise. A second operator must run the same build
on the peer. Network state and model configuration are controlled by the operators.

.EXAMPLE
./scripts/accept-windows.ps1 -Mode brownfield

.EXAMPLE
./scripts/accept-windows.ps1 -Mode brownfield -Installer ./tagfile-setup.exe -Install -Interactive
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('brownfield', 'isolation')][string]$Mode,
    [string]$Installer,
    [string]$UpgradeInstaller,
    [string]$Bundle,
    [string]$Output,
    [string]$Python,
    [string]$JobEvidence,
    [string]$DeviceLabel,
    [switch]$Install,
    [switch]$Interactive
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = Split-Path -Parent $PSScriptRoot
$source = Join-Path $repo 'src-serpens'
if (-not $Output) { $Output = Join-Path $repo '.artifacts/acceptance/D2' }
if ($Interactive -and -not $Install) { throw '-Interactive requires -Install.' }
if (($Install -or -not $Installer -or $Bundle) -and
    ([Environment]::OSVersion.Version.Build -lt 22000 -or
     [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64')) {
    throw 'Native Windows acceptance requires Windows 11 x64.'
}
$reportRoot = (New-Item -ItemType Directory -Force -Path $Output).FullName
$runId = [Guid]::NewGuid().ToString('N').Substring(0, 8)
$runDir = (New-Item -ItemType Directory -Path (Join-Path $reportRoot "$Mode-$runId")).FullName
$reportPath = Join-Path $runDir 'report.json'
$destination = Join-Path $runDir "安装 $Mode"
$localData = (New-Item -ItemType Directory -Path (Join-Path $runDir '用户数据')).FullName
$registration = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\tagfile'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'tagfile.lnk'
$report = [ordered]@{
    schema = 1
    mode = $Mode
    windows_build = [Environment]::OSVersion.Version.Build
    architecture = [string][Runtime.InteropServices.RuntimeInformation]::OSArchitecture
    device = $DeviceLabel
    started_utc = [DateTime]::UtcNow.ToString('o')
    source = $null
    version = $null
    engine = $null
    status = 'pending'
    checks = [ordered]@{
        locked_dependencies = 'pending'; build = 'pending'; bundle = 'pending'; installed = 'pending'
        reinstall_protection = 'pending'; upgrade = 'pending'; uninstall = 'pending'
    }
    artifacts = [ordered]@{ installer = $null; upgrade = $null }
    phases = [ordered]@{}
    journey = [ordered]@{ two_device = 'pending'; operator_window = 'pending' }
    samples = @()
    jobs = @()
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-ArchiveEvidence([string]$Path) {
    $file = Get-Item -LiteralPath $Path
    if ($file.PSIsContainer -or $file.Extension -ne '.exe') { throw "Expected an installer: $Path" }
    return [ordered]@{ name = $file.Name; bytes = $file.Length; sha256 = Get-Sha256 $file.FullName }
}

function Invoke-Logged([string]$Name, [string]$Executable, [string[]]$Arguments) {
    $log = Join-Path $runDir "$Name.log"
    & $Executable @Arguments *> $log
    return $LASTEXITCODE
}

function Assert-Command([string]$Name, [string]$Executable, [string[]]$Arguments) {
    $status = Invoke-Logged $Name $Executable $Arguments
    if ($status -ne 0) { throw "$Name exited with status $status. See $Name.log." }
}

function Initialize-Samples {
    $files = [ordered]@{
        '空间 A/工作目录/same.txt' = 'Tagfile D2 workspace A'
        '空间 B/工作目录/same.txt' = 'Tagfile D2 workspace B'
        '外部目录/linked.txt' = 'Tagfile D2 external target'
    }
    $samples = Join-Path $runDir 'samples'
    foreach ($relative in $files.Keys) {
        $path = Join-Path $samples $relative
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
        [IO.File]::WriteAllText($path, $files[$relative])
        $report.samples += [ordered]@{
            path = $relative; sha256 = Get-Sha256 $path; bytes = (Get-Item -LiteralPath $path).Length
        }
    }
}

function Read-Checkout([string]$Directory) {
    $revision = & git -C $Directory rev-parse HEAD 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    $changes = & git -C $Directory status --porcelain
    return [ordered]@{ revision = $revision; dirty = [bool]$changes }
}

function Build-Candidate {
    $report.source = [ordered]@{
        tagfile = Read-Checkout $repo
        serpens = 'serpens-desktop==0.5.0'
        updater = 'serpens-updater==0.1.2'
        python_lock_sha256 = Get-Sha256 (Join-Path $source 'uv.lock')
        frontend_lock_sha256 = Get-Sha256 (Join-Path $repo 'package-lock.json')
    }
    $uv = (Get-Command uv -ErrorAction Stop).Source
    $npm = (Get-Command npm.cmd -ErrorAction Stop).Source
    Assert-Command 'npm-ci' $npm @('--prefix', $repo, 'ci')

    Push-Location -LiteralPath $source
    try {
        $sync = @('sync', '--locked')
        if ($Python) { $sync += @('--python', $Python) }
        Assert-Command 'uv-sync' $uv $sync
        $report.checks.locked_dependencies = 'passed'
        foreach ($ipc in @('brownfield', 'isolation')) {
            Assert-Command "verify-$ipc" $npm @('--prefix', $repo, 'run', 'serpens', '--', 'dev', '--verify', '--mode', $ipc)
        }
        Assert-Command 'doctor' $uv @('run', '--locked', 'python', '-m', 'serpens', 'doctor', '--mode', $Mode)

        foreach ($phase in $report.phases.Keys) {
            if (-not (Test-Path -LiteralPath "tests/$phase" -PathType Container)) { continue }
            $junit = Join-Path $runDir "$phase.xml"
            $status = Invoke-Logged $phase $uv @('run', '--locked', 'python', '-m', 'pytest',
                                                "tests/$phase", '-q', "--junitxml=$junit")
            $record = $report.phases[$phase]
            $record.status = if ($status -eq 0) { 'passed' } else { 'failed' }
            $record.exit_code = $status
            $record.junit = "$phase.xml"
            $record.log = "$phase.log"
        }

        $dist = Join-Path $runDir 'dist'
        # The installer build discards its staging directory after NSIS finishes.
        Assert-Command 'bundle' $npm @('--prefix', $repo, 'run', 'serpens', '--', 'build', '--mode', $Mode,
                                       '--format', 'bundle', '--output', $dist)
        Assert-Command 'build' $npm @('--prefix', $repo, 'run', 'serpens', '--', 'build', '--mode', $Mode,
                                      '--format', 'installer', '--output', $dist)
        $archives = @(Get-ChildItem -LiteralPath $dist -File -Filter '*-setup.exe')
        if ($archives.Count -ne 1) { throw 'The build must produce exactly one installer.' }
        $report.checks.build = 'passed'
        return $archives[0].FullName
    } finally {
        Pop-Location
    }
}

function Invoke-InIsolatedProfile([scriptblock]$Action, [switch]$PrivateRuntime) {
    $names = @('LOCALAPPDATA', 'Path', 'PYTHONHOME', 'PYTHONPATH', 'SERPENS_WEBVIEW2_LOADER')
    $saved = @{}
    foreach ($name in $names) { $saved[$name] = [Environment]::GetEnvironmentVariable($name) }
    Push-Location -LiteralPath $localData
    try {
        $env:LOCALAPPDATA = $localData
        if ($PrivateRuntime) {
            $env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
            $env:PYTHONHOME = $null
            $env:PYTHONPATH = $null
            $env:SERPENS_WEBVIEW2_LOADER = $null
        }
        & $Action
    } finally {
        foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
        Pop-Location
    }
}

function Invoke-PrivateLauncher([string]$PythonExe, [string]$Entry, [string]$LaunchOption, [string]$Label) {
    $evidence = Join-Path $runDir "$Label.json"
    Invoke-InIsolatedProfile {
        $arguments = '-I -B "{0}" {1} --report "{2}"' -f $Entry, $LaunchOption, $evidence
        $process = Start-Process -FilePath $PythonExe -ArgumentList $arguments -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $runDir "$Label.log") `
            -RedirectStandardError (Join-Path $runDir "$Label.stderr.log")
        if (-not $process.WaitForExit(45000)) {
            $process.Kill()
            throw "$Label verification timed out after 45 seconds."
        }
        if ($process.ExitCode -ne 0) {
            throw "$Label exited with status $($process.ExitCode). See $Label.stderr.log."
        }
    } -PrivateRuntime
    return Get-Content -LiteralPath $evidence -Raw -Encoding utf8 | ConvertFrom-Json
}

function Test-PrivateRuntime([string]$Directory, [string]$Label) {
    $manifestPath = Join-Path $Directory 'manifest.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding utf8 | ConvertFrom-Json
    if ($manifest.package_id -ne 'tagfile' -or $manifest.platform -ne 'windows' -or $manifest.mode -ne $Mode) {
        throw 'The manifest does not describe a Tagfile Windows bundle for the requested mode.'
    }
    $pythonExe = Join-Path $Directory 'runtime/python.exe'
    $entry = Join-Path $Directory 'launch.py'
    $manifestHash = Get-Sha256 $manifestPath
    $doctor = Invoke-PrivateLauncher $pythonExe $entry '--doctor' "$Label-doctor"
    if ($doctor.status -ne 'passed' -or $doctor.mode -ne $Mode -or $doctor.desktop -ne 'windows' -or
        -not $doctor.engine -or $doctor.python -ne [IO.Path]::GetFullPath($pythonExe) -or
        $doctor.manifest_sha256 -ne $manifestHash) {
        throw 'Native diagnostics did not confirm the private runtime, mode and manifest.'
    }
    $report.version = $manifest.version
    $report.engine = $doctor.engine
    $report.checks["$Label-doctor"] = 'passed'
    $result = Invoke-PrivateLauncher $pythonExe $entry '--verify' $Label
    if ($result.status -ne 'passed' -or $result.mode -ne $Mode -or $result.desktop -ne 'windows' -or
        $result.engine -ne $doctor.engine -or $result.python -ne $doctor.python -or
        $result.manifest_sha256 -ne $manifestHash -or
        -not $result.checks.vue_mounted -or -not $result.checks.bridge_ready) {
        throw 'Native verification did not confirm the private runtime, manifest, Vue and Bridge.'
    }
    if ($Label -eq 'bundle') {
        if ($manifest.python_build.mode -ne 'cython' -or $manifest.python_build.compiled_modules -lt 1 -or
            @(Get-ChildItem -LiteralPath (Join-Path $Directory 'app\tagfile') -Recurse -File -Filter '*.py').Count) {
            throw 'Expected native application modules without Tagfile Python sources.'
        }
        $report.checks['bundle-native'] = 'passed'
    }
    if ($manifest.python_build.mode -eq 'cython') {
        $probe = Join-Path $PSScriptRoot 'verify-bundle.py'
        $guiPython = Join-Path $Directory 'runtime/pythonw.exe'
        $report.checks["$Label-features"] = Invoke-PrivateLauncher $guiPython $probe '' "$Label-features"
    }
    if ($result.checks.window_icon -and $Label -ne 'bundle') {
        $icon = Join-Path $Directory 'app\icons\tagfile.ico'
        $entry = Get-ItemProperty -LiteralPath $registration
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut($shortcut)
        if (-not (Test-Path -LiteralPath $icon -PathType Leaf) -or
            $entry.DisplayName -cne $result.checks.window_title -or
            $entry.DisplayIcon -ne ('"{0}",0' -f $icon) -or
            $link.IconLocation.Replace('"', '') -ne "$icon,0") {
            throw 'The installed icon or application name does not match the native window branding.'
        }
        $report.checks["$Label-branding"] = 'passed'
    }
    return [ordered]@{ version = $manifest.version; manifest_sha256 = $manifestHash; evidence = "$Label.json" }
}

function Invoke-Installer([string]$Archive, [switch]$Upgrade) {
    $arguments = if ($Upgrade) { '/S' } else { "/S /D=$destination" }
    $process = Start-Process -FilePath $Archive -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    return $process.ExitCode
}

function Get-RegisteredBundle {
    $entry = Get-ItemProperty -LiteralPath $registration
    $parent = Split-Path -Parent $entry.BundleDirectory
    $legacy = $parent -eq $destination -and (Split-Path -Leaf $entry.BundleDirectory) -match '^payload-[a-f0-9]+$'
    if ($entry.InstallLocation -ne $destination -or
        (-not $legacy -and $parent -ne (Join-Path $destination 'versions')) -or
        -not (Test-Path -LiteralPath $shortcut -PathType Leaf)) {
        throw 'The installer registered an unexpected location or did not create the Start menu shortcut.'
    }
    $shell = New-Object -ComObject WScript.Shell
    $target = $shell.CreateShortcut($shortcut).TargetPath
    $expected = if ($legacy) { Join-Path $entry.BundleDirectory 'runtime\pythonw.exe' } else { Join-Path $destination 'tagfile.exe' }
    if ($target -ne $expected -or -not (Test-Path -LiteralPath $expected -PathType Leaf)) {
        throw 'The Start menu shortcut does not target the installed application launcher.'
    }
    return $entry.BundleDirectory
}

function Test-InstalledCandidate {
    if ((Test-Path -LiteralPath $registration) -or (Test-Path -LiteralPath $shortcut)) {
        throw 'Use a disposable test account that has no Tagfile registration or Start menu shortcut.'
    }
    $marker = Join-Path $localData 'tagfile/desktop/acceptance-marker.txt'
    $markerCreated = $false
    try {
        $status = Invoke-Installer $Installer
        if ($status -ne 0) { throw "Installation exited with status $status." }
        $active = Get-RegisteredBundle
        $report.artifacts.installer.verification = Test-PrivateRuntime $active 'installed'
        $report.checks.installed = 'passed'
        $loader = Join-Path $active 'tools/WebView2Loader.dll'
        $savedLoader = "$loader.acceptance"
        Move-Item -LiteralPath $loader -Destination $savedLoader
        try {
            if ((Invoke-Installer $Installer -Upgrade) -ne 2 -or (Get-RegisteredBundle) -ne $active) {
                throw 'A failed reinstall changed the active installation.'
            }
            $report.checks.reinstall_protection = 'passed'
        } finally {
            Move-Item -LiteralPath $savedLoader -Destination $loader
        }
        Set-Content -LiteralPath $marker -Encoding utf8 -Value 'retained'
        $markerCreated = $true
        if ($Interactive) {
            Write-Host "Use the three fixture directories under $runDir\samples for the two-device journey."
            Write-Host 'Close Tagfile when the operator has finished recording the journey.'
            Invoke-InIsolatedProfile {
                $launcher = Join-Path $active 'launch.py'
                $process = Start-Process -FilePath (Join-Path $active 'runtime/pythonw.exe') `
                    -ArgumentList ('-I -B "' + $launcher + '"') -Wait -PassThru
                if ($process.ExitCode -ne 0) { throw "The interactive window exited with status $($process.ExitCode)." }
            } -PrivateRuntime
            $report.journey.operator_window = 'closed'
        }
        if ($UpgradeInstaller) {
            $status = Invoke-Installer $UpgradeInstaller -Upgrade
            if ($status -ne 0) { throw "Upgrade exited with status $status." }
            $newBundle = Get-RegisteredBundle
            $baseline = $report.artifacts.installer.verification
            $upgraded = Test-PrivateRuntime $newBundle 'upgraded'
            if ($newBundle -eq $active -or (Test-Path -LiteralPath $active) -or
                [version]$upgraded.version -le [version]$baseline.version -or
                (Get-Content -LiteralPath $marker -Raw).Trim() -ne 'retained') {
                throw 'Upgrade did not replace the payload with a newer version and preserve the profile.'
            }
            $report.artifacts.upgrade.verification = $upgraded
            $report.checks.upgrade = 'passed'
        }
    } finally {
        $uninstall = Join-Path $destination 'Uninstall.exe'
        if (Test-Path -LiteralPath $uninstall -PathType Leaf) {
            $copy = Join-Path $runDir 'acceptance-uninstaller.exe'
            Copy-Item -LiteralPath $uninstall -Destination $copy
            try {
                $process = Start-Process -FilePath $copy -ArgumentList "/S _?=$destination" `
                    -WindowStyle Hidden -Wait -PassThru
                if ($process.ExitCode -ne 0 -or (Test-Path -LiteralPath $destination) -or
                    (Test-Path -LiteralPath $registration) -or (Test-Path -LiteralPath $shortcut)) {
                    throw 'Uninstall did not remove the test installation, registration and shortcut.'
                }
                if ($markerCreated -and (-not (Test-Path -LiteralPath $marker) -or
                    (Get-Content -LiteralPath $marker -Raw).Trim() -ne 'retained')) {
                    throw 'Uninstall changed the test profile.'
                }
                $report.checks.uninstall = 'passed'
            } finally {
                Remove-Item -LiteralPath $copy
            }
        }
    }
}

foreach ($phase in @('a1', 'a2', 'b1', 'b2', 'c1', 'c2', 'd1', 'd2')) {
    $report.phases[$phase] = [ordered]@{ status = 'pending'; exit_code = $null; junit = $null; log = $null }
}
try {
    Initialize-Samples
    if (-not $Installer) {
        $Installer = Build-Candidate
        $Bundle = $Installer -replace '-setup\.exe$', ''
    }
    $Installer = (Resolve-Path -LiteralPath $Installer).Path
    $report.artifacts.installer = Get-ArchiveEvidence $Installer
    if ($UpgradeInstaller) {
        $UpgradeInstaller = (Resolve-Path -LiteralPath $UpgradeInstaller).Path
        $report.artifacts.upgrade = Get-ArchiveEvidence $UpgradeInstaller
    }
    if ($Bundle) {
        $report.bundle_verification = Test-PrivateRuntime (Resolve-Path -LiteralPath $Bundle).Path 'bundle'
        $report.checks.bundle = 'passed'
    }
    if ($Install) { Test-InstalledCandidate }
    if ($JobEvidence) {
        $evidence = Get-Content -LiteralPath $JobEvidence -Raw -Encoding utf8 | ConvertFrom-Json
        foreach ($job in $evidence) {
            if ($job.status -notin @('completed', 'cancelled', 'failed', 'interrupted')) {
                throw 'Job evidence must record a terminal status.'
            }
            $report.jobs += [ordered]@{
                id = $job.id; kind = $job.kind; status = $job.status; duration_ms = $job.duration_ms
            }
        }
    }
    if ($report.phases.Values.status -contains 'failed') { throw 'One or more phase tests failed.' }
    $report.status = 'evidence_recorded'
} catch {
    $report.status = 'failed'
    $report.error = $_.Exception.Message
    throw
} finally {
    $report.finished_utc = [DateTime]::UtcNow.ToString('o')
    $report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $reportPath -Encoding utf8
    Write-Host "Acceptance report: $reportPath"
}
