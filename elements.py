"""The periodic table, built into Wysp: no source to call, works offline and never goes down.

Masses are IUPAC standard atomic weights, rounded. For an element with no stable form the
number in brackets is the mass number of its longest-lived isotope, as school tables print it.
Elements 104 to 118 only last moments in a lab, so no mass is shown for them (nothing made up).
"""
import re

# (number, symbol, name, mass, category, group, period)
#   category: alkali, alkaline, transition, post, metalloid, nonmetal, halogen, noble, lanthanide, actinide, unknown
_RAW = """
1 H Hydrogen 1.008 nonmetal 1 1
2 He Helium 4.0026 noble 18 1
3 Li Lithium 6.94 alkali 1 2
4 Be Beryllium 9.0122 alkaline 2 2
5 B Boron 10.81 metalloid 13 2
6 C Carbon 12.011 nonmetal 14 2
7 N Nitrogen 14.007 nonmetal 15 2
8 O Oxygen 15.999 nonmetal 16 2
9 F Fluorine 18.998 halogen 17 2
10 Ne Neon 20.180 noble 18 2
11 Na Sodium 22.990 alkali 1 3
12 Mg Magnesium 24.305 alkaline 2 3
13 Al Aluminum 26.982 post 13 3
14 Si Silicon 28.085 metalloid 14 3
15 P Phosphorus 30.974 nonmetal 15 3
16 S Sulfur 32.06 nonmetal 16 3
17 Cl Chlorine 35.45 halogen 17 3
18 Ar Argon 39.95 noble 18 3
19 K Potassium 39.098 alkali 1 4
20 Ca Calcium 40.078 alkaline 2 4
21 Sc Scandium 44.956 transition 3 4
22 Ti Titanium 47.867 transition 4 4
23 V Vanadium 50.942 transition 5 4
24 Cr Chromium 51.996 transition 6 4
25 Mn Manganese 54.938 transition 7 4
26 Fe Iron 55.845 transition 8 4
27 Co Cobalt 58.933 transition 9 4
28 Ni Nickel 58.693 transition 10 4
29 Cu Copper 63.546 transition 11 4
30 Zn Zinc 65.38 transition 12 4
31 Ga Gallium 69.723 post 13 4
32 Ge Germanium 72.630 metalloid 14 4
33 As Arsenic 74.922 metalloid 15 4
34 Se Selenium 78.971 nonmetal 16 4
35 Br Bromine 79.904 halogen 17 4
36 Kr Krypton 83.798 noble 18 4
37 Rb Rubidium 85.468 alkali 1 5
38 Sr Strontium 87.62 alkaline 2 5
39 Y Yttrium 88.906 transition 3 5
40 Zr Zirconium 91.224 transition 4 5
41 Nb Niobium 92.906 transition 5 5
42 Mo Molybdenum 95.95 transition 6 5
43 Tc Technetium [98] transition 7 5
44 Ru Ruthenium 101.07 transition 8 5
45 Rh Rhodium 102.91 transition 9 5
46 Pd Palladium 106.42 transition 10 5
47 Ag Silver 107.87 transition 11 5
48 Cd Cadmium 112.41 transition 12 5
49 In Indium 114.82 post 13 5
50 Sn Tin 118.71 post 14 5
51 Sb Antimony 121.76 metalloid 15 5
52 Te Tellurium 127.60 metalloid 16 5
53 I Iodine 126.90 halogen 17 5
54 Xe Xenon 131.29 noble 18 5
55 Cs Cesium 132.91 alkali 1 6
56 Ba Barium 137.33 alkaline 2 6
57 La Lanthanum 138.91 lanthanide 3 6
58 Ce Cerium 140.12 lanthanide 0 6
59 Pr Praseodymium 140.91 lanthanide 0 6
60 Nd Neodymium 144.24 lanthanide 0 6
61 Pm Promethium [145] lanthanide 0 6
62 Sm Samarium 150.36 lanthanide 0 6
63 Eu Europium 151.96 lanthanide 0 6
64 Gd Gadolinium 157.25 lanthanide 0 6
65 Tb Terbium 158.93 lanthanide 0 6
66 Dy Dysprosium 162.50 lanthanide 0 6
67 Ho Holmium 164.93 lanthanide 0 6
68 Er Erbium 167.26 lanthanide 0 6
69 Tm Thulium 168.93 lanthanide 0 6
70 Yb Ytterbium 173.05 lanthanide 0 6
71 Lu Lutetium 174.97 lanthanide 0 6
72 Hf Hafnium 178.49 transition 4 6
73 Ta Tantalum 180.95 transition 5 6
74 W Tungsten 183.84 transition 6 6
75 Re Rhenium 186.21 transition 7 6
76 Os Osmium 190.23 transition 8 6
77 Ir Iridium 192.22 transition 9 6
78 Pt Platinum 195.08 transition 10 6
79 Au Gold 196.97 transition 11 6
80 Hg Mercury 200.59 transition 12 6
81 Tl Thallium 204.38 post 13 6
82 Pb Lead 207.2 post 14 6
83 Bi Bismuth 208.98 post 15 6
84 Po Polonium [209] post 16 6
85 At Astatine [210] halogen 17 6
86 Rn Radon [222] noble 18 6
87 Fr Francium [223] alkali 1 7
88 Ra Radium [226] alkaline 2 7
89 Ac Actinium [227] actinide 3 7
90 Th Thorium 232.04 actinide 0 7
91 Pa Protactinium 231.04 actinide 0 7
92 U Uranium 238.03 actinide 0 7
93 Np Neptunium [237] actinide 0 7
94 Pu Plutonium [244] actinide 0 7
95 Am Americium [243] actinide 0 7
96 Cm Curium [247] actinide 0 7
97 Bk Berkelium [247] actinide 0 7
98 Cf Californium [251] actinide 0 7
99 Es Einsteinium [252] actinide 0 7
100 Fm Fermium [257] actinide 0 7
101 Md Mendelevium [258] actinide 0 7
102 No Nobelium [259] actinide 0 7
103 Lr Lawrencium [266] actinide 0 7
104 Rf Rutherfordium - transition 4 7
105 Db Dubnium - transition 5 7
106 Sg Seaborgium - transition 6 7
107 Bh Bohrium - transition 7 7
108 Hs Hassium - transition 8 7
109 Mt Meitnerium - unknown 9 7
110 Ds Darmstadtium - unknown 10 7
111 Rg Roentgenium - unknown 11 7
112 Cn Copernicium - unknown 12 7
113 Nh Nihonium - unknown 13 7
114 Fl Flerovium - unknown 14 7
115 Mc Moscovium - unknown 15 7
116 Lv Livermorium - unknown 16 7
117 Ts Tennessine - unknown 17 7
118 Og Oganesson - unknown 18 7
"""

