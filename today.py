"""Today on Wysp (/today): four public domain picks a day, the same for everyone.

A daily reason to come back that shows what Wysp's free sources hold,
without breaking any promise.

  - Book of the day: a public domain book from Project Gutenberg. "Save to my shelf" keeps a
    copy in this browser so it can be read in the offline corner, even with no connection.
  - Learn something: a short educational film (NASA, the Prelinger Archives).
  - Classic film: a public domain feature, short or cartoon from the Internet Archive.
  - Music of the day: a public domain classical recording (Musopen and other free recordings).

How picks are made: only from the hand-checked lists below, rotated by the date. No clicks are
counted, nothing is ranked by popularity, nothing about the visitor is kept. School addresses
only see picks marked for their grade band.

Each Internet Archive pick is also checked by the server against the Archive's own record
(the item still exists, is the kind of thing we expect, its title matches, and it carries a
public domain or CC0 mark or sits in a public domain collection such as NASA's). A pick that
fails is skipped for the next one on the list. Checks run in the background and are kept for a
week, so the page never waits on the Archive.

Lists hand-checked against the Internet Archive and Project Gutenberg catalogs; linkcheck.py rechecks them.
"""
import datetime as dt
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import offline

e = lambda s: html.escape(str(s), quote=True)
VERSION = ""          # server.py sets this to WYSP_VERSION
IMG = lambda url, fb="": ""   # server.py sets this to media.img_url (same-origin picture proxy)

# Who may see a pick. Public addresses see everything. School bands: k5 sees "all",
# 6-8 sees "all" and "teen", 9-12 also sees "hs". "adult" picks are public only.
LEVELS = {"k5": ("all",), "6-8": ("all", "teen"), "9-12": ("all", "teen", "hs")}


def B(gid, title, author, check, level, blurb):
    return {"kind": "book", "id": str(gid), "title": title, "by": author, "check": check, "level": level, "blurb": blurb}


def A(ident, title, by, year, check, level, blurb, months=()):
    return {"id": ident, "title": title, "by": by, "year": year, "check": check, "level": level, "blurb": blurb, "months": tuple(months)}


# ---------------------------------------------------------------- books ----
# Project Gutenberg numbers checked on gutenberg.org. The books already on the offline
# shelf (Alice, Oz, Frankenstein, A Christmas Carol ...) are left out, since they're there already.
# "check" must appear in the Title line of the Gutenberg file before a copy is saved.
BOOKS = [
    B(1342, "Pride and Prejudice", "Jane Austen", "pride and prejudice", "teen", "Elizabeth Bennet, Mr. Darcy and five sisters, told with a sharp, funny eye."),
    B(1661, "The Adventures of Sherlock Holmes", "Arthur Conan Doyle", "sherlock", "all", "Twelve short mysteries for the world's most famous detective."),
    B(120, "Treasure Island", "Robert Louis Stevenson", "treasure island", "all", "A map, a buried treasure and Long John Silver."),
    B(35, "The Time Machine", "H. G. Wells", "time machine", "all", "A Victorian inventor travels 800,000 years into the future."),
    B(113, "The Secret Garden", "Frances Hodgson Burnett", "secret garden", "all", "A lonely girl finds a locked garden and brings it back to life."),
    B(98, "A Tale of Two Cities", "Charles Dickens", "two cities", "teen", "London, Paris and the French Revolution. It was the best of times..."),
    B(74, "The Adventures of Tom Sawyer", "Mark Twain", "tom sawyer", "all", "Fence painting, a cave and a treasure on the Mississippi."),
    B(1727, "The Odyssey", "Homer, translated by Samuel Butler", "odyssey", "teen", "Odysseus spends ten years trying to get home from the Trojan War."),
    B(45, "Anne of Green Gables", "L. M. Montgomery", "green gables", "all", "A talkative orphan arrives on Prince Edward Island by mistake."),
    B(36, "The War of the Worlds", "H. G. Wells", "war of the worlds", "teen", "Martians land in England. The first great alien invasion story."),
    B(1260, "Jane Eyre", "Charlotte Brontë", "jane eyre", "hs", "An orphan governess, a moody employer and a secret in the attic."),
    B(16, "Peter Pan", "J. M. Barrie", "peter pan", "all", "The boy who wouldn't grow up, Wendy, and Captain Hook."),
    B(2852, "The Hound of the Baskervilles", "Arthur Conan Doyle", "baskervilles", "teen", "Holmes and Watson on the foggy moor, and a legend of a giant hound."),
    B(23, "Narrative of the Life of Frederick Douglass", "Frederick Douglass", "frederick douglass", "teen", "Douglass tells how he escaped slavery, and how reading set him free."),
    B(103, "Around the World in Eighty Days", "Jules Verne", "eighty days", "all", "Phileas Fogg bets he can circle the globe in eighty days."),
    B(43, "The Strange Case of Dr. Jekyll and Mr. Hyde", "Robert Louis Stevenson", "jekyll", "teen", "A respected doctor and the terrible Mr. Hyde. A short, dark classic."),
    B(514, "Little Women", "Louisa May Alcott", "little women", "all", "Meg, Jo, Beth and Amy grow up during the American Civil War."),
    B(64317, "The Great Gatsby", "F. Scott Fitzgerald", "gatsby", "hs", "Parties, money and longing on Long Island in the 1920s."),
    B(289, "The Wind in the Willows", "Kenneth Grahame", "wind in the willows", "all", "Mole, Rat, Badger and the very reckless Mr. Toad."),
    B(844, "The Importance of Being Earnest", "Oscar Wilde", "earnest", "teen", "A comedy of made-up names, cucumber sandwiches and a handbag."),
    B(271, "Black Beauty", "Anna Sewell", "black beauty", "all", "The life of a horse in Victorian England, told by the horse."),
    B(205, "Walden", "Henry David Thoreau", "walden", "hs", "Two years in a cabin by a pond, and what Thoreau learned living simply."),
    B(1513, "Romeo and Juliet", "William Shakespeare", "romeo", "teen", "Two families, one feud and two young people in Verona."),
    B(236, "The Jungle Book", "Rudyard Kipling", "jungle book", "all", "Mowgli, raised by wolves, with Baloo, Bagheera and Shere Khan."),
    B(345, "Dracula", "Bram Stoker", "dracula", "hs", "The original vampire novel, told in letters and diaries."),
    B(20203, "Autobiography of Benjamin Franklin", "Benjamin Franklin", "franklin", "teen", "Printer, inventor and founder, in his own words."),
    B(12, "Through the Looking-Glass", "Lewis Carroll", "looking-glass", "all", "Alice steps through a mirror into a world laid out like a chess game."),
    B(174, "The Picture of Dorian Gray", "Oscar Wilde", "dorian gray", "hs", "A young man stays young while his portrait grows old."),
    B(132, "The Art of War", "Sunzi, translated by Lionel Giles", "art of war", "teen", "Short, ancient advice on strategy that people still quote."),
    B(76, "Adventures of Huckleberry Finn", "Mark Twain", "huckleberry", "hs", "Huck and Jim on a raft down the Mississippi."),
    B(2591, "Grimms' Fairy Tales", "Jacob and Wilhelm Grimm", "grimm", "all", "Hansel and Gretel, Rapunzel, Rumpelstiltskin and many more."),
    B(1952, "The Yellow Wallpaper", "Charlotte Perkins Gilman", "yellow wall", "hs", "A short, unsettling story about a woman confined to one room."),
    B(41, "The Legend of Sleepy Hollow", "Washington Irving", "sleepy hollow", "all", "Ichabod Crane and the Headless Horseman."),
    B(1080, "A Modest Proposal", "Jonathan Swift", "modest proposal", "hs", "A famous piece of satire. Very short, and not meant literally."),
    B(33283, "Calculus Made Easy", "Silvanus P. Thompson", "calculus", "teen", "A friendly 1910 book that says calculus is easier than it looks."),
    B(67098, "Winnie-the-Pooh", "A. A. Milne", "winnie", "all", "Pooh, Piglet, Eeyore and the Hundred Acre Wood."),
    B(161, "Sense and Sensibility", "Jane Austen", "sense and sensibility", "teen", "Two sisters, one sensible and one romantic, look for love."),
    B(1228, "On the Origin of Species", "Charles Darwin", "origin of species", "hs", "The 1859 book that explained evolution by natural selection."),
    B(730, "Oliver Twist", "Charles Dickens", "oliver twist", "teen", "An orphan in London, the Artful Dodger and Fagin's gang."),
    B(2680, "Meditations", "Marcus Aurelius", "meditations", "hs", "A Roman emperor's private notes on how to live well."),
    B(829, "Gulliver's Travels", "Jonathan Swift", "gulliver", "teen", "Tiny people, giants and talking horses, and plenty of satire."),
    B(16328, "Beowulf", "translated by Lesslie Hall", "beowulf", "teen", "The Old English hero who fights Grendel, his mother and a dragon."),
    B(408, "The Souls of Black Folk", "W. E. B. Du Bois", "souls of black folk", "hs", "Essays from 1903 on race and life in America."),
    B(5200, "Metamorphosis", "Franz Kafka", "metamorphosis", "hs", "Gregor Samsa wakes up one morning as a giant insect."),
    B(768, "Wuthering Heights", "Emily Brontë", "wuthering", "hs", "Heathcliff, Catherine and a wild house on the Yorkshire moors."),
    B(1400, "Great Expectations", "Charles Dickens", "great expectations", "teen", "Pip, a convict in the marsh, and Miss Havisham's stopped clocks."),
]

