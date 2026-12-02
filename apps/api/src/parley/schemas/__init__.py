"""Request models for the Parley HTTP API."""

from .auth import LoginRequest, RegisterRequest
from .conversations import (
    ConversationCreate,
    HintRequest,
    LookupRequest,
    MessageCheckRequest,
    RetryRequest,
    SayRequest,
    SpeechUpload,
)
from .grammar import GrammarCheck, GrammarDrill, GrammarLesson
from .review import ItemCreate, ItemPatch, ReviewCheck, ReviewRate
from .settings import SettingsPatch, ThemeRequest
from .today import ChallengeStart, CustomScenario, SeriesCreate, TodayGenerate
from .tts import TTSRequest, TTSVoicesRequest

__all__ = [
    'ChallengeStart',
    'ConversationCreate',
    'CustomScenario',
    'GrammarCheck',
    'GrammarDrill',
    'GrammarLesson',
    'HintRequest',
    'ItemCreate',
    'ItemPatch',
    'LoginRequest',
    'LookupRequest',
    'MessageCheckRequest',
    'RegisterRequest',
    'RetryRequest',
    'ReviewCheck',
    'ReviewRate',
    'SayRequest',
    'SpeechUpload',
    'SeriesCreate',
    'SettingsPatch',
    'ThemeRequest',
    'TodayGenerate',
    'TTSRequest',
    'TTSVoicesRequest',
]
