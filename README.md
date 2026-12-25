# RealRun CLI

RealRun 是一个用 Python 编写的路线回放工具，支持通过 USB 或 iap2loc 蓝牙连接 iPhone、控制 Android Studio 模拟器，也可以离线生成运动数据并导出 CSV。

| 运行模式 | 用途 |
| --- | --- |
| 离线回放 | 加速预览路线、配速和运动数据，无需连接设备 |
| iOS 真机（USB，默认） | 沿路线发送经纬度，退出时请求恢复真实定位 |
| iOS 蓝牙（iap2loc） | 发送经纬度与海拔，需在手机验证垂直精度 |
| Android 模拟器 | 回放 GPS 位置、海拔和速度，默认开启三轴陀螺仪和加速度输入 |

步数、步频、步长和心率由本地模型估算，仅用于终端显示或 CSV 分析。程序不会将这些数据写入系统健康记录。

## 开发进度
- ios真机可以正常使用，但是无法模拟海拔、陀螺仪等数据。其中海拔显示为0，海拔精度显示-1（无效）。（使用[ios-attitude](https://github.com/Naphthalene220/ios-attitude)实验获得）
- ios 蓝牙可以正常使用，可以模拟海拔，无法模拟陀螺仪数据，但是受限于蓝牙刷新频率，在实际使用的时候位置坐标会跳跃（1s更新1次）
- android模拟器可以在本机模拟海拔、陀螺仪、加速度，在模拟器内部Keep运动软件中可以正常使用，但是在zdty中无法正常显示地图，提示GPS信号弱，无法正常模拟(另外我尝试了[上游项目](https://github.com/Obladi0617/Realrun)中的Android模拟器实现同样出现了相似的问题)。

## macOS 安装

需要 Python 3.11 或更高版本和 Git。首次使用时，打开终端下载项目。已有仓库可直接进入项目根目录。

```bash
git clone https://github.com/Naphthalene220/Realrun.git
cd Realrun
```

创建虚拟环境并安装依赖。离线回放无需安装 iap2loc 或 Android Studio。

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

默认回放[紫金港西田径场路线](ZJGWestTrack.geojson)，目标距离为 3.2 公里，基准配速约为 5 分 30 秒/公里。使用 `--seconds` 或 `-m` 可缩短试跑时间。连接设备前，请先按下文对应模式完成设置。

### 固定海拔

使用 `--altitude` 指定本次回放的恒定海拔（米），可设为零或负数。该选项覆盖路线高程、海拔波动和逐圈海拔偏移，保留水平轨迹变化。省略时沿用原有配置。

```bash
python main.py --dry-run --altitude 4.5 --seconds 30 --live
python main.py --backend android --altitude 4.5 --seconds 30
```

`--altitude` 适用于离线回放、iOS 蓝牙和 Android 模拟器。默认的 iOS USB 模式只发送经纬度。第三方应用可能自行换算海拔或使用其他高度来源。

## iOS 蓝牙海拔回放

### 连接和回放

1. 安装 [iap2loc 桌面版 v0.2.4](https://github.com/D1ngtalk/iap2loc/releases/tag/v0.2.4)。Apple 芯片 Mac 选 `arm64`，Intel Mac 选 `x64`。启动后允许蓝牙访问。
2. 在[本机控制台](http://127.0.0.1:8737/)连接目标 iPhone，确认蓝牙认证成功。所有会话共享同一位置，请只保留一个蓝牙会话，回放期间不要同时在地图上改点。若控制台使用其他端口，请在每条蓝牙命令中加上 `--iap2loc-port 端口号`。
3. 在项目目录运行以下命令，按路线高程回放西操轨迹。

```bash
python main.py --backend iap2loc
```

默认立即起跑，每 0.2 秒向 iap2loc 更新经纬度和海拔。即使手机尚未订阅定位，路线和里程也会继续推进。手机订阅后从当前位置开始接收，不会补发之前的轨迹。

如果需要时间打开手机 App，改用 `--wait-start`。程序会保持起点和海拔，等你在终端按回车后再计时。

```bash
python main.py --backend iap2loc --wait-start
```

**回放结束或按 `Ctrl+C` 后，iap2loc 会保留最后一个位置。** 请执行以下命令断开蓝牙定位会话，并在手机上确认定位恢复。

```bash
python main.py --backend iap2loc --clear
```

### 检查定位和海拔

在 iPhone 上打开定位 App 并允许精确位置，然后按需运行 `--check`。它会检查蓝牙认证、携带海拔的 GGA 报文订阅和定位发送计数。正常回放无需先运行检查。

```bash
python main.py --backend iap2loc --check
```

要验证 iPhone 实际收到的海拔，可分别运行两次定高测试，每次 30 秒。

```bash
python main.py --backend iap2loc --altitude 4.5 --seconds 30
python main.py --backend iap2loc --altitude 24.5 --seconds 30
python main.py --backend iap2loc --clear
```

在 AltitudeTest 中观察新定位的海拔是否随设定变化约 20 米，且垂直精度大于 0。控制台回读只说明 iap2loc 接受了设定，CSV 记录的是本地模拟值。

RealRun 使用单点模式，关闭 iap2loc 的位置和海拔随机偏移，将定位质量设为 1、卫星数设为 8。它不改写速度、航向或发送周期。断开会话后，控制台参数不会自动还原。

### macOS 出现 iAP2 SDP 查询超时

设备已配对但没有缓存服务记录时，解锁手机并靠近 Mac，打开「设置 → 蓝牙」。用 Xcode 命令行工具编译并运行以下工具，把名称换成设备全名。

```bash
clang -fobjc-arc -framework Foundation -framework IOBluetooth util/refresh_iap2.m -o /tmp/realrun-refresh-iap2
/tmp/realrun-refresh-iap2 '你的 iPhone 名称'
```

工具只检查配对设备，缺少缓存时查询服务并等待约 18 秒。找到服务记录后在控制台移除失败会话并重新连接。

## iOS 真机（USB）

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

USB 模式只发送经纬度。使用 [ios-attitude](https://github.com/Naphthalene220/ios-attitude) 测试时，手机显示海拔 0 米、垂直精度 −1 米，海拔无效。终端和 CSV 中的海拔、角速度及加速度均为本地模拟值。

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

### 应用兼容性

本地测试中，Keep 可以正常使用模拟器定位。zdty 提示 GPS 信号弱，地图无法正常显示。使用[上游项目](https://github.com/Obladi0617/Realrun)的 Android 模拟器实现时也遇到了相同问题。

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

西操 GPX 版每圈都以原始路线为基准，沿跑道平滑改变横向位置和海拔，起终点附近保持不变。可在 [ZJGWestTrack.geojson](ZJGWestTrack.geojson) 的 `properties.lapVariation` 中调整模拟范围。横向偏移上限 `lateralMetres` 默认为 0.6 米，海拔偏移上限 `altitudeMetres` 默认为 0.15 米。两项均设为 `0` 可关闭逐圈偏移，仍会保留路线原有的高程变化。要全程保持同一海拔，请使用 `--altitude`。偏移属于模拟值，会影响每圈长度和累计爬升。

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

RealRun CLI 采用 [Mozilla Public License 2.0](LICENSE)。

- 本项目基于 [RealRun](https://github.com/Obladi0617/Realrun) 和 [iOSRealRun](https://github.com/iOSRealRun/iOSRealRun-cli-17) 开发。
- iOS USB 模式使用 [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) 连接设备并回放经纬度。
- iOS 蓝牙模式通过本机 HTTP 接口调用 [D1ngtalk/iap2loc](https://github.com/D1ngtalk/iap2loc)，由其向 iPhone 发送定位和海拔数据。iap2loc 需单独安装，采用 [GPL-3.0](https://github.com/D1ngtalk/iap2loc/blob/v0.2.4/LICENSE)。