# ------------------------------------------------------- learn something ----
# NASA films are US government works (public domain). Prelinger Archives films carry the
# Archive's public domain mark. Checked on archive.org.
LEARN = [
    A("OurWorldSnowflakes", "Our World: Snowflakes", "NASA eClips", 2010, "snowflake", "all", "Why no two snowflakes are alike, and how they form in clouds.", months=(12, 1, 2)),
    A("HowaWatc1949", "How a Watch Works", "Prelinger Archives", 1949, "watch", "all", "A classroom film about the springs and gears inside a watch."),
    A("OurWorldGravityInSpace", "Our World: Gravity in Space", "NASA eClips", 2010, "gravity", "all", "Why astronauts float, even though gravity still pulls on them."),
    A("HowtheEy1941", "How the Eye Functions", "Prelinger Archives", 1941, "eye", "all", "A 1941 film on how the eye focuses light and sends pictures to the brain."),
    A("Gemini4", "Gemini 4", "NASA", 1965, "gemini", "all", "NASA's 1965 film of the mission with the first American spacewalk."),
    A("MakingBo1947", "Making Books", "Prelinger Archives", 1947, "book", "all", "How a book was printed and bound in 1947, step by step."),
    A("OurWorldHoneybees_686", "Our World: Honeybees", "NASA eClips", None, "honeybee", "all", "How honeybees live and work, and why NASA studies them."),
    A("HowtheEa1940", "How the Ear Functions", "Prelinger Archives", 1940, "ear", "all", "A 1940 film about how the ear turns sound into something we hear."),
    A("NASA_Space_Operations_Launch_Services_Clip15_HD", "Food Aboard the International Space Station", "NASA", 2008, "food", "all", "What astronauts eat in orbit and how it's packed."),
    A("PrivateL1947", "The Private Life of a Cat", "Prelinger Archives", 1947, "cat", "all", "A quiet, close look at a mother cat and her kittens, from 1947."),
    A("OurWorldPlantsInSpace", "Our World: Plants in Space", "NASA eClips", None, "plant", "all", "How plants grow without gravity, and why it matters for long trips."),
    A("Bridging1937", "Bridging San Francisco Bay", "Prelinger Archives", 1937, "bridging", "all", "The building of the San Francisco-Oakland Bay Bridge."),
    A("nasa_eclips_081009", "Our World: Arecibo, the Largest Radio Telescope on Earth", "NASA eClips", 2009, "arecibo", "all", "The giant radio dish in Puerto Rico and what it listened for."),
    A("TripDown1905", "A Trip Down Market Street", "Prelinger Archives", 1906, "market street", "all", "San Francisco filmed from a cable car days before the 1906 earthquake."),
    A("OurWorldWindTunnelsInAction", "Our World: Wind Tunnels in Action", "NASA eClips", 2010, "wind tunnel", "all", "How engineers test airplanes with wind before they ever fly."),
    A("bacteria_friend_and_foe", "Bacteria: Friend and Foe", "Prelinger Archives", None, "bacteria", "all", "The tiny living things that make us sick, and the many that help us."),
    A("NasaWhyFiles-HistoryOfElectricity", "NASA Why? Files: History of Electricity", "NASA", 2002, "electricity", "all", "From lightning and kites to light bulbs, a kids' history of electricity."),
    A("HowtoUse1927", "How to Use the Dial Phone", "Prelinger Archives", 1927, "dial phone", "all", "A 1927 lesson for people who had never dialed a telephone."),
    A("InformationM", "The Information Machine", "Prelinger Archives", 1958, "information machine", "all", "A 1958 cartoon by Charles and Ray Eames on why people built computers."),
    A("NasaSciFiles-TheScientificMethod", "NASA SCI Files: The Scientific Method", "NASA", 2001, "scientific method", "all", "Kids solve a mystery the way scientists do: question, test, check."),
    A("Printing1947", "Printing", "Prelinger Archives", 1947, "printing", "all", "How words became printed pages in the days of metal type."),
    A("ISSVideoResourceEarthViews720p", "Earth Views from the Space Station", "NASA", 2013, "earth views", "all", "Calm footage of Earth passing below the International Space Station."),
    A("Libraria1947", "The Librarian", "Prelinger Archives", 1947, "librarian", "all", "A 1947 look at what a librarian's job involves."),
    A("Suit-Up_50-Years-of-Spacewalks", "Suit Up: 50 Years of Spacewalks", "NASA", 2015, "suit up", "all", "How the spacesuit was built, and the people who wore it outside."),
    A("SeeingLo1920", "Seeing London", "Prelinger Archives", 1920, "london", "all", "London streets, buses and landmarks as they looked in 1920."),
    A("Apollo1116mmOnboardFilm", "Apollo 11 Onboard Film", "NASA", 1969, "apollo 11", "all", "Film the astronauts shot themselves on the way to the Moon in 1969."),
    A("plow_that_broke_the_plains", "The Plow That Broke the Plains", "Prelinger Archives", 1936, "plow", "teen", "A 1936 government film about how the Great Plains became the Dust Bowl."),
    A("communications_primer", "A Communications Primer", "Prelinger Archives", 1953, "communications", "teen", "Charles and Ray Eames on how messages get from one mind to another."),
    A("ThirdAve1950", "Third Avenue El", "Prelinger Archives", 1950, "third avenue", "all", "New York's elevated train, filmed as a short city poem with harpsichord music."),
    A("1960_kennedy-nixon_1", "The 1960 Kennedy-Nixon Debate", "Prelinger Archives", 1960, "kennedy", "teen", "The first televised US presidential debate, in full."),
    A("hindenberg_explodes", "Hindenburg Explodes", "Prelinger Archives", 1937, "hindenburg", "teen", "Newsreel footage of the 1937 airship disaster."),
]

