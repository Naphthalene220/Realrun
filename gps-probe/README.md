# GPS 对照测试

仅供本地调试，Android 12 及以上。使用 Android Studio JBR、Android SDK Build Tools 36.0.0、android-37.0 和 Maven Central 的高德定位 SDK 6.5.1。构建脚本首次运行生成本地测试证书。保留 build/debug.p12，删除后重建会改变 SHA1，需要重新配置高德 Key。

```sh
cd gps-probe
bash build.sh
adb -s emulator-5554 install -r build/probe.apk
adb -s emulator-5554 shell am start -n local.gps.probe/.Main
adb -s emulator-5554 logcat -v time -s GpsProbe:I
```

选择「仅测系统 GPS」可以单独检查 Android GPS。对照时填写绑定 local.gps.probe 和本机签名 SHA1 的高德 Android Key，阅读隐私政策并同意后启动。测试期间保持前台，60 秒后自动停止。更换 Key 前请强行停止测试应用并重新打开。

日志中的 t 是启动采样后的毫秒数，acc 是水平精度估计（米），-1 表示缺失。age 以系统单调时钟计算，定位源没有提供有效时间戳时请忽略。gpsGapMs 是高德回调距最近一次系统 GPS 回调的时间差，-1 表示尚未收到 GPS。code 非零时请先排查错误，不比较该条精度。type 为高德定位类型。界面坐标可能采用不同坐标系，请勿直接相减。

独立测试只比较两条定位路径，不能读取其他应用内部的回调。只在模拟器内使用本地调试签名，请勿用于发布。

## 定位质量报告

每条 GPS 行附有最近的 Android GNSS 状态。reports 是已收到的状态回调总数，visible 是报告中的卫星数量，used 是 usedInFix 为真的卫星数，ttffMs 为首次定位耗时。-1 表示没有相应数据。没有卫星状态回调与收到报告、使用数为零是两种情况。

Quality 与 AMap 按序号匹配。status=0 表示 SDK 报告 GPS 状态正常，sdkSv 为其卫星数。wifi、network、netMs 分别表示 Wi-Fi 可用性、网络类型和 SDK 报告的网络耗时。advice 为过滤后的中文建议，完整建议仅在界面展示。type=4 表示缓存结果，此时不能从成功码推断本次在线鉴权结果。SDK 未提供单调时间戳时输出 age=-1ms。

通过以下命令保存当前进程日志并统计最后一轮测试。输出仅包含测试程序的 GpsProbe 标签。

```sh
adb -s emulator-5554 logcat -d --pid="$(adb -s emulator-5554 shell pidof local.gps.probe)" -s GpsProbe:I > build/quality.log
python3 summary.py build/quality.log
```
