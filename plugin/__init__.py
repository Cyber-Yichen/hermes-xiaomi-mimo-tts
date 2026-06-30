"""Xiaomi MiMo TTS provider for Hermes Agent."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from agent.tts_provider import TTSProvider


PROVIDER_NAME = "xiaomi-mimo"
DEFAULT_MODEL = "mimo-v2.5-tts"
DEFAULT_VOICE = "Chloe"
DEFAULT_BASE_URL = "https://api.xiaomimimo.com/v1"
NATIVE_FORMATS = frozenset({"mp3", "wav", "pcm", "pcm16"})

VOICES = (
    {"id": "冰糖", "display": "冰糖 - 中文女声", "language": "zh-CN", "gender": "female"},
    {"id": "茉莉", "display": "茉莉 - 中文女声", "language": "zh-CN", "gender": "female"},
    {"id": "苏打", "display": "苏打 - 中文男声", "language": "zh-CN", "gender": "male"},
    {"id": "白桦", "display": "白桦 - 中文男声", "language": "zh-CN", "gender": "male"},
    {"id": "Mia", "display": "Mia - English female", "language": "en-US", "gender": "female"},
    {"id": "Chloe", "display": "Chloe - English female", "language": "en-US", "gender": "female"},
    {"id": "Milo", "display": "Milo - English male", "language": "en-US", "gender": "male"},
    {"id": "Dean", "display": "Dean - English male", "language": "en-US", "gender": "male"},
)


def _hermes_home() -> Path:
    configured = os.getenv("HERMES_HOME", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".hermes"


def _load_dotenv() -> None:
    """Load simple KEY=VALUE entries without replacing process variables."""
    path = _hermes_home() / ".env"
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value[:1] == value[-1:] and value[:1] in {"'", '"'}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def _credentials() -> tuple[str, str]:
    _load_dotenv()
    candidates = (
        ("MIMO_TTS_API_KEY", "MIMO_TTS_BASE_URL", DEFAULT_BASE_URL),
        (
            "XIAOMI_TOKEN_PLAN_API_KEY",
            "XIAOMI_TOKEN_PLAN_BASE_URL",
            "https://token-plan-cn.xiaomimimo.com/v1",
        ),
        ("XIAOMI_API_KEY", "XIAOMI_BASE_URL", DEFAULT_BASE_URL),
    )
    for key_name, url_name, default_url in candidates:
        api_key = os.getenv(key_name, "").strip()
        if api_key:
            base_url = os.getenv(url_name, "").strip() or default_url
            return api_key, base_url.rstrip("/")
    raise ValueError(
        "No MiMo TTS credential found. Set MIMO_TTS_API_KEY, "
        "XIAOMI_TOKEN_PLAN_API_KEY, or XIAOMI_API_KEY in HERMES_HOME/.env."
    )


def _timeout_seconds() -> float:
    try:
        value = float(os.getenv("MIMO_TTS_TIMEOUT", "120"))
    except ValueError:
        value = 120.0
    return max(10.0, min(300.0, value))


def _http_error_message(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(8192).decode("utf-8", errors="replace")
        payload = json.loads(raw)
        detail = payload.get("error") or payload
        if isinstance(detail, dict):
            message = detail.get("message") or detail.get("code")
            if message:
                return str(message)
        return raw[:500]
    except Exception:
        return str(exc.reason or exc)


def _request_audio(
    *,
    text: str,
    voice: str,
    model: str,
    audio_format: str,
) -> bytes:
    api_key, base_url = _credentials()
    style = os.getenv("MIMO_TTS_STYLE", "").strip()
    messages: list[dict[str, str]] = []
    if style:
        messages.append({"role": "user", "content": style})
    messages.append({"role": "assistant", "content": text})

    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "audio": {"format": audio_format, "voice": voice},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_timeout_seconds()) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"MiMo TTS API returned HTTP {exc.code}: {_http_error_message(exc)}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"MiMo TTS API connection failed: {exc.reason}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("MiMo TTS API returned invalid JSON.") from exc

    try:
        encoded = payload["choices"][0]["message"]["audio"]["data"]
        audio = base64.b64decode(encoded, validate=True)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError("MiMo TTS response did not contain valid audio data.") from exc
    if not audio:
        raise RuntimeError("MiMo TTS returned an empty audio payload.")
    return audio


def _find_ffmpeg() -> Optional[str]:
    _load_dotenv()
    configured = os.getenv("MIMO_TTS_FFMPEG", "").strip()
    candidates = [
        configured,
        shutil.which("ffmpeg") or "",
        str(_hermes_home() / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


def _windows_hide_flags() -> int:
    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _convert_audio(source: Path, target: Path, output_format: str) -> bool:
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    if output_format in {"ogg", "opus"}:
        codec_args = ["-c:a", "libopus", "-ac", "1", "-ar", "24000", "-b:a", "64k"]
    elif output_format == "flac":
        codec_args = ["-c:a", "flac"]
    else:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vn",
            *codec_args,
            str(target),
        ],
        capture_output=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
        creationflags=_windows_hide_flags(),
        check=False,
    )
    if completed.returncode == 0 and target.is_file() and target.stat().st_size > 0:
        return True
    target.unlink(missing_ok=True)
    return False


class XiaomiMiMoTTSProvider(TTSProvider):
    @property
    def name(self) -> str:
        return PROVIDER_NAME

    @property
    def display_name(self) -> str:
        return "Xiaomi MiMo TTS"

    @property
    def voice_compatible(self) -> bool:
        return True

    def is_available(self) -> bool:
        try:
            _credentials()
            return True
        except ValueError:
            return False

    def list_voices(self) -> list[dict[str, Any]]:
        return [dict(voice) for voice in VOICES]

    def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "id": DEFAULT_MODEL,
                "display": "MiMo V2.5 TTS",
                "languages": ["zh-CN", "en-US"],
                "max_text_length": 4000,
            }
        ]

    def get_setup_schema(self) -> dict[str, Any]:
        return {
            "name": self.display_name,
            "badge": "paid",
            "tag": "MiMo V2.5 speech synthesis with OGG/Opus voice delivery",
            "env_vars": [
                {
                    "key": "MIMO_TTS_API_KEY",
                    "prompt": "Xiaomi MiMo API key",
                    "url": "https://platform.xiaomimimo.com",
                }
            ],
        }

    def default_model(self) -> str:
        return DEFAULT_MODEL

    def default_voice(self) -> str:
        return DEFAULT_VOICE

    def synthesize(
        self,
        text: str,
        output_path: str,
        *,
        voice: Optional[str] = None,
        model: Optional[str] = None,
        speed: Optional[float] = None,
        format: str = "mp3",
        **extra: Any,
    ) -> str:
        del speed, extra
        normalized_text = text.strip()
        if not normalized_text:
            raise ValueError("Text is required.")

        selected_model = (model or os.getenv("MIMO_TTS_MODEL") or DEFAULT_MODEL).strip()
        if selected_model != DEFAULT_MODEL:
            raise ValueError(
                f"Model {selected_model!r} is not supported by this provider release. "
                f"Use {DEFAULT_MODEL!r}."
            )
        selected_voice = (voice or os.getenv("MIMO_TTS_VOICE") or DEFAULT_VOICE).strip()
        requested_format = str(format or "mp3").strip().lower().lstrip(".")
        target = Path(output_path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)

        if requested_format in NATIVE_FORMATS:
            native_format = requested_format
            target = target.with_suffix(f".{requested_format}")
            target.write_bytes(
                _request_audio(
                    text=normalized_text,
                    voice=selected_voice,
                    model=selected_model,
                    audio_format=native_format,
                )
            )
            return str(target)

        native_format = "mp3" if requested_format in {"ogg", "opus"} else "wav"
        source = target.with_suffix(f".mimo-source.{native_format}")
        source.write_bytes(
            _request_audio(
                text=normalized_text,
                voice=selected_voice,
                model=selected_model,
                audio_format=native_format,
            )
        )
        converted = target.with_suffix(".ogg" if requested_format == "opus" else f".{requested_format}")
        if _convert_audio(source, converted, requested_format):
            source.unlink(missing_ok=True)
            return str(converted)

        fallback = target.with_suffix(f".{native_format}")
        if fallback.exists():
            fallback.unlink()
        source.replace(fallback)
        return str(fallback)


def register(ctx: Any) -> None:
    ctx.register_tts_provider(XiaomiMiMoTTSProvider())
