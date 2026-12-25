"""iOS route playback and pacing."""

import math
import time
import random
import asyncio
from bisect import bisect_right
from contextlib import asynccontextmanager

from session_control import RunStopped, interruptible_sleep, pause_requested, raise_if_stopped, stop_requested
from telemetry import TrackingLocation, distance_metres, emit
from util.route import FixedRoute


DT = 0.2  # 定位推送间隔（秒）

# 配速波动档位，数值均来自公开研究：
# * Valencia 马拉松 2014-2023（146,108 名跑者）5 km 分段速度 CV：
#   女性 6.79 ± 5.14%，男性 7.40 ± 5.43%（Eur J Sport Sci, 2025）
# * 奥运长跑决赛：全程速度变异系数 3.6-11.4%，每 100 m 配速变化均值 1.6-2.7%
#   （Thiel et al., J Sports Sci, 2012）
# * 步态/步幅级变异远小于配速级变异（CV 约 1-4%）
# * 水平越低波动越大，后程降速越明显；水平越高越平稳
#   （Medicina 2026 综述、PLoS ONE 2026 波士顿马拉松 7.9 万人分析）
SPEED_PROFILES = {
    "constant":     {"cvPercent": 0.0,  "correlationTime": 25.0, "fatiguePercent": 0.0, "lapPercent": 0.0},
    "steady":       {"cvPercent": 3.0,  "correlationTime": 25.0, "fatiguePercent": 1.5, "lapPercent": 1.5},
    "recreational": {"cvPercent": 6.0,  "correlationTime": 20.0, "fatiguePercent": 3.0, "lapPercent": 2.5},
    "variable":     {"cvPercent": 10.0, "correlationTime": 15.0, "fatiguePercent": 5.0, "lapPercent": 4.0},
}
DEFAULT_PROFILE = "recreational"


