#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys a zipped application package to a target folder and restarts its service.

.DESCRIPTION
    Deploy-Package.ps1 performs an in-place upgrade of a service-hosted application:

      1. Validates prerequisites (package, target folder, service, free disk space).
      2. Stops the Windows service that hosts the application.
      3. Backs up the currently deployed files into a timestamped zip archive.
      4. Extracts the new package into a staging folder and copies it over the target.
      5. Applies environment-specific overrides to the JSON configuration file.
      6. Restarts the service and waits for it to report Running.

    If any step after the service has been stopped fails, the script restores the
    previous version from the backup and attempts to start the service again.

.PARAMETER PackagePath
    Path to the zip package to deploy. The package must contain a version.txt file
    at its root.

.PARAMETER TargetPath
    Folder that holds the currently deployed application.

.PARAMETER ServiceName
    Name of the Windows service that runs the application.

.PARAMETER BackupRoot
    Folder in which backup archives are created.

.PARAMETER ConfigFileName
    Name of the JSON configuration file, relative to TargetPath.

.PARAMETER ConfigOverrides
    Hashtable of dotted key paths and values to write into the JSON configuration,
    for example @{ 'Logging.Level' = 'Warning'; 'Api.TimeoutSeconds' = 30 }.

.PARAMETER PreserveFiles
    Relative paths inside TargetPath that must survive the deployment unchanged.

.PARAMETER KeepBackups
    Number of backup archives to keep. Older archives are deleted.

.PARAMETER LogPath
    Path of the deployment log file.

.EXAMPLE
    ./Deploy-Package.ps1 -PackagePath ./drop/app-2.3.0.zip -TargetPath ./app -ServiceName AppHost

