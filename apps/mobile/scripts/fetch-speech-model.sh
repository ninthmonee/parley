#!/bin/sh
# Puts the offline English speech model (Vosk small en-US 0.15, Apache 2.0,
# about 40 MB download) into the Android assets, once. Cached in
# ~/.cache/parley so later builds and clean checkouts do not download again.
set -e
NAME=vosk-model-small-en-us-0.15
URL="https://alphacephei.com/vosk/models/$NAME.zip"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$HERE/android/app/src/main/assets/vosk-en-us"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/parley"

if [ -f "$TARGET/am/final.mdl" ]; then exit 0; fi
mkdir -p "$CACHE"
if [ ! -f "$CACHE/$NAME.zip" ]; then
  echo "下载离线语音识别模型（约 40 MB）：$URL"
  curl -fL --retry 3 -o "$CACHE/$NAME.zip.part" "$URL"
  mv "$CACHE/$NAME.zip.part" "$CACHE/$NAME.zip"
fi
rm -rf "$CACHE/$NAME" "$TARGET"
unzip -q "$CACHE/$NAME.zip" -d "$CACHE"
mkdir -p "$(dirname "$TARGET")"
cp -R "$CACHE/$NAME" "$TARGET"
echo "离线语音识别模型已就绪：$TARGET"
