"""Track one command restart until its replies have reached the broker.

The app allocates this state only for an accepted restart. The adapter reports
successful sends on the original connection before the app starts the grace time.
"""

DRAIN_TIMEOUT_S = 15.0
DELIVERY_GRACE_S = 2.0


class PendingRestart:
    """Track the ordered replies and deadline of an accepted config restart."""

    def __init__(self, request, transport, now):
        self.message_id = request.message_id
        self.mode = request.reboot_mode
        self.generation = transport.connection_generation
        self.ack_topic = request.topic[:-3] + "ack"
        self.reply_count = request.published_count
        self.sent = 0
        self.deadline = now + DRAIN_TIMEOUT_S
        self.reboot_at = None

    def matches(self, message):
        """Identify the next original reply while leaving other work in order."""
        payload = message.payload
        if (
            self.sent >= self.reply_count
            or not isinstance(payload, dict)
            or payload.get("message_id") != self.message_id
            or payload.get("duplicate")
        ):
            return False
        if self.sent == 0:
            return message.topic == self.ack_topic and payload.get("accepted")
        # A config write can change the base topic between the ACK and result.
        if self.sent == 1:
            return (
                message.topic.endswith("/config/result")
                and payload.get("restart")
                and payload.get("applied")
            )
        return (
            message.topic.endswith("/meta/patch")
            and payload.get("source") == "config_set"
        )

    def action(self, transport, now):
        """Return wait, restart, or a cancellation reason."""
        if (
            not transport.connected
            or transport.connection_generation != self.generation
        ):
            return "disconnected"
        if not transport.published_messages and self.sent == self.reply_count:
            if self.reboot_at is None:
                if now >= self.deadline:
                    return "drain_timeout"
                self.reboot_at = now + DELIVERY_GRACE_S
            return "restart" if now >= self.reboot_at else "wait"
        self.reboot_at = None
        if now >= self.deadline:
            return "drain_timeout"
        return "wait" if transport.published_messages else "reply_missing"
