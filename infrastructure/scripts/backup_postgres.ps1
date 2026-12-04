# MarketHub PostgreSQL Backup & Restore Verification Script (Windows PowerShell)
param(
    [string]$ContainerName = "markethub-postgres-prod",
    [string]$DbName = $env:POSTGRES_DB,
    [string]$DbUser = $env:POSTGRES_USER,
    [string]$BackupDir = "$PSScriptRoot\..\backups",
    [int]$RetentionDays = 14,
    [switch]$VerifyRestore
)

$ErrorActionPreference = "Stop"
if (-not $DbName) { $DbName = "markethub" }
if (-not $DbUser) { $DbUser = "postgres" }

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupFile = Join-Path $BackupDir "markethub_${timestamp}.dump"

Write-Host "Creating PostgreSQL custom-format backup: $backupFile"
docker exec $ContainerName pg_dump -U $DbUser -d $DbName -Fc -f "/tmp/markethub_${timestamp}.dump"
docker cp "${ContainerName}:/tmp/markethub_${timestamp}.dump" $backupFile
docker exec $ContainerName rm -f "/tmp/markethub_${timestamp}.dump"

if (-not (Test-Path $backupFile) -or (Get-Item $backupFile).Length -eq 0) {
    throw "Backup failed: $backupFile is missing or empty."
}

if ($VerifyRestore) {
    $verifyDb = "${DbName}_verify_${timestamp}"
    Write-Host "Verifying restore integrity into temporary DB: $verifyDb"
    docker exec $ContainerName createdb -U $DbUser $verifyDb
    try {
        docker cp $backupFile "${ContainerName}:/tmp/verify.dump"
        docker exec $ContainerName pg_restore -U $DbUser -d $verifyDb --no-owner --no-acl /tmp/verify.dump
        $tableCount = docker exec $ContainerName psql -U $DbUser -d $verifyDb -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
        Write-Host "Restore verification succeeded. Public tables restored: $tableCount"
    }
    finally {
        docker exec $ContainerName rm -f /tmp/verify.dump
        docker exec $ContainerName dropdb -U $DbUser --if-exists $verifyDb
    }
}

# Prune backups older than RetentionDays
Get-ChildItem -Path $BackupDir -Filter "markethub_*.dump" |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$RetentionDays) } |
    Remove-Item -Force

Write-Host "Backup completed successfully."
