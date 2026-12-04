"""WhatsApp messaging transports (Meta Cloud API, Twilio, local simulator).

Import from a concrete submodule when you need a provider class
(``app.services.messaging.registry`` is the normal entry point); this package
also re-exports the shared event models for convenience.
"""

from app.services.messaging.base import (
    InboundAudioEvent,
    InboundCallEvent,
    InboundStatusEvent,
    InboundTextEvent,
    MessagingProvider,
    OutboundResult,
    WebhookParseResult,
    optional_import,
    parse_timestamp,
)
from app.services.messaging.registry import (
    SIMULATOR_MESSAGE,
    get_voice_provider,
    get_whatsapp_provider,
    test_provider,
)
from app.services.messaging.simulator import SimulatorProvider
from app.services.messaging.twilio import TwilioProvider
from app.services.messaging.whatsapp_cloud import WhatsappCloudProvider

__all__ = [
    "InboundAudioEvent",
    "InboundCallEvent",
    "InboundStatusEvent",
    "InboundTextEvent",
    "MessagingProvider",
    "OutboundResult",
    "SIMULATOR_MESSAGE",
    "SimulatorProvider",
    "TwilioProvider",
    "WebhookParseResult",
    "WhatsappCloudProvider",
    "get_voice_provider",
    "get_whatsapp_provider",
    "optional_import",
    "parse_timestamp",
    "test_provider",
]
