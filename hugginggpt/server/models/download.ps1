# Downloads only the files Jarvis loads (about 30 GB for the full tier).
# Usage: .\download.ps1 [--tier full|standard|minimal] [--dir D:\jarvis-models]
Set-Location $PSScriptRoot
python download.py @args
