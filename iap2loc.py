"""Drive an existing, exclusive iap2loc Bluetooth session on localhost."""

import asyncio
import http.client
import json
import re
import sys
import time

from session_control import interruptible_sleep, raise_if_stopped


async def wait_for_enter():
    print("已保持起点。准备好后按回车起跑，Ctrl+C 取消。", flush=True)
    if not sys.stdin or not sys.stdin.isatty():
        raise RuntimeError("--wait-start 需要在交互式终端运行。")
    if sys.platform == "win32":
        import msvcrt
        while not (msvcrt.kbhit() and msvcrt.getwch() == "\r"):
            await interruptible_sleep(.1)
    else:
        import select
        while not select.select([sys.stdin], [], [], 0)[0]:
            await interruptible_sleep(.1)
        if not sys.stdin.readline():
            raise RuntimeError("终端输入已关闭。")
    raise_if_stopped()


class BluetoothLocation:
    def __init__(self, port=8737):
        self.port = port
        self.session = None
        self.subscribed = None
        self.playback_session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        if self.playback_session is None:
            return
        try:
            # Other devices may have been connected since playback started.
            sessions = (await self.request("state")).get("sessions")
            if not isinstance(sessions, list):
                raise RuntimeError("无法确认蓝牙会话状态。")
            session_id, address = self.playback_session
            for session in sessions:
                if session.get("id") == session_id:
                    if session.get("address") != address or session.get("transport") != "bt":
                        raise RuntimeError("会话已更换，未断开新设备。")
                    await self._remove(session_id)
                    break
            else:
                print("本次蓝牙定位会话已结束，请在手机确认定位恢复。", flush=True)
        except (OSError, RuntimeError, ValueError) as error:
            message = f"自动断开未完成：{error} 请在 iap2loc 控制台检查本次会话。"
            if exc_type is None:
                raise RuntimeError(message) from error
            print(message, file=sys.stderr, flush=True)


    def _request(self, path, payload):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            body = json.dumps(payload, allow_nan=False) if payload is not None else None
            conn.request("POST" if body else "GET", "/api/" + path, body,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"iap2loc {path} 返回 HTTP {response.status}")
            data = json.loads(response.read())
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            raise RuntimeError(f"无法访问本机 iap2loc 端口 {self.port}，请检查 Web 控制台：{exc}") from exc
        finally:
            conn.close()
        if not isinstance(data, dict) or data.get("ok") is False:
            raise RuntimeError(f"iap2loc {path} 请求失败：{data}")
        return data

    async def request(self, path, payload=None):
        return await asyncio.to_thread(self._request, path, payload)

    async def current(self):
        # All iap2loc sessions share a single target.
        sessions = (await self.request("state")).get("sessions")
        if not isinstance(sessions, list) or len(sessions) != 1:
            raise RuntimeError("请在 iap2loc 控制台只保留一个目标 iPhone 会话，所有会话共享定位。")
        s = sessions[0]
        if not isinstance(s, dict) or s.get("transport") != "bt" or not s.get("id"):
            raise RuntimeError("需要 iap2loc 蓝牙会话。")
        key = (s["id"], s.get("address"))
        if self.session and self.session != key:
            raise RuntimeError("iap2loc 目标设备已更换，停止回放。")
        self.session = key
        return s

    async def connected(self):
        s = await self.current()
        if s.get("error") or not s.get("running") or not s.get("authenticated"):
            raise RuntimeError(s.get("error") or "蓝牙未连接或认证，请检查 iap2loc。")
        return s

    async def hold_start(self, *point):
        await self.set(*point)
        await wait_for_enter()

    async def check(self):
        # Only the explicit diagnostic requires an active GGA subscriber.
        s = await self.connected()
        if s.get("subscribed") is not True:
            raise RuntimeError("iPhone 尚未订阅定位，请打开精确定位并启动定位应用。")
        log = await self.request("log?since=0")
        subscriptions = [m.group(1).lower().split(",") for e in log.get("entries", [])
                         if (m := re.search(r"StartLocationInformation, sentences=\[([^]]*)\]", e["text"]))]
        if not subscriptions:
            raise RuntimeError("无法从 iap2loc 日志确认 GGA 订阅，请断开并重新连接目标设备。")
        if not {"gga", "all"}.intersection(subscriptions[-1]):
            raise RuntimeError("iPhone 未订阅携带海拔的 GGA，不能仅使用 RMC。")
        before = s.get("sent")
        if not isinstance(before, int):
            raise RuntimeError("iap2loc 发送计数异常。")
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            await interruptible_sleep(.2)
            current = await self.connected()
            if not current.get("subscribed"):
                raise RuntimeError("iPhone 已停止订阅定位。")
            if current.get("sent", 0) > before:
                print(f"蓝牙已认证，已订阅 GGA，累计发送 {current['sent']} 条定位消息。")
                return
        raise RuntimeError("iap2loc 超过 6 秒没有发送定位，请检查蓝牙连接。")

    async def set(self, latitude, longitude, altitude):
        session = await self.connected()
        subscribed = session.get("subscribed") is True
        if subscribed != self.subscribed:
            print("iPhone 已订阅定位。" if subscribed else
                  "iPhone 未订阅定位，继续更新 iap2loc 经纬度和海拔。", flush=True)
            self.subscribed = subscribed
        payload = dict(mode="point", latitude=latitude, longitude=longitude, altitude=altitude,
                       jitterMeters=0, jitterAltitude=False, quality=1, satellites=8)
        # A cancelled HTTP request may already have changed the desktop target.
        self.playback_session = self.session
        result = await self.request("target", payload)
        target = result.get("target")
        if (result.get("ok") is not True or not isinstance(target, dict)
                or target.get("mode") != "point" or target.get("jitterAltitude") is not False
                or target.get("resolvedAltitude") != altitude):
            raise RuntimeError(f"iap2loc 未确认目标海拔 {altitude:g} 米，停止回放。")

    async def clear(self):
        s = await self.current()
        await self._remove(s["id"])

    async def _remove(self, session_id):
        if (await self.request("sessions/remove", {"id": session_id})).get("ok") is not True:
            raise RuntimeError("未能断开 iap2loc 蓝牙会话。")
        self.playback_session = None
        print("已断开 iap2loc 蓝牙会话，请在手机确认定位恢复。", flush=True)