class PaceModel:
    """模拟真人跑步时的速度起伏。

    由三部分叠加，全部按目标速度的百分比计算，因此在任意配速下表现一致：

    1. 相关噪声（Ornstein-Uhlenbeck 过程）：速度不会独立乱跳，而是缓慢漂移，
       相关时间约 15-25 秒，稳态标准差等于设定的变异系数。
    2. 每圈偏移：每个圈速整体快一点或慢一点，对应文献中"分段配速"差异。
    3. 疲劳漂移：随时间缓慢降速，对应马拉松常见的后程减速。
    """

    def __init__(self, base_speed, dt=DT, cvPercent=6.0, correlationTime=20.0,
                 fatiguePercent=3.0, lapPercent=2.5, duration_seconds=None,
                 targetDistance=4000.0):
        self.base_speed = float(base_speed)
        self.dt = float(dt)
        self.cv = max(0.0, float(cvPercent)) / 100.0
        self.tau = max(1.0, float(correlationTime))
        self.fatigue = max(0.0, float(fatiguePercent)) / 100.0
        self.lap_sigma = max(0.0, float(lapPercent)) / 100.0
        self.fatigue_window = float(duration_seconds) if duration_seconds else 3600.0
        self.time_limit = float(duration_seconds) if duration_seconds else math.inf
        target = float(targetDistance)
        self.target_distance = math.inf if target == 0 and duration_seconds else max(1.0, target)
        self.min_speed = self.base_speed * 0.5

        # cvPercent 是期望的总变速系数，圈速偏移占掉一部分方差，其余交给相关噪声
        self.ou_sigma = math.sqrt(max(0.0, self.cv * self.cv - self.lap_sigma * self.lap_sigma))
        self.offset = 0.0
        self.lap_offset = 0.0
        self.current_speed = self.base_speed
        self.elapsed = 0.0
        self.distance = 0.0
        self.turn_factor = 1.0
        self.event_factor = 1.0
        self.event_remaining = 0.0
        self.next_event = random.uniform(45.0, 90.0)
        self.acceleration_tau = 1.5
        self.deceleration_tau = 2.5
        self._sum = 0.0
        self._sum_sq = 0.0
        self._count = 0
        self.constant = not any((self.cv, self.fatigue, self.lap_sigma))
        self._weight = 0.0

    def start_lap(self) -> None:
        self.lap_offset = random.gauss(0.0, self.lap_sigma) if self.lap_sigma else 0.0

    def speed(self) -> float:
        progress = (self.distance / self.target_distance if math.isfinite(self.target_distance)
                    else self.elapsed / self.fatigue_window)
        progress = min(1.0, progress)
        drift = 1.0 - self.fatigue * progress ** 1.6
        factor = 1.0 + self.offset + self.lap_offset
        return max(self.min_speed, self.base_speed * factor * drift * self.turn_factor * self.event_factor)

    def step(self, turn_factor=1.0, dt=None) -> float:
        dt = self.dt if dt is None else float(dt)
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("配速时间间隔必须为正数。")
        decay = math.exp(-dt / self.tau)
        noise = math.sqrt(max(0.0, 1.0 - decay * decay)) * self.ou_sigma
        self.offset = self.offset * decay + random.gauss(0.0, 1.0) * noise
        self.elapsed += dt
        self.turn_factor += (max(0.82, min(1.0, turn_factor)) - self.turn_factor) * -math.expm1(-dt / 0.8)

        self.next_event -= dt
        if self.event_remaining > 0.0:
            self.event_remaining -= dt
            if self.event_remaining <= 0.0:
                self.event_factor = 1.0
        elif self.next_event <= 0.0:
            event = random.random()
            if event < 0.18:
                # 业余跑者偶发的短暂恢复，保持移动但明显降速。
                self.event_factor = random.uniform(0.62, 0.78)
                self.event_remaining = random.uniform(2.0, 4.0)
            elif event < 0.70:
                self.event_factor = random.uniform(0.90, 0.96)
                self.event_remaining = random.uniform(1.5, 3.0)
            else:
                self.event_factor = random.uniform(1.03, 1.08)
                self.event_remaining = random.uniform(1.5, 3.0)
            self.next_event = random.uniform(45.0, 90.0)

        target_speed = self.speed()
        response_tau = self.acceleration_tau if target_speed >= self.current_speed else self.deceleration_tau
        self.current_speed += (target_speed - self.current_speed) * -math.expm1(-dt / response_tau)
        speed = self.base_speed if self.constant else max(self.min_speed, self.current_speed)
        self.distance += speed * dt
        self._sum += speed * dt
        self._sum_sq += speed * speed * dt
        self._weight += dt
        self._count += 1
        return speed

    def reached_target(self) -> bool:
        return self.distance >= self.target_distance

    def mean_speed(self) -> float:
        return self._sum / self._weight if self._weight else self.base_speed

    def realized_cv(self) -> float:
        if self._count < 2:
            return 0.0
        mean = self.mean_speed()
        variance = max(0.0, self._sum_sq / self._weight - mean * mean)
        return math.sqrt(variance) / mean * 100.0

    def distance_label(self):
        if not math.isfinite(self.target_distance):
            return "仅按时长"
        return f"{self.target_distance / 1000:g} km"

    def describe(self) -> str:
        minutes, seconds = divmod(math.floor(1000.0 / self.base_speed + .5), 60)
        return (
            f"基准 {self.base_speed:.2f} m/s（{minutes}:{seconds:02d}/km），"
            f"CV {self.cv * 100:.1f}%，相关时间 {self.tau:.0f}s，"
            f"目标 {self.distance_label()}，疲劳减速 {self.fatigue * 100:.1f}%"
        )


def build_pace_model(base_speed, dt=DT, duration_seconds=None, variation=None) -> PaceModel:
    options = dict(variation or {})
    profile = options.pop("profile", DEFAULT_PROFILE)
    target_distance = options.pop("targetDistance", 4000.0)
    settings = dict(SPEED_PROFILES.get(profile, SPEED_PROFILES[DEFAULT_PROFILE]))
    settings.update({key: value for key, value in options.items() if key in settings})
    return PaceModel(base_speed, dt=dt, duration_seconds=duration_seconds,
                     targetDistance=target_distance, **settings)


