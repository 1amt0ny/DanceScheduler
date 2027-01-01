#!/bin/bash
# Builds "Dance Scheduler.app" into app/dist. Run it with a virtual environment active.
set -e
cd "$(dirname "$0")"
APP_NAME="Dance Scheduler"
VERSION="2.1.2"

echo "📦 Installing what the app needs..."
python -m pip install -r requirements.txt

echo "🧪 Running the tests..."
python -m unittest discover -s tests

echo "📦 Building the app..."
rm -rf build dist "$APP_NAME.spec"
python -m PyInstaller --windowed --noconfirm \
    --name "$APP_NAME" \
    --icon ../app_icon.icns \
    --add-data "ui:ui" \
    --add-data "THIRD_PARTY.md:." \
    --collect-data imageio_ffmpeg \
    --osx-bundle-identifier "io.github.1amt0ny.dancescheduler" \
    main.py

[ "$(uname)" = Darwin ] || exit 0  # the steps below only exist on a Mac

PLIST="dist/$APP_NAME.app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace LSMinimumSystemVersion -string "12.0" "$PLIST"
# the window shows pages that the app serves to itself
plutil -replace NSAppTransportSecurity -json '{"NSAllowsLocalNetworking": true}' "$PLIST"

# Changing Info.plist breaks the signature PyInstaller made, so sign the app again
echo "🔏 Signing the app..."
codesign --force --sign - "dist/$APP_NAME.app"
codesign --verify --deep --strict "dist/$APP_NAME.app"

echo "✅ Done. The app is at app/dist/$APP_NAME.app"
