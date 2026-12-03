#!/bin/sh
# Runs the Android Gradle build with a JDK that Capacitor 9 accepts (21+),
# so `npm run apk` works whatever `java` is first on the PATH.
#   sh scripts/gradle.sh assembleDebug        -> ./gradlew assembleDebug
#   sh scripts/gradle.sh --exec npx cap run   -> any command, with that JDK
set -e
cd "$(dirname "$0")/../android"

major() { "$1/bin/java" -version 2>&1 | sed -n 's/.*version "\([0-9]*\).*/\1/p' | head -1; }

if [ -z "$JAVA_HOME" ] || [ "$(major "$JAVA_HOME")" -lt 21 ] 2>/dev/null; then
  found=""
  if [ -x /usr/libexec/java_home ]; then
    found=$(/usr/libexec/java_home -v 21+ 2>/dev/null || true)
  fi
  if [ -z "$found" ]; then
    for dir in "$HOME"/Library/Java/JavaVirtualMachines/*/Contents/Home \
               /Library/Java/JavaVirtualMachines/*/Contents/Home \
               "/Applications/Android Studio.app/Contents/jbr/Contents/Home" \
               /usr/lib/jvm/*; do
      if [ -x "$dir/bin/java" ] && [ "$(major "$dir")" -ge 21 ] 2>/dev/null; then found="$dir"; break; fi
    done
  fi
  if [ -z "$found" ]; then
    echo "Android 构建需要 JDK 21 或更高版本，但没有找到。" >&2
    echo "可以安装 Android Studio（自带 JDK），或运行：brew install openjdk@21" >&2
    exit 1
  fi
  export JAVA_HOME="$found"
fi

if [ -z "$ANDROID_HOME" ] && [ ! -f local.properties ]; then
  for dir in "$HOME/Library/Android/sdk" "$HOME/Android/Sdk"; do
    if [ -d "$dir" ]; then export ANDROID_HOME="$dir"; break; fi
  done
fi

echo "使用 JDK：$JAVA_HOME"
if [ "$1" = "--exec" ]; then
  shift
  cd ..
  exec "$@"
fi
exec ./gradlew "$@"