def bd09Towgs84(position):
    wgs_p = {}

    x_pi = 3.14159265358979324 * 3000.0 / 180.0
    pi = 3.141592653589793238462643383  # π
    a = 6378245.0  # 长半轴
    ee = 0.00669342162296594323  # 偏心率平方

    def transform_lat(x, y):
        ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * pi) + 20.0 * math.sin(2.0 * x * pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(y * pi) + 40.0 * math.sin(y / 3.0 * pi)) * 2.0 / 3.0
        ret += (160.0 * math.sin(y / 12.0 * pi) + 320 * math.sin(y * pi / 30.0)) * 2.0 / 3.0
        return ret

    def transform_lon(x, y):
        ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * pi) + 20.0 * math.sin(2.0 * x * pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(x * pi) + 40.0 * math.sin(x / 3.0 * pi)) * 2.0 / 3.0
        ret += (150.0 * math.sin(x / 12.0 * pi) + 300.0 * math.sin(x / 30.0 * pi)) * 2.0 / 3.0
        return ret

    x = position['lng'] - 0.0065
    y = position['lat'] - 0.006
    z = math.sqrt(x * x + y * y) - 0.00002 * math.sin(y * x_pi)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * x_pi)

    gcj_lng = z * math.cos(theta)
    gcj_lat = z * math.sin(theta)

    d_lat = transform_lat(gcj_lng - 105.0, gcj_lat - 35.0)
    d_lng = transform_lon(gcj_lng - 105.0, gcj_lat - 35.0)

    rad_lat = gcj_lat / 180.0 * pi
    magic = math.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = math.sqrt(magic)

    d_lng = (d_lng * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * pi)
    d_lat = (d_lat * 180.0) / (a * (1 - ee) / (magic * sqrt_magic) * pi)

    wgs_p["lat"] = gcj_lat * 2 - gcj_lat - d_lat
    wgs_p["lng"] = gcj_lng * 2 - gcj_lng - d_lng
    return wgs_p


def route_wgs84(loc):
    if isinstance(loc, FixedRoute):
        return loc
    return [bd09Towgs84(point) for point in loc]

def smooth(start, end, i):
    i = (i-start)/(end-start)*math.pi
    return math.sin(i)**2

def randLoc(loc: list, d=0.000025, n=5):
    # deepcopy loc
    result = []
    for i in loc:
        result.append(i.copy())

    center = {"lat": 0, "lng": 0}
    for i in result:
        center["lat"] += i["lat"]
        center["lng"] += i["lng"]
    center["lat"] /= len(result)
    center["lng"] /= len(result)
    for i in range(n):
        start = int(i*len(result)/n)
        end = int((i+1)*len(result)/n)
        offset = (2*random.random()-1) * d
        for j in range(start, end):
            distance = math.sqrt(
                (result[j]["lat"]-center["lat"])**2 + (result[j]["lng"]-center["lng"])**2
            )
            if 0 == distance:
                continue
            result[j]["lat"] +=  (result[j]["lat"]-center["lat"])/distance*offset*smooth(start, end, j)
            result[j]["lng"] +=  (result[j]["lng"]-center["lng"])/distance*offset*smooth(start, end, j)
    start = int(i*len(result)/n)
    end = len(result)
    offset = (2*random.random()-1) * d
    for j in range(start, end):
        distance = math.sqrt(
            (result[j]["lat"]-center["lat"])**2 + (result[j]["lng"]-center["lng"])**2
        )
        if 0 == distance:
            continue
        result[j]["lat"] +=  (result[j]["lat"]-center["lat"])/distance*offset*smooth(start, end, j)
        result[j]["lng"] +=  (result[j]["lng"]-center["lng"])/distance*offset*smooth(start, end, j)
    return result


