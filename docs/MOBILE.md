# Parley 手机版（全本地）

手机版就是同一套 React 前端，加上在手机里运行的完整后端。没有服务器：练习记录、笔记本、复习进度、录音都只保存在这台手机上，模型和语音服务由手机直接调用。

## 结构

```
apps/web            前端（与电脑版共用）
  src/local/        手机版运行时
    mode.js         判断是否本地模式（原生 App 或 npm run mobile:dev）
    host.js         启动本地后端，把页面里所有 /api 请求交给它
    db.worker.js    SQLite（官方 WebAssembly 版）跑在独立 Worker 里，数据存在 OPFS
    native.js       系统栏、返回键、触感反馈、启动图、系统语音朗读与语音识别、分享
    media.js        录音回放、备份导出
packages/local-api  后端的 JavaScript 版：与 apps/api 同样的路由、数据库结构和返回格式
apps/mobile         Capacitor 工程（Android；之后加 iOS）
```

- 后端逻辑是 `apps/api` 的逐行移植。`packages/local-api/tools/trace.py` 把 186 个请求发给真正的 FastAPI 服务并记录结果，`npm test -w @parley/local-api` 用同样的请求测试 JS 版，所有返回都必须一致。
- 数据库结构与电脑版完全相同，**备份文件两边通用**：手机导出的备份能在电脑版“恢复备份”导入，反之亦然。
- API key 存在系统的应用偏好设置里，不进数据库，也不进备份文件。
- 流式回复在手机里直接用 `fetch`；对不允许浏览器跨域的服务商，会自动改走原生网络层（整段返回，不影响使用）。豆包语音这类需要特殊请求头的服务也走原生网络层。

## 常用命令

在仓库根目录：

```sh
npm install                      # 第一次
npm run mobile:dev               # 在电脑浏览器里跑手机版（全本地模式，便于调试）
npm run mobile:apk               # 构建前端 → 同步到 Android 工程 → 生成 debug APK
npm run mobile:run               # 构建并安装到已连接的手机或模拟器
```

APK 在 `apps/mobile/android/app/build/outputs/apk/debug/`，按处理器分包：普通手机装 `app-arm64-v8a-debug.apk`（约 60 MB），很老的 32 位手机装 `app-armeabi-v7a-debug.apk`，不确定就装 `app-universal-debug.apk`（约 90 MB，所有手机都能装）。

第一次构建会下载离线英文识别模型（vosk-model-small-en-us-0.15，约 41 MB）到 `~/.cache/parley`，之后复用；模型不提交到仓库。

在 `apps/mobile` 目录：

```sh
npm run e2e        # 用电脑上的 Chrome 以手机尺寸跑一遍端到端检查，截图在 e2e/shots/
npm run e2e:device # 在连接的手机或模拟器上安装 APK，驱动真实 WebView 检查原生功能，截图在 e2e/device-shots/
node apps/mobile/e2e/speech.mjs # 检查离线识别：加载模型、识别 macOS `say` 生成的英文句子、语法错误原样保留
npm run assets     # 重新生成图标和启动图
npm run open       # 用 Android Studio 打开工程
```

构建 Android 需要 JDK 21+ 和 Android SDK（compileSdk 37）。`npm run mobile:apk` 会自动找到电脑上的 JDK 21（Android Studio 自带的也可以），一般不用手动设置；找不到时设置：

```sh
export JAVA_HOME=~/Library/Java/JavaVirtualMachines/jbr-21.0.11/Contents/Home
export ANDROID_HOME=~/Library/Android/sdk
```

## 语音

- **朗读**：配置了 AI 语音（DeepSeek、豆包、ElevenLabs 等）时和电脑版一样；否则用手机系统的英文语音。
- **语音识别**：Android 版内置离线英文识别（Vosk），不需要网络、不需要 Google 语音服务，国内手机也能直接用。识别时边说边出字，同时录下这句，回放、语速和停顿统计都可用，原话里的语法错误会原样保留。
- 离线模型较小，口音重或语速快时准确率一般。想要更准，在“设置 → 语音 → 语音识别”里配置云端服务（如硅基流动 SenseVoice）；配置后优先用云端，录下整句再识别。
- 第一次点麦克风时系统会请求录音权限（只需允许一次）。如果拒绝过，到系统“设置 → 应用 → Parley → 权限 → 麦克风”打开。第一次识别时会把模型解压到应用目录，约 1 秒。
- 没听到声音时会提示“没有听清”并回到待命；切到键盘、返回或切到后台会取消这一句。
- 手机版不显示电脑上的分步新手引导，首次进入直接使用今日页；接入模型、个人情况和语音设置都在右上角“设置”里。

## 发布版本

`npm run apk -w @parley/mobile` 生成可直接安装的调试包；`npm run apk:release -w @parley/mobile` 生成未签名的发布包。正式分发必须自己签名。

第一次签名先生成 keystore（密码、别名和文件都要长期保存）：

```sh
cd apps/mobile/android
keytool -genkeypair -v -keystore parley-release.jks \
  -alias parley -keyalg RSA -keysize 2048 -validity 10000
```

给已经构建好的发布包签名：

```sh
SDK="$HOME/Library/Android/sdk/build-tools/36.0.0"
"$SDK/zipalign" -p -f 4 app/build/outputs/apk/release/app-release-unsigned.apk /tmp/parley-aligned.apk
"$SDK/apksigner" sign --ks parley-release.jks --ks-key-alias parley \
  --out app/build/outputs/apk/release/app-release-signed.apk /tmp/parley-aligned.apk
"$SDK/apksigner" verify --print-certs app/build/outputs/apk/release/app-release-signed.apk
```

也可以安装 Android Studio 后打开 `apps/mobile/android`，用 **Build → Generate Signed App Bundle / APK → APK** 向导生成。调试证书只能用于测试；换用正式证书时签名会变化，Android 不允许直接覆盖安装，需要先导出备份、卸载调试包、安装正式包，再恢复备份。keystore 和密码不要提交到仓库。

## 模拟器

```sh
ANDROID_HOME=~/Library/Android/sdk
$ANDROID_HOME/emulator/emulator -avd parley_pixel          # Android 16，Google Play 镜像
```

`parley_pixel` 用 `system-images;android-36;google_apis_playstore;arm64-v8a` 创建，自带 Google 语音服务，可以测试系统语音识别。
