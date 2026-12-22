import logging
from config import WARMUP_SIGNAL_CHANNEL
from signal_data import SignalData, SignalType
from signal_parser import clean_invisible_chars

import re

logger = logging.getLogger(__name__)


_WARMUP_SYMBOL_MAP = {
    "GOLD": "XAUUSD",
    "NQ": "NAS100",
}


_WARMUP_PATTERN = re.compile(
    r"\b(?:(xauusd|gold|nas100|nq)(?:\s+now)?\s+(buy|sell)"
    r"|(buy|sell)(?:\s+now)?\s+(xauusd|gold|nas100|nq))\b",
    re.IGNORECASE,
)


def is_warmup_message(text: str) -> tuple[bool, SignalType | None, str | None]:
    """
    Check if the message is a standalone warmup signal (no TP/SL) that instructs
    the EA to open a position; the real TP/SL arrives as a follow-up message.

    A warmup message is a single line (no newlines) that contains, anywhere in the
    line, a SYMBOL BUY/SELL or BUY/SELL SYMBOL pair (surrounding words are ignored,
    and an optional "now" is allowed between the two), e.g. "We gooo again gold buy
    now", "Jom sell gold again" or "SELL NOW GOLD".

    Single-line supported symbols: XAUUSD, GOLD, NAS100, NQ

    Args:
        text: Message text to check

    Returns:
        tuple: (is_ready: bool, signal_type: str or None, symbol: str or None)
    """
    text = clean_invisible_chars(text)
    stripped = text.strip()

    # Multi-line messages are never warmup signals; only the first line is considered,
    # and a second line never makes an otherwise-non-matching message a warmup.
    if "\n" in stripped:
        return False, None, None

    if re.search(
        r"\b(?:sl|stop\s*loss|tp\d*|take\s*profit)\s*:?\s*(?:at\s+)?\d",
        stripped,
        re.IGNORECASE,
    ):
        return False, None, None

    matches = list(_WARMUP_PATTERN.finditer(stripped))

    # SYMBOL BUY/SELL anywhere in the line takes priority (surrounding words are ignored)
    symbol_first = next((m for m in matches if m.group(1)), None)
    if symbol_first:
        raw_symbol = symbol_first.group(1).upper()
        signal_type = symbol_first.group(2).upper()
        symbol = _WARMUP_SYMBOL_MAP.get(raw_symbol, raw_symbol)
        return True, signal_type, symbol

    # Otherwise fall back to action-first format anywhere in the line: "...sell gold now"
    action_first = next((m for m in matches if m.group(3)), None)
    if action_first:
        # Reject if trailing text contains a numeric range like "4000-4010" or "4000/4010"
        # — that signals a regular trade entry, not a warmup placeholder
        trailing = stripped[action_first.end():].strip()
        if re.search(r"\d+[-\/]\d+", trailing):
            logger.info("Signal is not a warmup message.")
            return False, None, None
        signal_type = action_first.group(3).upper()
        raw_symbol = action_first.group(4).upper()
        symbol = _WARMUP_SYMBOL_MAP.get(raw_symbol, raw_symbol)
        return True, signal_type, symbol

    logger.info("Signal is not a warmup message.")
    return False, None, None


def generate_warmup_signal(
    signal_type: SignalType | None,
    symbol: str | None = None,
    tp_levels: int = 4,
):
    """
    Generate a warmup signal with zero values - EA calculates actual TP/SL.

    Args:
        signal_type: "BUY" or "SELL"
        symbol: Trading symbol (e.g. "XAUUSD", "NAS100"); defaults to "XAUUSD"
        tp_levels: Number of zero TP slots to include (default 4)

    Returns:
        SignalData: Generated warmup signal data with zeros for EA calculation
    """

    return SignalData(
        signal_type=signal_type,
        symbol=symbol or "XAUUSD",
        entry=0,  # EA will use current market price
        take_profits=[0] * tp_levels,  # EA will calculate based on its logic
        stop_loss=0,  # EA will calculate based on its logic
        channel_name=WARMUP_SIGNAL_CHANNEL,  # Use configured channel name
        is_warmup=True,  # Flag to identify warmup signals
    )
