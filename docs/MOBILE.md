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

APK 在 `apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk`。

在 `apps/mobile` 目录：

```sh
npm run e2e        # 用电脑上的 Chrome 以手机尺寸跑一遍端到端检查，截图在 e2e/shots/
npm run e2e:device # 在连接的手机或模拟器上安装 APK，驱动真实 WebView 检查原生功能，截图在 e2e/device-shots/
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
- **语音识别**：设置里配置了语音识别服务（如硅基流动 SenseVoice）时，录下整句再识别，能保留原话里的语法错误；否则用手机系统的识别器。国内很多手机没有 Google 语音服务，这种情况下请在“设置 → 语音”里配置语音识别服务。
- 使用系统识别器时，它独占麦克风，这一句不会同时录音（回放和语速统计只在使用语音识别服务时有）。

## 发布版本

正式发布需要签名。在 `apps/mobile/android` 里按 Android 官方文档创建 keystore，并在 `app/build.gradle` 配置 `signingConfigs`，然后运行 `npm run apk:release -w @parley/mobile`。keystore 和密码不要提交到仓库。

## 模拟器

```sh
ANDROID_HOME=~/Library/Android/sdk
$ANDROID_HOME/emulator/emulator -avd parley_pixel          # Android 16，Google Play 镜像
```

`parley_pixel` 用 `system-images;android-36;google_apis_playstore;arm64-v8a` 创建，自带 Google 语音服务，可以测试系统语音识别。
