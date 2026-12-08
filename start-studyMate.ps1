$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$python = (Resolve-Path -LiteralPath '.venv\Scripts\python.exe').Path
& $python -m streamlit run app.py
exit $LASTEXITCODE
