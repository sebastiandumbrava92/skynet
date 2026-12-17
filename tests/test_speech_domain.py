"""Speech domain: WAV framing, cleanup, prompts, and request resolution."""

from __future__ import annotations

import io
import wave

import pytest

from skynet.domain.speech import (
    SpeechRequest,
    clean_transcript,
    meaningful_transcript,
    pcm_to_wav,
    resolve_speech_request,
    speech_prompt,
    strip_code_fences,
    wav_duration,
    wav_tail_is_ignorable,
)
from skynet.settings import normalize_config
from skynet.settings.schema import DOMAINS, SETTING_SPECS


def test_speech_settings_default_off_and_normalized():
    settings = normalize_config({})["settings"]
    assert settings["speech_enabled"] is False
    assert settings["speech_provider"] == "google"
    assert settings["speech_model"] == "gemini-transcribe-live-1"
    assert "speech_mode" not in settings
    assert "speech_language" not in settings
    assert settings["speech_dynamic_correct"] is True
    assert settings["speech_final_pass"] is False
    assert settings["speech_local_streaming"] is True
    assert settings["speech_local_model"] == "base"
    assert settings["speech_input_device"] == ""
    assert "speech" in DOMAINS
    assert "speech_api_key" not in SETTING_SPECS
    assert "speech_correction_model" not in SETTING_SPECS
    assert "speech_mode" not in SETTING_SPECS
    assert "speech_language" not in SETTING_SPECS
    retired = normalize_config({"settings": {
        "speech_correction_model": "lfm3:latest",
        "speech_mode": "translate",
        "speech_language": "en",
    }})["settings"]
    assert "speech_correction_model" not in retired
    assert "speech_mode" not in retired
    assert "speech_language" not in retired


def test_speech_settings_reject_bad_choices():
    settings = normalize_config({"settings": {
        "speech_provider": "remote-secret-service",
        "speech_local_model": "gigantic",
        "speech_model": "   ",
    }})["settings"]
    assert settings["speech_provider"] == "google"
    assert settings["speech_local_model"] == "base"
    assert settings["speech_model"] == "gemini-transcribe-live-1"


def test_speech_diagnostics_stay_debug_and_never_log_private_fields(caplog):
    import logging
    import time

    from skynet.domain.speech import log_speech_event

    with caplog.at_level(logging.INFO, logger="skynet.speech"):
        log_speech_event(
            "dispatch", provider="google", audio_seconds=1.0,
            transcript="secret words", api_key="secret-key")
    assert caplog.records == []

    with caplog.at_level(logging.DEBUG, logger="skynet.speech"):
        log_speech_event(
            "dispatch",
            started_at=time.monotonic() - 0.01,
            provider="google",
            kind="live",
            audio_seconds=1.24,
            wav_bytes=123,
            transcript="secret words",
            api_key="secret-key",
            url="https://secret.example/path",
        )
    message = caplog.records[-1].getMessage()
    assert "event=dispatch" in message
    assert "provider=google" in message
    assert "kind=live" in message
    assert "audio_seconds=1.2" in message
    assert "wav_bytes=123.0" in message
    assert "secret" not in message
    assert "https://" not in message


