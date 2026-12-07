"""Natural human-like cursor path generation and smart idle state tracking."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import random


class MoverState(str, Enum):
    WATCHING = "watching"
    ACTIVE = "active"
    PAUSED = "paused"


def _clamp_point(
    pt: tuple[int, int],
    bounds: tuple[int, int, int, int],
    margin: int,
) -> tuple[int, int]:
    left, top, right, bottom = bounds
    min_x = min(right, left + margin)
    max_x = max(min_x, right - margin)
    min_y = min(bottom, top + margin)
    max_y = max(min_y, bottom - margin)
    return max(min_x, min(max_x, pt[0])), max(min_y, min(max_y, pt[1]))


def pick_natural_target(
    current: tuple[int, int],
    anchor: tuple[int, int],
    bounds: tuple[int, int, int, int],
    max_drift: int = 45,
    margin: int = 24,
    rng: random.Random | None = None,
) -> tuple[int, int]:
    """Pick a target near anchor so motion feels organic without wandering off-screen."""
    r = rng or random
    for _ in range(10):
        angle = r.uniform(0.0, math.tau)
        radius = r.uniform(max(12.0, max_drift * 0.35), float(max_drift))
        cand = (
            round(anchor[0] + math.cos(angle) * radius),
            round(anchor[1] + math.sin(angle) * radius),
        )
        clamped = _clamp_point(cand, bounds, margin)
        if math.hypot(clamped[0] - current[0], clamped[1] - current[1]) >= 10:
            return clamped
    # Fallback if anchor is tight against a clamped edge.
    dx = 18 if current[0] <= anchor[0] else -18
    dy = 12 if current[1] <= anchor[1] else -12
    return _clamp_point((current[0] + dx, current[1] + dy), bounds, margin)


def generate_natural_path(
    start: tuple[int, int],
    target: tuple[int, int],
    steps: int = 18,
    rng: random.Random | None = None,
) -> list[tuple[int, int]]:
    """Generate a smooth ease-in-out cubic Bezier path between start and target."""
    r = rng or random
    steps = max(2, steps)
    dx = target[0] - start[0]
    dy = target[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist < 1:
        return [target]

    # Perpendicular unit vector for subtle wrist arc.
    px, py = -dy / dist, dx / dist
    arc_scale = dist * r.uniform(0.15, 0.35) * r.choice((-1.0, 1.0))

    c1 = (
        start[0] + dx * r.uniform(0.2, 0.4) + px * arc_scale,
        start[1] + dy * r.uniform(0.2, 0.4) + py * arc_scale,
    )
    c2 = (
        start[0] + dx * r.uniform(0.6, 0.8) + px * arc_scale * r.uniform(0.3, 0.9),
        start[1] + dy * r.uniform(0.6, 0.8) + py * arc_scale * r.uniform(0.3, 0.9),
    )

    points: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        u = i / steps
        t = u * u * (3.0 - 2.0 * u)  # Smoothstep easing
        mt = 1.0 - t
        x = (
            mt**3 * start[0]
            + 3 * mt**2 * t * c1[0]
            + 3 * mt * t**2 * c2[0]
            + t**3 * target[0]
        )
        y = (
            mt**3 * start[1]
            + 3 * mt**2 * t * c1[1]
            + 3 * mt * t**2 * c2[1]
            + t**3 * target[1]
        )
        pt = (round(x), round(y))
        if not points or pt != points[-1]:
            points.append(pt)
    if points[-1] != target:
        points.append(target)
    return points


def next_interval_ms(base_interval_s: float, rng: random.Random | None = None) -> int:
    """Return a jittered delay in ms around base_interval_s to avoid robotic timing."""
    r = rng or random
    jittered = base_interval_s * r.uniform(0.65, 1.35)
    return max(1000, round(jittered * 1000))


@dataclass
class IdleStateTracker:
    """Coordinates smart idle detection, user-takeover detection, and pause state."""

    state: MoverState = MoverState.WATCHING
    anchor: tuple[int, int] | None = None
    last_known_pos: tuple[int, int] = (0, 0)
    last_self_input_tick: int = 0
    last_self_move_end_ms: int = -10_000
    next_move_at_ms: int = 0
    moves_done: int = 0

    def toggle_pause(self) -> MoverState:
        if self.state == MoverState.PAUSED:
            self.state = MoverState.WATCHING
            self.anchor = None
        else:
            self.state = MoverState.PAUSED
            self.anchor = None
        return self.state

    def note_self_move_finished(
        self,
        now_ms: int,
        cursor_pos: tuple[int, int],
        input_tick: int,
        base_interval_s: float,
        rng: random.Random | None = None,
    ) -> None:
        self.last_known_pos = cursor_pos
        self.last_self_input_tick = input_tick
        self.last_self_move_end_ms = now_ms
        self.next_move_at_ms = now_ms + next_interval_ms(base_interval_s, rng)
        self.moves_done += 1

    def cancel_active_to_watching(self) -> None:
        if self.state == MoverState.ACTIVE:
            self.state = MoverState.WATCHING
            self.anchor = None

    def evaluate(
        self,
        now_ms: int,
        idle_ms: int,
        input_tick: int,
        cursor_pos: tuple[int, int],
        idle_threshold_s: float,
    ) -> bool:
        """Update state from OS idle signals; return True when a natural move should start."""
        if self.state == MoverState.PAUSED:
            return False

        threshold_ms = max(0, round(idle_threshold_s * 1000))

        if self.state == MoverState.WATCHING:
            if idle_ms >= threshold_ms:
                self.state = MoverState.ACTIVE
                self.anchor = cursor_pos
                self.last_known_pos = cursor_pos
                self.last_self_input_tick = input_tick
                self.next_move_at_ms = now_ms
                return True
            return False

        # ACTIVE: detect if user moved the mouse or pressed a key.
        cursor_moved = (
            abs(cursor_pos[0] - self.last_known_pos[0]) > 3
            or abs(cursor_pos[1] - self.last_known_pos[1]) > 3
        )
        if cursor_moved:
            self.cancel_active_to_watching()
            return False

        if input_tick != self.last_self_input_tick:
            # Allow 150ms grace right after SendInput for Windows tick latching.
            if now_ms - self.last_self_move_end_ms <= 150:
                self.last_self_input_tick = input_tick
            else:
                self.cancel_active_to_watching()
                return False

        return now_ms >= self.next_move_at_ms
