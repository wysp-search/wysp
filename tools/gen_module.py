import json, sys, textwrap
syn = json.load(open(sys.argv[1]))
lic = open(sys.argv[2]).read().strip()
# keep only alternatives that are 3+ letters; pprint compactly
lines = []
for k in sorted(syn):
    lines.append(f"    {k!r}: {tuple(syn[k])!r},")
body = "\n".join(lines)
IRREG = {
 # nouns: plural -> singular
 "mice": "mouse", "geese": "goose", "children": "child", "teeth": "tooth", "feet": "foot", "men": "man", "women": "woman",
 "people": "person", "oxen": "ox", "lice": "louse", "dice": "die", "cacti": "cactus", "fungi": "fungus", "nuclei": "nucleus",
 "radii": "radius", "stimuli": "stimulus", "alumni": "alumnus", "larvae": "larva", "antennae": "antenna", "vertebrae": "vertebra",
 "criteria": "criterion", "phenomena": "phenomenon", "bacteria": "bacterium", "curricula": "curriculum", "memoranda": "memorandum",
 "analyses": "analysis", "crises": "crisis", "theses": "thesis", "hypotheses": "hypothesis", "oases": "oasis", "axes": "axis",
 "indices": "index", "matrices": "matrix", "vertices": "vertex", "appendices": "appendix",
 "wolves": "wolf", "leaves": "leaf", "knives": "knife", "lives": "life", "wives": "wife", "halves": "half", "shelves": "shelf",
 "loaves": "loaf", "thieves": "thief", "calves": "calf", "elves": "elf", "selves": "self", "scarves": "scarf", "hooves": "hoof",
 "dwarves": "dwarf", "wharves": "wharf",
 "potatoes": "potato", "tomatoes": "tomato", "heroes": "hero", "echoes": "echo", "volcanoes": "volcano", "mosquitoes": "mosquito",
 "tornadoes": "tornado", "buffaloes": "buffalo", "dominoes": "domino",
 # verbs: past -> base
 "ran": "run", "ate": "eat", "eaten": "eat", "flew": "fly", "flown": "fly", "swam": "swim", "swum": "swim", "went": "go", "gone": "go",
 "saw": "see", "seen": "see", "took": "take", "taken": "take", "gave": "give", "given": "give", "wrote": "write", "written": "write",
 "drew": "draw", "drawn": "draw", "grew": "grow", "grown": "grow", "threw": "throw", "thrown": "throw", "knew": "know", "known": "know",
 "began": "begin", "begun": "begin", "sang": "sing", "sung": "sing", "rang": "ring", "rung": "ring", "drank": "drink", "drunk": "drink",
 "sank": "sink", "sunk": "sink", "spoke": "speak", "spoken": "speak", "broke": "break", "broken": "break", "froze": "freeze",
 "frozen": "freeze", "chose": "choose", "chosen": "choose", "rode": "ride", "ridden": "ride", "rose": "rise", "risen": "rise",
 "drove": "drive", "driven": "drive", "fell": "fall", "fallen": "fall", "caught": "catch", "taught": "teach", "bought": "buy",
 "brought": "bring", "thought": "think", "fought": "fight", "sought": "seek", "built": "build", "sent": "send", "spent": "spend",
 "lost": "lose", "won": "win", "made": "make", "found": "find", "told": "tell", "sold": "sell", "held": "hold", "stood": "stand",
 "understood": "understand", "slept": "sleep", "kept": "keep", "felt": "feel", "left": "leave", "meant": "mean", "met": "meet",
 "paid": "pay", "said": "say", "laid": "lay", "lay": "lie", "lain": "lie", "hid": "hide", "hidden": "hide", "bit": "bite",
 "bitten": "bite", "shook": "shake", "shaken": "shake", "woke": "wake", "woken": "wake", "wore": "wear", "worn": "wear",
 "tore": "tear", "torn": "tear", "bore": "bear", "born": "bear", "struck": "strike", "stuck": "stick", "dug": "dig", "hung": "hang",
 "led": "lead", "fed": "feed", "bled": "bleed", "fled": "flee", "sprang": "spring", "sprung": "spring", "stole": "steal",
 "stolen": "steal", "forgot": "forget", "forgotten": "forget", "forgave": "forgive", "forgiven": "forgive", "became": "become",
 "came": "come", "did": "do", "done": "do", "had": "have", "was": "be", "were": "be", "been": "be",
 # adjectives
 "better": "good", "best": "good", "worse": "bad", "worst": "bad",
}
# words that are also ordinary words of their own: never folded
for w in ("saw", "left", "lay", "bit", "rose", "fell", "bore", "lives", "leaves", "axes", "dice", "won", "led", "met", "found",
          "spoke", "rung", "sunk", "drunk", "stuck", "born", "kept", "better", "best", "did", "done", "had", "was", "were", "been",
          "made", "said", "felt", "lost", "sent", "built", "held", "stood", "paid", "laid", "hung", "fed", "meant"):
    IRREG.pop(w, None)
irr = "\n".join(f"    {k!r}: {v!r}," for k, v in sorted(IRREG.items()))
lic_c = textwrap.indent(lic, "    ")
open(sys.argv[3], "w").write(f'''"""Human-written word knowledge for matching: irregular word forms and careful synonyms.

No AI and nothing learned from searches. Two lists, both readable here:
  IRREGULAR  plural or past forms that Wysp's light stemmer can't fold ("mice" -> "mouse", "flew" -> "fly"),
             written by hand. They count as the same word.
  SYNONYMS   built once from WordNet 3.1 (Princeton University) by tools/build_syn.py, plus a few common pairs
             added by hand. A pair is kept only when it is the MAIN meaning of BOTH words, judged by WordNet's own
             counts from hand-tagged texts, and both are used with that meaning in those texts. So "car" and
             "automobile" are linked, but "dog" never becomes "chase". A synonym counts as a match only for deciding
             whether a result is about the search, and a result found only through a synonym ranks lower than one
             with the searched words themselves.

WordNet licence (it asks that this notice appear on every copy):
{lic_c}
"""

IRREGULAR = {{
{irr}
}}

SYNONYMS = {{
{body}
}}


def base(w):
    """The plain form of an irregular word, or the word itself."""
    return IRREGULAR.get(w, w)


def forms(w):
    """Other spellings of the same word: its irregular plural/past forms and its plain form."""
    b = IRREGULAR.get(w, w)
    return ({{k for k, v in IRREGULAR.items() if v == b}} | {{b}}) - {{w}}


def synonyms(w):
    """Words that mean the same in their main sense, as a tuple (may be empty)."""
    return SYNONYMS.get(IRREGULAR.get(w, w), ())
''')
print("ok")
