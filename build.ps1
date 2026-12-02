# TechDeck Build Script - Enhanced with verification
# Builds executable, verifies assets, and creates installer

param(
    [switch]$SkipInstaller,
    [switch]$SkipVerification,
    [switch]$SkipTests,
    # Leave OneDrive running (it is paused for the build by default - see below).
    [switch]$KeepOneDrive,
    # Free memory the build needs before it starts (the full pytest run peaks
    # near 1.3 GB on its own; this leaves room for Windows to breathe).
    [int]$MinFreeMB = 1800,
    # Run only the OneDrive pause + memory check, then stop (restarting
    # OneDrive). Answers "is this box ready to build?" in a few seconds.
    [switch]$PreflightOnly
)

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "TechDeck Build Script" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Get version from constants.py
$constantsPath = "techdeck\core\constants.py"
if (-not (Test-Path $constantsPath)) {
    Write-Host "ERROR: Could not find $constantsPath" -ForegroundColor Red
    exit 1
}

$versionLine = Get-Content $constantsPath | Select-String 'APP_VERSION = "(.*)"'
if ($versionLine) {
    $version = $versionLine.Matches.Groups[1].Value
    Write-Host "Building TechDeck v$version" -ForegroundColor Green
} else {
    Write-Host "ERROR: Could not read version from constants.py" -ForegroundColor Red
    exit 1
}

# Version cross-check: TechDeck-Setup.iss hardcodes its own copy of the
# version. A stale .iss used to compile an old-named installer while the
# build still reported success. Fail fast instead.
$issPath = "TechDeck-Setup.iss"
$issLine = Get-Content $issPath | Select-String '#define MyAppVersion "(.*)"'
if (-not $issLine) {
    Write-Host "ERROR: Could not read MyAppVersion from $issPath" -ForegroundColor Red
    exit 1
}
$issVersion = $issLine.Matches.Groups[1].Value
if ($issVersion -ne $version) {
    Write-Host "ERROR: Version mismatch - constants.py says $version but $issPath says $issVersion" -ForegroundColor Red
    Write-Host "Update the '#define MyAppVersion' line in $issPath to match." -ForegroundColor Red
    exit 1
}
Write-Host "Installer script version matches: $issVersion" -ForegroundColor Green

