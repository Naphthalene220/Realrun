# RealRun CLI

# 开发进度
- ios端可以正常使用，但是无法模拟海拔、陀螺仪等数据。其中海拔显示为0，海拔精度显示-1（无效）。（使用[ios-attitude](https://github.com/Naphthalene220/ios-attitude)实验获得）
- android模拟器可以在本机模拟海拔、陀螺仪、加速度，在模拟器内部Keep运动软件中可以正常使用，但是在zdty中无法正常显示地图，提示GPS信号弱，无法正常模拟。(另外我尝试了上游项目中的Android模拟器实现同样出现了相似的问题)

# 简介

RealRun 是一个用 Python 编写的路线回放工具，支持通过 USB 连接 iPhone、控制 Android Studio 模拟器，也可以离线生成运动数据并导出 CSV。

| 运行模式 | 用途 |
| --- | --- |
| 离线回放 | 加速预览路线、配速和运动数据，无需连接设备 |
| iOS 真机（默认） | 沿路线发送经纬度，退出时请求恢复真实定位 |
| Android 模拟器 | 回放 GPS 位置、海拔和速度，默认开启三轴陀螺仪和加速度输入 |

步数、步频、步长和心率由本地模型估算，仅用于终端显示或 CSV 分析。程序不会将这些数据写入系统健康记录。

## 安装

需要 Python 3.11 或更高版本。离线回放只需 Python 依赖。连接设备时，按需安装对应平台的工具。

### Windows（PowerShell）

安装 [Python 3.12 64 位](https://www.python.org/downloads/windows/) 和 [Git for Windows](https://git-scm.com/download/win)。首次使用时打开 PowerShell，下载项目并进入目录。如果已下载仓库，直接在项目根目录打开 PowerShell 即可。

```powershell
git clone https://github.com/Naphthalene220/Realrun.git
cd Realrun
```

在 Windows 上新建虚拟环境，不要复制 macOS 的 `.venv` 目录。以下命令直接调用虚拟环境中的解释器，无需激活环境或修改 PowerShell 执行策略。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py --dry-run --seconds 30 --live
```

如果找不到 `py`，请用 `python --version` 确认版本，再用 `python -m venv .venv` 创建环境。之后每次打开 PowerShell，只需进入项目目录，直接运行下方命令。

#### Windows 上使用 Android 模拟器

1. 在 Intel 或 AMD 的 64 位 Windows 10/11 电脑上启用 BIOS/UEFI 虚拟化。在「启用或关闭 Windows 功能」中勾选「Windows 虚拟机监控程序平台」（Windows Hypervisor Platform），按提示重启。参见 [Google 硬件加速指南](https://developer.android.com/studio/run/emulator-acceleration)。
2. 安装 [Android Studio](https://developer.android.com/studio)，在 SDK Manager 中安装 Android Emulator 和 Android SDK Platform-Tools。
3. 在 Device Manager 中创建一台虚拟手机，例如 Pixel 5，选择 Android 15（API 35）Google APIs **x86_64** 镜像。安装应用时请确认 APK 支持该镜像的 CPU 架构。
4. 依次列出虚拟机、启动、检查连接，再按默认配置回放。下列命令适用于只配置了一台虚拟机的情况。

```powershell
.\.venv\Scripts\python.exe main.py --backend android --list-avds
.\.venv\Scripts\python.exe main.py --backend android --start
.\.venv\Scripts\python.exe main.py --backend android --check
.\.venv\Scripts\python.exe main.py --backend android
```

找不到 ADB 或模拟器时，先在 SDK Manager 查看 Android SDK Location。若使用默认安装路径，可在当前 PowerShell 窗口执行以下命令检查 SDK 和硬件加速。

```powershell
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
& "$env:ANDROID_HOME\emulator\emulator.exe" -accel-check
.\.venv\Scripts\python.exe main.py --backend android --list-avds
```

#### Windows 上连接 iPhone

按 [pymobiledevice3 的 Windows 安装说明](https://github.com/doronz88/pymobiledevice3/blob/master/docs/installation.md#platform-notes)，优先安装 [桌面版 iTunes](https://www.apple.com/itunes/download/win64) 提供的 Apple Mobile Device Service。用 USB 连接 iOS 17.4 或更新版本的 iPhone，解锁并信任电脑，开启开发者模式。

```powershell
# 检查连接
.\.venv\Scripts\python.exe main.py --check

# 回放 1 分钟
.\.venv\Scripts\python.exe main.py -m 1

# 仅在定位未恢复时执行
.\.venv\Scripts\python.exe main.py --clear
```

在 Windows 上执行下文示例时，将 `python main.py` 替换为 `.\.venv\Scripts\python.exe main.py`，其他参数保持不变。

### macOS

在项目根目录执行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

重新打开终端后，运行 `source .venv/bin/activate` 激活环境。也可以直接用 `.venv/bin/python` 替代下文的 `python`。

## 快速开始

先离线回放 30 秒，查看每秒的运动数据。离线模式按模拟时间加速运行，不会改变设备定位。

```bash
python main.py --dry-run --seconds 30 --live
```

指定路线并保存 CSV 文件。

```bash
python main.py --dry-run --route ZJGWestTrack.geojson --seconds 60 --csv run.csv
```

`--csv` 只创建新文件，重复运行时请更换文件名。使用 `python main.py --help` 查看全部选项。

### 固定海拔

使用 `--altitude` 指定本次回放的恒定海拔（米），可设为零或负数。该选项覆盖路线高程、海拔波动和逐圈海拔偏移，保留水平轨迹变化。省略时沿用原有配置。

```bash
python main.py --dry-run --altitude 4.5 --seconds 30 --live
python main.py --backend android --altitude 4.5 --seconds 30
```

程序固定的是本地模型和发往模拟器的 GPS 海拔值。第三方应用可能自行换算或使用其他高度来源。当前 iOS 真机接口不支持此选项。

## iOS 真机

需要 iOS 17.4 或更高版本。用 USB 连接一台设备，解锁并信任电脑，在「设置 → 隐私与安全性」中开启开发者模式。首次回放可能需要联网下载开发者镜像。

```bash
# 检查 USB 开发者通道
python main.py --check

# 回放 1 分钟
python main.py -m 1 --live

# 按 config.yaml 中的目标距离回放
python main.py
```

回放期间，其他使用系统定位的应用也可能收到模拟位置。按 `Ctrl+C` 可提前停止。若因断线或强制退出导致定位未恢复，请重新连接并解锁设备，再执行以下命令。

```bash
python main.py --clear
```

iOS 接口只发送经纬度。终端和 CSV 中的海拔、角速度及加速度均为本地模拟值。

## Android 模拟器

安装 [Android Studio](https://developer.android.com/studio)，通过 SDK Manager 安装 Android Emulator 和 Android SDK Platform-Tools，再用 Device Manager 创建 Android 虚拟设备（AVD）。Apple 芯片 Mac 可选 Android 15（API 35）的 Google APIs ARM64 镜像。

### 启动和检查

```bash
python main.py --backend android --list-avds
python main.py --backend android --start
python main.py --backend android --check
python main.py --backend android --sensors
```

只有一台虚拟机时可以省略名称。若有多台，用 `--avd` 指定名称。对已启动的设备，也可以用 `--serial` 指定 ADB 编号。两者不能同时使用。

```bash
python main.py --backend android --start --avd Pixel_5_API_35_ARM64
python main.py --backend android --check --serial emulator-5554
```

程序会查找 `ANDROID_HOME`、`ANDROID_SDK_ROOT` 和常见 SDK 目录。在 macOS 上若未找到工具，可在命令中加入 `--sdk "$HOME/Library/Android/sdk"`。

### 路线回放

模拟器启动后，运行以下命令即可按默认配置回放西操路线。程序会发送 GPS 位置、海拔和速度，同时开启陀螺仪和三轴加速度。

```bash
python main.py --backend android
```

默认只显示启动提示、每圈进度和结束汇总。加上 `--live` 可查看每秒的详细数据。使用 `--no-gyro` 或 `--no-accel` 可分别关闭陀螺仪或加速度输入。

启用加速度计时，请在开始前让虚拟设备保持静止。程序会读取初始重力方向，将线加速度转换到设备坐标系后叠加到初始读数上。终端和 CSV 显示的是跑者坐标系下的线加速度，不含重力。

回放结束或按 `Ctrl+C` 后，程序会尝试恢复所选传感器的初始读数。模拟器停在路线最后一个位置，速度归零。若要关闭虚拟机并保留其数据，执行以下命令。

```bash
python main.py --backend android --stop
```

### 应用管理

将示例路径和包名替换为自己的 APK 文件和应用包名。安装、启动应用和路线回放需要分别执行。

```bash
python main.py --backend android --install ./app.apk
python main.py --backend android --open com.example.app
```

## 配置

编辑 [config.yaml](config.yaml) 设置默认路线、速度和运动参数。命令行的 `--route` 只覆盖当次运行。

| 配置项 | 默认值 | 含义 |
| --- | --- | --- |
| `v` | `3.03` | 基准速度，单位为米/秒，约合 5 分 30 秒/公里 |
| `routeConfig` | `ZJGWestTrack.geojson` | 路线文件，相对路径从项目根目录解析 |
| `speedVariation.targetDistance` | `3200` | 目标距离，单位为米 |
| `speedVariation.profile` | `recreational` | 配速预设，可选 `constant`、`steady`、`recreational`、`variable` |
| `motion.altitude` | `10` | 二维路线的基准海拔，单位为米 |
| `motion.amplitude` | `1.5` | 每圈海拔波动的振幅，设为 `0` 表示平地 |
| `motion.cadence` | `170` | 基准步频，单位为步/分钟 |

### 停止条件
距离和时长先到即停。`--seconds` 和 `-m`（`--minutes`）只能选一个，均使用整数。省略时长或指定 `-m 0` 时只按距离停止。要只按时长回放，将 `targetDistance` 设为 `0`，并指定正的时长。

### 配速波动
`speedVariation` 下显式填写的 `cvPercent`、`correlationTime`、`fatiguePercent` 和 `lapPercent` 会覆盖预设。若想直接使用某个预设，请移除这四项，保留 `profile` 和 `targetDistance`。

## 路线文件

| 文件 | 路线 |
| --- | --- |
| [ZJGroute.txt](ZJGroute.txt) | 紫金港东田径场 |
| [ZJGWestTrack.geojson](ZJGWestTrack.geojson) | 紫金港西田径场（默认），GPX 多圈拟合，约 423 米一圈，含海拔 |
| [ZJGWestTrack400.geojson](ZJGWestTrack400.geojson) | 紫金港西田径场，原有约 400 米的二维路线 |
| [YQroute.txt](YQroute.txt) | 玉泉 |
| [HNroute.txt](HNroute.txt) | 海宁 |

默认路线的长度按 GPS 轨迹计算。海拔取自去除逐圈漂移后的 GPX 记录，约 3.73–4.18 米，仅作回放参考。`motion.altitude` 和 `motion.amplitude` 仅作用于二维路线。

西操 GPX 版每圈都以原始路线为基准，沿跑道平滑改变横向位置和海拔，起终点附近保持不变。可在 [ZJGWestTrack.geojson](ZJGWestTrack.geojson) 的 `properties.lapVariation` 中调整模拟范围。横向偏移上限 `lateralMetres` 默认为 0.6 米，海拔偏移上限 `altitudeMetres` 默认为 0.15 米。两项均设为 `0` 即可固定路线和海拔。偏移属于模拟值，会影响每圈长度和累计爬升。

自定义路线推荐使用 GeoJSON。保存一个 `Feature`，将 `geometry.type` 设为 `LineString`，提供至少两个不同的 WGS84 坐标点。每个点按经度、纬度、可选海拔（米）的顺序排列。所有点都提供海拔时，程序沿路段插值。全部省略时使用 `motion` 配置。路线会从终点连回起点并循环。

```json
{
  "type": "Feature",
  "properties": {},
  "geometry": {
    "type": "LineString",
    "coordinates": [
      [120.0774, 30.3070, 10],
      [120.0774, 30.3080, 12],
      [120.0780, 30.3075, 11]
    ]
  }
}
```

旧版 TXT 路线使用 BD-09 坐标，格式参考 [ZJGroute.txt](ZJGroute.txt)。程序会转换坐标，并在每圈加入少量位置变化。未设置 `lapVariation` 的 GeoJSON 路线保持固定。

## 许可与致谢

本项目采用 [Mozilla Public License 2.0](LICENSE)，基于 [RealRun](https://github.com/Obladi0617/Realrun) 和 [iOSRealRun](https://github.com/iOSRealRun/iOSRealRun-cli-17)，使用 [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) 连接 iOS 设备。西田径场 400 米版路线参考了[学校公布的跑道长度](https://tyys.zju.edu.cn/redir.php?catalog_id=172636)和 [OpenStreetMap 场地数据](https://www.openstreetmap.org/way/817997262)（[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)）。
