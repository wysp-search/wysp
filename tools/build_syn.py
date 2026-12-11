import sys, json, re, collections
D = sys.argv[1]; OUT = sys.argv[2]
POS = {"1": "noun", "2": "verb", "3": "adj", "4": "adv", "5": "adj"}
FILE = {"noun": "noun", "verb": "verb", "adj": "adj"}
senses = collections.defaultdict(list)   # (lemma,pos) -> [(sense_no, tag, offset)]
for line in open(f"{D}/index.sense"):
    key, off, sno, tag = line.split()
    lemma, rest = key.split("%", 1)
    pos = POS[rest[0]]
    if pos == "adv":
        continue
    senses[(lemma, pos)].append((int(sno), int(tag), off))
for v in senses.values():
    v.sort()

def synset(pos, off, cache={}):
    k = (pos, off)
    if k not in cache:
        f = open(f"{D}/data.{FILE[pos]}", "rb"); f.seek(int(off)); line = f.readline().decode("utf8", "replace")
        parts = line.split()
        n = int(parts[3], 16)
        words = [re.sub(r"\(.*\)$", "", parts[4 + 2 * i]) for i in range(n)]
        cache[k] = words
    return cache[k]

def total(lemma, pos):
    return sum(t for _, t, _ in senses.get((lemma, pos), []))

def main_pos(lemma):
    """The part of speech the word is mostly used as (by WordNet's tagged-text counts), or None when unclear."""
    tots = sorted(((total(lemma, p), p) for p in ("noun", "verb", "adj")), reverse=True)
    if tots[0][0] < 3 or tots[0][0] < 2 * tots[1][0]:
        return None
    return tots[0][1]

def dominant(lemma, pos):
    s = senses.get((lemma, pos))
    if not s or main_pos(lemma) != pos:
        return None
    first = s[0]
    second = s[1][1] if len(s) > 1 else 0
    if len(s) == 1 or (first[1] >= 4 and first[1] >= 3 * second):
        return first[2]
    return None


STOP = set("a an the of in on and or to for is are was were be been what how why who when where which does do did with by from about it this that make made get go take give have has had set put run say see come".split())
# Words whose everyday meaning has moved on from WordNet's, or that name people: never widened.
SKIP = set("done through part portion gay queer straight black white colored negro oriental retarded crippled midget dumb lame".split())
# Added by hand: common pairs WordNet doesn't link as main meanings.
HAND = [("film", "movie"), ("tv", "television"), ("bike", "bicycle"), ("photo", "photograph"), ("kid", "child"),
        ("fridge", "refrigerator"), ("math", "mathematics"), ("maths", "mathematics"), ("phone", "telephone"),
        ("airplane", "aeroplane"), ("color", "colour"), ("favorite", "favourite"), ("theater", "theatre"), ("center", "centre"),
        ("gray", "grey"), ("mom", "mother"), ("dad", "father")]
ok = lambda w: re.fullmatch(r"[a-z][a-z'-]{2,}", w) and w not in STOP
syn = collections.defaultdict(set)
for (lemma, pos), s in senses.items():
    if not ok(lemma):
        continue
    off = dominant(lemma, pos)
    if not off:
        continue
    for w in synset(pos, off):
        if w == lemma or not ok(w):   # capitalised (proper names) and multiword fail ok()
            continue
        s2 = senses.get((w, pos)) or []
        if not any(o == off and t >= 1 for _, t, o in s2) or w in SKIP or lemma in SKIP:
            continue       # the other word is never seen with this meaning in WordNet's tagged texts (rare or dated)
        # the other word must mean the same thing first: its own main meaning, or its only one
        if (dominant(w, pos) == off) or (len(s2) == 1 and s2[0][2] == off and main_pos(w) in (pos, None)
                                          and not any(senses.get((w, p)) for p in ("noun", "verb", "adj") if p != pos)):
            syn[lemma].add(w)
# keep only pairs that hold both ways (a lists b and b lists a), so each link is a shared main meaning
for a, b in HAND:
    syn[a].add(b); syn[b].add(a)
pairs = {a: sorted(bs) for a, bs in syn.items()}
pairs = {a: bs for a, bs in pairs.items() if bs}
json.dump(pairs, open(OUT, "w"), separators=(",", ":"), sort_keys=True)
print(len(pairs), sum(len(v) for v in pairs.values()))
