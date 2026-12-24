param([Parameter(Mandatory)][string]$Output, [string]$PgDump = 'pg_dump')
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Output) { throw 'Backup target already exists.' }
$localPort = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { '55432' }
$localHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { '127.0.0.1' }
$database = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { 'viewbyworld' }
$databaseUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { 'viewbyworld' }
& $PgDump --host $localHost --port $localPort --username $databaseUser --dbname $database --format custom --no-password --file $Output
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL backup failed.' }
