"""Nutrition answers ("calories in a banana", "protein in eggs") from USDA FoodData Central.

FoodData Central is the US Department of Agriculture's food database. Its data is public
domain (CC0) and it asks to be named as the source. It needs a free api.data.gov key, the
same kind of key the Smithsonian uses. Only the food's name is sent; nothing about the
visitor. Answers are kept for a week, because the numbers rarely change.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("USDA_URL", "https://api.nal.usda.gov/fdc/v1/foods/search")

# What people ask about, by the nutrient numbers FoodData Central uses.
NUTRIENTS = [
    ("calories", "Calories", ("208", "957", "958"), "kcal"),
    ("protein", "Protein", ("203",), "g"),
    ("fat", "Fat", ("204",), "g"),
    ("carbs", "Carbohydrates", ("205",), "g"),
    ("sugar", "Sugars", ("269", "269.3"), "g"),
    ("fiber", "Fiber", ("291",), "g"),
    ("sodium", "Sodium", ("307",), "mg"),
    ("potassium", "Potassium", ("306",), "mg"),
    ("calcium", "Calcium", ("301",), "mg"),
    ("iron", "Iron", ("303",), "mg"),
    ("vitamin c", "Vitamin C", ("401",), "mg"),
    ("caffeine", "Caffeine", ("262",), "mg"),
]
ALIASES = {"calorie": "calories", "kcal": "calories", "cals": "calories", "cal": "calories", "energy": "calories",
           "proteins": "protein", "fats": "fat", "carb": "carbs", "carbohydrate": "carbs", "carbohydrates": "carbs",
           "sugars": "sugar", "fibre": "fiber", "salt": "sodium", "vit c": "vitamin c", "vitamin-c": "vitamin c"}
_WORDS = r"(calories|calorie|cals?|kcal|energy|protein|proteins|fats?|carbs?|carbohydrates?|sugars?|fiber|fibre|sodium|salt|potassium|calcium|iron|vitamin[ -]?c|vit c|caffeine)"
_FOOD = r"(?:an?\s+|one\s+|1\s+|some\s+|the\s+)?([a-z][a-z' -]{1,40}?)"
PATTERNS = [
    re.compile(rf"^(?:how many|how much)\s+{_WORDS}\s+(?:are|is)?\s*(?:there\s+)?in\s+{_FOOD}\??$"),
    re.compile(rf"^{_WORDS}\s+(?:in|of)\s+{_FOOD}\??$"),
    re.compile(rf"^(?:does|do)\s+{_FOOD}\s+(?:have|contain)\s+(?:any\s+|much\s+|a lot of\s+)?{_WORDS}\??$"),
    re.compile(rf"^{_FOOD}\s+{_WORDS}$"),
    re.compile(rf"^{_FOOD}\s+(nutrition(?:al)?(?: facts| info(?:rmation)?| value)?)$"),
    re.compile(rf"^(nutrition(?:al)?(?: facts| info(?:rmation)?| value)?)\s+(?:in|of|for)\s+{_FOOD}$"),
]
NOT_FOOD = re.compile(r"\b(how|what|why|much|many|low|high|zero|no|free|best|foods?|rich|source|sources|deficiency|burn|burned|burns|lose|need|day|daily|walk|walking|run|running|exercise|pound|lb|kg|steps?|sleep|body|person|"
                      r"diet|men|women|kids?|children|baby|pregnan|sun|earth|planet|star|car|cars|blood|iron man|man|woman|the world|soil|water bill)\b")


def food_query(q):
    """("banana", "calories") for nutrition questions, ("egg", None) for "egg nutrition facts", else None."""
    s = re.sub(r"\s+", " ", (q or "").lower().strip().rstrip("?").strip())
    if len(s) > 70:
        return None
    for i, pat in enumerate(PATTERNS):
        m = pat.match(s)
        if not m:
            continue
        a, b = m.group(1), m.group(2)
        if i in (0, 1, 5):
            word, food = a, b
        else:
            food, word = a, b
        food = re.sub(r"^(an?|one|1|some|the)\s+", "", food.strip())
        if not food or NOT_FOOD.search(food) or len(food) < 3:
            return None
        word = word.strip()
        if word.startswith("nutrition"):
            return food, None
        word = re.sub(r"vitamin[ -]?c", "vitamin c", word)
        return food, ALIASES.get(word, word)
    return None


def _singular(w):
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("oes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def _score(food, desc, dtype):
    """Plain, raw everyday foods first: "Bananas, raw" beats "Banana pudding" and "Bread, banana"."""
    d = desc.lower()
    words = [_singular(w) for w in re.findall(r"[a-z]+", food)]
    first = [_singular(w) for w in re.findall(r"[a-z]+", d.split(",")[0])]
    score = 0
    if words and first[:len(words)] == words:
        score += 10
    elif all(w in [_singular(x) for x in re.findall(r"[a-z]+", d)] for w in words):
        score += 4
    else:
        score -= 10
    if re.search(r"\braw\b", d):
        score += 3
    if re.search(r"\b(baby food|infant|formula|dehydrated|powder|frozen|canned|imitation|substitute|industrial|restaurant)\b", d):
        score -= 4
    score -= d.count(",") * 0.6 + len(d) / 60
    score += {"Foundation": 1.5, "SR Legacy": 1.0, "Survey (FNDDS)": 0.5}.get(dtype, 0)
    return score


def _get(params, ua):
    req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params), headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=6) as r:      # FoodData Central's search often takes 2 to 4 seconds
        return json.loads(r.read().decode("utf-8", "replace"))


def lookup(food, key, ua):
    """The best plain match for a food: {"name", "fdc", "per": "100 g", "values": {kind: (amount, unit)}}."""
    params = [("api_key", key), ("query", food), ("pageSize", 25),
              ("dataType", "Foundation"), ("dataType", "SR Legacy"), ("dataType", "Survey (FNDDS)")]
    try:
        data = _get(params, ua)
    except urllib.error.HTTPError as ex:
        if ex.code != 400:
            raise
        data = _get(params[:3], ua)      # if the data-type filter is ever refused, ask without it
    if not (data.get("foods") or []):
        data = _get(params[:3], ua)
    foods = [f for f in data.get("foods") or [] if f.get("description") and f.get("fdcId")]
    if not foods:
        return None
    best = max(foods, key=lambda f: _score(food, str(f["description"]), str(f.get("dataType", ""))))
    if _score(food, str(best["description"]), str(best.get("dataType", ""))) < 0:
        return None
    values = {}
    for n in best.get("foodNutrients") or []:
        num = str(n.get("nutrientNumber") or "")
        unit = str(n.get("unitName") or "").lower()
        try:
            v = float(n.get("value"))
        except (TypeError, ValueError):
            continue
        for kind, _label, nums, want in NUTRIENTS:
            if num in nums and kind not in values and unit == want:
                values[kind] = v
    if "calories" not in values:
        return None
    return {"name": str(best["description"]), "fdc": int(best["fdcId"]), "values": values}


def fmt(v):
    if v >= 100:
        return f"{v:,.0f}"
    if v >= 10:
        return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"
    return f"{v:.1f}".rstrip("0").rstrip(".") if v else "0"
