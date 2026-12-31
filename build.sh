#!/bin/bash

# Stop at the first step that fails
set -e

# Name of your main Python file (entry point)
MAIN_SCRIPT="scheduler_app_drag_n_drop.py"
APP_NAME="Dance Scheduler"
# Path to the icon file (should be in the same directory as this script)
ICON_FILE="app_icon.icns"

# Ensure virtual environment is activated before running this script

if ! python -c "import tkinter" 2>/dev/null; then
    echo "❌ This Python has no tkinter. Use Python from python.org, see the README."
    exit 1
fi

echo "🔧 Cleaning previous builds..."
rm -rf build dist "$APP_NAME.spec"

# Install fresh dependencies
echo "📦 Installing dependencies..."
python -m pip install -r requirements.txt

echo "🧪 Running the tests..."
python -m unittest discover -s tests


echo "📦 Building macOS app with PyInstaller..."
python -m PyInstaller \
    --windowed \
    --icon="$ICON_FILE" \
    --hidden-import=Foundation \
    --hidden-import=tkinterdnd2 \
    --add-data="app_icon.png:." \
    --add-data="scheduler.py:." \
    --name "$APP_NAME" \
    --osx-bundle-identifier "com.yourname.dancescheduler" \
    "$MAIN_SCRIPT"

# Add Info.plist customization for better display
echo "🖥  Customizing app display..."
cat > "dist/$APP_NAME.app/Contents/Info.plist" <<EOL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key>
    <string>Dance Scheduler</string>
    <key>CFBundleName</key>
    <string>Dance Scheduler</string>
    <key>CFBundleExecutable</key>
    <string>$APP_NAME</string>
    <key>CFBundleIconFile</key>
    <string>app_icon.icns</string>
    <key>CFBundleIdentifier</key>
    <string>com.yourname.dancescheduler</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>NSHumanReadableCopyright</key>
    <string>Copyright © 2023 Your Name. All rights reserved.</string>
    <key>LSMinimumSystemVersion</key>
    <string>10.15</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOL

# Changing Info.plist breaks the signature PyInstaller made, so sign the app again
echo "🔏 Signing the app..."
codesign --force --sign - "dist/$APP_NAME.app"
codesign --verify --deep --strict "dist/$APP_NAME.app"

echo "✅ Done. App is at: dist/$APP_NAME.app"
