"""Synthetic runner-frame signals. No device sensor or HealthKit writes."""

import csv
import math


class Motion:
    def __init__(self, stream, speed, altitude=10, amplitude=1.5, cadence=170, *, fixed_altitude=None):
        self.base_speed = speed
        self.fixed_altitude = fixed_altitude
        self.altitude, self.amplitude, self.cadence = map(float, (altitude, amplitude, cadence))
        if (not all(map(math.isfinite, (self.altitude, self.amplitude, self.cadence)))
                or self.amplitude < 0 or self.cadence <= 0):
            raise ValueError("海拔参数必须有限，振幅不能为负，步频必须为正")
        self.writer = csv.writer(stream) if stream else None
        if self.writer:
            self.writer.writerow("time_s distance_m latitude longitude altitude_m ascent_m grade_pct "
                                 "speed_m_s heading_deg steps cadence_spm step_length_m heart_rate_bpm "
                                 "gyro_x_rad_s gyro_y_rad_s gyro_z_rad_s "
                                 "accel_x_m_s2 accel_y_m_s2 accel_z_m_s2".split())
        self.elapsed = self.distance = self.phase = self.ascent = 0.0
        self.height = self.heading = None
        self.pulse = 80.0
        self.tick = 1
        self.fixes = 0
        self.gyro = (0.0, 0.0, 0.0)
        self.acceleration = (0.0, 0.0, 0.0)
        self.live = False
        self.next_report = 0

    def elevation(self, path, pos):
        if self.fixed_altitude is not None:
            return self.fixed_altitude
        if path.heights[0] is None:
            return self.altitude + self.amplitude * math.sin(math.tau * pos / path.length)
        i, f = path.segment(pos)
        return path.heights[i] * (1 - f) + path.heights[i + 1] * f

    def record(self, path, pos, elapsed, distance, final=False):
        """Resample accepted GPS intervals at 50 Hz on the active route clock."""
        self.fixes += 1
        if not self.elapsed and not elapsed:
            self.sample(path, pos, 0, 0, 0, 0)
            return
        speed = (distance - self.distance) / (elapsed - self.elapsed)
        while self.tick / 50 <= elapsed + 1e-9:
            t = self.tick / 50
            gap = speed * (elapsed - t)
            self.sample(path, pos - gap, t, distance - gap, speed, .02)
            self.tick += 1
        tail = elapsed - (self.tick - 1) / 50
        if final and tail > 1e-9:
            self.sample(path, pos, elapsed, distance, speed, tail)
        self.elapsed, self.distance = elapsed, distance

    def sample(self, path, pos, t, distance, speed, dt):
        height = self.elevation(path, pos)
        if self.height is not None:
            self.ascent += max(0, height - self.height)
        self.height = height
        grade = (self.elevation(path, pos + 1) - self.elevation(path, pos - 1)) / 2
        a, b = path.sample(pos - 1), path.sample(pos + 1)
        heading = math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])
        turn = 0.0
        if dt:
            # Wrap north crossings and smooth sharp polygon corners.
            change = math.remainder(heading - self.heading, math.tau)
            turn = change * -math.expm1(-dt / .35) / dt
            heading = self.heading + turn * dt
        self.heading = heading
        cadence = self.cadence * (speed / self.base_speed) ** .32 * (1 + .012 * math.sin(t * .7))
        self.phase += cadence * dt / 60
        length = 60 * speed / cadence if cadence else 0
        effort = min(190, 80 + 21 * speed + 100 * grade) if speed else 80
        self.pulse += (max(80, effort) - self.pulse) * -math.expm1(-dt / 35)
        # x forward, y left, z up. Lateral sway alternates feet.
        stride = math.pi * self.phase
        scale = min(1.5, speed / self.base_speed)
        roll = .42 * math.cos(stride) * scale
        pitch = .32 * math.sin(2 * stride) * scale
        yaw = .55 * math.sin(stride) * scale - turn
        self.gyro = (roll, pitch, yaw)
        forward = 1.6 * math.sin(2 * stride) * scale
        left = .9 * math.sin(stride) * scale - speed * turn
        up = 4.2 * math.cos(2 * stride) * scale
        self.acceleration = (forward, left, up)
        if self.live and t >= self.next_report:
            self.next_report = int(t) + 1
            print(f"{t:.1f}s  海拔 {height:.2f}m  本地 {int(self.phase)} 步  "
                  f"陀螺仪 ({roll:.3f}, {pitch:.3f}, {yaw:.3f}) rad/s  "
                  f"线加速度 ({forward:.3f}, {left:.3f}, {up:.3f}) m/s²", flush=True)
        if not self.writer:
            return
        row = (t, distance, *path.sample(pos), height, self.ascent, grade * 100, speed,
               math.degrees(heading) % 360, int(self.phase), cadence, length, self.pulse,
               roll, pitch, yaw, forward, left, up)
        self.writer.writerow(round(x, 9) for x in row)

    def summary(self):
        if self.height is None:
            return "尚无定位点"
        return (f"定位点 {self.fixes}，{self.elapsed:.2f} 秒，{self.distance:.2f} 米，"
                f"本地模拟海拔 {self.height:.2f} 米，{int(self.phase)} 步，累计爬升 {self.ascent:.2f} 米")
