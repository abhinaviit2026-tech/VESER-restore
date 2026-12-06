from app.providers.types import ChatMessage, ChatRequest
from app.router.classifier import classify


def _req(text: str) -> ChatRequest:
    return ChatRequest(messages=[ChatMessage("user", text)])


def test_code_detected():
    assert classify(_req("write a python function to reverse a list")).task == "code"


def test_math_detected():
    assert classify(_req("solve the integral of x^2 dx")).task == "math"


def test_research_detected():
    assert classify(_req("what's the latest news on the mars mission")).task == "research"


def test_casual_greeting_is_chat_not_research():
    # "today" alone must not trip research detection.
    assert classify(_req("hey, how are you today?")).task == "chat"


def test_vision_detected():
    req = ChatRequest(messages=[ChatMessage("user", "what is this?",
                                            images=["data:image/png;base64,xxx"])])
    assert classify(req).task == "vision"


def test_long_context_threshold():
    big = "word " * 9000  # ~ exceeds default 16k token threshold
    assert classify(_req(big), long_context_threshold=1000).task == "long_context"
