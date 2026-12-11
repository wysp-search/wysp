"""Wysp's /students page: free lessons people have already written, gathered by topic,
plus practice problem makers and two money calculators.

Everything here is plain rules. Lessons are links to human-made, ad-free sources
(OpenStax, Illustrative Mathematics, Khan Academy, CK-12, PhET, Purdue OWL, UNC Writing
Center, Learn.Genetics, the SEC, CFPB, IRS, FTC, FINRA). Practice problems are made from a
random seed by math rules and checked by math rules; no AI writes or checks anything.
Nothing about a student is stored on the server: the seed and the answer travel in the
link, and progress counts stay in the browser's localStorage (static/practice.js).

Links were checked by hand when added; linkcheck.py rechecks them.
"""
import html
import math
import random
import re
import urllib.parse
from fractions import Fraction

e = lambda s: html.escape(str(s), quote=True)
VERSION = ""          # server.py sets this to WYSP_VERSION for the script link

# Grade bands on school addresses: k5 = grades K-5, ms = 6-8, hs = 9-12. The public page shows everything.
BAND_CODE = {"k5": "k5", "6-8": "ms", "9-12": "hs"}
ALL = ("k5", "ms", "hs")
MSHS = ("ms", "hs")


def L(title, source, url, note, bands=MSHS):
    return {"title": title, "source": source, "url": url, "note": note, "bands": tuple(bands)}


KHAN = "Khan Academy"
OSX = "OpenStax"
IM = "Illustrative Mathematics"
OWL = "Purdue OWL"
UNC = "UNC Writing Center"
PHET = "PhET, University of Colorado"

GROUPS = [
    ("math", "Math"),
    ("read", "Reading and writing"),
    ("sci", "Science"),
    ("study", "Study skills"),
    ("money", "Money and life skills"),
]

