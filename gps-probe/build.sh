#!/bin/bash
set -eu
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export PATH="$JAVA_HOME/bin:$sdk/build-tools/36.0.0:$PATH"
android="$sdk/platforms/android-37.0/android.jar"
mkdir -p build
if [ ! -f build/location.jar ]; then
  curl -fLsS https://repo.maven.apache.org/maven2/com/amap/api/location/6.5.1/location-6.5.1.jar -o build/location.tmp
  mv build/location.tmp build/location.jar
fi
if [ ! -f build/debug.p12 ]; then
  keytool -genkeypair -keystore build/debug.p12 -storepass android -alias probe -keyalg RSA -validity 3650 -dname CN=LocalProbe
fi
tmp=$(mktemp -d "$PWD/build/run.XXXXXX")
javac --release 11 -encoding UTF-8 -cp "$android:build/location.jar" -d "$tmp" Main.java
d8 --min-api 31 --lib "$android" --output "$tmp" "$tmp"/local/gps/probe/*.class build/location.jar
aapt2 link -I "$android" --manifest AndroidManifest.xml -o "$tmp/base.apk"
(cd "$tmp"; zip -q base.apk classes*.dex)
zipalign -f 4 "$tmp/base.apk" "$tmp/aligned.apk"
apksigner sign --ks build/debug.p12 --ks-pass pass:android --out build/probe.apk "$tmp/aligned.apk"
apksigner verify --print-certs build/probe.apk
