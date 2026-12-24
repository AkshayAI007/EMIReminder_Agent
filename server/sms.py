"""Simulated SMS. Replace send_demo_sms with a real provider call to go live."""


def send_demo_sms(phone: str, text: str) -> bool:
    """Return True only if the message was accepted. The demo page displays the text."""
    return bool(phone and text)