# Each topic: id, group, title, a short line on what it covers, bands, lesson links, practice kinds.
TOPICS = [
    # ---------------------------------------------------------------- math
    dict(id="fractions", group="math", title="Fractions, decimals and percents", bands=ALL,
         blurb="The root of most later algebra trouble: adding fractions, and moving between fractions, decimals and percents.",
         links=[
             L("Understand fractions (grade 3)", KHAN, "https://www.khanacademy.org/math/cc-third-grade-math/imp-fractions", "Videos and practice on what a fraction means.", ("k5",)),
             L("Add and subtract fractions (grade 5)", KHAN, "https://www.khanacademy.org/math/cc-fifth-grade-math/imp-fractions-3", "Step-by-step videos with practice.", ("k5",)),
             L("Fractions review", KHAN, "https://www.khanacademy.org/math/arithmetic-home/arith-review-fractions", "Every fraction skill in one place, from basics to dividing.", ALL),
             L("Prealgebra 2e, Chapter 4: Fractions", OSX, "https://openstax.org/books/prealgebra-2e/pages/4-introduction-to-fractions", "A free, peer-reviewed textbook chapter with worked examples.", MSHS),
             L("Prealgebra 2e, Chapter 5: Decimals", OSX, "https://openstax.org/books/prealgebra-2e/pages/5-introduction-to-decimals", "Decimals, and how they connect to fractions.", MSHS),
             L("Prealgebra 2e, Chapter 6: Percents", OSX, "https://openstax.org/books/prealgebra-2e/pages/6-introduction-to-percents", "Percent, percent of a number, and percent change.", MSHS),
             L("Grade 6, Unit 3: Unit Rates and Percentages", IM, "https://im.kendallhunt.com/MS/students/1/3/index.html", "Free student lessons with a summary at the end of each.", MSHS),
             L("Grade 6, Unit 4: Dividing Fractions", IM, "https://im.kendallhunt.com/MS/students/1/4/index.html", "Why dividing fractions works, not just the rule.", MSHS),
         ],
         practice=["frac_add", "frac_pct", "pct_of"]),
    dict(id="equations", group="math", title="Solving equations", bands=MSHS,
         blurb="Getting x by itself: one-step, two-step, and x on both sides.",
         links=[
             L("Solving equations and inequalities", KHAN, "https://www.khanacademy.org/math/algebra/x2f8bb11595b61c86:solve-equations-inequalities", "Algebra 1 unit with videos and practice."),
             L("Elementary Algebra 2e, Chapter 2: Solving Linear Equations", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/2-introduction", "The full chapter, with worked examples and exercises."),
             L("Use a general strategy to solve linear equations", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/2-4-use-a-general-strategy-to-solve-linear-equations", "One method that works for every linear equation."),
             L("Grade 7, Unit 6: Expressions, Equations, and Inequalities", IM, "https://im.kendallhunt.com/MS/students/2/6/index.html", "Free student lessons with summaries."),
             L("Algebra 1, Unit 2: Linear Equations, Inequalities, and Systems", IM, "https://im.kendallhunt.com/HS/students/1/2/index.html", "High school lessons with summaries.", ("hs",)),
         ],
         practice=["lin1", "lin2"]),
    dict(id="slope", group="math", title="Slope and graphing", bands=MSHS,
         blurb="Rise over run, and what y = mx + b means on a graph.",
         links=[
             L("Understand slope of a line", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/4-4-understand-slope-of-a-line", "Slope from a graph and from two points."),
             L("Use the slope-intercept form", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/4-5-use-the-slope-intercept-form-of-an-equation-of-a-line", "Graphing y = mx + b."),
             L("Grade 8, Unit 3: Linear Relationships", IM, "https://im.kendallhunt.com/MS/students/3/3/index.html", "Free student lessons with summaries."),
             L("Graphing Slope-Intercept", PHET, "https://phet.colorado.edu/en/simulations/graphing-slope-intercept", "Drag a line and watch the equation change."),
             L("Algebra 1 course", KHAN, "https://www.khanacademy.org/math/algebra", "Includes units on graphing lines and slope."),
         ],
         practice=["slope"]),
    dict(id="factoring", group="math", title="Factoring", bands=("hs",),
         blurb="Turning x² + bx + c into two brackets, and using it to solve quadratics.",
         links=[
             L("Elementary Algebra 2e, Chapter 7: Factoring", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/7-introduction", "Greatest common factor, trinomials, and special products.", ("hs",)),
             L("Algebra 1, Unit 7: Quadratic Equations", IM, "https://im.kendallhunt.com/HS/students/1/7/index.html", "Solving quadratics by factoring and other methods.", ("hs",)),
             L("Algebra 1 course", KHAN, "https://www.khanacademy.org/math/algebra", "See the unit on quadratics, multiplying and factoring.", ("hs",)),
         ],
         practice=["factor"]),
    dict(id="word", group="math", title="Word problems", bands=MSHS,
         blurb="Turning a story into an equation, then solving it.",
         links=[
             L("Use a problem-solving strategy", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/3-1-use-a-problem-solving-strategy", "A seven-step method for any word problem."),
             L("Grade 7, Unit 6: Expressions, Equations, and Inequalities", IM, "https://im.kendallhunt.com/MS/students/2/6/index.html", "Lessons that build equations from stories."),
         ],
         practice=["word"]),
    dict(id="area", group="math", title="Area and volume", bands=ALL,
         blurb="Rectangles, triangles, circles, boxes and cylinders.",
         links=[
             L("Grade 3 math", KHAN, "https://www.khanacademy.org/math/cc-third-grade-math", "Includes area and perimeter units.", ("k5",)),
             L("Grade 6, Unit 1: Area and Surface Area", IM, "https://im.kendallhunt.com/MS/students/1/1/index.html", "Free student lessons with summaries.", MSHS),
             L("Grade 7, Unit 3: Measuring Circles", IM, "https://im.kendallhunt.com/MS/students/2/3/index.html", "Circumference, area and pi.", MSHS),
             L("Properties of rectangles, triangles and trapezoids", OSX, "https://openstax.org/books/prealgebra-2e/pages/9-4-use-properties-of-rectangles-triangles-and-trapezoids", "Area and perimeter formulas with examples.", MSHS),
             L("Volume and surface area", OSX, "https://openstax.org/books/prealgebra-2e/pages/9-6-solve-geometry-applications-volume-and-surface-area", "Boxes, cylinders, cones and spheres.", MSHS),
             L("Geometry (all content)", KHAN, "https://www.khanacademy.org/math/geometry-home", "Every geometry topic, from area to circles.", MSHS),
         ],
         practice=["area", "volume"]),
    dict(id="angles", group="math", title="Angles", bands=MSHS,
         blurb="Complementary, supplementary and vertical angles, and the angles of a triangle.",
         links=[
             L("Grade 7, Unit 7: Angles, Triangles, and Prisms", IM, "https://im.kendallhunt.com/MS/students/2/7/index.html", "Free student lessons with summaries."),
             L("Grade 8 geometry", KHAN, "https://www.khanacademy.org/math/cc-eighth-grade-math/cc-8th-geometry", "Angles in triangles and with parallel lines."),
         ],
         practice=["angles"]),
    dict(id="proofs", group="math", title="Geometry proofs", bands=("hs",),
         blurb="Congruence, and writing a proof one reason at a time.",
         links=[
             L("Congruence", KHAN, "https://www.khanacademy.org/math/geometry/hs-geo-congruence", "Triangle congruence and proofs, with practice.", ("hs",)),
             L("Geometry, Unit 2: Congruence", IM, "https://im.kendallhunt.com/HS/students/2/2/index.html", "High school lessons that build up to proofs.", ("hs",)),
             L("Geometry, Unit 1: Constructions and Rigid Transformations", IM, "https://im.kendallhunt.com/HS/students/2/1/index.html", "The ideas proofs are built on.", ("hs",)),
         ],
         practice=[]),
    dict(id="pythagorean", group="math", title="The Pythagorean theorem", bands=MSHS,
         blurb="a² + b² = c²: finding a missing side of a right triangle.",
         links=[
             L("Grade 8, Unit 8: Pythagorean Theorem and Irrational Numbers", IM, "https://im.kendallhunt.com/MS/students/3/8/index.html", "Free student lessons with summaries."),
             L("Triangles, rectangles and the Pythagorean theorem", OSX, "https://openstax.org/books/elementary-algebra-2e/pages/3-4-solve-geometry-applications-triangles-rectangles-and-the-pythagorean-theorem", "Worked examples and exercises."),
             L("Pythagorean theorem proofs", KHAN, "https://www.khanacademy.org/math/geometry/hs-geo-trig/hs-geo-pythagorean-proofs", "Why the theorem is true, shown several ways.", ("hs",)),
         ],
         practice=["pythag"]),
    dict(id="stats", group="math", title="Mean, median and graphs", bands=MSHS,
         blurb="Finding the center of a set of numbers, and reading data displays.",
         links=[
             L("Summarizing quantitative data", KHAN, "https://www.khanacademy.org/math/statistics-probability/summarizing-quantitative-data", "Mean, median, mode, range and more."),
             L("Measures of the center of the data", OSX, "https://openstax.org/books/introductory-statistics-2e/pages/2-5-measures-of-the-center-of-the-data", "From Introductory Statistics 2e.", ("hs",)),
             L("Grade 6, Unit 8: Data Sets and Distributions", IM, "https://im.kendallhunt.com/MS/students/1/8/index.html", "Dot plots, histograms, mean and median."),
             L("Algebra 1, Unit 1: One-variable Statistics", IM, "https://im.kendallhunt.com/HS/students/1/1/index.html", "High school statistics lessons.", ("hs",)),
         ],
         practice=["stats"]),
    # ---------------------------------------------------------------- reading and writing
    dict(id="reading", group="read", title="Reading comprehension", bands=ALL,
         blurb="Finding the main idea and the evidence that supports it.",
         links=[
             L("Storyline Online", "SAG-AFTRA Foundation", "https://storylineonline.net/", "Picture books read aloud by actors, free.", ("k5",)),
             L("5th grade reading, grammar and vocab", KHAN, "https://www.khanacademy.org/ela/5th-grade-reading-and-vocab", "Short passages with questions.", ("k5",)),
             L("8th grade reading, grammar and vocab", KHAN, "https://www.khanacademy.org/ela/8th-grade-reading-and-vocabulary", "Passages with main-idea and evidence questions.", ("ms",)),
             L("10th grade reading, grammar and vocab", KHAN, "https://www.khanacademy.org/ela/10th-grade-reading-and-vocabulary", "Longer passages and close reading.", ("hs",)),
             L("All reading and grammar courses", KHAN, "https://www.khanacademy.org/ela", "Pick your grade.", ALL),
         ],
         practice=[]),
    dict(id="essays", group="read", title="Essay writing", bands=MSHS,
         blurb="A clear thesis, paragraphs that back it up, and citing your sources.",
         links=[
             L("Thesis statement tips", OWL, "https://owl.purdue.edu/owl/general_writing/the_writing_process/thesis_statement_tips.html", "How to write a strong, specific thesis."),
             L("Thesis statements", UNC, "https://writingcenter.unc.edu/tips-and-tools/thesis-statements/", "What a thesis does, with before-and-after examples."),
             L("Paragraphs", UNC, "https://writingcenter.unc.edu/tips-and-tools/paragraphs/", "Building a paragraph around one idea."),
             L("Argumentative essays", OWL, "https://owl.purdue.edu/owl/general_writing/academic_writing/essay_writing/argumentative_essays.html", "Structure of an argument essay."),
             L("Thesis, reasoning and evidence", OSX, "https://openstax.org/books/writing-guide/pages/10-3-glance-at-genre-thesis-reasoning-and-evidence", "From the free Writing Guide with Handbook.", ("hs",)),
             L("MLA citations overview", OWL, "https://owl.purdue.edu/owl/research_and_citation/mla_style/mla_formatting_and_style_guide/mla_formatting_and_style_guide.html", "How to cite in MLA style. Every Wysp result also has a Cite button."),
         ],
         practice=[]),
    dict(id="grammar", group="read", title="Grammar trouble spots", bands=ALL,
         blurb="Commas, its and it's, and their, there and they're.",
         links=[
             L("Commas: quick rules", OWL, "https://owl.purdue.edu/owl/general_writing/punctuation/commas/index.html", "The comma rules that matter most.", MSHS),
             L("Writing Guide handbook", OSX, "https://openstax.org/books/writing-guide/pages/handbook", "Grammar, punctuation and usage reference.", ("hs",)),
             L("Reading, grammar and vocab by grade", KHAN, "https://www.khanacademy.org/ela", "Grammar practice inside each grade's course.", ALL),
         ],
         practice=[]),
    # ---------------------------------------------------------------- science
    dict(id="chemistry", group="sci", title="Chemistry basics", bands=MSHS,
         blurb="Balancing chemical equations and reading the periodic table.",
         links=[
             L("Writing and balancing chemical equations", OSX, "https://openstax.org/books/chemistry-2e/pages/4-1-writing-and-balancing-chemical-equations", "From Chemistry 2e, with worked examples."),
             L("Balancing Chemical Equations", PHET, "https://phet.colorado.edu/en/simulations/balancing-chemical-equations", "Balance equations by trying, and see the atoms."),
             L("Balancing chemical equations (video)", KHAN, "https://www.khanacademy.org/science/chemistry/chemical-reactions-stoichiome/balancing-chemical-equations/v/balancing-chemical-equations-introduction", "A walk-through of the method."),
             L("Build an Atom", PHET, "https://phet.colorado.edu/en/simulations/build-an-atom", "Protons, neutrons and electrons, hands on."),
             L("Wysp's periodic table", "Wysp", "/search?q=periodic+table", "Tap any element for its facts."),
         ],
         practice=["balance"]),
    dict(id="physics", group="sci", title="Forces, speed and units", bands=ALL,
         blurb="Speed = distance ÷ time, force = mass × acceleration, and keeping units straight.",
         links=[
             L("Forces and Motion: Basics", PHET, "https://phet.colorado.edu/en/simulations/forces-and-motion-basics", "Push things and see what forces do.", ALL),
             L("Speed and velocity", OSX, "https://openstax.org/books/physics/pages/2-2-speed-and-velocity", "From the free high school Physics book.", MSHS),
             L("Force", OSX, "https://openstax.org/books/physics/pages/4-1-force", "Forces and free-body diagrams.", MSHS),
             L("Motion and forces", KHAN, "https://www.khanacademy.org/science/ms-physics/x1baed5db7c1bb50b:motion-and-forces", "Middle school physics unit.", MSHS),
             L("Wysp's unit converter", "Wysp", "/search?q=unit+converter", "Miles to km, minutes to hours and more.", ALL),
         ],
         practice=["speed", "force"]),
    dict(id="biology", group="sci", title="Cells and genetics", bands=ALL,
         blurb="Cell parts, traits, dominant and recessive genes, and Punnett squares.",
         links=[
             L("What are traits?", "Learn.Genetics, University of Utah", "https://learn.genetics.utah.edu/content/basics/traits/", "Traits, explained with pictures.", ALL),
             L("Basic genetics", "Learn.Genetics, University of Utah", "https://learn.genetics.utah.edu/content/basics/", "DNA, genes, and dominant and recessive traits.", MSHS),
             L("Middle school biology", KHAN, "https://www.khanacademy.org/science/ms-biology", "Cells, organisms and inheritance.", ("ms",)),
             L("High school biology", KHAN, "https://www.khanacademy.org/science/hs-bio", "From cells to organisms, and genetics.", ("hs",)),
             L("Characteristics and traits", OSX, "https://openstax.org/books/biology-2e/pages/12-2-characteristics-and-traits", "Mendel's experiments and Punnett squares, from Biology 2e.", ("hs",)),
             L("Punnett squares practice", KHAN, "https://www.khanacademy.org/science/biology/classical-genetics/punnett-squares", "More practice with feedback.", MSHS),
         ],
         practice=["punnett"]),
    dict(id="space", group="sci", title="Earth and space", bands=("k5",),
         blurb="Planets, weather, the Sun and the Moon.",
         links=[L("NASA Space Place", "NASA", "https://spaceplace.nasa.gov/", "Games, crafts and short articles from NASA for kids.", ("k5",))],
         practice=[]),
    # ---------------------------------------------------------------- study skills
    dict(id="studying", group="study", title="How to study", bands=ALL,
         blurb="Study methods that research shows work, note-taking, and getting ready for tests.",
         links=[
             L("Six strategies for effective learning", "The Learning Scientists", "https://learningscientists.org/downloadable-materials", "Free posters and guides on spaced practice, retrieval practice and more, by cognitive scientists.", ALL),
             L("Studying", OSX, "https://openstax.org/books/college-success/pages/6-2-studying", "From the free College Success book.", ("hs",)),
             L("Taking notes", OSX, "https://openstax.org/books/college-success/pages/5-3-taking-notes", "Note-taking methods compared.", ("hs",)),
             L("Test taking", OSX, "https://openstax.org/books/college-success/pages/6-3-test-taking", "Before, during and after a test.", MSHS),
         ],
         practice=[]),
    dict(id="research", group="study", title="Research skills", bands=MSHS,
         blurb="Judging whether a source is trustworthy, before you use it.",
         links=[
             L("SIFT: the four moves", "Mike Caulfield", "https://hapgood.us/2019/06/19/sift-the-four-moves/", "Stop, Investigate the source, Find better coverage, Trace claims."),
             L("Lateral reading vs. vertical reading", "Civic Online Reasoning", "https://cor.inquirygroup.org/curriculum/lessons/lateral-vs-vertical-reading", "How fact-checkers check a site: by leaving it."),
             L("Evaluating sources: where to begin", OWL, "https://owl.purdue.edu/owl/research_and_citation/conducting_research/evaluating_sources_of_information/where_to_begin.html", "Questions to ask about any source."),
             L("Evaluating digital sources", OWL, "https://owl.purdue.edu/owl/research_and_citation/conducting_research/evaluating_sources_of_information/evaluating_digital_sources.html", "Websites, social media and more."),
             L("Wysp's Scholar tab", "Wysp", "/search?q=&t=scholar", "Research papers from OpenAlex, PubMed and arXiv, each with a ready-made citation."),
         ],
         practice=[]),
    # ---------------------------------------------------------------- money (education, never advice; hidden on k5)
    dict(id="budget", group="money", title="Budgeting and saving", bands=MSHS,
         blurb="Where your money goes, and making a plan for it.",
         links=[
             L("MyMoney Five", "MyMoney.gov (US Treasury)", "https://www.mymoney.gov/mymoneyfive/", "Five basics: earn, save and invest, protect, spend, borrow."),
             L("Your Money, Your Goals toolkit", "Consumer Financial Protection Bureau", "https://www.consumerfinance.gov/consumer-tools/educator-tools/your-money-your-goals/toolkit/", "Worksheets for budgeting, saving and bills."),
             L("Savings goal calculator", "Investor.gov (SEC)", "https://www.investor.gov/financial-tools-calculators/calculators/savings-goal-calculator", "How much to save each month to reach a goal."),
             L("Money Smart", "FDIC", "https://www.fdic.gov/consumer-resource-center/teach-money-smart", "Free money lessons for young people and young adults."),
         ],
         practice=["budget"]),
    dict(id="credit", group="money", title="Credit and borrowing", bands=MSHS,
         blurb="What a credit report and credit score are, and how interest on debt works.",
         links=[
             L("Understand your credit score", "Consumer Financial Protection Bureau", "https://www.consumerfinance.gov/consumer-tools/credit-reports-and-scores/understand-your-credit-score/", "What goes into a score."),
             L("Credit report vs. credit score", "Consumer Financial Protection Bureau", "https://www.consumerfinance.gov/ask-cfpb/what-is-the-difference-between-a-credit-report-and-a-credit-score-en-2069/", "The difference, in plain words."),
             L("Credit key terms", "Consumer Financial Protection Bureau", "https://www.consumerfinance.gov/consumer-tools/credit-reports-and-scores/answers/key-terms/", "A glossary of credit words."),
         ],
         practice=[]),
    dict(id="taxes", group="money", title="Taxes and paychecks", bands=MSHS,
         blurb="Why your paycheck is smaller than your pay, and what the forms at a first job mean.",
         links=[
             L("Understanding Taxes (student site)", "IRS", "https://apps.irs.gov/app/understandingTaxes/student/index.jsp", "Free IRS lessons for students on taxes and paychecks."),
             L("About Form W-4", "IRS", "https://www.irs.gov/forms-pubs/about-form-w-4", "The form you fill in at a new job, which sets how much tax is withheld."),
         ],
         practice=[]),
    dict(id="investing", group="money", title="Investing basics", bands=MSHS,
         blurb="How investing works, and what the common words mean. Wysp never recommends any product, company or stock.",
         links=[
             L("Introduction to investing", "Investor.gov (SEC)", "https://www.investor.gov/introduction-investing", "The basics, from the US Securities and Exchange Commission."),
             L("Getting started as an investor", "FINRA", "https://www.finra.org/investors/insights/getting-started-investing", "Questions to think about first."),
             L("Investing glossary", "Investor.gov (SEC)", "https://www.investor.gov/introduction-investing/investing-basics/glossary", "Plain definitions of investing words."),
             L("Compound interest calculator", "Investor.gov (SEC)", "https://www.investor.gov/financial-tools-calculators/calculators/compound-interest-calculator", "The SEC's own calculator."),
         ],
         practice=["compound"]),
    dict(id="renting", group="money", title="Renting a place", bands=("hs",),
         blurb="Signs of a fake rental listing, and what to check before you pay.",
         links=[
             L("Rental listing scams", "Federal Trade Commission", "https://consumer.ftc.gov/articles/rental-listing-scams", "How the scams work and how to spot them.", ("hs",)),
             L("Back to college: renting a house or apartment", "Federal Trade Commission", "https://www.consumer.ftc.gov/consumer-alerts/2019/08/back-college-renting-house-or-apartment", "Tips for first-time renters.", ("hs",)),
         ],
         practice=[]),
    dict(id="scams", group="money", title="Avoiding scams", bands=MSHS,
         blurb="The signs that a call, text or offer is a scam.",
         links=[
             L("How to avoid a scam", "Federal Trade Commission", "https://consumer.ftc.gov/articles/how-avoid-scam", "The four signs of a scam."),
             L("Avoid investment fraud", "FINRA", "https://www.finra.org/investors/protect-your-money/avoid-fraud", "Spotting investment scams."),
             L("Watch for red flags", "FINRA", "https://www.finra.org/investors/protect-your-money/watch-red-flags", "Warning signs, such as promises of high returns with no risk."),
         ],
         practice=[]),
]

# Money words, explained neutrally in one line each, with the official page for the full definition.
MONEY_WORDS = [
    ("Compound interest", "Interest earned on your original money and also on the interest already added to it.",
     "Investor.gov", "https://www.investor.gov/introduction-investing/investing-basics/glossary/compound-interest"),
    ("Index fund", "A fund that tries to match the returns of a market index, such as a set list of large companies' stocks.",
     "Investor.gov", "https://www.investor.gov/introduction-investing/investing-basics/glossary/index-fund"),
    ("ETF (exchange-traded fund)", "A fund that holds many investments and is bought and sold on a stock exchange during the day, like a share of stock.",
     "Investor.gov", "https://www.investor.gov/introduction-investing/investing-basics/investment-products/mutual-funds-and-exchange-traded-2"),
    ("Roth IRA", "A retirement account paid into with money that has already been taxed. The IRS sets who can use one, how much can go in, and the rules for taking money out.",
     "IRS", "https://www.irs.gov/retirement-plans/roth-iras"),
    ("Credit score", "A number lenders use to estimate how likely you are to pay back money you borrow, worked out from your credit report.",
     "CFPB", "https://www.consumerfinance.gov/consumer-tools/credit-reports-and-scores/understand-your-credit-score/"),
]
NOT_ADVICE = "General education, not financial advice. Wysp doesn't recommend any product, company or investment."


# ============================================================ practice problems
# A problem is made from (kind, seed): the same seed always makes the same problem, so the
# answer can be checked from the link alone and the server keeps nothing.

def pn(n):
    """A number inside a calculation: negatives in brackets, so 3 − (−2) reads clearly."""
    return f"({n})" if n < 0 else str(n)


def frac_str(f):
    f = Fraction(f)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def mixed(f):
    f = Fraction(f)
    if f.denominator == 1 or abs(f) < 1:
        return frac_str(f)
    w = int(f)
    r = abs(f - w)
    return f"{w} {r.numerator}/{r.denominator}"


def num_str(x, places=2):
    """A tidy number: 12, 12.5, 3.14."""
    x = Fraction(x)
    if x.denominator == 1:
        return f"{x.numerator:,}"
    s = f"{float(x):,.{places}f}".rstrip("0").rstrip(".")
    return s


def parse_num(s, pct=False):
    """A typed answer as a Fraction: -3, 3/4, 1 3/4, 0.75, 75%, $1,200. None if it isn't a number."""
    s = (s or "").strip().lower().replace(",", "").replace("$", "").replace("−", "-").replace("–", "-")
    s = re.sub(r"(?<=[\d.%])\s*(?:degrees?|deg|°|cm²|cm³|m²|m³|units?|square \w+|cubic \w+|newtons?|kg|m/s²|m/s2|m/s|km/h|mph|miles?|km|meters?|metres?|hours?|hrs?|seconds?|secs?|minutes?|mins?|feet|ft|inches|cm|n|h|s|m)$", "", s)
    is_pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        m = re.fullmatch(r"(-?\d+)\s+(\d+)/(\d+)", s)
        if m:
            w, n, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            v = Fraction(abs(w) * d + n, d) * (-1 if w < 0 else 1)
        elif re.fullmatch(r"-?\d+/-?\d+", s):
            n, d = s.split("/")
            v = Fraction(int(n), int(d))
        elif re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", s):
            v = Fraction(s)
        else:
            return None
    except (ValueError, ZeroDivisionError):
        return None
    if is_pct and not pct:
        v /= 100
    return v


def _r(kind, seed):
    return random.Random(f"wysp-practice:{kind}:{seed}")


def sgn(n, first=False):
    """+ 5, − 5 for the middle of an expression."""
    if first:
        return f"−{abs(n)}" if n < 0 else f"{n}"
    return f"− {abs(n)}" if n < 0 else f"+ {n}"


def term(coef, var="x", first=False):
    if coef == 0:
        return ""
    c = "" if abs(coef) == 1 else str(abs(coef))
    if first:
        return f"{'−' if coef < 0 else ''}{c}{var}"
    return f"{'−' if coef < 0 else '+'} {c}{var}"


def lin_side(a, b):
    """ax + b as text."""
    t = term(a, first=True)
    return f"{t} {sgn(b)}" if b else t


# Each maker returns a dict: title, q (HTML), inputs [(name, label)], answer {name: Fraction or text},
# steps [HTML], plus optional "check" (a function) and "show" (the answer as text).

def mk_frac_add(rng, easy=False):
    if easy:
        d = rng.choice([3, 4, 5, 6, 8, 10, 12])
        a, c = rng.randint(1, d - 1), rng.randint(1, d - 1)
        b = d
    else:
        b, d = rng.sample([2, 3, 4, 5, 6, 8, 9, 10, 12], 2)
        a = rng.choice([n for n in range(1, b) if math.gcd(n, b) == 1])
        c = rng.choice([n for n in range(1, d) if math.gcd(n, d) == 1])
    x, y = Fraction(a, b), Fraction(c, d)
    op = "+"
    if rng.random() < 0.4 and x != y:
        op = "−"
        if x < y:
            a, b, c, d, x, y = c, d, a, b, y, x
    ans = x + y if op == "+" else x - y
    lcd = b * d // math.gcd(b, d)
    steps = []
    if b == d:
        top = a + c if op == "+" else a - c
        steps.append(f"The bottoms (denominators) are the same, {b}, so {'add' if op == '+' else 'subtract'} the tops: {a} {op} {c} = {top}. That gives {top}/{b}.")
        den = b
    else:
        steps.append(f"Find a common denominator: the smallest number both {b} and {d} go into is <b>{lcd}</b>.")
        na, nc = a * lcd // b, c * lcd // d
        steps.append(f"Rewrite each fraction over {lcd}: {a}/{b} = {na}/{lcd} (times {lcd // b} top and bottom), and {c}/{d} = {nc}/{lcd} (times {lcd // d}).")
        top = na + nc if op == "+" else na - nc
        steps.append(f"{'Add' if op == '+' else 'Subtract'} the tops: {na} {op} {nc} = {top}, so you get {top}/{lcd}.")
        den = lcd
    g = math.gcd(top, den)
    if top == 0:
        steps.append("That's <b>0</b>.")
    elif g > 1:
        steps.append(f"Simplify: divide the top and bottom by {g} to get <b>{frac_str(ans)}</b>.")
    else:
        steps.append(f"It can't be simplified, so the answer is <b>{frac_str(ans)}</b>.")
    if ans > 1 and ans.denominator != 1:
        steps.append(f"As a mixed number, that's {mixed(ans)}.")
    return dict(title="Add and subtract fractions", q=f"Work out <b>{a}/{b} {op} {c}/{d}</b>. Give your answer as a fraction in simplest form.",
                inputs=[("a", "Answer")], answer={"a": ans}, steps=steps, simplest=True, hint="Type a fraction like 5/6, or a whole number.")


def mk_frac_pct(rng, easy=False):
    q = rng.choice([2, 4, 5, 8, 10, 20, 25, 50])
    p = rng.randint(1, q - 1)
    while math.gcd(p, q) != 1 and q not in (10, 20, 50):
        p = rng.randint(1, q - 1)
    f = Fraction(p, q)
    dec = num_str(f, 4)
    pc = num_str(f * 100, 2)
    steps = [f"A fraction is a division: {p} ÷ {q} = <b>{dec}</b>.",
             f"To make a percent, multiply the decimal by 100 (move the point two places right): {dec} × 100 = <b>{pc}%</b>."]
    if 100 % q == 0:
        steps.append(f"Check another way: {p}/{q} = {p * (100 // q)}/100, and “out of 100” is what percent means.")
    return dict(title="Fractions to decimals and percents", q=f"Write <b>{p}/{q}</b> as a decimal and as a percent.",
                inputs=[("a", "Decimal"), ("b", "Percent")], answer={"a": f, "b": f * 100}, pct_fields=("b",), dec_fields=("a",), steps=steps,
                hint="For example 0.25 and 25%.")


def mk_pct_of(rng, easy=False):
    p = rng.choice([5, 10, 12, 15, 20, 25, 30, 40, 50, 60, 75, 80])
    n = rng.choice([20, 40, 60, 80, 120, 150, 200, 240, 300, 360, 400, 500, 640, 800])
    ans = Fraction(p * n, 100)
    steps = [f"“Percent” means “out of 100”, so {p}% = {p}/100 = {num_str(Fraction(p, 100), 2)}.",
             f"“Of” means multiply: {num_str(Fraction(p, 100), 2)} × {n} = <b>{num_str(ans)}</b>."]
    if p in (10, 20, 25, 50):
        steps.append(f"Shortcut: {p}% is 1/{100 // p}, so divide {n} by {100 // p}: {n} ÷ {100 // p} = {num_str(ans)}.")
    return dict(title="Percent of a number", q=f"What is <b>{p}% of {n}</b>?", inputs=[("a", "Answer")], answer={"a": ans}, steps=steps)


def mk_lin1(rng, easy=False):
    a = rng.choice([2, 3, 4, 5, 6, 7, 8, 9, -2, -3, -4, -5])
    x = rng.randint(-10, 12)
    b = rng.choice([n for n in range(-15, 16) if n])
    c = a * x + b
    steps = [f"Start: {lin_side(a, b)} = {c}",
             f"Undo the {'+ ' + str(b) if b > 0 else '− ' + str(-b)}: {'subtract' if b > 0 else 'add'} {abs(b)} on both sides. "
             f"{term(a, first=True)} = {c} {'−' if b > 0 else '+'} {abs(b)} = {c - b}",
             f"Undo the “times {a}”: divide both sides by {a}. x = {c - b} ÷ {a} = <b>{x}</b>",
             f"Check: {a} × {x} {sgn(b)} = {a * x} {sgn(b)} = {c}. ✓"]
    return dict(title="Two-step equations", q=f"Solve for x: <b>{lin_side(a, b)} = {c}</b>", inputs=[("a", "x =")], answer={"a": Fraction(x)}, steps=steps)


def mk_lin2(rng, easy=False):
    a, c = rng.sample([2, 3, 4, 5, 6, 7, 8, 9, -2, -3], 2)
    x = rng.randint(-9, 10)
    b = rng.choice([n for n in range(-12, 13) if n])
    d = a * x + b - c * x
    k = a - c
    steps = [f"Start: {lin_side(a, b)} = {lin_side(c, d) if d else term(c, first=True)}",
             f"Get the x terms on one side: {'subtract' if c > 0 else 'add'} {abs(c) if abs(c) != 1 else ''}x on both sides. {lin_side(k, b)} = {d}",
             f"{'Subtract' if b > 0 else 'Add'} {abs(b)} on both sides: {term(k, first=True)} = {d - b}",
             f"Divide both sides by {k}: x = {d - b} ÷ {k} = <b>{x}</b>",
             f"Check: left side {a}({x}) {sgn(b)} = {a * x + b}; right side {c}({x}) {sgn(d)} = {c * x + d}. Both match. ✓"]
    return dict(title="Variables on both sides", q=f"Solve for x: <b>{lin_side(a, b)} = {lin_side(c, d) if d else term(c, first=True)}</b>",
                inputs=[("a", "x =")], answer={"a": Fraction(x)}, steps=steps)


WORD = [
    ("A gym charges ${f} to join and ${r} a month. Someone has paid ${t} in all. How many months have they paid for?", "months", "{f} + {r}m = {t}", "m"),
    ("A taxi charges ${f} to start and ${r} for each mile. A ride costs ${t}. How many miles long was the ride?", "miles", "{f} + {r}m = {t}", "m"),
    ("A student has ${f} saved and adds ${r} every week. After how many weeks will they have ${t}?", "weeks", "{f} + {r}w = {t}", "w"),
    ("A plant is {f} cm tall and grows {r} cm a week. After how many weeks will it be {t} cm tall?", "weeks", "{f} + {r}w = {t}", "w"),
    ("A phone plan costs ${f} a month plus ${r} for each gigabyte of data. One month's bill is ${t}. How many gigabytes were used?", "gigabytes", "{f} + {r}g = {t}", "g"),
    ("A pool holds {f} liters of water and is filled at {r} liters a minute. After how many minutes will it hold {t} liters?", "minutes", "{f} + {r}t = {t2}", "t"),
]


def mk_word(rng, easy=False):
    i = rng.randrange(len(WORD) + 1)
    if i == len(WORD):      # the sum and difference of two numbers
        small = rng.randint(4, 40)
        diff = rng.randint(2, 20)
        s = 2 * small + diff
        steps = [f"Let the smaller number be n. The larger number is n + {diff}.",
                 f"They add up to {s}: n + (n + {diff}) = {s}, so 2n + {diff} = {s}.",
                 f"Subtract {diff}: 2n = {s - diff}. Divide by 2: n = <b>{small}</b>.",
                 f"Check: {small} + {small + diff} = {s}, and {small + diff} is {diff} more than {small}. ✓"]
        return dict(title="Word problems", q=f"Two numbers add up to <b>{s}</b>. One is <b>{diff}</b> more than the other. What is the smaller number?",
                    inputs=[("a", "Smaller number")], answer={"a": Fraction(small)}, steps=steps)
    text, unit, eq, v = WORD[i]
    f = rng.choice([10, 15, 20, 25, 30, 40, 50, 60])
    r = rng.choice([2, 3, 4, 5, 6, 8, 10, 12, 15])
    n = rng.randint(3, 14)
    t = f + r * n
    q = text.format(f=f, r=r, t=t)
    eqs = eq.format(f=f, r=r, t=t, t2=t)
    steps = [f"Let {v} be the number of {unit}. The fixed amount is {f}, and {r} is added for each one, so the equation is <b>{eqs}</b>.",
             f"Subtract {f} from both sides: {r}{v} = {t - f}.",
             f"Divide both sides by {r}: {v} = {t - f} ÷ {r} = <b>{n}</b> {unit}.",
             f"Check: {f} + {r} × {n} = {f} + {r * n} = {t}. ✓"]
    return dict(title="Word problems", q=e(q), inputs=[("a", unit.capitalize())], answer={"a": Fraction(n)}, steps=steps)


def mk_slope(rng, easy=False):
    while True:
        x1, x2 = rng.sample(range(-8, 9), 2)
        y1, y2 = rng.randint(-8, 8), rng.randint(-8, 8)
        if (x1, y1) != (x2, y2):
            break
    m = Fraction(y2 - y1, x2 - x1)
    steps = [f"Slope = rise ÷ run = (y₂ − y₁) ÷ (x₂ − x₁).",
             f"Rise: {pn(y2)} − {pn(y1)} = {y2 - y1}.  Run: {pn(x2)} − {pn(x1)} = {x2 - x1}.",
             f"Slope = {y2 - y1}/{x2 - x1} = <b>{frac_str(m)}</b>" + (" (simplified)" if (y2 - y1) != m.numerator or (x2 - x1) != m.denominator else "") + ".",
             ("A slope of 0 means the line is flat." if m == 0 else
              f"The slope is {'positive, so the line goes up' if m > 0 else 'negative, so the line goes down'} from left to right.")]
    return dict(title="Slope from two points", q=f"Find the slope of the line through <b>({x1}, {y1})</b> and <b>({x2}, {y2})</b>.",
                inputs=[("a", "Slope")], answer={"a": m}, steps=steps, simplest=True, hint="A whole number or a fraction like −3/4.")


def poly(b, c):
    s = "x²"
    if b:
        s += f" {term(b)}"
    if c:
        s += f" {sgn(c)}"
    return s


def mk_factor(rng, easy=False):
    p = rng.choice([n for n in range(-9, 10) if n])
    q = rng.choice([n for n in range(-9, 10) if n])
    b, c = p + q, p * q
    pairs = sorted({tuple(sorted((i, c // i))) for i in range(-abs(c), abs(c) + 1) if i and c % i == 0})
    listed = ", ".join(f"{i} and {j}" for i, j in pairs[:8])
    br = lambda n: f"(x {sgn(n)})"
    steps = [f"Look for two numbers that <b>multiply</b> to {c} and <b>add</b> to {b}.",
             f"Pairs that multiply to {c}: {listed}{'…' if len(pairs) > 8 else ''}.",
             f"{p} and {q} add to {b}. ✓",
             f"So {poly(b, c)} = <b>{br(p)}{br(q)}</b>.",
             f"Check by multiplying out: x² {term(q)} {term(p)} {sgn(c)} = {poly(b, c)}. ✓".replace("+ 1x", "+ x").replace("− 1x", "− x")]
    return dict(title="Factoring x² + bx + c", q=f"Factor <b>{poly(b, c)}</b> as (x + m)(x + n). Find m and n.",
                inputs=[("a", "m"), ("b", "n")], answer={"a": Fraction(p), "b": Fraction(q)}, any_order=True, steps=steps,
                hint="Either order is fine. Negative numbers are fine, for example −3.")


def mk_area(rng, easy=False):
    shapes = ["rect", "perim"] if easy else ["rect", "tri", "circle", "trap"]
    s = rng.choice(shapes)
    if s in ("rect", "perim"):
        w, h = rng.randint(2, 15 if easy else 25), rng.randint(2, 12 if easy else 20)
        if s == "perim":
            ans = 2 * (w + h)
            steps = [f"Perimeter is the distance all the way around: add all four sides.",
                     f"{w} + {h} + {w} + {h} = <b>{ans}</b> cm. (Or 2 × ({w} + {h}) = {ans}.)"]
            return dict(title="Perimeter", q=f"A rectangle is <b>{w} cm</b> long and <b>{h} cm</b> wide. What is its perimeter?",
                        inputs=[("a", "Perimeter (cm)")], answer={"a": Fraction(ans)}, steps=steps)
        steps = [f"Area of a rectangle = length × width.", f"{w} × {h} = <b>{w * h}</b> square cm (cm²)."]
        return dict(title="Area", q=f"A rectangle is <b>{w} cm</b> long and <b>{h} cm</b> wide. What is its area?",
                    inputs=[("a", "Area (cm²)")], answer={"a": Fraction(w * h)}, steps=steps)
    if s == "tri":
        b, h = rng.randint(3, 24), rng.randint(2, 20)
        ans = Fraction(b * h, 2)
        steps = ["Area of a triangle = ½ × base × height.", f"½ × {b} × {h} = {b * h} ÷ 2 = <b>{num_str(ans)}</b> cm²."]
        return dict(title="Area", q=f"A triangle has a base of <b>{b} cm</b> and a height of <b>{h} cm</b>. What is its area?",
                    inputs=[("a", "Area (cm²)")], answer={"a": ans}, steps=steps)
    if s == "trap":
        a, b, h = rng.randint(3, 15), rng.randint(4, 20), rng.randint(2, 12)
        ans = Fraction((a + b) * h, 2)
        steps = ["Area of a trapezoid = ½ × (top + bottom) × height.", f"½ × ({a} + {b}) × {h} = ½ × {a + b} × {h} = <b>{num_str(ans)}</b> cm²."]
        return dict(title="Area", q=f"A trapezoid has parallel sides of <b>{a} cm</b> and <b>{b} cm</b>, and a height of <b>{h} cm</b>. What is its area?",
                    inputs=[("a", "Area (cm²)")], answer={"a": ans}, steps=steps)
    r = rng.randint(2, 15)
    diam = rng.random() < 0.4
    val = math.pi * r * r
    steps = ([f"The radius is half the diameter: {2 * r} ÷ 2 = {r} cm."] if diam else []) + [
        "Area of a circle = π × radius².", f"π × {r}² = π × {r * r} = {r * r}π ≈ <b>{val:.1f}</b> cm²."]
    return dict(title="Area", q=f"A circle has a {'diameter' if diam else 'radius'} of <b>{2 * r if diam else r} cm</b>. What is its area? Round to the nearest tenth.",
                inputs=[("a", "Area (cm²)")], answer={"a": val}, tol=0.06 + val * 0.002, show=f"{val:.1f}", steps=steps, hint="Use the π key or 3.14159.")


def mk_volume(rng, easy=False):
    if rng.random() < 0.55:
        l, w, h = rng.randint(2, 15), rng.randint(2, 12), rng.randint(2, 10)
        steps = ["Volume of a box (rectangular prism) = length × width × height.", f"{l} × {w} × {h} = <b>{l * w * h}</b> cm³."]
        return dict(title="Volume", q=f"A box is <b>{l} cm</b> long, <b>{w} cm</b> wide and <b>{h} cm</b> tall. What is its volume?",
                    inputs=[("a", "Volume (cm³)")], answer={"a": Fraction(l * w * h)}, steps=steps)
    r, h = rng.randint(2, 10), rng.randint(2, 20)
    val = math.pi * r * r * h
    steps = ["Volume of a cylinder = π × radius² × height.", f"π × {r}² × {h} = π × {r * r} × {h} = {r * r * h}π ≈ <b>{val:.1f}</b> cm³."]
    return dict(title="Volume", q=f"A cylinder has a radius of <b>{r} cm</b> and a height of <b>{h} cm</b>. What is its volume? Round to the nearest tenth.",
                inputs=[("a", "Volume (cm³)")], answer={"a": val}, tol=0.06 + val * 0.002, show=f"{val:.1f}", steps=steps, hint="Use the π key or 3.14159.")


def mk_angles(rng, easy=False):
    k = rng.choice(["comp", "supp", "tri", "vert"])
    if k == "comp":
        a = rng.randint(8, 82)
        return dict(title="Angles", q=f"Two angles are <b>complementary</b>. One is <b>{a}°</b>. What is the other?",
                    inputs=[("a", "Angle (°)")], answer={"a": Fraction(90 - a)},
                    steps=["Complementary angles add up to 90°.", f"90° − {a}° = <b>{90 - a}°</b>."])
    if k == "supp":
        a = rng.randint(12, 168)
        return dict(title="Angles", q=f"Two angles are <b>supplementary</b>. One is <b>{a}°</b>. What is the other?",
                    inputs=[("a", "Angle (°)")], answer={"a": Fraction(180 - a)},
                    steps=["Supplementary angles add up to 180° (a straight line).", f"180° − {a}° = <b>{180 - a}°</b>."])
    if k == "tri":
        a = rng.randint(20, 100)
        b = rng.randint(15, 160 - a)
        return dict(title="Angles", q=f"Two angles of a triangle are <b>{a}°</b> and <b>{b}°</b>. What is the third angle?",
                    inputs=[("a", "Angle (°)")], answer={"a": Fraction(180 - a - b)},
                    steps=["The three angles of any triangle add up to 180°.", f"{a}° + {b}° = {a + b}°.", f"180° − {a + b}° = <b>{180 - a - b}°</b>."])
    a = rng.randint(20, 160)
    return dict(title="Angles", q=f"Two straight lines cross. One of the four angles is <b>{a}°</b>. What is the angle <b>vertically opposite</b> it, and what is the angle <b>next to</b> it?",
                inputs=[("a", "Opposite (°)"), ("b", "Next to it (°)")], answer={"a": Fraction(a), "b": Fraction(180 - a)},
                steps=["Vertically opposite angles are equal, so the opposite angle is <b>" + str(a) + "°</b>.",
                       f"Angles next to each other on a straight line add up to 180°, so the one beside it is 180° − {a}° = <b>{180 - a}°</b>."])


TRIPLES = [(3, 4, 5), (5, 12, 13), (8, 15, 17), (7, 24, 25), (20, 21, 29), (9, 40, 41), (12, 35, 37)]


def mk_pythag(rng, easy=False):
    a, b, c = rng.choice(TRIPLES)
    k = rng.choice([1, 1, 2, 3]) if c < 20 else 1
    a, b, c = a * k, b * k, c * k
    if rng.random() < 0.5:
        steps = ["For a right triangle, a² + b² = c², where c is the hypotenuse (the longest side, across from the right angle).",
                 f"{a}² + {b}² = {a * a} + {b * b} = {c * c}.", f"c = √{c * c} = <b>{c}</b>."]
        return dict(title="The Pythagorean theorem", q=f"A right triangle has legs of <b>{a}</b> and <b>{b}</b>. How long is the hypotenuse?",
                    inputs=[("a", "Hypotenuse")], answer={"a": Fraction(c)}, steps=steps)
    steps = ["For a right triangle, a² + b² = c², where c is the hypotenuse.", f"Put in what you know: {a}² + b² = {c}², so {a * a} + b² = {c * c}.",
             f"Subtract {a * a}: b² = {c * c - a * a}.", f"b = √{c * c - a * a} = <b>{b}</b>."]
    return dict(title="The Pythagorean theorem", q=f"A right triangle has a hypotenuse of <b>{c}</b> and one leg of <b>{a}</b>. How long is the other leg?",
                inputs=[("a", "Other leg")], answer={"a": Fraction(b)}, steps=steps)


def mk_stats(rng, easy=False):
    n = rng.randint(5, 7)
    k = rng.choice(["mean", "median", "mode", "range"])
    xs = [rng.randint(1, 20) for _ in range(n)]
    if k == "mean":
        r = sum(xs) % n
        if r:
            xs[-1] += n - r
    if k == "mode":
        xs[rng.randrange(n)] = xs[0]
        cnt = {x: xs.count(x) for x in xs}
        top = max(cnt.values())
        while list(cnt.values()).count(top) > 1:
            xs.append(xs[0])
            cnt = {x: xs.count(x) for x in xs}
            top = max(cnt.values())
    srt = sorted(xs)
    shown = ", ".join(map(str, xs))
    if k == "mean":
        s = sum(xs)
        ans = Fraction(s, len(xs))
        steps = [f"Add them up: {' + '.join(map(str, xs))} = {s}.", f"Divide by how many there are ({len(xs)}): {s} ÷ {len(xs)} = <b>{num_str(ans)}</b>."]
    elif k == "median":
        m = len(srt)
        if m % 2:
            ans = Fraction(srt[m // 2])
            steps = [f"Put them in order: {', '.join(map(str, srt))}.", f"There are {m} numbers, so the median is the middle one, number {m // 2 + 1}: <b>{num_str(ans)}</b>."]
        else:
            lo, hi = srt[m // 2 - 1], srt[m // 2]
            ans = Fraction(lo + hi, 2)
            steps = [f"Put them in order: {', '.join(map(str, srt))}.", f"There are {m} numbers (even), so take the two in the middle, {lo} and {hi}.",
                     f"Their mean: ({lo} + {hi}) ÷ 2 = <b>{num_str(ans)}</b>."]
    elif k == "mode":
        cnt = {x: xs.count(x) for x in xs}
        mo = max(cnt, key=cnt.get)
        ans = Fraction(mo)
        steps = [f"Put them in order: {', '.join(map(str, srt))}.", f"The mode is the number that appears most often: {mo} appears {cnt[mo]} times, so the mode is <b>{mo}</b>."]
    else:
        ans = Fraction(srt[-1] - srt[0])
        steps = [f"The range is the biggest minus the smallest.", f"Biggest {srt[-1]}, smallest {srt[0]}: {srt[-1]} − {srt[0]} = <b>{num_str(ans)}</b>."]
    names = {"mean": "mean (average)", "median": "median", "mode": "mode", "range": "range"}
    return dict(title="Mean, median, mode and range", q=f"Find the <b>{names[k]}</b> of: {shown}", inputs=[("a", k.capitalize())], answer={"a": ans}, steps=steps)


# ---------------------------------------------------------------- chemistry: balancing
# Each: (reactants, products, smallest whole-number coefficients). Checked by counting atoms (tests do too).
REACTIONS = [
    (["H2", "O2"], ["H2O"], [2, 1, 2]),
    (["N2", "H2"], ["NH3"], [1, 3, 2]),
    (["Na", "Cl2"], ["NaCl"], [2, 1, 2]),
    (["Mg", "O2"], ["MgO"], [2, 1, 2]),
    (["CH4", "O2"], ["CO2", "H2O"], [1, 2, 1, 2]),
    (["Fe", "O2"], ["Fe2O3"], [4, 3, 2]),
    (["Al", "O2"], ["Al2O3"], [4, 3, 2]),
    (["C3H8", "O2"], ["CO2", "H2O"], [1, 5, 3, 4]),
    (["Mg", "HCl"], ["MgCl2", "H2"], [1, 2, 1, 1]),
    (["Zn", "HCl"], ["ZnCl2", "H2"], [1, 2, 1, 1]),
    (["KClO3"], ["KCl", "O2"], [2, 2, 3]),
    (["H2O2"], ["H2O", "O2"], [2, 2, 1]),
    (["C6H12O6", "O2"], ["CO2", "H2O"], [1, 6, 6, 6]),
    (["Fe", "Cl2"], ["FeCl3"], [2, 3, 2]),
    (["CaCO3"], ["CaO", "CO2"], [1, 1, 1]),
    (["P4", "O2"], ["P4O10"], [1, 5, 1]),
    (["Al", "HCl"], ["AlCl3", "H2"], [2, 6, 2, 3]),
    (["Cu", "AgNO3"], ["Cu(NO3)2", "Ag"], [1, 2, 1, 2]),
    (["C2H6", "O2"], ["CO2", "H2O"], [2, 7, 4, 6]),
    (["Na", "H2O"], ["NaOH", "H2"], [2, 2, 2, 1]),
    (["N2", "O2"], ["NO2"], [1, 2, 2]),
    (["SO2", "O2"], ["SO3"], [2, 1, 2]),
]


def atoms(formula):
    """Atom counts in a formula such as Cu(NO3)2."""
    def group(s, i):
        out = {}
        while i < len(s):
            ch = s[i]
            if ch == "(":
                inner, i = group(s, i + 1)
                m = re.match(r"\d*", s[i:])
                k = int(m.group(0) or 1)
                i += len(m.group(0))
                for el, n in inner.items():
                    out[el] = out.get(el, 0) + n * k
            elif ch == ")":
                return out, i + 1
            else:
                m = re.match(r"([A-Z][a-z]?)(\d*)", s[i:])
                if not m:
                    raise ValueError(formula)
                out[m.group(1)] = out.get(m.group(1), 0) + int(m.group(2) or 1)
                i += len(m.group(0))
        return out, i
    return group(formula, 0)[0]


def side_counts(formulas, coefs):
    tot = {}
    for f, c in zip(formulas, coefs):
        for el, n in atoms(f).items():
            tot[el] = tot.get(el, 0) + n * c
    return tot


def sub_html(f):
    return re.sub(r"(\d+)", r"<sub>\1</sub>", e(f))


def mk_balance(rng, easy=False):
    lhs, rhs, co = rng.choice(REACTIONS)
    species = lhs + rhs
    names = [f"c{i}" for i in range(len(species))]
    unbal = " + ".join(f"__ {sub_html(f)}" for f in lhs) + " → " + " + ".join(f"__ {sub_html(f)}" for f in rhs)
    good = " + ".join(f"{'' if c == 1 else c}{sub_html(f)}" for f, c in zip(lhs, co[:len(lhs)])) + " → " + \
        " + ".join(f"{'' if c == 1 else c}{sub_html(f)}" for f, c in zip(rhs, co[len(lhs):]))
    L_, R_ = side_counts(lhs, co[:len(lhs)]), side_counts(rhs, co[len(lhs):])
    rows = "".join(f"<tr><td>{el}</td><td>{L_[el]}</td><td>{R_[el]}</td></tr>" for el in sorted(L_))
    steps = ["Count each kind of atom on both sides. You may only change the big numbers in front (coefficients), never the small ones in a formula.",
             "Start with the element that appears in the fewest formulas, and leave H and O (or a lone element like O₂) for last.",
             f"Balanced: <b>{good}</b>",
             f'<table class="st-tab"><tr><th>Atom</th><th>Left</th><th>Right</th></tr>{rows}</table>']

    def check(form):
        vals = []
        for n in names:
            v = parse_num(form.get(n, "") or "1")
            if v is None or v.denominator != 1 or v <= 0:
                return False, "Each box needs a whole number, 1 or more. A blank box counts as 1."
            vals.append(int(v))
        Lc, Rc = side_counts(lhs, vals[:len(lhs)]), side_counts(rhs, vals[len(lhs):])
        if Lc != Rc:
            off = [el for el in sorted(set(Lc) | set(Rc)) if Lc.get(el, 0) != Rc.get(el, 0)]
            return False, "Not balanced yet: " + ", ".join(f"{el} has {Lc.get(el, 0)} on the left and {Rc.get(el, 0)} on the right" for el in off) + "."
        g = 0
        for v in vals:
            g = math.gcd(g, v)
        if g > 1:
            return True, f"Balanced! You can divide every number by {g} to get the smallest whole numbers."
        return True, ""
    inputs = [(n, f) for n, f in zip(names, species)]
    return dict(title="Balancing chemical equations", q=f"Balance: <span class=\"st-eq\">{unbal}</span>", inputs=inputs, check=check,
                show=good, steps=steps, chem=True, lhs_n=len(lhs), hint="Type the number for each blank. Leave a box empty for 1.")


def mk_speed(rng, easy=False):
    k = rng.choice(["s", "d", "t"])
    unit = rng.choice([("km", "km/h", "hours"), ("miles", "mph", "hours"), ("m", "m/s", "seconds")])
    s = rng.choice([4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 45, 50, 60, 75, 80])
    t = rng.choice([2, 3, 4, 5, 6, 8, 10])
    d = s * t
    if k == "s":
        return dict(title="Speed, distance and time", q=f"Something travels <b>{d} {unit[0]}</b> in <b>{t} {unit[2]}</b>. What is its average speed in {unit[1]}?",
                    inputs=[("a", f"Speed ({unit[1]})")], answer={"a": Fraction(s)},
                    steps=["Speed = distance ÷ time.", f"{d} {unit[0]} ÷ {t} {unit[2]} = <b>{s} {unit[1]}</b>."])
    if k == "d":
        return dict(title="Speed, distance and time", q=f"Something moves at <b>{s} {unit[1]}</b> for <b>{t} {unit[2]}</b>. How far does it go, in {unit[0]}?",
                    inputs=[("a", f"Distance ({unit[0]})")], answer={"a": Fraction(d)},
                    steps=["Distance = speed × time.", f"{s} {unit[1]} × {t} {unit[2]} = <b>{d} {unit[0]}</b>."])
    return dict(title="Speed, distance and time", q=f"How long does it take to go <b>{d} {unit[0]}</b> at <b>{s} {unit[1]}</b>? Answer in {unit[2]}.",
                inputs=[("a", f"Time ({unit[2]})")], answer={"a": Fraction(t)},
                steps=["Time = distance ÷ speed.", f"{d} {unit[0]} ÷ {s} {unit[1]} = <b>{t} {unit[2]}</b>."])


def mk_force(rng, easy=False):
    k = rng.choice(["F", "m", "a"])
    m = rng.choice([2, 3, 4, 5, 8, 10, 12, 15, 20, 25, 50, 60, 80, 100])
    a = rng.choice([2, 3, 4, 5, 6, 8, 10])
    F = m * a
    if k == "F":
        return dict(title="Force = mass × acceleration", q=f"A <b>{m} kg</b> cart speeds up at <b>{a} m/s²</b>. What net force is acting on it, in newtons (N)?",
                    inputs=[("a", "Force (N)")], answer={"a": Fraction(F)},
                    steps=["Newton's second law: force = mass × acceleration (F = ma).", f"{m} kg × {a} m/s² = <b>{F} N</b>."])
    if k == "a":
        return dict(title="Force = mass × acceleration", q=f"A net force of <b>{F} N</b> pushes a <b>{m} kg</b> object. What is its acceleration in m/s²?",
                    inputs=[("a", "Acceleration (m/s²)")], answer={"a": Fraction(a)},
                    steps=["F = ma, so acceleration = force ÷ mass.", f"{F} N ÷ {m} kg = <b>{a} m/s²</b>."])
    return dict(title="Force = mass × acceleration", q=f"A net force of <b>{F} N</b> gives an object an acceleration of <b>{a} m/s²</b>. What is its mass in kg?",
                inputs=[("a", "Mass (kg)")], answer={"a": Fraction(m)},
                steps=["F = ma, so mass = force ÷ acceleration.", f"{F} N ÷ {a} m/s² = <b>{m} kg</b>."])


PEA_TRAITS = [("T", "tall", "short", "plant height in pea plants"), ("P", "purple flowers", "white flowers", "flower color in pea plants"),
              ("R", "round seeds", "wrinkled seeds", "seed shape in pea plants"), ("Y", "yellow seeds", "green seeds", "seed color in pea plants")]


def mk_punnett(rng, easy=False):
    A, dom, rec, what = rng.choice(PEA_TRAITS)
    a = A.lower()
    g = lambda: rng.choice([A + A, A + a, A + a, a + a])
    p1, p2 = g(), g()
    if p1 == p2 == A + A or (p1 == A + A and p2 == A + A):
        p2 = A + a
    kids = [x + y for x in p1 for y in p2]
    norm = lambda k: "".join(sorted(k, key=lambda ch: (ch.islower(), ch)))
    kids = [norm(k) for k in kids]
    ask = rng.choice(["rec", "dom", "het"])
    if ask == "rec":
        n = sum(1 for k in kids if k == a + a)
        qtxt = f"What fraction of the offspring are expected to have <b>{rec}</b>?"
    elif ask == "dom":
        n = sum(1 for k in kids if A in k)
        qtxt = f"What fraction of the offspring are expected to have <b>{dom}</b>?"
    else:
        n = sum(1 for k in kids if k == A + a)
        qtxt = f"What fraction of the offspring are expected to be <b>heterozygous</b> ({A}{a})?"
    ans = Fraction(n, 4)
    grid = (f'<table class="st-tab st-pun"><tr><th></th><th>{p2[0]}</th><th>{p2[1]}</th></tr>'
            f'<tr><th>{p1[0]}</th><td>{kids[0]}</td><td>{kids[1]}</td></tr><tr><th>{p1[1]}</th><td>{kids[2]}</td><td>{kids[3]}</td></tr></table>')
    steps = [f"Put one parent's two letters across the top ({p2[0]}, {p2[1]}) and the other's down the side ({p1[0]}, {p1[1]}).",
             "Fill each box with one letter from its row and one from its column:" + grid,
             f"{A} is dominant, so any box with a capital {A} shows {dom}; only {a}{a} shows {rec}. {A}{a} is heterozygous (one of each).",
             f"{n} of the 4 boxes match, so the answer is {n}/4 = <b>{frac_str(ans)}</b> ({num_str(ans * 100)}%)."]
    return dict(title="Punnett squares", q=f"In pea plants, the allele for <b>{dom}</b> ({A}) is dominant over the allele for <b>{rec}</b> ({a}). Two parents, <b>{p1}</b> and <b>{p2}</b>, are crossed. {qtxt}",
                inputs=[("a", "Fraction or percent")], answer={"a": ans}, percent_ok=True, steps=steps, hint="For example 1/4 or 25%.")


def mk_times(rng, easy=True):
    a, b = rng.randint(2, 12), rng.randint(2, 12)
    steps = [f"{a} × {b} means {b} groups of {a}" + (f": {' + '.join([str(a)] * b)} = <b>{a * b}</b>." if b <= 6 else f". Count by {a}s {b} times to get <b>{a * b}</b>."),
             f"Turn it around to check: {b} × {a} is the same, {a * b}."]
    return dict(title="Times tables", q=f"What is <b>{a} × {b}</b>?", inputs=[("a", "Answer")], answer={"a": Fraction(a * b)}, steps=steps)


KINDS = {
    "frac_add": ("Add fractions", mk_frac_add, ALL),
    "frac_pct": ("Fraction to decimal and percent", mk_frac_pct, MSHS),
    "pct_of": ("Percent of a number", mk_pct_of, MSHS),
    "lin1": ("Two-step equations", mk_lin1, MSHS),
    "lin2": ("Variables on both sides", mk_lin2, MSHS),
    "word": ("Word problems", mk_word, MSHS),
    "slope": ("Slope from two points", mk_slope, MSHS),
    "factor": ("Factor x² + bx + c", mk_factor, ("hs",)),
    "area": ("Area and perimeter", mk_area, ALL),
    "volume": ("Volume", mk_volume, MSHS),
    "angles": ("Angles", mk_angles, MSHS),
    "pythag": ("Pythagorean theorem", mk_pythag, MSHS),
    "stats": ("Mean, median, mode, range", mk_stats, MSHS),
    "balance": ("Balance an equation", mk_balance, MSHS),
    "speed": ("Speed, distance, time", mk_speed, MSHS),
    "force": ("Force = mass × acceleration", mk_force, MSHS),
    "punnett": ("Punnett squares", mk_punnett, MSHS),
    "times": ("Times tables", mk_times, ("k5",)),
}
CALCS = {"compound": "Compound interest calculator", "budget": "Budget split calculator"}
TOPICS[0]["practice"] = ["times", "frac_add", "frac_pct", "pct_of"]   # times tables show on k5 only (see band filter)


def make(kind, seed, band=""):
    title, fn, _ = KINDS[kind]
    p = fn(_r(kind, seed), easy=(band == "k5"))
    p["kind"] = kind
    return p


def check(p, form):
    """(right, message) for the typed answers in form."""
    if p.get("check"):
        return p["check"](form)
    got = {}
    for name, _ in p["inputs"]:
        v = parse_num(form.get(name, ""), pct=name in p.get("pct_fields", ()))
        if v is None:
            return False, "Type a number in each box" + (f" ({p['hint']})" if p.get("hint") else ".")
        if p.get("percent_ok") and "%" in form.get(name, ""):
            pass
        elif p.get("percent_ok") and v > 1:
            v = v / 100          # "25" on a fraction-or-percent question means 25%
        got[name] = v
    want = p["answer"]
    if p.get("any_order"):
        ok = sorted(got.values()) == sorted(want.values())
    elif p.get("tol") is not None:
        ok = all(abs(float(got[k]) - float(want[k])) <= p["tol"] for k in want)
    else:
        ok = all(got[k] == want[k] for k in want)
    if not ok:
        return False, ""
    if p.get("simplest"):
        raw = form.get("a", "").strip().replace(" ", "")
        m = re.fullmatch(r"-?(\d+)/(\d+)", raw)
        if m and math.gcd(int(m.group(1)), int(m.group(2))) > 1:
            return True, f"Right! It can be simplified to {frac_str(want['a'])}."
    return True, ""


def answer_text(p):
    if p.get("show"):
        return p["show"]
    parts = []
    for name, label in p["inputs"]:
        v = p["answer"][name]
        if name in p.get("dec_fields", ()):
            parts.append(f"{label}: {num_str(v, 4)}")
        elif name in p.get("pct_fields", ()):
            parts.append(f"{label}: {num_str(v, 2)}%")
        elif isinstance(v, Fraction) and v.denominator != 1:
            parts.append(f"{label}: {frac_str(v)}" + (f" ({num_str(v, 4)})" if v.denominator in (2, 4, 5, 8, 10, 20, 25) else ""))
        else:
            parts.append(f"{label} {num_str(v)}" if label.endswith("=") else f"{label}: {num_str(v)}")
    return "; ".join(parts)


# ============================================================ money calculators

def compound(start, monthly, rate, years):
    """Balance year by year with monthly compounding and deposits at the end of each month."""
    bal, put = start, start
    rows = []
    r = rate / 100 / 12
    for y in range(1, years + 1):
        for _ in range(12):
            bal = bal * (1 + r) + monthly
            put += monthly
        rows.append((y, put, bal))
    return rows


def money_num(s, lo, hi, default):
    v = parse_num(s or "", pct=True)
    if v is None:
        return default
    return max(lo, min(hi, float(v)))


def money_fmt(x):
    return f"${x:,.2f}"


def compound_html(qs, base="/students"):
    g = lambda k: (qs.get(k) or [""])[0]
    start = money_num(g("p"), 0, 10_000_000, 1000)
    monthly = money_num(g("m"), 0, 1_000_000, 50)
    rate = money_num(g("r"), 0, 50, 5)
    years = int(money_num(g("y"), 1, 60, 10))
    rows = compound(start, monthly, rate, years)
    put, bal = rows[-1][1], rows[-1][2]
    table = "".join(f"<tr><td>{y}</td><td>{money_fmt(p)}</td><td>{money_fmt(b)}</td><td>{money_fmt(b - p)}</td></tr>" for y, p, b in rows)
    v = lambda x: f"{x:g}"
    return f"""<section class="st-calc" id="compound"><h3>Compound interest calculator</h3>
<form method="get" action="{base}#compound" class="st-form"><input type="hidden" name="calc" value="compound">
<label>Starting amount ($)<input name="p" value="{v(start)}" inputmode="decimal"></label>
<label>Added each month ($)<input name="m" value="{v(monthly)}" inputmode="decimal"></label>
<label>Yearly interest rate (%)<input name="r" value="{v(rate)}" inputmode="decimal"></label>
<label>Years<input name="y" value="{years}" inputmode="numeric"></label>
<button>Work it out</button></form>
<p class="st-big">After {years} year{"s" if years != 1 else ""}: <b>{money_fmt(bal)}</b></p>
<p>You put in {money_fmt(put)}; interest added {money_fmt(bal - put)}.</p>
<details><summary>Year by year</summary><table class="st-tab st-money"><tr><th>Year</th><th>Put in</th><th>Balance</th><th>Interest so far</th></tr>{table}</table></details>
<p class="muted small">How it's worked out: the yearly rate is split into 12 monthly rates of {v(round(rate / 12, 4))}%. Each month the balance grows by that rate, then the monthly amount is added. Real rates change over time and investments can lose value; this only shows how the math works.</p>
</section>"""


def budget_html(qs, base="/students"):
    g = lambda k: (qs.get(k) or [""])[0]
    pay = money_num(g("pay"), 0, 1_000_000, 2000)
    n = money_num(g("n"), 0, 100, 50)
    w = money_num(g("w"), 0, 100, 30)
    s = money_num(g("s"), 0, 100, 20)
    tot = n + w + s
    note = "" if abs(tot - 100) < 0.01 else f'<p class="notice">Your percents add up to {tot:g}%, not 100%. The amounts below use them as typed.</p>'
    rows = "".join(f"<tr><td>{lab}</td><td>{pc:g}%</td><td>{money_fmt(pay * pc / 100)}</td></tr>"
                   for lab, pc in (("Needs (rent, food, bills, transport)", n), ("Wants (fun, eating out, extras)", w), ("Savings and paying off debt", s)))
    return f"""<section class="st-calc" id="budget"><h3>Budget split calculator</h3>
<form method="get" action="{base}#budget" class="st-form"><input type="hidden" name="calc" value="budget">
<label>Monthly take-home pay ($)<input name="pay" value="{pay:g}" inputmode="decimal"></label>
<label>Needs (%)<input name="n" value="{n:g}" inputmode="decimal"></label>
<label>Wants (%)<input name="w" value="{w:g}" inputmode="decimal"></label>
<label>Savings (%)<input name="s" value="{s:g}" inputmode="decimal"></label>
<button>Split it</button></form>{note}
<table class="st-tab st-money"><tr><th>Part</th><th>Share</th><th>Each month</th></tr>{rows}</table>
<p class="muted small">50/30/20 is one common rule of thumb for splitting take-home pay, not a rule you must follow. Change the percents to fit your own plan. "Take-home pay" is what's left after taxes and other deductions.</p>
</section>"""


# ============================================================ pages

def visible(item_bands, code):
    return code == "" or code in item_bands


def topic_list(code):
    out = []
    for t in TOPICS:
        if not visible(t["bands"], code):
            continue
        links = [l for l in t["links"] if visible(l["bands"], code)]
        kinds = [k for k in t["practice"] if (k in KINDS and visible(KINDS[k][2], code)) or (k in CALCS and code != "k5")]
        if links or kinds:
            out.append((t, links, kinds))
    return out


def practice_href(kind, seed=None):
    if kind in CALCS:
        return f"/students?calc={kind}#{kind}"
    return f"/students/practice?{urllib.parse.urlencode({'k': kind, 's': seed or new_seed()})}"


def new_seed():
    return random.SystemRandom().randrange(10 ** 6, 10 ** 9)


def link_html(l):
    ext = l["url"].startswith("http")
    rel = ' rel="noopener noreferrer"' if ext else ""
    return (f'<li><a href="{e(l["url"])}"{rel}>{e(l["title"])}</a> <span class="st-src">{e(l["source"])}</span>'
            f'<br><span class="muted">{e(l["note"])}</span></li>')


def students_html(band="", school=False, qs=None):
    """The /students page. band is the school band ("k5", "6-8", "9-12") on school addresses, else ""."""
    qs = qs or {}
    code = BAND_CODE.get(band, "") if school else ""
    topics = topic_list(code)
    groups = [(g, name) for g, name in GROUPS if any(t["group"] == g for t, _, _ in topics)]
    nav = "".join(f'<li><a href="#g-{g}">{e(name)}</a></li>' for g, name in groups)
    body = []
    calc = (qs.get("calc") or [""])[0]
    for g, name in groups:
        cards = []
        for t, links, kinds in [x for x in topics if x[0]["group"] == g]:
            prac = "".join(f'<a class="st-btn" href="{e(practice_href(k))}" rel="nofollow">{e(CALCS.get(k) or KINDS[k][0])}</a>' for k in kinds)
            cards.append(f"""<article class="st-card" id="{t['id']}"><h3>{e(t['title'])}</h3><p class="st-blurb">{e(t['blurb'])}</p>
{f'<p class="st-prac"><span class="muted">{"Calculator" if all(k in CALCS for k in kinds) else "Practice"}:</span> {prac}</p>' if prac else ""}<ul class="st-links">{"".join(link_html(l) for l in links)}</ul></article>""")
        extra = ""
        if g == "money":
            words = "".join(f'<dt>{e(w)}</dt><dd>{e(d)} <a href="{e(u)}" rel="noopener noreferrer">Full definition at {e(src)}</a></dd>' for w, d, src, u in MONEY_WORDS)
            extra = (f'<article class="st-card st-wide st-words-card"><h3>Words to know</h3><dl class="st-words">{words}</dl></article>'
                     + compound_html(qs if calc == "compound" else {}) + budget_html(qs if calc == "budget" else {}))
        sub = ""
        if g == "money":
            sub = ('<p class="muted">For teens and young adults: how money works, from official US government and nonprofit sources.</p>'
                   f'<p class="notice st-advice">{e(NOT_ADVICE)}</p>')
        body.append(f'<section class="st-group" id="g-{g}"><h2>{e(name)}</h2>{sub}<div class="st-grid">{"".join(cards)}</div>{extra}</section>')
    lead = ("Free lessons from teachers, textbooks and museums, and practice problems that show every step."
            if code == "k5" else
            "Free lessons that teachers, universities and public agencies have already written, gathered by the topics students get stuck on most, "
            "plus practice problems that check your answer and show every step.")
    return f"""<div class="students">
<header class="st-head"><h2>Study help</h2><p>{e(lead)}</p>
<p class="muted small">Every lesson is made by people, every source is named, and there are no ads on any of them. Practice problems are made and checked by math rules, not AI. Wysp keeps no record of what you practice; your counts stay on this device.</p>
<ul class="chips st-nav">{nav}</ul></header>
{"".join(body)}
<p class="muted small st-foot">Know a free, ad-free lesson that should be here? Email hello@askwysp.org. Teachers: see the <a href="/teachers">teaching collections</a>.</p>
<script src="/static/practice.js?v={VERSION}" defer></script>
</div>"""


def practice_html(kind, seed, form, band="", school=False):
    """One practice problem. form holds the typed answers when the student pressed Check."""
    p = make(kind, seed, band if school else "")
    code = BAND_CODE.get(band, "") if school else ""
    topic = next((t for t in TOPICS if kind in t["practice"]), None)
    answered = any(form.get(n, "").strip() for n, _ in p["inputs"]) or "show" in form and form.get("show") == "1"
    shown = form.get("show") == "1"
    ok, msg = (False, "")
    if answered and not shown:
        ok, msg = check(p, form)
    if p.get("chem"):
        n_l = p["lhs_n"]
        box = lambda n, f: f'<label class="st-co"><input name="{n}" value="{e(form.get(n, ""))}" inputmode="numeric" size="2" aria-label="Number in front of {e(f)}"><span>{sub_html(f)}</span></label>'
        items = [box(n, f) for n, f in p["inputs"]]
        fields = " + ".join(items[:n_l]) + ' <span class="st-arrow">→</span> ' + " + ".join(items[n_l:])
        fields = f'<div class="st-chem">{fields}</div>'
    else:
        fields = "".join(f'<label>{e(lab)} <input name="{n}" value="{e(form.get(n, ""))}" autocomplete="off" inputmode="text" class="st-in"></label>'
                         for n, lab in p["inputs"])
    result = ""
    if shown:
        result = f'<div class="st-res st-show" data-kind="{e(kind)}" data-ok="0"><p><b>The answer:</b> {p.get("show") and p["show"] or e(answer_text(p))}</p></div>'
    elif answered:
        if ok:
            result = f'<div class="st-res st-ok" data-kind="{e(kind)}" data-ok="1"><p><b>Right!</b> {e(msg)}</p></div>'
        else:
            result = f'<div class="st-res st-no" data-kind="{e(kind)}" data-ok="0"><p><b>Not quite.</b> {e(msg) or "Try again, or see the steps."}</p></div>'
    steps = "".join(f"<li>{s}</li>" for s in p["steps"])
    open_steps = " open" if (answered or shown) else ""
    nxt = practice_href(kind)
    back = f'/students#{topic["id"]}' if topic else "/students"
    more = ""
    if topic:
        links = [l for l in topic["links"] if visible(l["bands"], code)][:3]
        if links:
            more = f'<h3>Learn it</h3><ul class="st-links">{"".join(link_html(l) for l in links)}</ul>'
    hint = f'<p class="muted small">{e(p["hint"])}</p>' if p.get("hint") else ""
    return f"""<div class="students st-practice">
<p><a href="{e(back)}">← Study help</a></p>
<article class="st-card st-problem"><p class="muted small">{e(p['title'])}</p>
<p class="st-q">{p['q']}</p>
<form method="get" action="/students/practice" class="st-form st-answer"><input type="hidden" name="k" value="{e(kind)}"><input type="hidden" name="s" value="{seed}">
{fields}<button>Check</button></form>{hint}
{result}
<details class="st-steps"{open_steps}><summary>Show the steps</summary><ol>{steps}</ol></details>
<p class="st-next"><a class="st-btn" href="{e(nxt)}" rel="nofollow">Next problem →</a> <a class="muted" href="/students/practice?{urllib.parse.urlencode({'k': kind, 's': seed, 'show': 1})}" rel="nofollow">Just show the answer</a></p>
<p class="muted small st-count" hidden></p>
</article>
{more}
<p class="muted small">Made and checked by math rules, not AI. Wysp keeps no record of your answers. <a href="/students">More topics</a></p>
<script src="/static/practice.js?v={VERSION}" defer></script>
</div>"""


# ============================================================ search hook
# Narrow on purpose: only searches that ask for practice, help or one of the calculators.
_HELP = re.compile(r"(?i)^(?:homework|study|studying|school|math|maths|algebra|geometry|chemistry|biology|physics|essay|writing)\s+help$|^help with (?:homework|math|algebra)$|^(?:study tips|how to study|practice problems|math practice)$")
_PRACTICE = [
    (r"(?:solv(?:e|ing)|two[- ]step|linear) equations?", "lin1"), (r"(?:variables?|x) on both sides", "lin2"),
    (r"(?:adding|add|subtracting) fractions?|fractions?", "frac_add"), (r"percents?|percentages?", "pct_of"),
    (r"slope", "slope"), (r"factor(?:ing|ising)?(?: quadratics| trinomials)?", "factor"), (r"word problems?", "word"),
    (r"area(?: and perimeter)?|perimeter", "area"), (r"volume", "volume"), (r"angles?", "angles"),
    (r"pythagorean(?: theorem)?|pythagoras", "pythag"), (r"mean,? median(?:,? (?:and )?mode)?|mean and median|median|averages?", "stats"),
    (r"balancing (?:chemical )?equations|balance (?:chemical )?equations", "balance"),
    (r"speed,? distance,? (?:and )?time|speed distance time", "speed"), (r"f ?= ?ma|newton'?s second law|force", "force"),
    (r"punnett squares?|genetics", "punnett"), (r"times tables?|multiplication facts?", "times"),
]
_PRAC_RE = re.compile(r"(?i)^(?:(?P<t1>.+?)\s+(?:practice(?: problems| questions)?|worksheets?|problems|quiz)|(?:practice|practise)\s+(?P<t2>.+?))$")
_CALC_RE = [(re.compile(r"(?i)^compound interest(?: calculator)?$|^savings? calculator$|^interest calculator$"), "compound"),
            (re.compile(r"(?i)^budget(?:ing)?(?: calculator| planner| split)?$|^50[ /-]30[ /-]20(?: rule| budget)?$"), "budget")]


def search_kind(q, band="", school=False):
    """What a search asks for: ("help", None), ("practice", kind), ("calc", name) or None."""
    s = " ".join((q or "").lower().split()).rstrip("?.! ")
    code = BAND_CODE.get(band, "") if school else ""
    if _HELP.search(s):
        return ("help", None)
    for rx, name in _CALC_RE:
        if rx.search(s):
            return None if code == "k5" else ("calc", name)
    m = _PRAC_RE.match(s)
    if m:
        topic = (m.group("t1") or m.group("t2") or "").strip()
        for pat, kind in _PRACTICE:
            if re.fullmatch(pat, topic):
                if code and not visible(KINDS[kind][2], code):
                    return ("help", None)
                return ("practice", kind)
    return None


def search_card(q, band="", school=False):
    k = search_kind(q, band, school)
    if not k:
        return ""
    what, name = k
    if what == "help":
        return ('<aside class="answer study"><p class="a-q">Study help</p>'
                '<p>Free lessons from OpenStax, Illustrative Mathematics, Khan Academy, PhET, Purdue OWL and more, gathered by topic, '
                'with practice problems that show every step.</p><p><a class="btn-lite" href="/students">Open study help</a></p></aside>')
    if what == "calc":
        return (f'<aside class="answer study calc-{name}"><p class="a-q">{e(CALCS[name])}</p>'
                f'<p>Work it out on Wysp\'s study help page. {e(NOT_ADVICE)}</p>'
                f'<p><a class="btn-lite" href="/students?calc={name}#{name}">Open the calculator</a></p></aside>')
    seed = new_seed()
    p = make(name, seed, band if school else "")
    return (f'<aside class="answer study practice"><p class="a-q">Practice: {e(KINDS[name][0])}</p>'
            f'<p class="st-q">{p["q"]}</p>'
            f'<p><a class="btn-lite" href="{e(practice_href(name, seed))}" rel="nofollow">Try this one</a> '
            f'<a class="btn-lite" href="/students" >All topics</a></p>'
            f'<p class="muted small">Made by math rules, not AI, with every step shown.</p></aside>')
