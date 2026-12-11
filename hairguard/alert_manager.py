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
    __slots__ = ("click_idx", "sample", "length", "gain_l", "gain_r", "swap")

    def __init__(
        self,
        click_idx: int,
        length: int,
        gain_l: float,
        gain_r: float,
        swap: bool,
    ) -> None:
        self.click_idx = click_idx
        self.sample = 0
        self.length = length
        self.gain_l = gain_l
        self.gain_r = gain_r
        self.swap = swap


class _ClickBank:
    """Pre-synthesized pool of varied stereo Geiger click waveforms."""

    def __init__(self, sample_rate: int, count: int = 16) -> None:
        self.sample_rate = sample_rate
        self.count = count
        self.left: list[np.ndarray] = []
        self.right: list[np.ndarray] = []

        rng = random.Random(0x474D545542453031)
        sr = float(sample_rate)
        two_pi = 2.0 * math.pi

        for _ in range(count):
            head_sec = 0.0040 + 0.0018 * rng.random()
            total_sec = 0.026 + 0.005 * rng.random()
            length = max(1, int(sr * total_sec))
            head_t = head_sec
            total_t = length / sr
            tail_span = max(0.001, total_t - head_t)
            polarity = 1.0 if rng.random() < 0.5 else -1.0

            jitter = 0.96 + 0.08 * rng.random()
            f_low1 = (365.0 + 35.0 * rng.random()) * jitter
            f_low2 = (420.0 + 45.0 * rng.random()) * jitter
            f_hi1 = (2380.0 + 120.0 * rng.random()) * jitter
            f_hi2 = (2780.0 + 140.0 * rng.random()) * jitter
            f_hi3 = (3060.0 + 110.0 * rng.random()) * jitter
            f_hi4 = (3240.0 + 160.0 * rng.random()) * jitter
            phase_r = (rng.random() * 2.0 - 1.0) * 0.45

            t = np.arange(length, dtype=np.float64) / sr
            in_head = t < head_t
            rise = np.minimum(1.0, t / 0.00022)
            fall = np.where(
                t > head_t * 0.65,
                np.maximum(0.0, 1.0 - (t - head_t * 0.65) / (head_t * 0.35)),
                1.0,
            )
            head_env = np.where(in_head, rise * (0.25 + 0.75 * fall), 0.0)

            tail_prog = np.clip((t - head_t) / tail_span, 0.0, 1.0)
            taper = np.where(
                tail_prog > 0.72,
                np.maximum(0.0, 1.0 - (tail_prog - 0.72) / 0.28),
                1.0 - 0.18 * tail_prog,
            )
            tail_env = np.where(in_head, 0.24 * rise, 0.22 * taper)

            wt = two_pi * t
            low_l = 0.55 * np.sin(f_low1 * wt) + 0.45 * np.sin(f_low2 * wt)
            low_r = 0.55 * np.sin(f_low1 * wt + phase_r * 0.35) + 0.45 * np.sin(
                f_low2 * wt - phase_r * 0.25
            )
            hi_l = (
                0.22 * np.sin(f_hi1 * wt)
                + 0.28 * np.sin(f_hi2 * wt)
                + 0.26 * np.sin(f_hi3 * wt)
                + 0.24 * np.sin(f_hi4 * wt)
            )
            hi_r = (
                0.22 * np.sin(f_hi1 * wt + phase_r)
                + 0.28 * np.sin(f_hi2 * wt - phase_r * 0.8)
                + 0.26 * np.sin(f_hi3 * wt + phase_r * 0.6)
                + 0.24 * np.sin(f_hi4 * wt - phase_r * 0.5)
            )

            crack_l = np.tanh((1.85 * hi_l + 0.90 * low_l * polarity) * 2.2) * head_env
            crack_r = np.tanh((1.85 * hi_r + 0.90 * low_r * polarity) * 2.2) * head_env
            body_l = (0.72 * low_l + 0.38 * hi_l) * tail_env
            body_r = (0.72 * low_r + 0.38 * hi_r) * tail_env

            self.left.append((crack_l + body_l).astype(np.float32))
            self.right.append((crack_r + body_r).astype(np.float32))


