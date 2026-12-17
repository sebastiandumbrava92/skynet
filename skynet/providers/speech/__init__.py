"""Speech-to-text provider transport and optional local Whisper.

The public facade re-exports the speech workers, model helpers, and
transcription entry points. Implementation lives in focused sibling modules.
Audio stays in memory and is never written to disk. Provider credentials
arrive in a plain ``SpeechRequest`` so this package does not depend on the
settings subsystem.
"""

from __future__ import annotations

from skynet.providers.speech.batch import transcribe as transcribe
from skynet.providers.speech.errors import (
    SpeechError as SpeechError,
)
from skynet.providers.speech.errors import (
    WhisperPrepareCancelled as WhisperPrepareCancelled,
)
from skynet.providers.speech.live_base import (
    GoogleLiveSignals as GoogleLiveSignals,
)
from skynet.providers.speech.live_base import (
    OpenAILiveSignals as OpenAILiveSignals,
)
from skynet.providers.speech.live_base import (
    StreamingSpeechSignals as StreamingSpeechSignals,
)
from skynet.providers.speech.live_base import (
    streaming_speech_available as streaming_speech_available,
)
from skynet.providers.speech.live_google import (
    GoogleLiveSpeechWorker as GoogleLiveSpeechWorker,
)
from skynet.providers.speech.live_google import (
    google_live_available as google_live_available,
)
from skynet.providers.speech.live_local import (
    LocalStreamingSpeechWorker as LocalStreamingSpeechWorker,
)
from skynet.providers.speech.live_openai import (
    OpenAILiveSpeechWorker as OpenAILiveSpeechWorker,
)
from skynet.providers.speech.live_openai import (
    openai_live_available as openai_live_available,
)
from skynet.providers.speech.local_models import (
    WHISPER_MODEL_REPOS as WHISPER_MODEL_REPOS,
)
from skynet.providers.speech.local_models import (
    WHISPER_MODEL_REVISIONS as WHISPER_MODEL_REVISIONS,
)
from skynet.providers.speech.local_models import (
    WHISPER_MODEL_SIZES as WHISPER_MODEL_SIZES,
)
from skynet.providers.speech.local_models import (
    delete_local_model as delete_local_model,
)
from skynet.providers.speech.local_models import (
    hold_local_model as hold_local_model,
)
from skynet.providers.speech.local_models import (
    local_model_loaded as local_model_loaded,
)
from skynet.providers.speech.local_models import (
    local_whisper_available as local_whisper_available,
)
from skynet.providers.speech.local_models import (
    prepare_local_model as prepare_local_model,
)
from skynet.providers.speech.local_models import (
    release_local_model as release_local_model,
)
from skynet.providers.speech.local_models import (
    whisper_model_cache_size as whisper_model_cache_size,
)
from skynet.providers.speech.local_models import (
    whisper_model_cached as whisper_model_cached,
)
from skynet.providers.speech.workers import (
    SpeechSignals as SpeechSignals,
)
from skynet.providers.speech.workers import (
    SpeechWorker as SpeechWorker,
)
from skynet.providers.speech.workers import (
    WhisperDeleteSignals as WhisperDeleteSignals,
)
from skynet.providers.speech.workers import (
    WhisperDeleteWorker as WhisperDeleteWorker,
)
from skynet.providers.speech.workers import (
    WhisperPrepareSignals as WhisperPrepareSignals,
)
from skynet.providers.speech.workers import (
    WhisperPrepareWorker as WhisperPrepareWorker,
)