.EXAMPLE
    ./Deploy-Package.ps1 -PackagePath ./drop/app.zip -TargetPath ./app -ServiceName AppHost `
        -ConfigOverrides @{ 'Logging.Level' = 'Information' } -WhatIf
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ Test-Path -LiteralPath $_ -PathType Leaf })]
    [ValidatePattern('\.zip$')]
    [string] $PackagePath,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string] $TargetPath,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[\w\.\-]+$')]
    [string] $ServiceName,

    [ValidateNotNullOrEmpty()]
    [string] $BackupRoot = './backups',

    [ValidatePattern('\.json$')]
    [string] $ConfigFileName = 'appsettings.json',

    [hashtable] $ConfigOverrides = @{},

    [string[]] $PreserveFiles = @('appsettings.local.json', 'logs'),

    [ValidateRange(1, 50)]
    [int] $KeepBackups = 5,

    [ValidateRange(10, 600)]
    [int] $ServiceTimeoutSeconds = 60,

    [string] $LogPath = './logs/deploy.log'
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$script:DeploymentId = (Get-Date).ToString('yyyyMMdd-HHmmss')
$script:MinimumFreeBytes = 500MB

#region Logging

function Write-DeployLog {
    <#
    .SYNOPSIS
        Writes a timestamped message to the console and the deployment log file.
    .PARAMETER Message
        Text to log.
    .PARAMETER Level
        Severity of the message.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true, Position = 0)]
        [string] $Message,

        [ValidateSet('Info', 'Warning', 'Error', 'Verbose')]
        [string] $Level = 'Info'
    )

    $line = '{0} [{1,-7}] [{2}] {3}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss.fff'), $Level.ToUpper(), $script:DeploymentId, $Message

    $logDir = Split-Path -Path $LogPath -Parent
    if ($logDir -and -not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    }
    Add-Content -LiteralPath $LogPath -Value $line -Encoding utf8

    switch ($Level) {
        'Warning' { Write-Warning $Message }
        'Error'   { Write-Host $line -ForegroundColor Red }
        'Verbose' { Write-Verbose $Message }
        default   { Write-Host $line }
    }
}

#endregion

#region Prerequisites

function Test-DeployPrerequisite {
    <#
    .SYNOPSIS
        Verifies that the environment is ready for a deployment.
    .DESCRIPTION
        Checks that the service exists, the target folder exists, the package can
        be opened as a zip archive and contains version.txt, and that the drive
        holding the target has enough free space.
    .OUTPUTS
        System.String. The version string read from the package.
    #>
    [CmdletBinding()]
    [OutputType([string])]
    param(
        [Parameter(Mandatory = $true)] [string] $Package,
        [Parameter(Mandatory = $true)] [string] $Target,
        [Parameter(Mandatory = $true)] [string] $Service
    )

    $svc = Get-Service -Name $Service -ErrorAction SilentlyContinue
    if (-not $svc) {
        throw "Service '$Service' was not found on this machine."
    }

    if (-not (Test-Path -LiteralPath $Target -PathType Container)) {
        throw "Target folder '$Target' does not exist."
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Package).ProviderPath)
    try {
        $entry = $zip.Entries | Where-Object { $_.FullName -eq 'version.txt' }
        if (-not $entry) {
            throw "Package '$Package' does not contain version.txt at its root."
        }
        $reader = [System.IO.StreamReader]::new($entry.Open())
        try {
            $content = $reader.ReadToEnd()
        }
        finally {
            $reader.Dispose()
        }
    }
    finally {
        $zip.Dispose()
    }

    $drive = (Get-Item -LiteralPath $Target).PSDrive
    if ($drive -and $drive.Free -lt $script:MinimumFreeBytes) {
        throw ("Drive '{0}' has only {1:N0} MB free; at least {2:N0} MB required." -f $drive.Name, ($drive.Free / 1MB), ($script:MinimumFreeBytes / 1MB))
    }

    $versionLines = $content -split "`r?`n" | Where-Object { $_.Trim() }
    $version = "$($versionLines[0])".Trim()
    if (-not $version) {
        throw "version.txt in '$Package' is empty."
    }
    return $version
}

#endregion

#region Service control

function Stop-AppService {
    <#
    .SYNOPSIS
        Stops the application service and waits until it reports Stopped.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)] [string] $Name,
        [int] $TimeoutSeconds = 60
    )

    $svc = Get-Service -Name $Name
    if ($svc.Status -eq 'Stopped') {
        Write-DeployLog "Service '$Name' is already stopped."
        return
    }

    Write-DeployLog "Stopping service '$Name'."
    Stop-Service -Name $Name -Force -ErrorAction SilentlyContinue
    try {
        $svc.WaitForStatus('Stopped', [timespan]::FromSeconds($TimeoutSeconds))
    }
    catch {
        Write-DeployLog "Service '$Name' did not report Stopped within $TimeoutSeconds s; continuing." -Level Warning
    }
}

function Start-AppService {
    <#
    .SYNOPSIS
        Starts the application service and waits until it reports Running.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)] [string] $Name,
        [int] $TimeoutSeconds = 60
    )

    Write-DeployLog "Starting service '$Name'."
    Start-Service -Name $Name
    $svc = Get-Service -Name $Name
    $svc.WaitForStatus('Running', [timespan]::FromSeconds($TimeoutSeconds))
    Write-DeployLog "Service '$Name' is running."
}

#endregion

#region Backup and restore

function New-DeploymentBackup {
    <#
    .SYNOPSIS
        Archives the current contents of the target folder.
    .OUTPUTS
        System.String. Full path of the created archive, or $null when there was
        nothing to back up.
    #>
    [CmdletBinding()]
    [OutputType([string])]
    param(
        [Parameter(Mandatory = $true)] [string] $Source,
        [Parameter(Mandatory = $true)] [string] $Destination,
        [int] $Keep = 5
    )

    if (-not (Test-Path -LiteralPath $Destination)) {
        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    }

    $existing = @(Get-ChildItem -LiteralPath $Source -Force)
    if ($existing -eq $null) {
        Write-DeployLog "Target folder '$Source' is empty; no backup created." -Level Warning
        return $null
    }

    $archive = Join-Path -Path (Resolve-Path -LiteralPath $Destination).ProviderPath -ChildPath "backup-$script:DeploymentId.zip"
    Write-DeployLog "Backing up $($existing.Count) item(s) to '$archive'."
    Compress-Archive -Path $existing.FullName -DestinationPath $archive -CompressionLevel Optimal

    $old = Get-ChildItem -LiteralPath $Destination -Filter 'backup-*.zip' |
        Sort-Object -Property LastWriteTime -Descending |
        Select-Object -Skip $Keep
    foreach ($file in $old) {
        Write-DeployLog "Removing old backup '$($file.Name)'." -Level Verbose
        Remove-Item -LiteralPath $file.FullName -Force
    }

    return $archive
}

function Restore-DeploymentBackup {
    <#
    .SYNOPSIS
        Replaces the contents of the target folder with a backup archive.
    #>
    [CmdletBinding()]
    param(
        [string] $ArchivePath,
        [Parameter(Mandatory = $true)] [string] $Target,
        [string[]] $Preserve = @()
    )

    Write-DeployLog "Restoring '$Target' from '$ArchivePath'." -Level Warning

    Get-ChildItem -LiteralPath $Target -Force |
        Where-Object { $Preserve -notcontains $_.Name } |
        Remove-Item -Recurse -Force

    Expand-Archive -LiteralPath $ArchivePath -DestinationPath $Target -Force
    Write-DeployLog "Restore completed."
}

#endregion

#region Deployment steps

function Copy-PackageContent {
    <#
    .SYNOPSIS
        Extracts the package to a staging folder and copies it over the target.
    .DESCRIPTION
        Files listed in Preserve are never overwritten. Files that exist in the
        target but not in the package are removed, except preserved ones.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)] [string] $Package,
        [Parameter(Mandatory = $true)] [string] $Target,
        [string[]] $Preserve = @()
    )

    $staging = Join-Path -Path ([System.IO.Path]::GetTempPath()) -ChildPath "deploy-$script:DeploymentId"
    if (Test-Path -LiteralPath $staging) {
        Remove-Item -LiteralPath $staging -Recurse -Force
    }

    try {
        Write-DeployLog "Extracting package to staging folder '$staging'."
        Expand-Archive -LiteralPath $Package -DestinationPath $staging -Force

        Get-ChildItem -LiteralPath $Target -Force |
            Where-Object { $Preserve -notcontains $_.Name } |
            Remove-Item -Recurse -Force

        $items = Get-ChildItem -LiteralPath $staging -Force |
            Where-Object { $Preserve -notcontains $_.Name }
        foreach ($item in $items) {
            Copy-Item -LiteralPath $item.FullName -Destination $Target -Recurse -Force
        }
        Write-DeployLog "Copied $(@($items).Count) top-level item(s) into '$Target'."
    }
    finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

function Set-JsonConfigValue {
    <#
    .SYNOPSIS
        Applies dotted-path overrides to a JSON configuration file.
    .EXAMPLE
        Set-JsonConfigValue -Path ./app/appsettings.json -Overrides @{ 'Logging.Level' = 'Debug' }
    #>
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [Parameter(Mandatory = $true)] [string] $Path,
        [Parameter(Mandatory = $true)] [hashtable] $Overrides
    )

    if ($Overrides.Count -eq 0) {
        Write-DeployLog 'No configuration overrides supplied.' -Level Verbose
        return
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Configuration file '$Path' was not found in the package."
    }

    $config = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -AsHashtable

    foreach ($key in $Overrides.Keys) {
        $segments = $key -split '\.'
        $node = $config
        for ($i = 0; $i -lt $segments.Length - 1; $i++) {
            $segment = $segments[$i]
            if (-not $node.ContainsKey($segment) -or $node[$segment] -isnot [System.Collections.IDictionary]) {
                $node[$segment] = [ordered]@{}
            }
            $node = $node[$segment]
        }
        $leaf = $segments[-1]
        Write-DeployLog "Config: $key = $($Overrides[$key])" -Level Verbose
        $node[$leaf] = $Overrides[$key]
    }

    if ($PSCmdlet.ShouldProcess($Path, 'Write configuration overrides')) {
        $config | ConvertTo-Json -Depth 32 | Set-Content -LiteralPath $Path -Encoding utf8
        Write-DeployLog "Applied $($Overrides.Count) configuration override(s) to '$Path'."
    }
}

#endregion

#region Main

$resolvedTarget = (Resolve-Path -LiteralPath $TargetPath).ProviderPath
Write-DeployLog "Deployment started: package='$PackagePath' target='$resolvedTarget' service='$ServiceName'."

try {
    $newVersion = Test-DeployPrerequisite -Package $PackagePath -Target $resolvedTarget -Service $ServiceName
}
catch {
    Write-DeployLog "Prerequisite check failed: $($_.Exception.Message)" -Level Error
    exit 2
}

$versionFile = Join-Path -Path $resolvedTarget -ChildPath 'version.txt'
$currentVersion = if (Test-Path -LiteralPath $versionFile) { (Get-Content -LiteralPath $versionFile -TotalCount 1).Trim() } else { 'unknown' }
Write-DeployLog "Current version: $currentVersion; package version: $newVersion."

if (-not $PSCmdlet.ShouldProcess("$ServiceName at $resolvedTarget", "Deploy version $newVersion")) {
    Write-DeployLog 'Deployment skipped by user (WhatIf/Confirm).'
    exit 0
}

$serviceStopped = $false
try {
    Stop-AppService -Name $ServiceName -TimeoutSeconds $ServiceTimeoutSeconds
    $serviceStopped = $true

    $backupPath = New-DeploymentBackup -Source $resolvedTarget -Destination $BackupRoot -Keep $KeepBackups

    Copy-PackageContent -Package $PackagePath -Target $resolvedTarget -Preserve $PreserveFiles

    $configPath = Join-Path -Path $resolvedTarget -ChildPath $ConfigFileName
    Set-JsonConfigValue -Path $configPath -Overrides $ConfigOverrides

    Start-AppService -Name $ServiceName -TimeoutSeconds $ServiceTimeoutSeconds
    Write-DeployLog "Deployment of version $newVersion completed successfully."
    exit 0
}
catch {
    $failure = $_
    Write-DeployLog "Deployment failed: $($failure.Exception.Message)" -Level Error
    Write-DeployLog "At: $($failure.InvocationInfo.PositionMessage)" -Level Verbose

    if ($serviceStopped) {
        try {
            Restore-DeploymentBackup -ArchivePath $backupPath -Target $resolvedTarget -Preserve $PreserveFiles
            Start-AppService -Name $ServiceName -TimeoutSeconds $ServiceTimeoutSeconds
            Write-DeployLog "Rolled back to version $currentVersion." -Level Warning
        }
        catch {
            Write-DeployLog "Rollback failed: $($_.Exception.Message). Manual intervention required." -Level Error
            exit 4
        }
    }
    exit 1
}

#endregion
