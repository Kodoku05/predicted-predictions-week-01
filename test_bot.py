#!/usr/bin/env python3
"""Offline checks for Meridian Calibration (no network, no key)."""
import bot


def main():
    # Symbol construction matches predicted.gg's slug folding.
    assert bot.contract_symbol("will-btc-hit-100k", "YES", "1") == \
        "WILL_BTC_HIT_100K_YES.POLYMARKET"
    long_slug = "a" * 90
    sym = bot.contract_symbol(long_slug, "NO", "42")
    assert len(sym) == 64 and sym.endswith("_NO.POLYMARKET"), sym
    # Same slug+token is deterministic; different token differs.
    assert bot.contract_symbol(long_slug, "NO", "42") == sym
    assert bot.contract_symbol(long_slug, "NO", "43") != sym

    # Scoring prefers tight spreads, in-band prices, in-race settlement.
    tight = bot.candidate_score(0.84, 0.01, 500_000, 72, 144)
    wide = bot.candidate_score(0.84, 0.05, 500_000, 72, 144)
    late = bot.candidate_score(0.84, 0.01, 500_000, 400, 144)
    longshot = bot.candidate_score(0.30, 0.01, 500_000, 72, 144)
    assert tight > wide and tight > late and tight > longshot

    # Exits: take profit high, stop on a broken thesis, else hold.
    assert bot.exit_reason(0.85, 0.97) == "take-profit"
    assert bot.exit_reason(0.85, 0.68) == "stop"
    assert bot.exit_reason(0.70, 0.49) == "stop"
    assert bot.exit_reason(0.85, 0.80) is None
    assert bot.exit_reason(0.85, 0.90) is None

    # Sizing constants keep a single resolution survivable under
    # MPPM(gamma=10): worst single loss is one position, and the book
    # can never be fully invested.
    assert bot.POSITION_FRAC * bot.MAX_POSITIONS >= bot.EXPOSURE_CAP
    assert bot.POSITION_FRAC <= 0.03 and bot.EXPOSURE_CAP <= 0.35
    assert bot.PRICE_MIN >= 0.65 and bot.PRICE_MAX <= 0.93
    print("test_bot: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
