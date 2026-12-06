import threading
import logging
from datetime import datetime
from enum import Enum
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Any

logger = logging.getLogger(__name__)

class CallState(Enum):
    IDLE = "IDLE"
    OUTGOING_REQUESTED = "OUTGOING_REQUESTED"
    DIALING = "DIALING"
    RINGING = "RINGING"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    AI_STARTING = "AI_STARTING"
    AI_ACTIVE = "AI_ACTIVE"
    AI_SPEAKING = "AI_SPEAKING"
    CALLER_SPEAKING = "CALLER_SPEAKING"
    INTERRUPTED = "INTERRUPTED"
    HOLD = "HOLD"
    RECONNECTING = "RECONNECTING"
    DISCONNECTING = "DISCONNECTING"
    ENDED = "ENDED"
    FAILED = "FAILED"

class CallDirection(str, Enum):
    INCOMING = "INCOMING"
    OUTGOING = "OUTGOING"

@dataclass
class CallTransition:
    timestamp: datetime
    from_state: CallState
    to_state: CallState
    
    def __str__(self) -> str:
        return f"[{self.timestamp.strftime('%H:%M:%S.%f')[:-3]}] {self.from_state.name} -> {self.to_state.name}"

@dataclass
class CallInfo:
    contact_name: Optional[str] = None
    phone_number: Optional[str] = None
    direction: Optional[str] = None  # "INCOMING" or "OUTGOING"
    opening_message: Optional[str] = None
    start_time: Optional[datetime] = None
    connect_time: Optional[datetime] = None
    end_time: Optional[datetime] = None

class CallStateManager:
    """Manages thread-safe state transitions for the cellular call."""
    
    # Define valid transitions for basic safety (optional to strictly enforce, but good for validation)
    VALID_TRANSITIONS = {
        CallState.IDLE: [CallState.OUTGOING_REQUESTED, CallState.DIALING, CallState.RINGING, CallState.CONNECTING, CallState.CONNECTED, CallState.ENDED, CallState.FAILED],
        CallState.OUTGOING_REQUESTED: [CallState.DIALING, CallState.RINGING, CallState.CONNECTING, CallState.CONNECTED, CallState.FAILED, CallState.ENDED],
        CallState.DIALING: [CallState.RINGING, CallState.CONNECTING, CallState.CONNECTED, CallState.FAILED, CallState.ENDED],
        CallState.RINGING: [CallState.CONNECTING, CallState.CONNECTED, CallState.FAILED, CallState.ENDED],
        CallState.CONNECTING: [CallState.CONNECTED, CallState.FAILED, CallState.ENDED],
        CallState.CONNECTED: [CallState.AI_STARTING, CallState.AI_ACTIVE, CallState.HOLD, CallState.DISCONNECTING, CallState.ENDED, CallState.FAILED],
        CallState.AI_STARTING: [CallState.AI_ACTIVE, CallState.AI_SPEAKING, CallState.FAILED, CallState.ENDED, CallState.DISCONNECTING],
        CallState.AI_ACTIVE: [CallState.AI_SPEAKING, CallState.CALLER_SPEAKING, CallState.INTERRUPTED, CallState.HOLD, CallState.ENDED, CallState.DISCONNECTING, CallState.FAILED],
        CallState.AI_SPEAKING: [CallState.AI_ACTIVE, CallState.INTERRUPTED, CallState.CALLER_SPEAKING, CallState.HOLD, CallState.ENDED, CallState.DISCONNECTING, CallState.FAILED],
        CallState.CALLER_SPEAKING: [CallState.AI_ACTIVE, CallState.AI_SPEAKING, CallState.INTERRUPTED, CallState.HOLD, CallState.ENDED, CallState.DISCONNECTING, CallState.FAILED],
        CallState.INTERRUPTED: [CallState.AI_ACTIVE, CallState.AI_SPEAKING, CallState.CALLER_SPEAKING, CallState.ENDED, CallState.DISCONNECTING, CallState.FAILED],
        CallState.HOLD: [CallState.RECONNECTING, CallState.CONNECTED, CallState.ENDED, CallState.DISCONNECTING, CallState.FAILED],
        CallState.RECONNECTING: [CallState.CONNECTED, CallState.FAILED, CallState.ENDED, CallState.DISCONNECTING],
        CallState.DISCONNECTING: [CallState.ENDED, CallState.FAILED, CallState.IDLE],
        CallState.ENDED: [CallState.IDLE, CallState.OUTGOING_REQUESTED, CallState.DIALING, CallState.RINGING, CallState.CONNECTED],
        CallState.FAILED: [CallState.IDLE, CallState.OUTGOING_REQUESTED, CallState.DIALING, CallState.RINGING, CallState.CONNECTED]
    }

    def __init__(self):
        self._state = CallState.IDLE
        self._lock = threading.RLock()
        self.call_info = CallInfo()
        self.transition_log: List[CallTransition] = []
        self._callbacks: List[Callable[[CallState, CallState], None]] = []

    @property
    def current_state(self) -> CallState:
        with self._lock:
            return self._state

    @property
    def state(self) -> CallState:
        with self._lock:
            return self._state

    def start_call(self, contact_name: Optional[str] = None, phone_number: Optional[str] = None,
                   direction: Any = None, opening_message: Optional[str] = None):
        with self._lock:
            dir_str = direction.value if isinstance(direction, Enum) else str(direction or "OUTGOING")
            self.call_info = CallInfo(
                contact_name=contact_name,
                phone_number=phone_number,
                direction=dir_str,
                opening_message=opening_message,
                start_time=datetime.now()
            )

    def transition(self, new_state: Any, reason: str = "") -> bool:
        """Convenience method accepting either CallState enum or string name."""
        if isinstance(new_state, str):
            try:
                new_state = CallState[new_state.upper()]
            except KeyError:
                logger.warning(f"Unknown CallState name: {new_state}")
                return False
        return self.transition_to(new_state)

    def add_callback(self, callback: Callable[[CallState, CallState], None]):
        """Add a callback to be invoked on state change."""
        with self._lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def remove_callback(self, callback: Callable[[CallState, CallState], None]):
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def transition_to(self, new_state: CallState, force: bool = False) -> bool:
        """
        Transition to a new state. Returns True if successful.
        """
        with self._lock:
            if self._state == new_state:
                return True
                
            if not force and new_state not in self.VALID_TRANSITIONS.get(self._state, []):
                logger.warning(f"Invalid state transition attempted: {self._state.name} -> {new_state.name}")
                return False

            old_state = self._state
            self._state = new_state
            
            now = datetime.now()
            transition = CallTransition(timestamp=now, from_state=old_state, to_state=new_state)
            self.transition_log.append(transition)
            logger.info(str(transition))

            # Record critical times
            if new_state in (CallState.OUTGOING_REQUESTED, CallState.RINGING) and self.call_info.start_time is None:
                self.call_info.start_time = now
            elif new_state == CallState.CONNECTED and self.call_info.connect_time is None:
                self.call_info.connect_time = now
            elif new_state in (CallState.ENDED, CallState.FAILED) and self.call_info.end_time is None:
                self.call_info.end_time = now

            # Fire callbacks
            for cb in self._callbacks:
                try:
                    cb(old_state, new_state)
                except Exception as e:
                    logger.error(f"Error in state transition callback: {e}", exc_info=True)

            return True

    def reset(self):
        """Reset the call state manager for a new call."""
        with self._lock:
            self.transition_to(CallState.IDLE, force=True)
            self.call_info = CallInfo()
            self.transition_log.clear()