CATEGORY = {
    "alkali": "Alkali metal", "alkaline": "Alkaline earth metal", "transition": "Transition metal",
    "post": "Post-transition metal", "metalloid": "Metalloid", "nonmetal": "Nonmetal", "halogen": "Halogen",
    "noble": "Noble gas", "lanthanide": "Lanthanide", "actinide": "Actinide", "unknown": "Not yet known",
}
GASES = {"H", "He", "N", "O", "F", "Ne", "Cl", "Ar", "Kr", "Xe", "Rn"}
LIQUIDS = {"Br", "Hg"}

ELEMENTS = []
for _line in _RAW.strip().splitlines():
    _n, _sym, _name, _mass, _cat, _grp, _per = _line.split()
    _n, _grp, _per = int(_n), int(_grp), int(_per)
    ELEMENTS.append({
        "n": _n, "sym": _sym, "name": _name, "mass": "" if _mass == "-" else _mass, "cat": _cat,
        "group": _grp or None, "period": _per,
        "state": "gas" if _sym in GASES else "liquid" if _sym in LIQUIDS else "unknown" if _n >= 100 else "solid",
    })
BY_NUM = {x["n"]: x for x in ELEMENTS}
BY_SYM = {x["sym"].lower(): x for x in ELEMENTS}
BY_NAME = {x["name"].lower(): x for x in ELEMENTS}
BY_NAME.update({"aluminium": BY_NUM[13], "caesium": BY_NUM[55], "sulphur": BY_NUM[16]})


def grid_pos(x):
    """(row, column) on the usual 18-column table; lanthanides and actinides go in rows 9 and 10."""
    n = x["n"]
    if 58 <= n <= 71:
        return 9, n - 58 + 4
    if 90 <= n <= 103:
        return 10, n - 90 + 4
    return x["period"], x["group"]


def wiki_url(x):
    name = {"Aluminum": "Aluminium", "Cesium": "Caesium", "Mercury": "Mercury (element)"}.get(x["name"], x["name"])
    return "https://en.wikipedia.org/wiki/" + name.replace(" ", "_")


def find(word):
    """An element from its name, symbol or number, or None."""
    w = (word or "").strip().lower().strip(" .?")
    if w.isdigit():
        return BY_NUM.get(int(w))
    return BY_NAME.get(w) or BY_SYM.get(w)


_WHAT = {"atomic number": "number", "atomic mass": "mass", "atomic weight": "mass", "molar mass": "mass", "symbol": "sym",
         "chemical symbol": "sym", "element symbol": "sym", "group": "group", "period": "period"}
_TABLE = {"periodic table", "periodic table of elements", "periodic table of the elements", "the periodic table", "elements",
          "chemical elements", "element table", "table of elements", "list of elements", "periodic chart", "interactive periodic table"}
_Q = [
    re.compile(r"^(?:what(?:'s| is) )?(?:the )?(atomic number|atomic mass|atomic weight|chemical symbol|element symbol|symbol|group|period) (?:of|for) (?:the element )?([a-z]{1,15})$"),
    re.compile(r"^([a-z]{1,15}) (atomic number|atomic mass|atomic weight|chemical symbol|symbol)$"),
    re.compile(r"^(?:what(?:'s| is) )?(?:the )?(?:chemical )?element ([a-z]{1,15}|\d{1,3})$"),
    re.compile(r"^(?:what )?element (?:is|has) (?:atomic number |the symbol )?([a-z]{1,2}|\d{1,3})$"),
    re.compile(r"^([a-z]{1,15}) (?:element|\(element\)|on the periodic table|periodic table)$"),
    re.compile(r"^periodic table ([a-z]{3,15})$"),
]


def query(q):
    """("table", None, None) for the periodic table, ("element", element, what) for one element, or None."""
    s = " ".join((q or "").lower().split()).rstrip("?").strip()
    if s in _TABLE:
        return ("table", None, None)
    for i, rx in enumerate(_Q):
        m = rx.match(s)
        if not m:
            continue
        if i == 0:
            what, word = m.group(1), m.group(2)
        elif i == 1:
            word, what = m.group(1), m.group(2)
        else:
            what, word = None, m.group(1)
        # "what is element 79" or "element au", but a bare one-letter word only as a symbol ("element c")
        x = find(word)
        if x and i == 5 and word in BY_SYM:
            x = None
        if x:
            return ("element", x, _WHAT.get(what) if what else None)
    return None
