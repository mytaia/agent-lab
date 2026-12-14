$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Invoke-LabDocker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed" }
}
if (!(Test-Path .env)) { throw 'Copy .env.example to .env and configure credentials first.' }
$info = Invoke-LabDocker inspect --type container postgres18 | ConvertFrom-Json
if (!$info.State.Running) { throw 'Start postgres18 first.' }
$userName = ((Get-Content .env | Select-String '^POSTGRES_USER=').Line -split '=',2)[1]
if (!$userName) { $userName='postgres' }
if ((Invoke-LabDocker exec postgres18 psql -U $userName -d postgres -Atc "SHOW server_version_num") -notmatch '^18\d{4}$') { throw 'Expected PostgreSQL 18' }
if (!(Invoke-LabDocker exec postgres18 psql -U $userName -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='agent_platform'")) {
    Invoke-LabDocker exec postgres18 createdb -U $userName agent_platform
}
if (!(Invoke-LabDocker network ls --filter 'name=^agent-lab-db$' --quiet)) { Invoke-LabDocker network create agent-lab-db }
if (!$info.NetworkSettings.Networks.'agent-lab-db') { Invoke-LabDocker network connect agent-lab-db postgres18 }
Invoke-LabDocker compose -f compose.yaml -f compose.dev.yaml up -d --build