class MetricRoute:
    """Interpolate by metres along WGS84 segments instead of rounded point counts."""

    def __init__(self, points):
        self.points = []
        self.heights = []
        for point in points:
            value = (point["lat"], point["lng"])
            if not self.points or distance_metres(self.points[-1], value) > .001:
                self.points.append(value)
                self.heights.append(point.get("altitude"))
        if len(self.points) > 1 and distance_metres(self.points[0], self.points[-1]) < .001:
            self.points.pop()
            self.heights.pop()
        if len(self.points) < 2:
            raise ValueError("路线至少需要两个不同的坐标点。")
        self.points.append(self.points[0])
        self.heights.append(self.heights[0])
        self.cumulative = [0.0]
        for a, b in zip(self.points, self.points[1:]):
            self.cumulative.append(self.cumulative[-1] + distance_metres(a, b))
        self.length = self.cumulative[-1]

    @classmethod
    def for_lap(cls, route, rng=random):
        if not isinstance(route, FixedRoute):
            return cls(route_wgs84(randLoc(route, n=min(len(route), random.randint(5, 9)))))
        base = cls(route)
        if not (route.lateral_metres or route.altitude_metres):
            return base

        # Interpolate independent offsets by distance, not by GPS sample count.
        # Leave the first/last few metres unchanged for the fractional lap carry.
        segments = max(2, round(base.length / 65))
        margin = min(7., base.length / 10)

        def profile(limit):
            return [0.] + [rng.uniform(-limit, limit) for _ in range(segments - 1)] + [0.]

        lateral = profile(route.lateral_metres)
        vertical = profile(route.altitude_metres)
        varied = []
        for i, (lat, lng) in enumerate(base.points[:-1]):
            distance = base.cumulative[i]
            fraction = (distance - margin) / (base.length - 2 * margin)
            u = segments * min(1., max(0., fraction))
            j = min(int(u), segments - 1)
            weight = (1 - math.cos(math.pi * (u - j))) / 2
            side = lateral[j] * (1 - weight) + lateral[j + 1] * weight
            rise = vertical[j] * (1 - weight) + vertical[j + 1] * weight

            # Offset along the local normal in a tangent plane measured in metres.
            if side:
                a, b = base.sample(distance - 4), base.sample(distance + 4)
                scale = math.cos(math.radians(lat))
                east, north = (b[1] - a[1]) * scale, b[0] - a[0]
                norm = math.hypot(east, north)
                if norm and abs(scale) > 1e-8:
                    degrees = math.degrees(side / 6371008.8)
                    lat += degrees * east / norm
                    lng -= degrees * north / (norm * scale)
            point = {"lat": lat, "lng": lng}
            if base.heights[i] is not None:
                point["altitude"] = base.heights[i] + rise
            varied.append(point)
        return cls(varied)

    def segment(self, travelled):
        travelled %= self.length
        index = min(bisect_right(self.cumulative, travelled) - 1, len(self.points) - 2)
        fraction = (travelled - self.cumulative[index]) / (self.cumulative[index + 1] - self.cumulative[index])
        return index, fraction

    def sample(self, travelled):
        index, fraction = self.segment(travelled)
        a, b = self.points[index:index + 2]
        return tuple(a[i] + (b[i] - a[i]) * fraction for i in (0, 1))

    def turn_factor(self, travelled, lookahead):
        travelled %= self.length
        index = min(bisect_right(self.cumulative, travelled) - 1, len(self.points) - 2)
        distance_to_turn = self.cumulative[index + 1] - travelled
        if distance_to_turn >= lookahead:
            return 1.0
        previous, current = self.points[index:index + 2]
        following = self.points[(index + 2) % (len(self.points) - 1)]
        scale = math.cos(math.radians(current[0]))
        incoming = (current[0] - previous[0], (current[1] - previous[1]) * scale)
        outgoing = (following[0] - current[0], (following[1] - current[1]) * scale)
        denominator = math.hypot(*incoming) * math.hypot(*outgoing)
        if not denominator:
            return 1.0
        cosine = max(-1.0, min(1.0, sum(a * b for a, b in zip(incoming, outgoing)) / denominator))
        return 1.0 - .18 * math.acos(cosine) / math.pi * (1.0 - distance_to_turn / lookahead)


async def run1(loc_sim, loc: list, model, dt=DT, *, clock=None, sleep=None, pause=None, motion=None,
               with_altitude=False, on_motion=None, before_start=None):
    """Advance by real elapsed time; slow device calls do not slow the route clock."""
    clock, sleep = clock or time.monotonic, sleep or asyncio.sleep
    path = MetricRoute.for_lap(loc)
    model.start_lap()
    progress = getattr(model, "_lap_remainder", 0.0)

    def current_point():
        point = path.sample(progress)
        if with_altitude:
            point += (motion.elevation(path, progress),)
        return point

    async def send_fix():
        await loc_sim.set(*current_point())
        if motion is not None:
            motion.record(path, progress, model.elapsed, model.distance,
                          final=model.reached_target() or model.time_limit - model.elapsed < 1e-9)
            if on_motion:
                await on_motion(motion)

    if getattr(model, "_last_sample_time", None) is None:
        if stop_requested():
            raise RunStopped()
        if before_start:
            await before_start(*current_point())
            raise_if_stopped()
        now = clock()
        await send_fix()
        model._last_sample_time = now
    while not model.reached_target() and model.elapsed < model.time_limit:
        if stop_requested():
            raise RunStopped()
        remaining_time = model.time_limit - model.elapsed
        # Avoid a sub-ULP final interval stalling a virtual clock.
        if remaining_time < 1e-9:
            model.elapsed = model.time_limit
            break
        await sleep(max(0.0, model._last_sample_time + min(dt, remaining_time) - clock()))
        if stop_requested():
            raise RunStopped()
        if pause and pause_requested():
            await pause()
            model._last_sample_time = clock()
            continue
        now = clock()
        delta = min(remaining_time, now - model._last_sample_time)
        if delta <= 0:
            continue
        previous_distance = model.distance
        remaining = model.target_distance - previous_distance
        velocity = model.step(turn_factor=path.turn_factor(progress, model.base_speed), dt=delta)
        movement = min(velocity * delta, remaining)
        model.distance = min(model.target_distance, previous_distance + movement)
        progress += movement
        await send_fix()
        model._last_sample_time = now
        if progress >= path.length:
            # Carry the fractional remainder into the next lap; do not insert
            # a short last interval or repeat the start point at each boundary.
            model._lap_remainder = progress % path.length
            return

