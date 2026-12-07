# Checks the whole install (Python, GPU, Ollama, models, Claude/ChatGPT sign-in, tests, self-tests)
# and writes hugginggpt\server\logs\install-check.txt.
& (Join-Path $PSScriptRoot "update-orion.ps1") -Command check