def test_pcm_to_wav_round_trip():
    pcm = b"\x00\x01" * 1600
    data = pcm_to_wav(pcm)
    with wave.open(io.BytesIO(data), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 16_000
        assert reader.getnframes() == 1600
    assert wav_duration(data) == pytest.approx(0.1)


def test_wav_tail_is_ignorable_only_for_silent_short_tails():
    base_pcm = b"\x00\x01" * 1600
    base = pcm_to_wav(base_pcm)
    silent_tail = pcm_to_wav(base_pcm + b"\x00\x00" * 1600)
    loud_tail = pcm_to_wav(base_pcm + b"\x00\x40" * 1600)
    long_tail = pcm_to_wav(base_pcm + b"\x00\x00" * 4000)
    assert wav_tail_is_ignorable(base, len(base)) is True
    assert wav_tail_is_ignorable(silent_tail, len(base)) is True
    assert wav_tail_is_ignorable(loud_tail, len(base)) is False
    assert wav_tail_is_ignorable(long_tail, len(base)) is False
    assert wav_tail_is_ignorable(b"not-a-wav", len(base)) is False


def test_clean_transcript_removes_fillers_and_noise():
    assert clean_transcript(
        "  um, hello   uh world  ", language="en") == "Hello world"
    assert clean_transcript("```text\nhello there\n```") == "hello there"
    assert strip_code_fences("```\nvalue\n```") == "value"
    assert clean_transcript("wait ,  what ?") == "wait, what?"
    assert clean_transcript("album umbrella") == "album umbrella"
    assert clean_transcript(
        "  um, hello   uh world  ", remove_fillers=False, language="en"
    ) == "um, hello uh world"
    assert clean_transcript(
        "hello hm mm mh uhm world", language="pt") == "hello world"
    assert clean_transcript(
        'The word is "um".', language="en") == 'The word is "um".'


def test_clean_transcript_gates_english_fillers_and_restores_casing():
    assert clean_transcript("Um, hello there", language="en") == (
        "Hello there")
    assert clean_transcript("Um. Hello", language="en") == "Hello"
    assert clean_transcript("I think um. next", language="en") == (
        "I think. Next")
    assert clean_transcript("um, one", language="pt") == "um, one"
    assert clean_transcript("I think um so", language="pt") == "I think um so"
    assert clean_transcript("uh, olá", language="pt") == "Olá"


def test_meaningful_transcript_respects_remove_fillers():
    assert meaningful_transcript("um", remove_fillers=False) is True
    assert meaningful_transcript("um", language="en") is False
    assert meaningful_transcript("uh") is False


def test_clean_transcript_collapses_loops_and_drops_known_hallucinations():
    assert clean_transcript("hello hello hello world") == "hello world"
    assert clean_transcript("very very good") == "very very good"
    assert clean_transcript("Same sentence. Same sentence. Same sentence.") == (
        "Same sentence.")
    assert clean_transcript("Same sentence. Same sentence.") == (
        "Same sentence. Same sentence.")
    assert clean_transcript("Thank you for watching.") == ""
    assert clean_transcript("Продолжение следует.") == ""
    assert clean_transcript("Subtitles by DimaTorzok") == ""
    assert clean_transcript("Thank you for watching the demo.") == (
        "Thank you for watching the demo.")


def test_timestamp_and_non_speech_hallucinations_are_rejected():
    assert meaningful_transcript("0:00") is False
    assert meaningful_transcript("[00:01:02]") is False
    assert meaningful_transcript("[BLANK_AUDIO]") is False
    assert meaningful_transcript("(silence)") is False
    assert meaningful_transcript(" ... ") is False
    assert meaningful_transcript("hello there") is True
    assert meaningful_transcript("0:00 is midnight") is True


def test_prompts_include_only_requested_instructions():
    transcript = speech_prompt(False)
    assert "Keep the spoken language" in transcript
    assert "Remove filler words" not in transcript

    corrected = speech_prompt(True)
    assert "Remove filler words" in corrected
    assert "self-corrections" in corrected
    assert "Translate" not in corrected


def _google_profile():
    return {
        "id": "g",
        "name": "Gemini",
        "provider": "Google Gemini",
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key": "secret-key",
    }


def test_speech_request_is_disabled_by_default():
    request, reason = resolve_speech_request(
        {"speech_enabled": False}, [_google_profile()])
    assert request is None
    assert "disabled" in reason.casefold()


def test_speech_request_uses_connection_credentials_and_hides_key():
    settings = {
        "speech_enabled": True,
        "speech_provider": "google",
        "speech_connection_id": "g",
        "speech_model": "gemini-2.5-flash",
        "speech_dynamic_correct": True,
    }
    request, reason = resolve_speech_request(settings, [_google_profile()])
    assert reason == ""
    assert request.provider == "google"
    assert request.api_key == "secret-key"
    assert "secret-key" not in repr(request)


def test_speech_request_requires_explicit_override_for_remote_plain_http():
    settings = {
        "speech_enabled": True,
        "speech_provider": "google",
        "speech_connection_id": "g",
        "speech_model": "gemini-2.5-flash",
    }
    insecure = {**_google_profile(), "url": "http://api.example.com/v1beta"}
    request, reason = resolve_speech_request(settings, [insecure])
    assert request is None
    assert "plain HTTP" in reason
    allowed = {**insecure, "allow_insecure_http": True}
    request, reason = resolve_speech_request(settings, [allowed])
    assert reason == ""
    assert request is not None
    local = {**insecure, "url": "http://127.0.0.1:8080/v1beta"}
    request, reason = resolve_speech_request(settings, [local])
    assert reason == ""
    assert request is not None


def test_speech_request_rejects_missing_or_mismatched_connection():
    base = {"speech_enabled": True, "speech_provider": "google"}
    request, reason = resolve_speech_request(base, [])
    assert request is None
    assert "connection" in reason.casefold()

    request, reason = resolve_speech_request({
        "speech_enabled": True,
        "speech_provider": "openai",
        "speech_connection_id": "g",
        "speech_model": "gpt-4o-transcribe",
    }, [_google_profile()])
    assert request is None
    assert "OpenAI-compatible" in reason


def test_google_live_request_property_requires_live_model():
    live = SpeechRequest(
        provider="google", model="gemini-transcribe-live-1",
        api_key="secret")
    assert live.google_live is True
    assert SpeechRequest(
        provider="google", model="gemini-2.5-flash",
        api_key="secret").google_live is False
    assert SpeechRequest(
        provider="openai", model="gemini-transcribe-live-1",
        api_key="secret").google_live is False


def test_openai_live_request_and_streaming_properties():
    live = SpeechRequest(
        provider="openai", model="gpt-live-transcribe",
        api_key="secret")
    assert live.openai_live is True
    assert live.streams_audio is True
    assert SpeechRequest(
        provider="openai", model="gpt-4o-transcribe",
        api_key="secret").openai_live is False
    assert SpeechRequest(
        provider="google", model="gpt-live-transcribe",
        api_key="secret").openai_live is False


def test_streaming_standard_fallback_requests_use_standard_models():
    google = SpeechRequest(
        provider="google", model="gemini-transcribe-live-1",
        api_key="secret", final_pass=True, local_streaming=True)
    fallback = google.standard_model_request()
    assert fallback.model == "gemini-2.5-flash"
    assert fallback.final_pass is False
    assert fallback.google_live is False
    openai = SpeechRequest(
        provider="openai", model="gpt-live-transcribe",
        api_key="secret", final_pass=True)
    assert openai.standard_model_request().model == "gpt-4o-transcribe"
    local = SpeechRequest(
        provider="local", model="base", local_model="base",
        local_streaming=True, final_pass=True)
    restored = local.standard_model_request()
    assert restored.local_streaming is False
    assert restored.final_pass is False


def test_local_request_does_not_require_cloud_credentials():
    request, reason = resolve_speech_request({
        "speech_enabled": True,
        "speech_provider": "local",
        "speech_local_model": "small",
        "speech_dynamic_correct": True,
    }, [])
    assert reason == ""
    assert request == SpeechRequest(
        provider="local",
        model="small",
        local_model="small",
        dynamic_correct=True,
    )


def test_speech_request_rejects_connection_from_another_provider():
    request, reason = resolve_speech_request({
        "speech_enabled": True,
        "speech_provider": "google",
        "speech_connection_id": "wrong",
    }, [{
        "id": "wrong",
        "provider": "OpenAI-compatible",
        "url": "https://api.openai.com/v1",
        "api_key": "secret",
    }])
    assert request is None
    assert "Google Gemini" in reason


def test_bounded_dictation_context_keeps_trailing_sentence_and_limit():
    from skynet.domain.speech import bounded_dictation_context

    assert bounded_dictation_context("") == ""
    assert bounded_dictation_context("first sentence. second sentence.") == (
        "second sentence.")
    long_text = "alpha beta gamma delta epsilon zeta eta theta"
    limited = bounded_dictation_context(long_text, max_chars=18)
    assert len(limited) <= 18
    assert long_text.endswith(limited)
    assert limited.startswith(("theta", "eta", "zeta", "eta", "theta", "gamma"))


def test_speech_prompt_includes_bounded_dictation_context_only_when_given():
    from skynet.domain.speech import bounded_dictation_context

    plain = speech_prompt(True)
    assert "Previous dictated text" not in plain
    context = "old sentence. keep me"
    prompted = speech_prompt(True, context=context)
    assert "Previous dictated text for context only" in prompted
    assert bounded_dictation_context(context) in prompted
    assert "chat history" not in prompted.lower()


def test_wav_is_silent_detects_silence_and_rejects_malformed_payloads():
    from skynet.domain.speech import wav_is_silent

    silent = pcm_to_wav(b"\x00\x00" * 1600)
    loud = pcm_to_wav(b"\x00\x40" * 1600)
    assert wav_is_silent(silent) is True
    assert wav_is_silent(loud) is False
    assert wav_is_silent(b"not-a-wav") is False
    assert wav_is_silent(b"") is True