class _GeigerAudioEngine:
    """Real-time Geiger-Müller counter synthesizer via PySide6 QAudioSink + NumPy.

    Matches the acoustic model of HairGuardMac/iOS (2.4–3.4 kHz piezo crack +
    360–460 Hz hollow casing resonance, 28 ms two-stage envelope, cluster bursts
    escalating with intensity). Pre-synthesizes 16 varied stereo click buffers
    once per hardware sample rate so playback only does fast NumPy slice adds.
    """

    DEFAULT_SAMPLE_RATE = 48_000

    def __init__(self) -> None:
        self._sink = None
        self._io = None
        self._running = False
        self._intensity = 0.0
        self._sample_rate = self.DEFAULT_SAMPLE_RATE
        self._chunk_frames = int(self.DEFAULT_SAMPLE_RATE * 0.04)
        self._bank: _ClickBank | None = None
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

        preferred_sr = device.preferredFormat().sampleRate()
        sr = preferred_sr if preferred_sr > 0 else self.DEFAULT_SAMPLE_RATE
        fmt = QAudioFormat()
        fmt.setSampleRate(sr)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            sr = 44_100
            fmt.setSampleRate(sr)

        chunk_frames = max(512, int(sr * 0.04))
        try:
            sink = QAudioSink(device, fmt)
            sink.setBufferSize(chunk_frames * 4 * 4)
            io = sink.start()
        except Exception:
            return

        if self._bank is None or self._bank.sample_rate != sr:
            self._bank = _ClickBank(sr)

        self._sample_rate = sr
        self._chunk_frames = chunk_frames
        self._sink = sink
        self._io = io
        self._running = True
        self._voices.clear()
        self._samples_until_next = int(sr * 0.012)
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
        bytes_per_chunk = self._chunk_frames * 4  # 2 channels * 2 bytes
        try:
            free = self._sink.bytesFree()
        except Exception:
            self.stop()
            return
        while free >= bytes_per_chunk:
            pcm_bytes = self._render_chunk(self._chunk_frames)
            written = self._io.write(pcm_bytes)
            if written <= 0:
                break
            free -= written

    def _make_voice(self, bank: _ClickBank, master_gain: float) -> _GeigerVoice:
        rng = self._rng
        idx = rng.randrange(bank.count)
        amp = (0.82 + 0.18 * rng.random()) * master_gain
        pan = (rng.random() * 2.0 - 1.0) * 0.28
        angle = (pan + 1.0) * (math.pi / 4.0)
        sign = 1.0 if rng.random() < 0.5 else -1.0
        return _GeigerVoice(
            click_idx=idx,
            length=len(bank.left[idx]),
            gain_l=float(amp * math.cos(angle) * sign),
            gain_r=float(amp * math.sin(angle) * sign),
            swap=rng.random() < 0.5,
        )

    def _render_chunk(self, num_frames: int) -> bytes:
        bank = self._bank
        if bank is None:
            return bytes(num_frames * 4)

        sr = self._sample_rate
        intensity = self._intensity
        base_rate = 6.0 + 28.0 * (intensity ** 1.25)
        master_gain = 0.78 + 0.20 * intensity
        min_dead = int(sr * 0.012)

        out_l = np.zeros(num_frames, dtype=np.float32)
        out_r = np.zeros(num_frames, dtype=np.float32)

        # Render existing active voices into this chunk first
        next_voices: list[_GeigerVoice] = []
        for voice in self._voices:
            self._mix_voice(bank, voice, 0, num_frames, out_l, out_r)
            if voice.sample < voice.length:
                next_voices.append(voice)
        self._voices = next_voices

        # Schedule new clicks arriving inside this chunk
        pos = self._samples_until_next
        while pos < num_frames:
            voice = self._make_voice(bank, master_gain)
            self._mix_voice(bank, voice, pos, num_frames - pos, out_l, out_r)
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

        # Fast Padé soft-clip matching tanh(x * 0.95)
        xl = np.clip(out_l * np.float32(0.95), np.float32(-3.0), np.float32(3.0))
        xr = np.clip(out_r * np.float32(0.95), np.float32(-3.0), np.float32(3.0))
        xl2 = xl * xl
        xr2 = xr * xr
        out_l = xl * (np.float32(27.0) + xl2) / (np.float32(27.0) + np.float32(9.0) * xl2)
        out_r = xr * (np.float32(27.0) + xr2) / (np.float32(27.0) + np.float32(9.0) * xr2)

        interleaved = np.empty(num_frames * 2, dtype=np.int16)
        interleaved[0::2] = np.clip(out_l * np.float32(32767.0), -32767.0, 32767.0).astype(np.int16)
        interleaved[1::2] = np.clip(out_r * np.float32(32767.0), -32767.0, 32767.0).astype(np.int16)
        return interleaved.tobytes()

    def _mix_voice(
        self,
        bank: _ClickBank,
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

        src_start = v.sample
        src_end = src_start + count
        dst_end = dst_start + count
        src_l = bank.left[v.click_idx][src_start:src_end]
        src_r = bank.right[v.click_idx][src_start:src_end]
        if v.swap:
            out_l[dst_start:dst_end] += src_r * np.float32(v.gain_l)
            out_r[dst_start:dst_end] += src_l * np.float32(v.gain_r)
        else:
            out_l[dst_start:dst_end] += src_l * np.float32(v.gain_l)
            out_r[dst_start:dst_end] += src_r * np.float32(v.gain_r)
        v.sample = src_end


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
