# RealRun

在 Windows 上沿路线回放 GPS，或在世界地图上定点定位。支持 iPhone、iPad 和 Google Android Emulator，Android 模式无需连接手机。

**[下载 Windows 安装包](https://github.com/Obladi0617/Realrun/releases/latest/download/iOS-RealRun-Setup.exe)** · [便携版和版本记录](https://github.com/Obladi0617/Realrun/releases)

v1.5.0 起可在「设置 → 程序更新」手动检查更新。v1.4.4 及更早版本请直接下载上方安装包升级。

## 快速开始

Windows 10/11（64 位）可直接安装，默认使用 iPhone。安装时可勾选 Android，也能在「设置 → Android 虚拟手机」随时开关。便携版解压后运行 `iOSRealRun.exe`。

| 模式 | 准备 |
| --- | --- |
| iPhone / iPad | iOS 17.4 或更新版本。安装 Apple 设备驱动，用 USB 连接一台设备，解锁并信任电脑，开启开发者模式。 |
| Android（可选） | 复用已有 SDK。新电脑可在设置中阅读 [Google 许可协议](https://developer.android.com/studio/terms) 后下载 Android 15 组件，约 2.20 GB，建议预留 12 GB 空间。内置准备流程无需安装 Android Studio 或 JDK。 |

1. 在「工作台」选择设备、路线和配速，默认 5:00/km。里程和时长先到即停，填 0 可取消其中一项。暂停会冻结时间和里程。
2. iPhone 和 Android「仅定位」点击「开始定位」。Android 也可选择浙大体艺或钉钉，点击「打开应用并开始」，首次使用会创建虚拟手机、安装并打开应用。
3. 在官方应用内登录，点「登录完成，继续」。下次会沿用同一台虚拟手机的登录状态。若应用要求验证，请重新登录。RealRun 只保存确认时间。

地图右上角可打开独立轨迹窗口。停止定位后，iPhone 会恢复真实位置，Android 停在最后的位置。「应用」页可安装本机 APK 或关闭虚拟手机，关机保留应用数据。

「定点定位」默认显示浙大紫金港，可切换全球视图或用 [Photon](https://github.com/komoot/photon) 搜索地点。点击「开始定点定位」后才发送位置，定位期间点选地图即可换点。紫金港、坐标和收藏可离线使用。

## 内置路线

- **紫金港东田径场**（默认）
- **紫金港西田径场**（约 400 米一圈）
- **玉泉**
- **海宁**

西田径场路线根据 [学校公布的跑道长度](https://tyys.zju.edu.cn/redir.php?catalog_id=172636) 和 [地图上的场地位置](https://www.openstreetmap.org/way/817997262) 拟合。所有路线都可以离线预览。

## 命令行与构建

源码运行需要 Python 3.11 或更新版本。在仓库目录运行

```powershell
python -m pip install -r requirements.txt
python worker.py --check
python worker.py --run --route ZJGWestTrack.geojson --distance-km 4 --minutes 0
```

运行 `.\start_android_cli.ps1` 可在后台启动或复用虚拟手机。Android 定位命令加 `--backend android`，可用 `--sdk` 指定 SDK。用 `build_windows.ps1` 构建安装包，需要 Node.js、PyInstaller 和 Inno Setup。

## 排障

- iPhone 连不上时，检查 Apple Mobile Device 服务、USB 数据线、开发者模式和「信任此电脑」。需要下载开发者镜像时先联网。
- 在 Windows 版的「运行日志」查看报错。日志文件在 `%LOCALAPPDATA%\iOSRealRun\desktop.log`，偏好设置也保存在该目录。
- 手机窗口卡顿时，在「设置」切换轻量画质并重连。手动选择其他 SDK 创建虚拟手机时需要 Command-line Tools、JDK 和 Android 15 Google APIs x86_64 镜像。

[Mozilla Public License 2.0](LICENSE) · 基于 [iOSRealRun](https://github.com/iOSRealRun/iOSRealRun-cli-17) 和 [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) · 地图数据 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