# Memory preflight (2026-12-02). This 15.7 GB laptop has ~2 GB free on a
# normal day: Windows plus the IT agents take ~6 GB before any app opens, and
# OneDrive (syncing the whole Electric Boat ASA Docs library, 1.1M files) is the
# biggest app at ~1.5-1.8 GB and growing. Measured peaks: full pytest 1.3 GB,
# PyInstaller 0.9 GB. A build that runs out is killed mid-way and leaves its
# pytest alive, so: pause OneDrive for the build, then refuse to start if there
# still is not enough free memory. OneDrive is restarted in the finally below,
# on EVERY exit path - tested on PowerShell 5.1: `exit 1` inside try, a thrown
# error, and Ctrl+C (also while a python child runs) all run the finally, and
# `exit 1` keeps its exit code. Only a OneDrive this script stopped is restarted.
$oneDrivePath = $null
$stoppedOneDrive = $false
try {
    Write-Host "`nFreeing memory for the build..." -ForegroundColor Yellow
    $oneDrive = Get-Process -Name OneDrive -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($KeepOneDrive) {
        Write-Host "  OneDrive left running (-KeepOneDrive)" -ForegroundColor Gray
    } elseif (-not $oneDrive) {
        Write-Host "  OneDrive is not running" -ForegroundColor Gray
    } else {
        $oneDrivePath = $oneDrive.Path
        if (-not $oneDrivePath) { $oneDrivePath = Join-Path $env:LOCALAPPDATA "Microsoft\OneDrive\OneDrive.exe" }
        if (-not (Test-Path $oneDrivePath)) {
            Write-Host "  [WARN] OneDrive is running but $oneDrivePath was not found - leaving it running" -ForegroundColor Yellow
        } else {
            $oneDriveMB = [math]::Round($oneDrive.WorkingSet64 / 1MB)
            & $oneDrivePath /shutdown
            $stoppedOneDrive = $true
            $deadline = (Get-Date).AddSeconds(30)
            while ((Get-Process -Name OneDrive -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $deadline)) {
                Start-Sleep -Milliseconds 500
            }
            if (Get-Process -Name OneDrive -ErrorAction SilentlyContinue) {
                Write-Host "  [WARN] OneDrive did not close within 30 s - carrying on" -ForegroundColor Yellow
            } else {
                Start-Sleep -Seconds 2   # let Windows hand the memory back
                Write-Host "  [OK] OneDrive paused for the build (was using $oneDriveMB MB); it restarts when the build ends" -ForegroundColor Green
            }
        }
    }

    $freeMB = [int](Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).AvailableMBytes
    if ($freeMB -lt $MinFreeMB) {
        Write-Host "  [FAIL] Only $freeMB MB of memory is free; the build needs $MinFreeMB MB." -ForegroundColor Red
        Write-Host "  Stopping now instead of being killed half-way through. Biggest memory users:" -ForegroundColor Red
        Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 8 | ForEach-Object {
            Write-Host ("    {0,6} MB  {1} (pid {2})" -f [math]::Round($_.WorkingSet64 / 1MB), $_.ProcessName, $_.Id) -ForegroundColor Red
        }
        $pythons = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'"
        if ($pythons) {
            Write-Host "  Python processes still running (a killed earlier build leaves its pytest behind):" -ForegroundColor Red
            foreach ($p in $pythons) {
                $cmd = "$($p.CommandLine)"
                if ($cmd.Length -gt 110) { $cmd = $cmd.Substring(0, 110) + "..." }
                Write-Host ("    pid {0,-6} {1,5} MB  {2}" -f $p.ProcessId, [math]::Round($p.WorkingSetSize / 1MB), $cmd) -ForegroundColor Red
            }
        }
        Write-Host "  Close Teams, Chrome, Creative Cloud and any extra Claude Code windows, end stale pytest processes, then build again." -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] $freeMB MB free (needs $MinFreeMB MB)" -ForegroundColor Green
    if ($PreflightOnly) {
        Write-Host "`nPreflight only - stopping before anything is cleaned or built." -ForegroundColor Cyan
        exit 0
    }

    # Step 1: Clean previous builds
    Write-Host "`n[1/9] Cleaning previous builds..." -ForegroundColor Yellow
    if (Test-Path "build") { 
        Remove-Item -Recurse -Force "build" 
        Write-Host "  [OK] Cleaned build directory" -ForegroundColor Green
    }
    if (Test-Path "dist") { 
        Remove-Item -Recurse -Force "dist" 
        Write-Host "  [OK] Cleaned dist directory" -ForegroundColor Green
    }

    # Step 2: Verify source files exist
    Write-Host "`n[2/9] Verifying source files..." -ForegroundColor Yellow
    $requiredFiles = @(
        "TechDeck.spec",
        "techdeck\__main__.py",
        "assets\icons\dark\chevron-down.svg",
        "assets\icons\light\chevron-down.svg",
        "assets\TechDeck.ico",
        "plugins"
    )

    $missingFiles = @()
    foreach ($file in $requiredFiles) {
        if (-not (Test-Path $file)) {
            $missingFiles += $file
            Write-Host "  [MISSING] $file" -ForegroundColor Red
        }
    }

    if ($missingFiles.Count -gt 0) {
        Write-Host "`nERROR: Missing required source files!" -ForegroundColor Red
        Write-Host "Please ensure all required files exist before building." -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] All required source files present" -ForegroundColor Green

    # Step 3: Test suite gate - the frozen exe ships to a locked-down environment
    # with no way to hotfix, so a failing suite must never build. -SkipTests exists
    # for emergency local iteration only; CI runs the same suite on every push.
    if (-not $SkipTests) {
        Write-Host "`n[3/9] Running test suite..." -ForegroundColor Yellow
        python -m pytest -q
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  [FAIL] Test suite failed - fix the failing tests before building (or -SkipTests to bypass)" -ForegroundColor Red
            exit 1
        }
        Write-Host "  [OK] Test suite passed" -ForegroundColor Green
    } else {
        Write-Host "`n[3/9] Skipping test suite" -ForegroundColor Gray
    }

    # Step 4: Ship-readiness gate - every plugin import must exist in the frozen
    # bundle (hiddenimports / app import graph), manifests must be valid, and every
    # plugin must load through PluginLoader. Catches works-in-dev-only failures
    # BEFORE they ship (e.g. the v0.8.6 plugin_window miss).
    Write-Host "`n[4/9] Running ship-readiness check..." -ForegroundColor Yellow
    python tools\check_ship_readiness.py --load
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [FAIL] Ship-readiness check failed - fix the errors above before building" -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] Ship-readiness check passed" -ForegroundColor Green

    # Step 5: Build the User Guide PDF - regenerated for every build so the
    # shipped manual (assets\docs, opened by /guide and Settings > Help & Feedback)
    # can never be stale. Its own gates (voice, images, integrity) fail the build.
    Write-Host "`n[5/9] Building the User Guide PDF..." -ForegroundColor Yellow
    python tools\build_user_guide.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [FAIL] User Guide build failed - fix the errors above before building" -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] User Guide PDF built" -ForegroundColor Green

    # Step 6: Run PyInstaller
    Write-Host "`n[6/9] Running PyInstaller..." -ForegroundColor Yellow
    Write-Host "  This may take 2-5 minutes..." -ForegroundColor Gray

    # Full output goes to build\pyinstaller.log (build\ is gitignored) so a
    # failed build is diagnosable - Out-Null used to discard everything.
    if (-not (Test-Path "build")) { New-Item -ItemType Directory -Path "build" | Out-Null }
    $pyiLog = "build\pyinstaller.log"
    pyinstaller TechDeck.spec --clean 2>&1 | Out-File -FilePath $pyiLog -Encoding utf8

    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [FAIL] PyInstaller failed - last 20 lines of $pyiLog :" -ForegroundColor Red
        Get-Content $pyiLog -Tail 20 | ForEach-Object { Write-Host "    $_" -ForegroundColor Red }
        exit 1
    }
    Write-Host "  [OK] PyInstaller completed successfully (full output: $pyiLog)" -ForegroundColor Green

    # Step 7: Verify build output
    Write-Host "`n[7/9] Verifying build output..." -ForegroundColor Yellow

    $exePath = "dist\TechDeck\TechDeck.exe"
    if (-not (Test-Path $exePath)) {
        Write-Host "  [FAIL] Executable not found at $exePath" -ForegroundColor Red
        exit 1
    }

    $exeSize = [math]::Round((Get-Item $exePath).Length / 1MB, 2)
    Write-Host "  [OK] Executable created: $exeSize MB" -ForegroundColor Green

    # Verify critical assets were copied
    $criticalAssets = @(
        "dist\TechDeck\_internal\assets\icons\dark\chevron-down.svg",
        "dist\TechDeck\_internal\assets\icons\light\chevron-down.svg",
        "dist\TechDeck\_internal\assets\TechDeck.ico",
        "dist\TechDeck\_internal\plugins"
    )

    $missingAssets = @()
    foreach ($asset in $criticalAssets) {
        if (-not (Test-Path $asset)) {
            $missingAssets += $asset
            Write-Host "  [MISSING ASSET] $asset" -ForegroundColor Red
        }
    }

    if ($missingAssets.Count -gt 0) {
        Write-Host "`n  ERROR: Build is missing required assets!" -ForegroundColor Red
        Write-Host "  This build will NOT work properly." -ForegroundColor Red
        Write-Host "`n  Possible fixes:" -ForegroundColor Yellow
        Write-Host "    1. Check TechDeck.spec includes: ('assets', 'assets')" -ForegroundColor Yellow
        Write-Host "    2. Check TechDeck.spec includes: ('plugins', 'plugins')" -ForegroundColor Yellow
        Write-Host "    3. Verify source assets exist in project root" -ForegroundColor Yellow
        exit 1
    }

    Write-Host "  [OK] All critical assets included" -ForegroundColor Green

    # Count total assets
    $assetCount = (Get-ChildItem -Path "dist\TechDeck\_internal\assets" -Recurse -File).Count
    Write-Host "  [OK] Total assets bundled: $assetCount files" -ForegroundColor Green

    # Step 7: Build Inno Setup installer
    if (-not $SkipInstaller) {
        Write-Host "`n[8/9] Building Inno Setup installer..." -ForegroundColor Yellow

        $isccPaths = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
        )

        $iscc = $null
        foreach ($path in $isccPaths) {
            if (Test-Path $path) {
                $iscc = $path
                break
            }
        }

        # Every failure below exits 1. This step used to fall through to the
        # summary and exit 0 with no installer - a false-green any automation
        # (or a tired human) would read as a successful build.
        if ($iscc) {
            $isccLog = "build\iscc.log"
            & $iscc "TechDeck-Setup.iss" 2>&1 | Out-File -FilePath $isccLog -Encoding utf8
            if ($LASTEXITCODE -ne 0) {
                Write-Host "  [FAIL] Inno Setup compilation failed - last 20 lines of $isccLog :" -ForegroundColor Red
                Get-Content $isccLog -Tail 20 | ForEach-Object { Write-Host "    $_" -ForegroundColor Red }
                exit 1
            }
            $installerPath = "installer_output\TechDeck-$version-Setup.exe"
            if (-not (Test-Path $installerPath)) {
                Write-Host "  [FAIL] Installer not found at $installerPath (full ISCC output: $isccLog)" -ForegroundColor Red
                exit 1
            }
            $installerSize = [math]::Round((Get-Item $installerPath).Length / 1MB, 2)
            Write-Host "  [OK] Installer created: $installerSize MB" -ForegroundColor Green

            # Prune superseded installers - keep the 2 newest by write time. Every
            # shipped installer lives forever on its GitHub Release, so local
            # copies of old versions are pure disk cost (they had grown to 2.5 GB
            # by 2026-09-04). Two are kept, not one, so the previous release is
            # still on hand for a quick A/B check without a download.
            $old = Get-ChildItem "installer_output\TechDeck-*-Setup.exe" |
                Sort-Object LastWriteTime -Descending | Select-Object -Skip 2
            foreach ($f in $old) {
                Remove-Item $f.FullName -Force
                Write-Host "  [OK] Pruned old installer: $($f.Name)" -ForegroundColor Gray
            }
        } else {
            Write-Host "  [FAIL] Inno Setup (ISCC.exe) not found - install it, or build with -SkipInstaller if you only need the exe" -ForegroundColor Red
            exit 1
        }
    } else {
        Write-Host "`n[8/9] Skipping installer build" -ForegroundColor Gray
    }

    # Step 8: Summary
    Write-Host "`n[9/9] Build Summary" -ForegroundColor Yellow
    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host "  Version: v$version" -ForegroundColor Green
    Write-Host "  Executable: $exePath ($exeSize MB)" -ForegroundColor Green
    Write-Host "  Assets: $assetCount files" -ForegroundColor Green

    if (-not $SkipInstaller -and (Test-Path "installer_output\TechDeck-$version-Setup.exe")) {
        $installerPath = "installer_output\TechDeck-$version-Setup.exe"
        $installerSize = [math]::Round((Get-Item $installerPath).Length / 1MB, 2)
        Write-Host "  Installer: $installerPath ($installerSize MB)" -ForegroundColor Green
    }

    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host "Build Complete!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host ""

    # Next steps
    Write-Host "Next steps:" -ForegroundColor Yellow
    Write-Host "  1. Test: .\dist\TechDeck\TechDeck.exe" -ForegroundColor White
    Write-Host "  2. Release pipeline (commit/tag/push, GitHub Release, manifest):" -ForegroundColor White
    Write-Host "     see .claude\skills\techdeck-release" -ForegroundColor White
    Write-Host ""

} finally {
    if ($stoppedOneDrive) {
        Start-Process -FilePath $oneDrivePath -ArgumentList '/background'
        Write-Host "OneDrive restarted." -ForegroundColor Gray
    }
}
