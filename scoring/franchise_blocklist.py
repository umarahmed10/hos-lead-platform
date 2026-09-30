"""
National franchise blocklist — normalized company name fragments.

Matching is substring-based against a lowercased, whitespace-normalized
company name (see is_franchise()). Per CLAUDE.md, franchise detection is
a hard −30 on both reachability and signal, and forces tier="skip".
"""

FRANCHISE_FRAGMENTS = {
    # Removed (2026-06-24): generic name fragments that were catching small
    # owner-operators with no relation to the actual national franchise —
    # "abc plumbing", "abc heating", "economy plumbing", "precision plumbing",
    # "rescue plumbing", "rescue air", "mr plumber", "legacy plumbing",
    # "legacy ac", "nick's plumbing", "nicks plumbing", "clog kings",
    # "fred's plumbing", "freds plumbing", "fred smith plumbing",
    # "o'brien plumbing", "obrien plumbing", "swan plumbing",
    # "black mountain plumbing", "sundevil home services", "cal-air",
    # "cal air", "cooling company", "classic aire care", "atlas mechanical",
    # "fast response plumbing", "ground zero plumbing", "as low as plumbing",
    # "john moore services", "lee company", "ierna's heating",
    # "ierna heating", "jon wayne service", "total comfort",
    # "abacus plumbing", "carter's my plumber", "carters my plumber".
    # These were either single generic dictionary words or regional/single-
    # market operators, not 50+-location national franchises.
    "roto-rooter", "roto rooter", "mr rooter",
    "one hour heating", "one hour air", "aire serv",
    "benjamin franklin plumbing", "rescue rooter", "ars rescue rooter",
    "service experts", "clockwork", "homeadvisor", "angi",
    "american leak detection", "the leak company", "servicemaster",
    "milestone electric", "milestone plumbing", "atlas copco",
    "bluefrog plumbing", "mr electric",
    "rooter-man", "rooterman", "zoom drain",
    "1-800-plumber", "1800plumber",
    "service champions", "goettl air conditioning", "goettl heating",
    "parker hannifin", "ferguson enterprises",
}


def normalize_name(text: str) -> str:
    return (text or "").lower().strip()


def is_franchise(company_name: str) -> bool:
    """True if any blocklist fragment appears as a substring of the
    normalized company name."""
    name = normalize_name(company_name)
    if not name:
        return False
    return any(fragment in name for fragment in FRANCHISE_FRAGMENTS)
