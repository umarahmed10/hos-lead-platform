# -*- coding: utf-8 -*-
"""What counts as an HOS lead: all interior flooring and all interior
remodeling. Nothing exterior.

This is an ALLOWLIST, not a blocklist, and that choice matters. BBB carries
2,222 distinct categories in the current corpus; a blocklist has to name every
one of chimney-repair, pole-barns, walk-in-tubs, duct-cleaning and asphalt to
keep them out, and whatever it forgets lands in a caller's sheet. An allowlist
fails the other way: a category nobody thought of is skipped rather than
dialled. Skipping a good lead costs one lead. Dialling a roofer costs a dial
and the caller's patience, and those are the scarce things.

Categories are the slug form of BBB's own primary category -- the first path
segment after /profile/ in a profile URL. Counts in the comments are from the
32,952-lead corpus as of 2026-09-30.

ADD to CORE or ADJACENT when a real miss turns up; that is the intended way to
tune this. Do not add anything exterior to buy volume -- that was the explicit
instruction, and the culling history (cleaning, janitorial, handyman, concrete,
landscapers all removed after the fact) is what it cost last time.
"""

# ── Flooring ──────────────────────────────────────────────────────────────
FLOORING = {
    "flooring-contractors",            # 15,302
    "floor-installation",              # 10,107
    "hardwood-floor-contractors",      #  7,275
    "floor-coverings",                 #  6,287
    "hardwood-floors",                 #  6,048
    "vinyl-flooring",                  #  5,388
    "ceramic-tile-contractors",        #  4,868
    "laminate-floors",                 #  4,127
    "carpet-installation",             #  3,948
    "floor-removal",                   #  3,044
    "new-carpets",                     #  2,814
    "tile-installation",               #  2,792
    "floor-refinishing",               #  2,510
    "hardwood-floor-maintenance",      #  1,765
    "resurfacing-and-refinishing",     #  1,674
    "floor-materials",                 #  1,662
    "tile-and-marble",                 #  1,418
    "epoxy-floor-coating",             #  1,395
    "non-ceramic-tile-contractors",    #  1,340
    "floor-resurfacing",               #  1,317
    "linoleum-dealers",                #    194
    "raised-floors",                   #    188
    "natural-marble",                  #    153
    "carpet-measuring",                #    153
    "grout-repair",                    #    135
    "carpet-and-rug-binding",          #    181
    "stone-setting",                   #    126
    "rubber-flooring",
    "custom-flooring",
}

# ── Interior remodeling ───────────────────────────────────────────────────
REMODEL = {
    "kitchen-remodel",                 #  9,219
    "bathroom-remodel",                #  9,192
    "remodel-contractors",             #  7,014
    "remodeling",                      #  6,417
    "basement-remodeling",             #  4,161
    "home-additions",                  #  3,642
    "bathroom-design",                 #  3,388
    "home-renovation",                 #  2,694
    "cabinets",                        #  2,094
    "countertops",                     #  1,913
    "kitchen-cabinets",                #  1,408
    "finish-carpentry",                #  1,401
    "kitchen-design",                  #  1,143
    "basement-finishing",              #  1,084
    "bathroom-remodelers",             #  1,049
    "interior-contractors",            #  1,012
    "ceiling-contractors",             #    294
    "showers",                         #    294
    "design-contractors",              #    310
    "cabinet-maker",                   #    252
    "foreclosed-property-remodeling",  #    248
    "millwork",                        #    247
    "shower-doors",                    #    247
    "cabinet-doors",                   #    243
    "wallpaper-removal",               #    220
    "countertop-fabrication",          #    186
    "home-design",                     #    188
    "shower-enclosures",               #    178
    "bathtub-refinishing",             #    159
    "quartz",                          #    147
    "bathtub-repair",                  #    142
    "baths",                           #    133
    "molding",                         #    128
    "interior-remodeling",
    "whole-house-remodeling",
}

# ── General contractors ───────────────────────────────────────────────────
# Kept deliberately. GCs are where the kitchen and bath work actually sits,
# and an earlier cull that caught them as collateral damage removed the
# best-converting segment in the book. The cost is a broader sheet: roughly a
# fifth of what a GC query returns is someone who mostly does exteriors, and
# the caller finds that out in the first twenty seconds.
#
# home-builders and barn-construction are NOT here -- new construction is not
# remodeling, and they were the largest source of wasted dials in the sample.
GENERAL = {
    "general-contractor",              #  6,298
    "home-improvement",                #  5,740
    "residential-general-contractor",  #    971
    "construction-services",           #  5,462
    "building-contractors",            #  1,240
    "home-repair",                     #  1,973
    "construction",                    #  2,070
    "carpenter",                       #  2,579
    "woodworking",                     #    247
    "construction-management",         #    180
}

IN_NICHE = FLOORING | REMODEL | GENERAL

