# Old name of update-orion.ps1 (the assistant is now ORION); kept so older shortcuts and ORION Hub
# versions that look for it still work. Passes everything on.
& (Join-Path $PSScriptRoot "update-orion.ps1") @args
exit $LASTEXITCODE
