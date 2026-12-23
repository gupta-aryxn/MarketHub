# MarketHub PostgreSQL Backup & Restore Verification Script (Windows PowerShell)
param(
    [string]$ContainerName = "markethub-postgres-prod",
    [string]$DbName = $env:POSTGRES_DB,
    [string]$DbUser = $env:POSTGRES_USER,
    [string]$BackupDir = "$PSScriptRoot\..\backups",
    [int]$RetentionDays = 14,
    [switch]$VerifyRestore,
    [string]$Environment = $env:ENVIRONMENT,
    [string]$AgeRecipient = $env:BACKUP_AGE_RECIPIENT,
    [string]$GpgRecipient = $env:BACKUP_GPG_RECIPIENT,
    [switch]$AllowUnencryptedBackup
)

$ErrorActionPreference = "Stop"
if (-not $DbName) { $DbName = "markethub" }
if (-not $DbUser) { $DbUser = "postgres" }
if (-not $Environment) { $Environment = "production" }
$allowUnencrypted = $AllowUnencryptedBackup.IsPresent -or ($env:ALLOW_UNENCRYPTED_BACKUP -eq "true")

if (-not $AgeRecipient -and -not $GpgRecipient) {
    if ($Environment -eq "production" -and -not $allowUnencrypted) {
        throw "BACKUP_AGE_RECIPIENT or BACKUP_GPG_RECIPIENT is required in production (or pass -AllowUnencryptedBackup / ALLOW_UNENCRYPTED_BACKUP=true for local testing)."
    }
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$rawBackupFile = Join-Path $BackupDir "markethub_${timestamp}.dump"
$finalBackupFile = $rawBackupFile

try {
    Write-Host "Creating PostgreSQL custom-format backup: $rawBackupFile"
    docker exec $ContainerName pg_dump -U $DbUser -d $DbName -Fc -f "/tmp/markethub_${timestamp}.dump"
    docker cp "${ContainerName}:/tmp/markethub_${timestamp}.dump" $rawBackupFile
    docker exec $ContainerName rm -f "/tmp/markethub_${timestamp}.dump"

    if (-not (Test-Path $rawBackupFile) -or (Get-Item $rawBackupFile).Length -eq 0) {
        throw "Backup failed: $rawBackupFile is missing or empty."
    }

    if ($VerifyRestore) {
        $verifyDb = "${DbName}_verify_${timestamp}"
        Write-Host "Verifying restore integrity into temporary DB: $verifyDb"
        docker exec $ContainerName createdb -U $DbUser $verifyDb
        try {
            docker cp $rawBackupFile "${ContainerName}:/tmp/verify.dump"
            docker exec $ContainerName pg_restore -U $DbUser -d $verifyDb --no-owner --no-acl /tmp/verify.dump
            $tableCount = docker exec $ContainerName psql -U $DbUser -d $verifyDb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
            Write-Host "Restore verification succeeded. Public tables restored: $tableCount"
        }
        finally {
            docker exec $ContainerName rm -f /tmp/verify.dump
            docker exec $ContainerName dropdb -U $DbUser --if-exists $verifyDb
        }
    }

    if ($AgeRecipient) {
        $finalBackupFile = "${rawBackupFile}.age"
        & age -r $AgeRecipient -o $finalBackupFile $rawBackupFile
        if ($LASTEXITCODE -ne 0) { throw "age encryption failed with exit code $LASTEXITCODE" }
        Remove-Item -Force $rawBackupFile
    }
    elseif ($GpgRecipient) {
        $finalBackupFile = "${rawBackupFile}.gpg"
        & gpg --batch --yes --trust-model always --encrypt --recipient $GpgRecipient --output $finalBackupFile $rawBackupFile
        if ($LASTEXITCODE -ne 0) { throw "gpg encryption failed with exit code $LASTEXITCODE" }
        Remove-Item -Force $rawBackupFile
    }
}
catch {
    if ($AgeRecipient -or $GpgRecipient) {
        if (Test-Path $rawBackupFile) { Remove-Item -Force $rawBackupFile -ErrorAction SilentlyContinue }
    }
    throw
}

# Prune backups older than RetentionDays
Get-ChildItem -Path $BackupDir -Filter "markethub_*.dump*" |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$RetentionDays) } |
    Remove-Item -Force

Write-Host "Backup completed successfully: $finalBackupFile"