# ── Named exclusions, for reporting only ──────────────────────────────────
# The allowlist above already rejects everything not in it. This map exists so
# a probe can say "this term is 41% roofing" instead of "this term scores 41%",
# which is the difference between a number and a reason to drop a term.
EXCLUDED_LABELS = {
    "roofing-contractors": "roofing", "metal-roofing-contractors": "roofing",
    "commercial-roofing": "roofing", "roof-leak-repair": "roofing",
    "roof-replacement": "roofing", "roof-deck": "roofing",
    "shingles": "roofing", "hail-repair": "roofing",
    "siding-contractors": "siding", "siding-cleaning": "siding",
    "stucco": "siding",
    "concrete-contractors": "concrete", "concrete": "concrete",
    "decorative-concrete": "concrete", "custom-concrete": "concrete",
    "concrete-restoration": "concrete", "driveway-installation": "concrete",
    "concrete-coatings": "concrete", "concrete-countertops": "concrete",
    "paving-contractors": "concrete", "asphalt": "concrete",
    "mason-contractors": "masonry", "tuckpointing": "masonry",
    "deck-builder": "decks", "deck-repair": "decks",
    "patios-and-decks": "decks", "patio-contractor": "decks",
    "composite-decking": "decks", "vinyl-decking": "decks",
    "fence-contractors": "fencing", "vinyl-fences": "fencing",
    "chain-link-fence-contractors": "fencing",
    "gutters": "gutters", "gutter-contractors": "gutters",
    "gutter-guards": "gutters",
    "landscape-contractors": "landscaping", "landscape-design": "landscaping",
    "lawn-care": "landscaping", "tree-services": "landscaping",
    "pressure-washing": "pressure washing",
    "janitor-service": "janitorial", "cleaning-services": "cleaning",
    "commercial-cleaning-services": "cleaning", "maid-service": "cleaning",
    "carpet-and-rug-cleaners": "cleaning", "floor-cleaning": "cleaning",
    "floor-waxing": "cleaning", "tile-and-grout-cleaning": "cleaning",
    "air-duct-cleaning": "cleaning", "duct-cleaning": "cleaning",
    "handyman": "handyman",
    "painting-contractors": "painting", "residential-painter": "painting",
    "commercial-painter": "painting", "industrial-painting": "painting",
    "commercial-painting-contractors": "painting",
    "drywall-contractors": "drywall", "drywall-repair": "drywall",
    "plastering-contractors": "drywall",
    "windows": "windows/doors", "window-installation": "windows/doors",
    "doors": "windows/doors", "door-installation": "windows/doors",
    "window-and-door-installation": "windows/doors",
    "storm-windows-and-doors": "windows/doors", "vinyl-windows": "windows/doors",
    "garage-doors": "windows/doors", "garage-door-repair": "windows/doors",
    "heating-and-air-conditioning": "hvac", "heating-contractors": "hvac",
    "residential-air-conditioning-contractors": "hvac",
    "electrician": "electrical", "electrical": "electrical",
    "mold-removal": "restoration", "mold-remediation": "restoration",
    "fire-and-water-damage-restoration": "restoration",
    "restoration-companies": "restoration",
    "home-builders": "new construction", "garage-builders": "new construction",
    "barn-construction": "new construction", "pole-barns": "new construction",
    "commercial-contractors": "commercial", "commercial-renovations": "commercial",
    "commercial-kitchen-renovations": "commercial",
    "commercial-concrete-contractors": "commercial",
    "commercial-landscape-contractors": "commercial",
}


# ── Pattern layer ─────────────────────────────────────────────────────────
# BBB's live slug vocabulary is much larger than the category spellings in the
# corpus, so a purely static allowlist leaks obvious wins: a 1,141-lead sample
# lost granite-installation, kitchen-cabinet-refacing, cabinet-supplies,
# nonceramic-tile-contractors and used-carpet, none of which are guessable in
# advance. These tokens catch that long tail.
#
# Precedence is EXCLUDED first, then the static allowlist, then these. That
# ordering is what makes the tokens safe: "vinyl" would otherwise pull in
# vinyl-fences and vinyl-windows, and "marble" would pull in marble-cleaning,
# but all three are named exclusions and never reach this layer.
INCLUDE_TOKENS = (
    "floor", "carpet", "tile", "hardwood", "laminate", "linoleum", "terrazzo",
    "remodel", "renovat", "cabinet", "countertop", "counter-top", "granite",
    "quartz", "marble", "bathroom", "bathtub", "kitchen", "basement",
    "shower", "vanity", "backsplash", "subfloor", "grout", "millwork",
)

# Anything with these in the slug is a different business even when it also
# matches an include token -- "commercial-kitchen-renovations" is a commercial
# fit-out, "marble-cleaning" is a cleaner, "carpet-and-rug-cleaners" is a
# cleaner. Checked before the include tokens.
VETO_TOKENS = (
    "cleaning", "cleaners", "clean-up", "janitor", "maid", "disinfect",
    "commercial", "industrial", "restaurant", "supplies", "dealers",
    "manufacturers", "furniture", "wholesale", "rental",
)


def is_in_niche(slug):
    """Allowlist first, then tokens. Named exclusions always win."""
    if not slug or slug in EXCLUDED_LABELS:
        return False
    if slug in IN_NICHE:
        return True
    if any(v in slug for v in VETO_TOKENS):
        return False
    return any(t in slug for t in INCLUDE_TOKENS)


def why_excluded(slug):
    """A human-readable reason, or None if it is simply unrecognised."""
    if slug in EXCLUDED_LABELS:
        return EXCLUDED_LABELS[slug]
    for v in VETO_TOKENS:
        if v in (slug or ""):
            return v
    return None
