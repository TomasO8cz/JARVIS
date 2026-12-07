#!/bin/sh
# Builds installer/dist/JarvisSetup.exe with NSIS (Linux: apt install nsis; Windows: makensis from nsis.sourceforge.io).
set -e
cd "$(dirname "$0")"
mkdir -p dist
makensis -V2 -DVERSION="${VERSION:-1.0.0}" JarvisSetup.nsi
ls -l dist/JarvisSetup.exe
