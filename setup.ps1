# Run from a regular PowerShell terminal on Windows (not as administrator).
& py -3.13 -EB (Join-Path $PSScriptRoot 'setup_project.py') @args
exit $LASTEXITCODE
