"""Three-channel pull alert manager supporting Gentle Mode and Geiger Mode."""

from __future__ import annotations

import math
import random
import sys
import time
from typing import Callable

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .i18n import tr
from .settings import AlertMode
from .ui.screen_flash_overlay import FlashIntensity, RadiationSnowOverlay, ScreenFlashOverlay


class _GeigerVoice:
    __slots__ = (
        "sample",
        "length",
        "head_len",
        "amp",
        "polarity",
        "f_low1",
        "f_low2",
        "f_hi1",
        "f_hi2",
        "f_hi3",
        "f_hi4",
        "gain_l",
        "gain_r",
        "phase_r",
    )

    def __init__(self, sr: int, master_gain: float, rng: random.Random) -> None:
        self.sample = 0
        head_sec = 0.0040 + 0.0018 * rng.random()
        total_sec = 0.026 + 0.005 * rng.random()
        self.head_len = int(sr * head_sec)
        self.length = int(sr * total_sec)
        self.amp = (0.82 + 0.18 * rng.random()) * master_gain
        self.polarity = 1.0 if rng.random() < 0.5 else -1.0

        jitter = 0.96 + 0.08 * rng.random()
        self.f_low1 = (365.0 + 35.0 * rng.random()) * jitter
        self.f_low2 = (420.0 + 45.0 * rng.random()) * jitter
        self.f_hi1 = (2380.0 + 120.0 * rng.random()) * jitter
        self.f_hi2 = (2780.0 + 140.0 * rng.random()) * jitter
        self.f_hi3 = (3060.0 + 110.0 * rng.random()) * jitter
        self.f_hi4 = (3240.0 + 160.0 * rng.random()) * jitter

        pan = (rng.random() * 2.0 - 1.0) * 0.28
        angle = (pan + 1.0) * (math.pi / 4.0)
        self.gain_l = math.cos(angle)
        self.gain_r = math.sin(angle)
        self.phase_r = (rng.random() * 2.0 - 1.0) * 0.45