# ---------------------------------------------------------------- films ----
# Public domain in the United States. December adds holiday shorts and cartoons.
FILMS = [
    A("The_General_Buster_Keaton", "The General", "Buster Keaton", 1926, "general", "all", "Keaton chases a stolen train across the South. Silent, and one of the great comedies."),
    A("his_girl_friday", "His Girl Friday", "Howard Hawks, with Cary Grant and Rosalind Russell", 1940, "his girl friday", "teen", "A newspaper editor tries to win back his star reporter. Very fast talking."),
    A("CC_1917_06_17_TheImmigrant", "The Immigrant", "Charlie Chaplin", 1917, "immigrant", "all", "Chaplin's Tramp crosses the ocean to America. A short silent comedy."),
    A("GulliversTravels720p_652", "Gulliver's Travels", "Fleischer Studios", 1939, "gulliver", "all", "The Fleischer brothers' animated feature about a giant among tiny people."),
    A("Cyrano_DeBergerac", "Cyrano de Bergerac", "Michael Gordon, with José Ferrer", 1950, "cyrano", "teen", "A swordsman poet with a famous nose writes love letters for another man."),
    A("SteamboatBillJr", "Steamboat Bill, Jr.", "Buster Keaton", 1928, "steamboat", "all", "Keaton, a river boat and a cyclone that blows a whole town apart."),
    A("ThePhantomoftheOpera", "The Phantom of the Opera", "Rupert Julian, with Lon Chaney", 1925, "phantom", "teen", "The masked Phantom haunts the Paris Opera. Silent."),
    A("CC_1916_10_02_ThePawnshop", "The Pawnshop", "Charlie Chaplin", 1916, "pawnshop", "all", "Chaplin takes apart a customer's alarm clock. A short silent comedy."),
    A("MyManGodfrey1936", "My Man Godfrey", "Gregory La Cava, with William Powell and Carole Lombard", 1936, "godfrey", "teen", "A rich family hires a 'forgotten man' as their butler. A screwball comedy."),
    A("OneWeek", "One Week", "Buster Keaton", 1920, "one week", "all", "Newlyweds build a kit house. Someone switched the numbers on the boxes."),
    A("JungleBook", "Jungle Book", "Zoltan Korda, with Sabu", 1942, "jungle book", "all", "Kipling's Mowgli, in a lush Technicolor adventure."),
    A("ChelovekskinoapparatomManWithAMovieCamera", "Man with a Movie Camera", "Dziga Vertov", 1929, "movie camera", "teen", "A day in Soviet cities, shot with every camera trick of the time. No story, no words."),
    A("TheFlyingDeuces", "The Flying Deuces", "Laurel and Hardy", 1939, "flying deuces", "all", "Laurel and Hardy join the French Foreign Legion."),
    A("CC_1917_10_22_TheAdventurer", "The Adventurer", "Charlie Chaplin", 1917, "adventurer", "all", "An escaped convict crashes a high-society party. Short and silent."),
    A("meet_john_doe", "Meet John Doe", "Frank Capra, with Gary Cooper and Barbara Stanwyck", 1941, "john doe", "teen", "A newspaper invents a hero, then hires a drifter to play him."),
    A("AliceInWonderland1915_503", "Alice in Wonderland", "W. W. Young", 1915, "alice", "all", "An early silent Alice, with costumes based on Tenniel's drawings."),
    A("TheGoat", "The Goat", "Buster Keaton", 1921, "goat", "all", "Keaton is mistaken for an escaped killer. A short silent comedy."),
    A("royal_wedding", "Royal Wedding", "Stanley Donen, with Fred Astaire and Jane Powell", 1951, "royal wedding", "all", "Fred Astaire dances on the ceiling. A colourful musical."),
    A("20000LeaguesUndertheSea", "20,000 Leagues Under the Sea", "Stuart Paton", 1916, "leagues", "all", "Jules Verne's Captain Nemo, with some of the first underwater filming."),
    A("BerlinSymphonyofaGreatCity", "Berlin: Symphony of a Great City", "Walter Ruttmann", 1927, "berlin", "teen", "A day in 1920s Berlin, from dawn to night, cut like music."),
    A("AfricaScreams", "Africa Screams", "Abbott and Costello", 1949, "africa screams", "all", "Abbott and Costello on a safari that goes wrong in every way."),
    A("NothingSacred", "Nothing Sacred", "William Wellman, with Carole Lombard", 1937, "nothing sacred", "teen", "A newspaper turns a small-town woman into a national story. In early Technicolor."),
    A("CC_1916_12_04_TheRink", "The Rink", "Charlie Chaplin", 1916, "rink", "all", "Chaplin as a waiter, then a roller skater. Short and silent."),
    A("The_Hunchback_of_Notre_Dame", "The Hunchback of Notre Dame", "Wallace Worsley, with Lon Chaney", 1923, "hunchback", "teen", "Victor Hugo's Quasimodo and the bells of Notre Dame. Silent."),
    A("Cops", "Cops", "Buster Keaton", 1922, "cops", "all", "Keaton accidentally ends up chased by an entire police parade."),
    A("Topper_Returns_41", "Topper Returns", "Roy Del Ruth, with Joan Blondell", 1941, "topper", "teen", "A ghost asks Mr. Topper to help solve her own murder. A comedy mystery."),
    A("TheWizardOfOz1925", "The Wizard of Oz", "Larry Semon", 1925, "wizard of oz", "all", "A silent, slapstick Oz, made fourteen years before the famous one."),
    A("DasKabinettdesDoktorCaligariTheCabinetofDrCaligari", "The Cabinet of Dr. Caligari", "Robert Wiene", 1920, "caligari", "hs", "A sleepwalker, a showman and painted, crooked sets. Silent horror."),
    A("CC_1916_06_12_TheFireman", "The Fireman", "Charlie Chaplin", 1916, "fireman", "all", "Chaplin joins a fire brigade. Short and silent."),
    A("angel_and_the_badman", "Angel and the Badman", "James Edward Grant, with John Wayne", 1947, "badman", "teen", "A wounded gunfighter is taken in by a Quaker family."),
    A("ThePlayhouse", "The Playhouse", "Buster Keaton", 1921, "playhouse", "all", "Keaton plays every member of the band, the cast and the audience."),
    A("TheStranger_0", "The Stranger", "Orson Welles", 1946, "stranger", "hs", "A war crimes investigator hunts a hidden Nazi in a quiet Connecticut town."),
    A("ThePoorLittleRichGirl", "The Poor Little Rich Girl", "Maurice Tourneur, with Mary Pickford", 1917, "rich girl", "all", "A lonely rich girl in a big house. Silent."),
    A("Nosferatu_DVD_quality", "Nosferatu", "F. W. Murnau", 1922, "nosferatu", "hs", "The first great vampire film. Silent, and still creepy."),
    A("TheMostDangerousGame", "The Most Dangerous Game", "Irving Pichel and Ernest Schoedsack", 1932, "dangerous game", "hs", "A shipwrecked hunter becomes the hunted on a strange island."),
    A("Detour", "Detour", "Edgar G. Ulmer", 1945, "detour", "adult", "A hitchhiker's bad luck turns into a nightmare. A famous low-budget noir."),
    A("AStarIsBorn", "A Star Is Born", "William Wellman, with Janet Gaynor and Fredric March", 1937, "star is born", "hs", "A young actress rises in Hollywood as her husband falls."),
    # December only
    A("AChristmasCarol1910", "A Christmas Carol", "Edison Studios", 1910, "christmas carol", "all", "The earliest surviving Christmas Carol film. Ten silent minutes.", months=(12,)),
    A("RudolphTheRed-nosedReindeer1948", "Rudolph the Red-Nosed Reindeer", "Max Fleischer", 1948, "rudolph", "all", "The first cartoon of Rudolph, eight years after the story was written.", months=(12,)),
    A("bb_parade_of_the_wooden_soldiers", "Betty Boop: Parade of the Wooden Soldiers", "Fleischer Studios", 1933, "wooden soldiers", "all", "Toys come to life in Santa's workshop.", months=(12,)),
    A("SantasSuprise", "Santa's Surprise", "Famous Studios", 1947, "santa", "all", "Children from around the world surprise Santa. A cartoon.", months=(12,)),
    A("JackFrost_", "Jack Frost", "Ub Iwerks", 1934, "jack frost", "all", "A little bear ignores Jack Frost's warning about winter. A cartoon.", months=(12, 1)),
    A("TheNightBeforeChristmas_235", "The Night Before Christmas", "Edison Studios", 1905, "night before christmas", "all", "Clement Moore's poem, filmed in 1905.", months=(12,)),
]