async def follow_route(loc_sim, loc, speed, duration_seconds=None, variation=None, motion=None, *, offline=False,
                       with_altitude=False, on_motion=None, before_start=None):
    if (with_altitude or on_motion) and motion is None:
        raise ValueError("模拟海拔或惯性传感器需要运动模型")
    interval = .04 if on_motion else DT
    if len(loc) < 2:
        raise ValueError("路线至少需要两个坐标点。")
    model = build_pace_model(speed, interval, duration_seconds, variation)
    virtual_time = 0.0

    async def advance(seconds):
        nonlocal virtual_time
        virtual_time += seconds

    clock = (lambda: virtual_time) if offline else time.monotonic
    loc_sim = TrackingLocation(loc_sim, clock=clock)
    emit("run_state", state="running")
    print(f"速度波动：{model.describe()}", flush=True)

    # Schedule the last (possibly fractional) sample on the route clock. Use a
    # separate deadline only to bound an unresponsive provider's acknowledgement.
    grace = min(2.0, max(.35, (duration_seconds or 0) * .1))
    limit = asyncio.timeout(duration_seconds + grace if duration_seconds and not offline else None)

    async def hold_start(*point):
        limit.reschedule(None)
        emit("run_state", state="paused")
        await before_start(*point)
        if duration_seconds and not offline:
            limit.reschedule(asyncio.get_running_loop().time() + duration_seconds + grace)
        emit("run_state", state="running")

    async def pause():
        # Keep the current GPS connection open, but don't spend the route's
        # time budget or integrate the wall-clock gap into the next fix.
        loop = asyncio.get_running_loop()
        limit.reschedule(None)
        await loc_sim.hold()
        if on_motion:
            await on_motion(None)
        emit("run_state", state="paused")
        while pause_requested():
            await interruptible_sleep(.1)
        raise_if_stopped()
        await loc_sim.resume()
        if duration_seconds and not offline:
            limit.reschedule(loop.time() + model.time_limit - model.elapsed + grace)
        emit("run_state", state="running")

    async def loop():
        while True:
            await run1(loc_sim, loc, model, dt=interval, pause=pause, motion=motion,
                       with_altitude=with_altitude, on_motion=on_motion,
                       before_start=hold_start if before_start else None,
                       clock=clock, sleep=advance if offline else None)
            if model.reached_target():
                print(f"已达到目标里程 {model.distance_label()}", flush=True)
                return "completed"
            if model.elapsed >= model.time_limit:
                print("已达到设定时长，正在停止路线推送...", flush=True)
                return "duration"
            print(
                f"跑完一圈了（{model.distance / 1000:.2f} km / {model.distance_label()}，"
                f"当前均值 {model.mean_speed():.2f} m/s，实测 CV {model.realized_cv():.1f}%）",
                flush=True,
            )

    reason = "error"
    try:
        async with limit:
            reason = await loop()
    except RunStopped:
        reason = "stopped"
        print("收到停止请求，正在停止路线推送...", flush=True)
    except asyncio.TimeoutError:
        if not limit.expired():
            reason = "error"
            raise
        reason = "duration"
        print("已达到设定时长，正在停止路线推送...", flush=True)
    except BaseException:
        reason = "error"
        raise
    finally:
        emit("run_state", state="stopped", reason=reason)


@asynccontextmanager
async def ios_location(rsd):
    from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider

    async with DvtProvider(rsd) as dvt:
        async with LocationSimulation(dvt) as loc_sim:
            try:
                yield loc_sim
            finally:
                try:
                    await asyncio.wait_for(loc_sim.clear(), timeout=5)
                    print("已发送恢复真实定位请求", flush=True)
                except Exception as error:
                    raise RuntimeError(f"清除模拟定位失败，请解锁并重新连接设备：{error}") from error


async def run_on_provider(rsd, loc, v, duration_seconds=None, variation=None, motion=None):
    async with ios_location(rsd) as loc_sim:
        await follow_route(loc_sim, loc, v, duration_seconds, variation, motion)