class _GeigerAudioEngine:
    """Real-time Geiger-Müller counter synthesizer via PySide6 QAudioSink + NumPy.

    Matches the acoustic model of HairGuardMac/iOS (2.4–3.4 kHz piezo crack +
    360–460 Hz hollow casing resonance, 28 ms two-stage envelope, cluster bursts
    escalating with intensity). Runs only while pulling (0% idle CPU).
    """

    SAMPLE_RATE = 44_100
    CHUNK_FRAMES = 1764  # 40 ms stereo Int16 chunks

    def __init__(self) -> None:
        self._sink = None
        self._io = None
        self._running = False
        self._intensity = 0.0
        self._rng = random.Random()
        self._voices: list[_GeigerVoice] = []
        self._samples_until_next = 0
        self._burst_remaining = 0
        self._pump_timer = QTimer()
        self._pump_timer.setInterval(25)
        self._pump_timer.timeout.connect(self._pump_audio)

    def start(self, intensity: float) -> None:
        self.set_intensity(intensity)
        if self._running:
            return
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        except Exception:
            return

        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return

        fmt = QAudioFormat()
        fmt.setSampleRate(self.SAMPLE_RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        try:
            sink = QAudioSink(device, fmt)
            sink.setBufferSize(self.CHUNK_FRAMES * 4 * 4)
            io = sink.start()
        except Exception:
            return

        self._sink = sink
        self._io = io
        self._running = True
        self._voices.clear()
        self._samples_until_next = int(self.SAMPLE_RATE * 0.012)
        self._burst_remaining = 0
        self._pump_audio()
        self._pump_timer.start()

    def set_intensity(self, intensity: float) -> None:
        self._intensity = max(0.0, min(1.0, intensity))

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._pump_timer.stop()
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:
                pass
        self._sink = None
        self._io = None
        self._voices.clear()

    def _pump_audio(self) -> None:
        if not self._running or self._sink is None or self._io is None:
            return
        bytes_per_chunk = self.CHUNK_FRAMES * 4  # 2 channels * 2 bytes
        try:
            free = self._sink.bytesFree()
        except Exception:
            self.stop()
            return
        while free >= bytes_per_chunk:
            pcm_bytes = self._render_chunk(self.CHUNK_FRAMES)
            written = self._io.write(pcm_bytes)
            if written <= 0:
                break
            free -= written

    def _render_chunk(self, num_frames: int) -> bytes:
        sr = self.SAMPLE_RATE
        intensity = self._intensity
        base_rate = 6.0 + 28.0 * (intensity ** 1.25)
        master_gain = 0.78 + 0.20 * intensity
        min_dead = int(sr * 0.012)

        out_l = np.zeros(num_frames, dtype=np.float64)
        out_r = np.zeros(num_frames, dtype=np.float64)

        # Render existing active voices into this chunk first
        next_voices: list[_GeigerVoice] = []
        for voice in self._voices:
            self._mix_voice(voice, 0, num_frames, out_l, out_r)
            if voice.sample < voice.length:
                next_voices.append(voice)
        self._voices = next_voices

        # Schedule new clicks arriving inside this chunk
        pos = self._samples_until_next
        while pos < num_frames:
            voice = _GeigerVoice(sr, master_gain, self._rng)
            self._mix_voice(voice, pos, num_frames - pos, out_l, out_r)
            if voice.sample < voice.length and len(self._voices) < 6:
                self._voices.append(voice)

            if self._burst_remaining > 0:
                self._burst_remaining -= 1
                dt = 0.014 + 0.022 * self._rng.random()
            elif self._rng.random() < (0.35 + 0.30 * intensity):
                self._burst_remaining = 1 + int(self._rng.random() * (2.0 + 3.0 * intensity))
                dt = 0.014 + 0.022 * self._rng.random()
            else:
                u = max(1e-7, self._rng.random())
                dt = -math.log(u) / base_rate
            pos += max(min_dead, int(dt * sr))

        self._samples_until_next = pos - num_frames

        out_l = np.tanh(out_l * 0.95)
        out_r = np.tanh(out_r * 0.95)
        interleaved = np.empty(num_frames * 2, dtype=np.int16)
        interleaved[0::2] = np.clip(out_l * 32767.0, -32767.0, 32767.0).astype(np.int16)
        interleaved[1::2] = np.clip(out_r * 32767.0, -32767.0, 32767.0).astype(np.int16)
        return interleaved.tobytes()

    def _mix_voice(
        self,
        v: _GeigerVoice,
        dst_start: int,
        avail: int,
        out_l: np.ndarray,
        out_r: np.ndarray,
    ) -> None:
        rem = v.length - v.sample
        count = min(rem, avail)
        if count <= 0:
            return

        sr = float(self.SAMPLE_RATE)
        idx = np.arange(v.sample, v.sample + count, dtype=np.float64)
        t = idx / sr
        head_t = v.head_len / sr
        total_t = v.length / sr
        tail_span = max(0.001, total_t - head_t)

        in_head = t < head_t
        rise = np.minimum(1.0, t / 0.00022)
        fall = np.where(t > head_t * 0.65, np.maximum(0.0, 1.0 - (t - head_t * 0.65) / (head_t * 0.35)), 1.0)
        head_env = np.where(in_head, rise * (0.25 + 0.75 * fall), 0.0)

        tail_prog = np.clip((t - head_t) / tail_span, 0.0, 1.0)
        taper = np.where(
            tail_prog > 0.72,
            np.maximum(0.0, 1.0 - (tail_prog - 0.72) / 0.28),
            1.0 - 0.18 * tail_prog,
        )
        tail_env = np.where(in_head, 0.24 * rise, 0.22 * taper)

        two_pi_t = (2.0 * math.pi) * t
        low_l = 0.55 * np.sin(v.f_low1 * two_pi_t) + 0.45 * np.sin(v.f_low2 * two_pi_t)
        low_r = 0.55 * np.sin(v.f_low1 * two_pi_t + v.phase_r * 0.35) + 0.45 * np.sin(
            v.f_low2 * two_pi_t - v.phase_r * 0.25
        )
        hi_l = (
            0.22 * np.sin(v.f_hi1 * two_pi_t)
            + 0.28 * np.sin(v.f_hi2 * two_pi_t)
            + 0.26 * np.sin(v.f_hi3 * two_pi_t)
            + 0.24 * np.sin(v.f_hi4 * two_pi_t)
        )
        hi_r = (
            0.22 * np.sin(v.f_hi1 * two_pi_t + v.phase_r)
            + 0.28 * np.sin(v.f_hi2 * two_pi_t - v.phase_r * 0.8)
            + 0.26 * np.sin(v.f_hi3 * two_pi_t + v.phase_r * 0.6)
            + 0.24 * np.sin(v.f_hi4 * two_pi_t - v.phase_r * 0.5)
        )

        crack_l = np.tanh((1.85 * hi_l + 0.90 * low_l * v.polarity) * 2.2) * head_env
        crack_r = np.tanh((1.85 * hi_r + 0.90 * low_r * v.polarity) * 2.2) * head_env
        body_l = (0.72 * low_l + 0.38 * hi_l) * tail_env
        body_r = (0.72 * low_r + 0.38 * hi_r) * tail_env

        end = dst_start + count
        out_l[dst_start:end] += (crack_l + body_l) * (v.amp * v.gain_l)
        out_r[dst_start:end] += (crack_r + body_r) * (v.amp * v.gain_r)
        v.sample += count


class AlertManager:
    """Fans a detected hair-pulling event out to sound, screen overlay,
    and Windows system tray notification (rate-limited).
    """

    MIN_NOTIFICATION_GAP = 2.0
    FULL_INTENSITY_DURATION = 6.0
    _shared: AlertManager | None = None

    def __init__(self) -> None:
        self._mode = AlertMode.GENTLE
        self._last_notification_at = 0.0
        self._notifier: Callable[[str, str], None] | None = None
        self._pull_started_at: float | None = None
        self._geiger_engine = _GeigerAudioEngine()
        self._escalation_timer = QTimer()
        self._escalation_timer.setInterval(100)
        self._escalation_timer.timeout.connect(self._on_escalation_tick)

    @classmethod
    def shared(cls) -> AlertManager:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def set_notifier(self, notifier: Callable[[str, str], None]) -> None:
        self._notifier = notifier

    def set_mode(self, mode: AlertMode) -> None:
        self._mode = mode
        if mode != AlertMode.GEIGER:
            self.stop_pull_effects()

    def fire_pull_alert(self) -> None:
        if self._mode == AlertMode.GEIGER:
            if self._pull_started_at is None:
                self._pull_started_at = time.monotonic()
                initial = self._compute_intensity(0.0)
                self._geiger_engine.start(initial)
                RadiationSnowOverlay.shared().update_radiation(initial)
                self._escalation_timer.start()
            self._notify(tr("alert.pull.title"), tr("alert.pull.body"))
            return

        self._play_gentle_sound()
        ScreenFlashOverlay.shared().flash(intensity=FlashIntensity.STRONG)
        self._notify(tr("alert.pull.title"), tr("alert.pull.body"))

    def stop_pull_effects(self) -> None:
        self._pull_started_at = None
        self._escalation_timer.stop()
        self._geiger_engine.stop()
        RadiationSnowOverlay.shared().stop_radiation()

    def _on_escalation_tick(self) -> None:
        if self._pull_started_at is None:
            return
        elapsed = time.monotonic() - self._pull_started_at
        intensity = self._compute_intensity(elapsed)
        self._geiger_engine.set_intensity(intensity)
        RadiationSnowOverlay.shared().update_radiation(intensity)

    def _compute_intensity(self, elapsed: float) -> float:
        progress = max(0.0, min(1.0, elapsed / self.FULL_INTENSITY_DURATION))
        return 0.12 + 0.88 * progress

    def _play_gentle_sound(self) -> None:
        if sys.platform == "win32":
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                return
            except Exception:
                pass
        QApplication.beep()

    def _notify(self, title: str, body: str) -> None:
        now = time.monotonic()
        if (now - self._last_notification_at) < self.MIN_NOTIFICATION_GAP:
            return
        self._last_notification_at = now
        if self._notifier is not None:
            self._notifier(title, body)