# ---------------------------------------------------------------- music ----
# Recordings, not just compositions, must be free: these carry public domain or CC0 marks
# (Musopen recorded and released its orchestral sessions into the public domain).
MUSIC = [
    A("MoonlightSonata_845", "Moonlight Sonata", "Ludwig van Beethoven, played by Paul Pitman", None, "moonlight", "all", "The famous slow first movement, then the stormy last one."),
    A("mozart-symphony-no-40-k-550-pd36", "Symphony No. 40 in G minor", "Wolfgang Amadeus Mozart", None, "40", "all", "One of Mozart's last symphonies. You'll know the opening."),
    A("parso-1c53a71e4ef6f47591ab605d801bc3780b27824a", "Nocturne in G major, Op. 37 No. 2", "Frédéric Chopin", None, "nocturne", "all", "A gently rocking piano piece for the evening."),
    A("musopen-smetana-vltava-compressed", "Vltava (The Moldau)", "Bedřich Smetana", None, "vltava", "all", "Music that follows a river from two small springs to the city of Prague."),
    A("SymphonyNo.5", "Symphony No. 5", "Ludwig van Beethoven", None, "symphony no. 5", "all", "Da-da-da-DUM. The most famous four notes in music."),
    A("MusopenChopinWaltzOp69no1", "Waltz in A-flat major, Op. 69 No. 1", "Frédéric Chopin, played by Luke Faulkner", None, "waltz", "all", "The 'Farewell' waltz, written when Chopin was 25."),
    A("musopen-grieg-peer-gynt-compressed", "Peer Gynt", "Edvard Grieg", None, "peer gynt", "all", "Includes 'Morning Mood' and 'In the Hall of the Mountain King'."),
    A("Sonata.no.16InCMajor", "Piano Sonata No. 16 in C major", "Wolfgang Amadeus Mozart", None, "sonata", "all", "Mozart called it a sonata for beginners. Pianists still love it."),
    A("musopen-mozart-magic-flute-overture-compressed", "The Magic Flute: Overture", "Wolfgang Amadeus Mozart", None, "magic flute", "all", "The bright opening to Mozart's last opera."),
    A("parso-0d048780adf4ae8d2a6ab9cc58f40e71f5ed8ecf", "Egmont Overture", "Ludwig van Beethoven", None, "egmont", "all", "Ten dramatic minutes written for a play about a hero who stands up to a tyrant."),
    A("modest-mussorgsky-pictures-at-an-exhibition-promenade", "Pictures at an Exhibition: Promenade", "Modest Mussorgsky, Skidmore College Orchestra", None, "promenade", "all", "Music for walking through an art gallery, one painting at a time."),
    A("musopen-mendelssohn-scottish-symphony-compressed", "Symphony No. 3, 'Scottish'", "Felix Mendelssohn", None, "scottish", "all", "Inspired by a trip to the misty Highlands."),
    A("parso-1156004eeb5fe19016e5be19e02efbfd0d26d675", "Grande Valse Brillante, Op. 18", "Frédéric Chopin", None, "valse", "all", "A sparkling waltz for a ballroom."),
    A("musopen-dvorak-american-in-f-major-compressed", "String Quartet in F major, 'American'", "Antonín Dvořák", None, "american", "all", "Written in a summer in Iowa in 1893."),
    A("musopen-mozart-marriage-of-figaro-compressed", "The Marriage of Figaro", "Wolfgang Amadeus Mozart", None, "figaro", "all", "From Mozart's comic opera about a very busy wedding day."),
    A("karine-gilanyan-beethoven-piano-sonata-nr.-15-in-d-major-op.-28-pastoral", "Piano Sonata No. 15, 'Pastoral': Andante", "Ludwig van Beethoven, played by Karine Gilanyan", None, "pastoral", "all", "A calm, walking movement from a country-flavored sonata."),
    A("musopen-borodin-in-the-steppes-of-central-asia-compressed", "In the Steppes of Central Asia", "Alexander Borodin", None, "steppes", "all", "A caravan crosses the plains, and you can hear it come and go."),
    A("parso-803fbb5d87f0bfa84a5b1396408a32201eebf19d", "Prelude in E-flat minor, Op. 28 No. 14", "Frédéric Chopin", None, "prelude", "all", "Under a minute of rumbling, restless piano."),
    A("musopen-beethoven-symphony-no-3-eroica-compressed", "Symphony No. 3, 'Eroica'", "Ludwig van Beethoven", None, "eroica", "all", "Beethoven's huge 'heroic' symphony, first written for Napoleon."),
    A("musopen-tchaikovsky-symphony-pathetique-compressed", "Symphony No. 6, 'Pathétique'", "Pyotr Ilyich Tchaikovsky", None, "pathetique", "all", "Tchaikovsky's last symphony, full of big feelings."),
    A("nathan-eckel-sonata-in-g-minor", "Sonata in G minor, 'Didone abbandonata', Op. 50 No. 3", "Muzio Clementi, played by Nathan Eckel", None, "sonata", "all", "A piano sonata that tells the story of Dido, queen of Carthage."),
    A("musopen-mendelssohn-4th-symphony-compressed", "Symphony No. 4, 'Italian'", "Felix Mendelssohn", None, "4th", "all", "Sunny music from a trip to Italy."),
    A("parso-2baabd827af86a852bb54f058dbceba9edc4ec00", "Nocturne in F minor, Op. 55 No. 1", "Frédéric Chopin", None, "nocturne", "all", "A quiet, singing piano piece."),
    A("musopen-haydn-quartet-in-d-major-op-64-compressed", "String Quartet in D major, Op. 64 No. 5, 'The Lark'", "Joseph Haydn", None, "quartet", "all", "The violin rises at the start like a lark."),
    A("musopen-rimsky-korsakov-russian-overture-compressed", "Russian Easter Festival Overture", "Nikolai Rimsky-Korsakov", None, "russian", "all", "Church bells, chant and a big festival finish."),
    A("parso-1ae1f9fc05985bf2211260cea452237e7a0b168d", "Ballade No. 4, Op. 52", "Frédéric Chopin", None, "ballade", "all", "A piano story that starts softly and ends in a storm."),
    A("musopen-suk-meditation-compressed", "Meditation on an Old Czech Hymn", "Josef Suk", None, "meditation", "all", "A slow, warm piece for strings, from 1914."),
    A("musopen-mozart-quartet-in-c-major-k465-compressed", "String Quartet in C major, K. 465, 'Dissonance'", "Wolfgang Amadeus Mozart", None, "k465", "all", "It starts with strange, clashing chords, then turns bright."),
]

