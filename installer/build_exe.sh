#!/bin/sh
# Builds installer/dist/ORIONSetup.exe with NSIS (Linux: apt install nsis; Windows: makensis from nsis.sourceforge.io).
set -e
cd "$(dirname "$0")"
mkdir -p dist
makensis -V2 -DVERSION="${VERSION:-1.0.0}" ORIONSetup.nsi
ls -l dist/ORIONSetup.exe
