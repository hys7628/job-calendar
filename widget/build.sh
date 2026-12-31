#!/bin/zsh
# 위젯 앱을 빌드해 ~/Applications에 설치한다. Xcode 없이 명령줄 도구만 쓴다.
set -euo pipefail
cd "${0:A:h}"
BUILD=$(mktemp -d); trap 'rm -rf "$BUILD"' EXIT
APP="$BUILD/JobCalendar.app"; EXT="$APP/Contents/PlugIns/JobCalendarWidget.appex"
DEST="$HOME/Applications/JobCalendar.app"
TARGET="$(uname -m)-apple-macosx15.0"
mkdir -p "$APP/Contents/MacOS" "$EXT/Contents/MacOS" "$HOME/Applications"

swiftc -O -parse-as-library -target "$TARGET" Shared.swift App.swift -o "$APP/Contents/MacOS/JobCalendar" & APP_JOB=$!
swiftc -O -parse-as-library -application-extension -target "$TARGET" -module-name JobCalendarWidget \
  Shared.swift Views.swift Widget.swift -Xlinker -e -Xlinker _NSExtensionMain -o "$EXT/Contents/MacOS/JobCalendarWidget" & EXT_JOB=$!
wait $APP_JOB; wait $EXT_JOB

VERSION=$(date +%Y%m%d%H%M)
python3 - "$APP" "$EXT" "$VERSION" "$BUILD" <<'P'
import plistlib, sys
app, ext, version, build = sys.argv[1:]
common = {"CFBundleDevelopmentRegion": "ko", "CFBundleInfoDictionaryVersion": "6.0", "CFBundleShortVersionString": "1.0",
          "CFBundleVersion": version, "LSMinimumSystemVersion": "15.0", "CFBundleDisplayName": "채용공고 달력",
          "CFBundleSupportedPlatforms": ["MacOSX"], "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}}
def write(path, data):
    with open(path, "wb") as f: plistlib.dump(data, f)
write(f"{app}/Contents/Info.plist", common | {
    "CFBundleIdentifier": "local.job-calendar.app", "CFBundleName": "JobCalendar", "CFBundleExecutable": "JobCalendar",
    "CFBundlePackageType": "APPL", "LSUIElement": True,
    "CFBundleURLTypes": [{"CFBundleURLName": "local.job-calendar.app", "CFBundleURLSchemes": ["jobcalendar"]}]})
write(f"{ext}/Contents/Info.plist", common | {
    "CFBundleIdentifier": "local.job-calendar.app.widget", "CFBundleName": "JobCalendarWidget",
    "CFBundleExecutable": "JobCalendarWidget", "CFBundlePackageType": "XPC!",
    "NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}})
write(f"{build}/widget.entitlements", {"com.apple.security.app-sandbox": True, "com.apple.security.network.client": True})
P
codesign --force --sign - --options runtime --entitlements "$BUILD/widget.entitlements" "$EXT"
codesign --force --sign - --options runtime "$APP"
codesign --verify --deep --strict "$APP"

rm -rf "$DEST"; cp -R "$APP" "$DEST"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$DEST"
pluginkit -a "$DEST/Contents/PlugIns/JobCalendarWidget.appex"
echo "설치했습니다: $DEST"
