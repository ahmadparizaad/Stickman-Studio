"""Tests for AudioMixer, MusicSynth, and TTSManager stability and synchronization fixes."""
from __future__ import annotations

import math
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from audio.mixer import AudioMixer
from audio.music_synth import MusicSynth
from tts.tts_manager import KOKORO_VOICE_CATALOG, TTSManager


def _write_test_wav(path: Path, freq: float = 440.0, duration: float = 0.6, sr: int = 24000, channels: int = 1) -> None:
    n_samples = int(sr * duration)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(16000 * math.sin(2.0 * math.pi * freq * (i / float(sr))))
            for _ in range(channels):
                frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def _find_ffmpeg() -> str:
    local = Path(__file__).resolve().parent.parent / "ffmpeg" / "ffmpeg.exe"
    if local.exists():
        return str(local)
    return shutil.which("ffmpeg") or "ffmpeg"


class TestAudioAndTTS(unittest.TestCase):
    def test_music_synth_supports_style_aliases_and_short_reverb(self) -> None:
        synth = MusicSynth()
        # Trigger _simple_reverb with ultra-short buffer (< delay_samps) directly
        short = synth._zeros(10)
        res = synth._simple_reverb(short, delay_ms=85.0)
        self.assertEqual(len(res), 10)

        with tempfile.TemporaryDirectory() as tmp:
            for alias in ("dramatic", "cozy", "cinematic_story", "epic_hype"):
                out = Path(tmp) / f"{alias}.wav"
                ok = synth.generate_music(alias, 0.8, str(out))
                self.assertTrue(ok, f"Alias '{alias}' failed")
                self.assertGreater(out.stat().st_size, 1000)

            self.assertFalse(synth.generate_music("calm", 0.0, str(Path(tmp) / "zero.wav")))

    def test_audio_mixer_sfx_path_apostrophe_concat_and_inplace_pad(self) -> None:
        ffmpeg_bin = _find_ffmpeg()
        mixer = AudioMixer(ffmpeg_path=ffmpeg_bin)
        with tempfile.TemporaryDirectory() as tmp:
            voice = Path(tmp) / "it's a voice.wav"
            voice2 = Path(tmp) / "part'two.wav"
            sfx = Path(tmp) / "sfx.wav"
            joined = Path(tmp) / "joined.wav"
            out = Path(tmp) / "mixed.wav"
            _write_test_wav(voice, duration=0.5)
            _write_test_wav(voice2, freq=520.0, duration=0.4)
            _write_test_wav(sfx, freq=880.0, duration=0.3)

            if shutil.which(ffmpeg_bin) or Path(ffmpeg_bin).exists():
                self.assertTrue(mixer.concatenate_audio([str(voice), str(voice2)], str(joined)))
                self.assertGreater(mixer.get_duration(str(joined)), 0.7)

                # In-place pad_audio_to_duration must not truncate source file
                self.assertTrue(mixer.pad_audio_to_duration(str(voice), str(voice), 1.0))
                self.assertGreaterEqual(mixer.get_duration(str(voice)), 0.9)

                # mix_audio accepts sfx_path keyword argument (CIS pipeline caller fix)
                self.assertTrue(mixer.mix_audio(voice_path=str(voice), music_path=None, sfx_path=str(sfx), output_path=str(out)))
                self.assertTrue(out.exists())
                self.assertGreater(out.stat().st_size, 1000)

            self.assertFalse(mixer.mix_audio(voice_path=str(Path(tmp) / "missing.wav"), output_path=str(out)))

    def test_tts_blends_pcm_resample_and_speech_envelope(self) -> None:
        blends = [v for v in KOKORO_VOICE_CATALOG if str(v["id"]).startswith("blend:")]
        self.assertGreaterEqual(len(blends), 4)
        for b in blends:
            self.assertTrue(b.get("blend"), f"{b['id']} missing blend constituents")

        with tempfile.TemporaryDirectory() as tmp:
            w22_stereo = Path(tmp) / "sapi_stereo.wav"
            _write_test_wav(w22_stereo, sr=22050, channels=2, duration=0.5)

            pcm = TTSManager._read_normalized_pcm16(str(w22_stereo), target_sr=24000)
            # 0.5s @ 24kHz mono int16 ~= 24,000 bytes
            self.assertGreater(len(pcm), 20000)
            self.assertLess(len(pcm), 28000)

            env = TTSManager.compute_speech_envelope(str(w22_stereo), fps=24)
            self.assertGreaterEqual(len(env), 10)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in env))

            mgr = TTSManager(models_dir=tmp)
            turns = mgr.parse_dialogue_script("Sarah: Hello Liam.\nLiam: Ready to roll!", name1="Sarah", name2="Liam")
            self.assertGreaterEqual(len(turns), 2)
            self.assertFalse(turns[0]["text"].lower().startswith("sarah"))

    def test_sapi_Uses_encoded_command_without_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = TTSManager(models_dir=tmp)
            out_wav = str(Path(tmp) / "sapi.wav")
            captured: dict = {}

            def fake_run(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["env"] = kwargs.get("env", {})
                Path(out_wav).write_bytes(b"RIFF" + b"\x00" * 64)
                m = mock.MagicMock()
                m.returncode = 0
                return m

            with mock.patch("subprocess.run", side_effect=fake_run):
                ok = mgr._synthesize_sapi('$(calc.exe) "hello"', out_wav, speed=1.0, pitch=2.0, sapi_voice_name="David")
            self.assertTrue(ok)
            self.assertIn("-EncodedCommand", captured["cmd"])
            self.assertNotIn("$(calc.exe)", " ".join(captured["cmd"]))
            self.assertEqual(captured["env"].get("SS_MODE"), "ssml")
            self.assertIn("David", captured["env"].get("SS_VOICE", ""))


if __name__ == "__main__":
    unittest.main()