KINDS = {
    "learn": {"items": LEARN, "label": "Learn something", "media": "movies", "verb": "Watch"},
    "film": {"items": FILMS, "label": "Classic film", "media": "movies", "verb": "Watch"},
    "music": {"items": MUSIC, "label": "Music of the day", "media": "audio", "verb": "Listen"},
}
for _k, _v in KINDS.items():
    for _it in _v["items"]:
        _it["kind"] = _k

# Collections whose items are public domain as a whole (US government works, Musopen's PD releases).
PD_COLLECTIONS = {"nasa", "musopen", "prelinger"}
META_URL = os.environ.get("TODAY_META_URL", "https://archive.org/metadata/{id}")
META_DAYS = 7

_dir = None
_ua = "Wysp"
_lock = threading.Lock()
_meta = {}          # id -> {"ok": bool|None, "t": time, "runtime": str, "why": str}


def setup(data_dir, ua):
    global _dir, _ua
    _dir = Path(data_dir)
    _ua = ua
    try:
        _meta.update(json.loads((_dir / "checks.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


def _save_meta():
    if _dir is None:
        return
    try:
        _dir.mkdir(parents=True, exist_ok=True)
        tmp = _dir / "checks.tmp"
        tmp.write_text(json.dumps(_meta), encoding="utf-8")
        tmp.replace(_dir / "checks.json")
    except OSError:
        pass


# -------------------------------------------------------------- checking ----

def _runtime(md, files):
    """A short length like "1 h 31 min" or "8 min", from the Archive record, or ""."""
    secs = 0
    rt = str(md.get("runtime") or "")
    m = re.fullmatch(r"\s*(?:(\d+):)?(\d+):(\d+)\s*", rt)
    if m:
        secs = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    else:
        m = re.search(r"(\d+)\s*min", rt)
        if m:
            secs = int(m.group(1)) * 60
    if not secs and files:
        # Audio: add up the original tracks. Video: the longest original file.
        lens = []
        for f in files:
            if f.get("source") == "original" and re.search(r"\.(mp3|flac|ogg|wav|mp4|mpeg|mpg|avi|ogv)$", str(f.get("name", "")), re.I):
                try:
                    lens.append(float(f.get("length") or 0))
                except (TypeError, ValueError):
                    pass
        if lens:
            secs = int(sum(lens)) if md.get("mediatype") == "audio" else int(max(lens))
    if secs < 30:
        return ""
    h, mins = divmod(round(secs / 60), 60)
    return f"{h} h {mins} min" if h else f"{max(1, mins)} min"


VIDEO_FORMATS = ("h.264", "h.264 ia", "512kb mpeg4", "mpeg4")
AUDIO_FORMATS = ("vbr mp3", "128kbps mp3", "64kbps mp3", "mp3", "ogg vorbis")
MAX_TRACKS = 20


def _secs(v):
    try:
        v = str(v)
        if ":" in v:
            parts = [float(x) for x in v.split(":")]
            return int(sum(x * 60 ** i for i, x in enumerate(reversed(parts))))
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def media_files(item, data):
    """The files the page can play: [{"name", "title", "secs"}]. One video (the first part, in
    the best plain MP4 the Archive made), or up to 20 audio tracks in album order."""
    files = [f for f in (data.get("files") or []) if isinstance(f, dict) and f.get("name")]
    video = KINDS[item["kind"]]["media"] == "movies"
    order = VIDEO_FORMATS if video else AUDIO_FORMATS
    for fmt in order:
        got = [f for f in files if str(f.get("format", "")).lower() == fmt
               and re.search(r"\.(mp4|m4v)$" if video else r"\.(mp3|ogg)$", f["name"], re.I)]
        if got:
            break
    else:
        return []

    def track_key(f):
        m = re.match(r"\d+", str(f.get("track") or ""))
        return (int(m.group(0)) if m else 9999, f["name"].lower())
    got.sort(key=track_key)
    if video:
        got = got[:1]
    out = []
    for f in got[:MAX_TRACKS]:
        title = str(f.get("title") or "").strip() or re.sub(r"[_-]+", " ", re.sub(r"\.\w+$", "", f["name"].rsplit("/", 1)[-1])).strip()
        out.append({"name": f["name"], "title": title[:120], "secs": _secs(f.get("length"))})
    return out


def judge(item, data):
    """(ok, why, runtime) for an Archive pick, from the Archive's metadata record."""
    if not data or not isinstance(data, dict) or not data.get("metadata"):
        return False, "not found", ""
    if data.get("is_dark") or data.get("is_collection"):
        return False, "not available", ""
    md = data["metadata"]
    want = KINDS[item["kind"]]["media"]
    if str(md.get("mediatype", "")) != want:
        return False, f"not {want}", ""
    title = " ".join(md["title"]) if isinstance(md.get("title"), list) else str(md.get("title") or "")
    if item["check"].lower() not in (title + " " + item["id"]).lower():
        return False, "title changed", ""
    lic = str(md.get("licenseurl") or "").lower()
    cols = md.get("collection") or []
    cols = {c.lower() for c in ([cols] if isinstance(cols, str) else cols)}
    if not ("publicdomain" in lic or "/zero/" in lic or cols & PD_COLLECTIONS):
        return False, "no public domain mark", ""
    if re.search(r"/licenses/(by|nc|nd)", lic):
        return False, "licence changed", ""
    if str(md.get("access-restricted-item") or "").lower() == "true":
        return False, "restricted", ""
    return True, "", _runtime(md, data.get("files") or [])


def check(item, force=False):
    """Fetches and judges one Archive pick (at most once a week). Network errors are not failures."""
    old = _meta.get(item["id"])
    if old and not force and "files" in old and time.time() - old.get("t", 0) < META_DAYS * 86400:
        return old
    url = META_URL.format(id=urllib.parse.quote(item["id"]))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _ua, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read(4_000_000).decode("utf-8", "replace"))
    except Exception:
        return old or {"ok": None, "t": 0}
    ok, why, rt = judge(item, data)
    rec = {"ok": ok, "t": time.time(), "runtime": rt, "why": why, "files": media_files(item, data) if ok else []}
    with _lock:
        _meta[item["id"]] = rec
    _save_meta()
    if not ok:
        print(f"today: skipping {item['kind']} pick {item['id']}: {why}", flush=True)
    return rec


def check_upcoming(days=3):
    """Checks the picks for today and the next few days (every band), politely, one at a time."""
    today = dt.date.today()
    seen = set()
    for d in range(-1, days):
        day = today + dt.timedelta(days=d)
        for band in ("", "k5", "6-8", "9-12"):
            for kind in KINDS:
                for it in candidates(kind, day, band)[:3]:
                    if it["id"] not in seen:
                        seen.add(it["id"])
                        if check(it).get("t", 0) > time.time() - 5:
                            time.sleep(1)


def start(data_dir, ua):
    setup(data_dir, ua)

    def loop():
        while True:
            try:
                check_upcoming()
            except Exception as ex:
                print("today: check failed:", ex, flush=True)
            time.sleep(6 * 3600)
    threading.Thread(target=loop, daemon=True).start()


# --------------------------------------------------------------- picking ----

def allowed(item, band):
    return not band or item["level"] in LEVELS.get(band, ("all",))


def candidates(kind, day, band=""):
    """The picks for a day in order of preference: the day's pick first, then the next ones on the list."""
    items = BOOKS if kind == "book" else KINDS[kind]["items"]
    pool = [it for it in items if allowed(it, band) and (not it.get("months") or day.month in it["months"])]
    if not pool:
        return []
    seasonal = [it for it in pool if it.get("months")]
    n = day.toordinal()
    # A month with several seasonal picks (December's holiday films) shows one every other day.
    # One or two seasonal picks just join the normal rotation.
    if len(seasonal) < 4:
        seasonal = []
    if seasonal and n % 2 == 0:
        i = (n // 2) % len(seasonal)
        return seasonal[i:] + seasonal[:i] + [it for it in pool if not it.get("months")]
    plain = [it for it in pool if it not in seasonal] or pool
    i = n % len(plain)
    return plain[i:] + plain[:i]


def pick(kind, day, band=""):
    """The day's pick for one kind, skipping any the Archive check turned down."""
    for it in candidates(kind, day, band)[:12]:
        if kind == "book" or _meta.get(it["id"], {}).get("ok") is not False:
            return it
    return None


def picks(day, band=""):
    return {k: pick(k, day, band) for k in ("book", "learn", "film", "music")}


# ----------------------------------------------------------------- books ----
BOOK_MAX = 1_600_000
_book_lock = threading.Lock()


def book_by_id(gid):
    return next((b for b in BOOKS if b["id"] == str(gid)), None)


def book_json(gid):
    """The text of a pick for "Save to my shelf", downloaded once from Project Gutenberg and kept.
    Returns the JSON text, or None."""
    b = book_by_id(gid)
    if not b or _dir is None:
        return None
    path = _dir / "books" / f"{b['id']}.json"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        pass
    with _book_lock:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            pass
        url = offline.SOURCE.format(id=b["id"])
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _ua, "Accept": "text/plain"})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read(5_000_000).decode("utf-8", "replace")
        except Exception:
            return None
        old = offline.MAX_CHARS
        offline.MAX_CHARS = BOOK_MAX
        try:
            paras = offline.clean(raw, {"check": b["check"]})
        finally:
            offline.MAX_CHARS = old
        if not paras:
            print(f"today: Gutenberg {b['id']} did not look like {b['title']}", flush=True)
            return None
        body = json.dumps({"key": "g" + b["id"], "title": b["title"], "author": b["by"], "blurb": b["blurb"],
                           "paras": paras, "source": f"https://www.gutenberg.org/ebooks/{b['id']}"},
                          ensure_ascii=False, separators=(",", ":"))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(path)
        return body


# ------------------------------------------------------------------ page ----

def _card_book(b, day_label):
    gid = b["id"]
    cover = IMG(f"https://www.gutenberg.org/cache/epub/{gid}/pg{gid}.cover.medium.jpg", "book")
    return f"""<article class="td-card td-book" id="td-book">
<p class="td-kind">Book of the day</p>
<div class="td-body">{f'<img class="td-cover" src="{e(cover)}" alt="" loading="lazy">' if cover else ''}
<div><h2>{e(b["title"])}</h2><p class="td-by">{e(b["by"])}</p><p class="td-blurb">{e(b["blurb"])}</p>
<p class="td-acts"><a class="td-btn" href="https://www.gutenberg.org/ebooks/{gid}" target="_blank" rel="noopener noreferrer">Read at Project Gutenberg</a>
<button type="button" class="td-btn td-save" data-gid="{gid}" data-title="{e(b["title"])}" data-author="{e(b["by"])}" data-blurb="{e(b["blurb"])}" hidden>Save to my shelf</button></p>
<p class="td-saved muted small" aria-live="polite"></p>
<p class="td-src muted small">Project Gutenberg · public domain in the US. Saving keeps a copy in this browser only, for the <a href="/offline">offline corner</a>.</p></div></div></article>"""


NEW_TAB = 'target="_blank" rel="noopener noreferrer"'
ARCHIVE_DL = "https://archive.org/download/"


def _fmt_secs(n):
    if not n:
        return ""
    m, sec = divmod(int(n), 60)
    return f"{m // 60}:{m % 60:02d}:{sec:02d}" if m >= 60 else f"{m}:{sec:02d}"


def _source(it, kind):
    if kind == "learn":
        return "NASA" if "NASA" in it["by"] else "Prelinger Archives" if it["by"] == "Prelinger Archives" else ""
    return "Musopen" if it["id"].startswith(("musopen", "Musopen")) else ""


def _player(it, kind, files, poster):
    """A plain built-in player. preload="none": nothing is asked of the Internet Archive until Play is pressed."""
    src = lambda f: ARCHIVE_DL + urllib.parse.quote(it["id"]) + "/" + urllib.parse.quote(f["name"])
    if KINDS[kind]["media"] == "movies":
        return (f'<video class="td-video" controls preload="none" playsinline{f' poster="{e(poster)}"' if poster else ""}>'
                f'<source src="{e(src(files[0]))}" type="video/mp4"></video>')
    player = f'<audio class="td-audio" controls preload="none" src="{e(src(files[0]))}"></audio>'
    if len(files) < 2:
        return player
    tracks = "".join(
        f'<li><button type="button" class="td-track" data-src="{e(src(f))}" aria-pressed="{"true" if i == 0 else "false"}">'
        f'<span class="td-tn">{i + 1}</span> <span class="td-tt">{e(f["title"])}</span>'
        f'{f' <span class="td-tl muted">{e(_fmt_secs(f["secs"]))}</span>' if f["secs"] else ""}</button></li>'
        for i, f in enumerate(files))
    return player + f'<ol class="td-tracks" aria-label="Tracks">{tracks}</ol>'


def _card_archive(it, kind):
    k = KINDS[kind]
    rec = _meta.get(it["id"]) or {}
    rt, files = rec.get("runtime", ""), rec.get("files") or []
    thumb = IMG(f"https://archive.org/services/img/{it['id']}")
    url = f"https://archive.org/details/{urllib.parse.quote(it['id'])}"
    bits = [x for x in (str(it["year"]) if it.get("year") else "", rt) if x]
    src = _source(it, kind)
    by = "" if kind == "learn" else it["by"]
    credit = f"{'Played from' if files else 'At'} the Internet Archive{' · ' + src if src else ''} · Public domain"
    head = f'<h2>{e(it["title"])}</h2>{f"<p class=\"td-by\">{e(by)}</p>" if by else ""}{f"<p class=\"td-meta muted small\">{e(" · ".join(bits))}</p>" if bits else ""}'
    link = f'<a href="{e(url)}" {NEW_TAB}>{"More about it at the Internet Archive" if files else e(k["verb"]) + " at the Internet Archive"}</a>'
    if files and k["media"] == "movies":
        # Video: the player across the top of the card, the words underneath.
        return f"""<article class="td-card td-{kind} td-has-video" id="td-{kind}">
<p class="td-kind">{e(k["label"])}</p>
{_player(it, kind, files, thumb)}
<div class="td-text">{head}<p class="td-blurb">{e(it["blurb"])}</p>
<p class="td-credit small">{e(credit)} · {link}</p>
<p class="td-note muted small">Nothing loads from the Internet Archive until you press play.</p></div></article>"""
    player = _player(it, kind, files, thumb) if files else ""
    acts = "" if files else f'<p class="td-acts"><a class="td-btn" href="{e(url)}" {NEW_TAB}>{e(k["verb"])} at the Internet Archive</a></p>'
    return f"""<article class="td-card td-{kind}" id="td-{kind}">
<p class="td-kind">{e(k["label"])}</p>
<div class="td-body">{f'<a class="td-thumb" href="{e(url)}" {NEW_TAB}><img src="{e(thumb)}" alt="" loading="lazy"></a>' if thumb else ''}
<div>{head}
<p class="td-blurb">{e(it["blurb"])}</p>{acts}</div></div>
{player}
<p class="td-credit small">{e(credit)}{" · " + link if files else ""}</p>
{'<p class="td-note muted small">Nothing loads from the Internet Archive until you press play.</p>' if files else ''}</article>"""


def _date_label(day):
    return f"{day:%A}, {day:%B} {day.day}"


def today_html(day, band="", school=False):
    """The /today page body. band is the school band on school addresses, else ""."""
    p = picks(day, band if school else "")
    cards = []
    if p["book"]:
        cards.append(_card_book(p["book"], day))
    for k in ("learn", "film", "music"):
        if p[k]:
            cards.append(_card_archive(p[k], k))
    # The past six days, worked out from the date the same way, so nothing is stored.
    rows = []
    for d in range(1, 7):
        past = day - dt.timedelta(days=d)
        pp = picks(past, band if school else "")
        links = []
        if pp["book"]:
            links.append(f'<a href="https://www.gutenberg.org/ebooks/{pp["book"]["id"]}" target="_blank" rel="noopener noreferrer">{e(pp["book"]["title"])}</a>')
        for k in ("learn", "film", "music"):
            if pp[k]:
                links.append(f'<a href="https://archive.org/details/{e(urllib.parse.quote(pp[k]["id"]))}" target="_blank" rel="noopener noreferrer">{e(pp[k]["title"])}</a>')
        rows.append(f'<li><span class="td-day">{e(f"{past:%A}")}</span> {" · ".join(links)}</li>')
    return f"""<div class="today">
<header class="td-head"><h2>Today on Wysp</h2><p class="td-date">{e(_date_label(day))}</p>
<p>A book, something to learn, a classic film and a piece of music, all free to everyone. New ones every day.</p>
<p class="muted small">Picked by people from a checked list of public domain works, and the same for everyone. Nothing is ranked by clicks and Wysp keeps no record of what you open or play. Films and music play from the Internet Archive only when you press play; like any site you visit, the Archive then sees your connection, under its own privacy policy.</p></header>
<div class="td-grid"><div class="td-col">{"".join(cards[0::2])}</div><div class="td-col">{"".join(cards[1::2])}</div></div>
<section class="td-past"><h3>Earlier this week</h3><ul>{"".join(rows)}</ul></section>
<p class="muted small td-foot">Know a public domain gem that belongs here? Email hello@askwysp.org.</p>
<script src="/static/today.js?v={VERSION}" defer></script>
</div>"""


def selfcheck():
    """Problems in the lists themselves (run by the tests)."""
    bad = []
    seen = set()
    for it in BOOKS + LEARN + FILMS + MUSIC:
        key = (it["kind"], it["id"])
        if key in seen:
            bad.append(f"duplicate {key}")
        seen.add(key)
        if it["level"] not in ("all", "teen", "hs", "adult"):
            bad.append(f"bad level {it['id']}")
        if not it["blurb"] or len(it["blurb"]) > 140:
            bad.append(f"blurb length {it['id']}")
        if it["kind"] != "book" and it["check"].lower() not in (it["title"] + " " + it["id"]).lower() and it["kind"] != "music":
            bad.append(f"check word not in title {it['id']}")
    shelf = {b["gid"] for b in offline.BOOKS if not b.get("start")}   # the shelf's Holmes is one story only
    bad += [f"book {b['id']} is already on the offline shelf" for b in BOOKS if int(b["id"]) in shelf]
    return bad
