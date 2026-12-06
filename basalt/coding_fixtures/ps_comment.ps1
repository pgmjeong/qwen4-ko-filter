function Remove-OldLogFile {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param(
        [Parameter(Mandatory = $true)]
        [string]$LogDirectory,

        [ValidateRange(1, 3650)]
        [int]$RetentionDays = 30,

        [string[]]$Include = @('*.log', '*.txt'),

        [switch]$Recurse
    )

    if (-not (Test-Path -LiteralPath $LogDirectory -PathType Container)) {
        throw "Directory not found: $LogDirectory"
    }

    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    $files = Get-ChildItem -LiteralPath $LogDirectory -File -Include $Include -Recurse:$Recurse |
        Where-Object { $_.LastWriteTime -lt $cutoff }

    $removed = 0
    $freedBytes = 0
    foreach ($file in $files) {
        if ($PSCmdlet.ShouldProcess($file.FullName, 'Remove')) {
            $freedBytes += $file.Length
            Remove-Item -LiteralPath $file.FullName -Force
            $removed++
        }
    }

    [PSCustomObject]@{
        Directory  = $LogDirectory
        Cutoff     = $cutoff
        Removed    = $removed
        FreedBytes = $freedBytes
    }
}
