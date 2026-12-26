"""Channel-agnostic messaging event models and adapter protocol."""

from shared.channels.base import MessagingAdapter
from shared.channels.context import RequestContext
from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply

__all__ = ["DeliveryReceipt", "IncomingEvent", "MessagingAdapter", "Reply", "RequestContext"]
