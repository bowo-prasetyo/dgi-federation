"""Generate two benchmarks of short factual questions that have no objective check.

    python benchmarks/generate_nocheck.py explore > benchmarks/nocheck-explore.jsonl
    python benchmarks/generate_nocheck.py confirm > benchmarks/nocheck-confirm.jsonl

No checker can verify a fact, so these tasks have ``verifier.type = "none"``:
agreement between the hypothesis and the derivation is the only signal
(ADR 0002 Part B). Each task declares an ``answer_type`` (year, number, name or
choice) and an answer format strict enough that two models giving the same
answer write it in a way the comparison recognises (design §5).

The questions were written for this benchmark. They ask for stable,
well-documented facts (dates, counts, capitals, authors, units), not for
anything that changes over time. The reference answers are used only to score;
they were written by hand and need a human spot-check before a recording.

Every fact appears once. The two sets split each type's list alternately (the
1st, 3rd, 5th, ... question to ``explore``, the 2nd, 4th, ... to ``confirm``),
so they have the same mix of types and share no question. The output is
deterministic. Every task is validated before it is written: its reference
answers must be readable as its type, the mock's correct answer must agree with
them and every mock distractor must disagree.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from dgi.tasks import Task
from dgi.verification import answers_equivalent

YEAR_FMT = "The year only, as digits, e.g. 1234. For a year before the common era, add BC, e.g. 100 BC."
CHOICE_FMT = "The letter of the correct option only: A, B, C or D."
NAME_FMT = {
    "capital": "The city's name only.",
    "author": "The author's surname only, e.g. 'Dickens'.",
    "artist": "The name the artist is usually known by, e.g. 'Turner' or 'Caravaggio'.",
    "composer": "The composer's surname only, e.g. 'Mozart'.",
    "scientist": "The person's surname only, e.g. 'Newton'.",
    "symbol": "The element symbol only, e.g. 'He'.",
    "currency": "The currency's name only, without the country, e.g. 'peso', not 'Mexican peso'.",
    "place": "The name only, without words such as 'Ocean', 'Mount', 'River', 'Desert' or 'Strait', e.g. 'Atlantic'.",
    "thing": "The name only, in one or two words.",
}

# ---------------------------------------------------------------------------
# Years: (question, year; negative for BC). Category "year".
# ---------------------------------------------------------------------------
YEARS: list[tuple[str, int]] = [
    ("In which year was the Battle of Hastings fought?", 1066),
    ("In which year did King John agree to Magna Carta at Runnymede?", 1215),
    ("In which year did Christopher Columbus's first voyage reach the Americas?", 1492),
    ("In which year did Martin Luther write his Ninety-five Theses?", 1517),
    ("In which year was the Spanish Armada defeated?", 1588),
    ("In which year did the Great Fire of London take place?", 1666),
    ("In which year did Isaac Newton first publish his Principia (Philosophiae Naturalis Principia Mathematica)?", 1687),
    ("In which year was the United States Declaration of Independence adopted?", 1776),
    ("In which year was the Bastille stormed in Paris?", 1789),
    ("In which year was the Battle of Trafalgar fought?", 1805),
    ("In which year was the Battle of Waterloo fought?", 1815),
    ("In which year was Charles Darwin's On the Origin of Species first published?", 1859),
    ("In which year did the American Civil War begin?", 1861),
    ("In which year was Abraham Lincoln assassinated?", 1865),
    ("In which year was the Suez Canal opened?", 1869),
    ("In which year did Dmitri Mendeleev publish his first periodic table of the elements?", 1869),
    ("In which year was Alexander Graham Bell granted his patent for the telephone?", 1876),
    ("In which year was the Statue of Liberty dedicated in New York Harbor?", 1886),
    ("In which year was the Eiffel Tower completed?", 1889),
    ("In which year were the first modern Olympic Games held in Athens?", 1896),
    ("In which year were the first Nobel Prizes awarded?", 1901),
    ("In which year did the Wright brothers make the first powered aeroplane flight?", 1903),
    ("In which year did Albert Einstein publish his paper on special relativity?", 1905),
    ("In which year did the RMS Titanic sink?", 1912),
    ("In which year did the First World War begin?", 1914),
    ("In which year was the Panama Canal opened?", 1914),
    ("In which year did the October Revolution take place in Russia?", 1917),
    ("In which year was the Treaty of Versailles signed?", 1919),
    ("In which year did Alexander Fleming discover penicillin?", 1928),
    ("In which year did the Wall Street Crash take place?", 1929),
    ("In which year was the first FIFA World Cup held?", 1930),
    ("In which year was the Empire State Building completed?", 1931),
    ("In which year was the Golden Gate Bridge opened?", 1937),
    ("In which year did Japan attack Pearl Harbor?", 1941),
    ("In which year did the D-Day landings in Normandy take place?", 1944),
    ("In which year was the United Nations founded?", 1945),
    ("In which year did India gain independence from British rule?", 1947),
    ("In which year was NATO founded?", 1949),
    ("In which year was the People's Republic of China proclaimed?", 1949),
    ("In which year did Watson and Crick publish the double-helix structure of DNA?", 1953),
    ("In which year was Sputnik 1 launched?", 1957),
    ("In which year did Yuri Gagarin become the first human in space?", 1961),
    ("In which year did construction of the Berlin Wall begin?", 1961),
    ("In which year did the Cuban Missile Crisis take place?", 1962),
    ("In which year was President John F. Kennedy assassinated?", 1963),
    ("In which year did Richard Nixon resign as President of the United States?", 1974),
    ("In which year was the Sydney Opera House opened?", 1973),
    ("In which year did the Chernobyl nuclear disaster take place?", 1986),
    ("In which year did the Berlin Wall fall?", 1989),
    ("In which year was Nelson Mandela released from prison?", 1990),
    ("In which year was the Hubble Space Telescope launched?", 1990),
    ("In which year was the Soviet Union dissolved?", 1991),
    ("In which year did Nelson Mandela become President of South Africa?", 1994),
    ("In which year was the Channel Tunnel between England and France opened?", 1994),
    ("In which year did euro banknotes and coins enter circulation?", 2002),
    ("In which year was the first iPhone released?", 2007),
    ("In which year was Julius Caesar assassinated?", -44),
    ("In which year was the Battle of Marathon fought?", -490),
    ("In which year did Alexander the Great die?", -323),
    ("In which year did Constantinople fall to the Ottoman Turks?", 1453),
    ("In which year was William Shakespeare born?", 1564),
    ("In which year did William Shakespeare die?", 1616),
    ("In which year was Wolfgang Amadeus Mozart born?", 1756),
    ("In which year was Ludwig van Beethoven born?", 1770),
    ("In which year was the Battle of Gettysburg fought?", 1863),
    ("In which year was Charles Dickens's A Christmas Carol first published?", 1843),
    ("In which year did Victoria become Queen of the United Kingdom?", 1837),
    ("In which year did Queen Victoria die?", 1901),
    ("In which year was Napoleon crowned Emperor of the French?", 1804),
    ("In which year did the United States make the Louisiana Purchase?", 1803),
    ("In which year was the Treaty of Paris signed that ended the American Revolutionary War?", 1783),
    ("In which year did James Cook first land at Botany Bay?", 1770),
    ("In which year did Edmund Hillary and Tenzing Norgay first reach the summit of Mount Everest?", 1953),
    ("In which year did Roger Bannister run the first mile in under four minutes?", 1954),
    ("In which year did Rosa Parks refuse to give up her bus seat in Montgomery, Alabama?", 1955),
    ("In which year did Martin Luther King Jr. give his 'I Have a Dream' speech?", 1963),
    ("In which year was the Woodstock music festival held?", 1969),
    ("In which year did the Space Shuttle Challenger break apart shortly after launch?", 1986),
    ("In which year did the September 11 attacks on the United States take place?", 2001),
    ("In which year was Wikipedia launched?", 2001),
    ("In which year was the Treaty of Rome, establishing the European Economic Community, signed?", 1957),
    ("In which year was the Maastricht Treaty signed?", 1992),
    ("In which year did the Korean War begin?", 1950),
    ("In which year did Saigon fall, ending the Vietnam War?", 1975),
    ("In which year did the Iranian Revolution overthrow the Shah?", 1979),
    ("In which year did Nicolaus Copernicus publish De revolutionibus orbium coelestium?", 1543),
    ("In which year did Edward Jenner first test his smallpox vaccine?", 1796),
    ("In which year did Marie Curie win her first Nobel Prize, in Physics?", 1903),
    ("In which year did Christiaan Barnard perform the first human heart transplant?", 1967),
    ("In which year was Dolly the sheep, the first mammal cloned from an adult cell, born?", 1996),
    ("In which year was the Human Genome Project declared complete?", 2003),
    ("In which year did Apollo 8 become the first crewed spacecraft to orbit the Moon?", 1968),
    ("According to tradition, in which year was Rome founded?", -753),
    ("In which year was the Battle of Thermopylae fought?", -480),
    ("In which year did Octavian receive the title Augustus, becoming the first Roman emperor?", -27),
    ("In which year was Mahatma Gandhi assassinated?", 1948),
    ("In which year did the UN General Assembly adopt the Universal Declaration of Human Rights?", 1948),
    ("In which year did the Battle of Stalingrad end?", 1943),
    ("In which year was an atomic bomb dropped on Hiroshima?", 1945),
    ("In which year was the Peace of Westphalia concluded?", 1648),
    ("In which year was the Constitution of the United States signed?", 1787),
    ("In which year did the Boston Tea Party take place?", 1773),
    ("In which year was Joan of Arc burned at the stake?", 1431),
    ("In which year was the Battle of Agincourt fought?", 1415),
    ("In which year was the Domesday Book compiled?", 1086),
    ("In which year did Samuel Morse send the telegraph message 'What hath God wrought'?", 1844),
    ("In which year did Thomas Edison invent the phonograph?", 1877),
    ("In which year did Charles Lindbergh make the first solo non-stop transatlantic flight?", 1927),
    ("In which year was the first Tour de France held?", 1903),
    ("In which year did the eruption of Mount Vesuvius bury Pompeii?", 79),
    ("In which year was Charlemagne crowned Emperor by the Pope?", 800),
    ("In which year was the Battle of Bosworth Field fought?", 1485),
    ("In which year did Henry VIII become King of England?", 1509),
    ("In which year did Elizabeth I become Queen of England?", 1558),
    ("In which year did Galileo Galilei die?", 1642),
    ("In which year was Charles Darwin born?", 1809),
    ("In which year was the first Super Bowl played?", 1967),
    ("In which year did the Summer Olympics take place in Berlin under the Nazi regime?", 1936),
    ("In which year was Hong Kong handed over from the United Kingdom to China?", 1997),
    ("In which year did the United Kingdom hold the referendum in which it voted to leave the European Union?", 2016),
]

# ---------------------------------------------------------------------------
# Numbers: (question, value as written, answer format, category).
# ---------------------------------------------------------------------------
ATOMIC = "A whole number only."
COUNT = "A whole number only, in digits."
NUMBERS: list[tuple[str, str, str, str]] = [
    ("What is the atomic number of hydrogen?", "1", ATOMIC, "atomic-number"),
    ("What is the atomic number of helium?", "2", ATOMIC, "atomic-number"),
    ("What is the atomic number of lithium?", "3", ATOMIC, "atomic-number"),
    ("What is the atomic number of carbon?", "6", ATOMIC, "atomic-number"),
    ("What is the atomic number of nitrogen?", "7", ATOMIC, "atomic-number"),
    ("What is the atomic number of oxygen?", "8", ATOMIC, "atomic-number"),
    ("What is the atomic number of fluorine?", "9", ATOMIC, "atomic-number"),
    ("What is the atomic number of neon?", "10", ATOMIC, "atomic-number"),
    ("What is the atomic number of sodium?", "11", ATOMIC, "atomic-number"),
    ("What is the atomic number of magnesium?", "12", ATOMIC, "atomic-number"),
    ("What is the atomic number of aluminium?", "13", ATOMIC, "atomic-number"),
    ("What is the atomic number of silicon?", "14", ATOMIC, "atomic-number"),
    ("What is the atomic number of phosphorus?", "15", ATOMIC, "atomic-number"),
    ("What is the atomic number of sulfur?", "16", ATOMIC, "atomic-number"),
    ("What is the atomic number of chlorine?", "17", ATOMIC, "atomic-number"),
    ("What is the atomic number of argon?", "18", ATOMIC, "atomic-number"),
    ("What is the atomic number of potassium?", "19", ATOMIC, "atomic-number"),
    ("What is the atomic number of calcium?", "20", ATOMIC, "atomic-number"),
    ("What is the atomic number of iron?", "26", ATOMIC, "atomic-number"),
    ("What is the atomic number of copper?", "29", ATOMIC, "atomic-number"),
    ("What is the atomic number of zinc?", "30", ATOMIC, "atomic-number"),
    ("What is the atomic number of silver?", "47", ATOMIC, "atomic-number"),
    ("What is the atomic number of gold?", "79", ATOMIC, "atomic-number"),
    ("What is the atomic number of uranium?", "92", ATOMIC, "atomic-number"),
    ("How many players does each team have on the field in a game of association football (soccer)?", "11", COUNT, "count"),
    ("How many players does each team have on the court in a game of basketball?", "5", COUNT, "count"),
    ("How many players does each team have on the field in rugby union?", "15", COUNT, "count"),
    ("How many players does the fielding team have on the field in baseball?", "9", COUNT, "count"),
    ("How many players does each team have on the court in indoor volleyball?", "6", COUNT, "count"),
    ("How many players does each team have on court in netball?", "7", COUNT, "count"),
    ("How many squares are there on a chessboard?", "64", COUNT, "count"),
    ("How many pieces does each player have at the start of a game of chess?", "16", COUNT, "count"),
    ("How many cards are in a standard deck of playing cards, without jokers?", "52", COUNT, "count"),
    ("How many keys does a standard modern piano have?", "88", COUNT, "count"),
    ("How many strings does a violin have?", "4", COUNT, "count"),
    ("How many strings does a standard guitar have?", "6", COUNT, "count"),
    ("How many symphonies did Ludwig van Beethoven complete?", "9", COUNT, "count"),
    ("How many sonnets are in the 1609 collection of Shakespeare's sonnets?", "154", COUNT, "count"),
    ("How many states are there in the United States?", "50", COUNT, "count"),
    ("How many senators sit in the United States Senate?", "100", COUNT, "count"),
    ("How many voting members does the United States House of Representatives have?", "435", COUNT, "count"),
    ("How many justices sit on the Supreme Court of the United States?", "9", COUNT, "count"),
    ("How many stripes are on the flag of the United States?", "13", COUNT, "count"),
    ("How many amendments make up the United States Bill of Rights?", "10", COUNT, "count"),
    ("How many permanent members does the UN Security Council have?", "5", COUNT, "count"),
    ("How many rings are in the Olympic symbol?", "5", COUNT, "count"),
    ("How many provinces does Canada have?", "10", COUNT, "count"),
    ("How many territories does Canada have?", "3", COUNT, "count"),
    ("How many states does Australia have?", "6", COUNT, "count"),
    ("How many planets are in the Solar System?", "8", COUNT, "count"),
    ("How many natural moons does Mars have?", "2", COUNT, "count"),
    ("How many chromosomes are in a typical human body cell?", "46", COUNT, "count"),
    ("How many bones are in a typical adult human skeleton?", "206", COUNT, "count"),
    ("How many teeth are in a full set of adult human teeth, wisdom teeth included?", "32", COUNT, "count"),
    ("How many hearts does an octopus have?", "3", COUNT, "count"),
    ("How many legs does an insect have?", "6", COUNT, "count"),
    ("How many legs does a spider have?", "8", COUNT, "count"),
    ("How many chambers does the human heart have?", "4", COUNT, "count"),
    ("How many letters are in the modern Greek alphabet?", "24", COUNT, "count"),
    ("How many letters are in the modern Russian alphabet?", "33", COUNT, "count"),
    ("How many books are in the main Harry Potter series?", "7", COUNT, "count"),
    ("How many minutes does a regulation association football (soccer) match last, without added time?", "90", COUNT, "count"),
    ("How many holes are played in a standard round of golf?", "18", COUNT, "count"),
    ("How many points is a touchdown worth in American football, before any conversion?", "6", COUNT, "count"),
    ("What is the maximum break in snooker, without a free ball?", "147", COUNT, "count"),
    ("How many hydrogen atoms are in a molecule of methane?", "4", COUNT, "count"),
    ("How many carbon atoms are in a molecule of glucose?", "6", COUNT, "count"),
    ("How many humps does a Bactrian camel have?", "2", COUNT, "count"),
    ("How many vertebrae are in the human neck (cervical vertebrae)?", "7", COUNT, "count"),
    ("How many pairs of ribs does a typical human have?", "12", COUNT, "count"),
    ("How many countries are members of the G7?", "7", COUNT, "count"),
    ("How many members did the Beatles have in their best-known line-up?", "4", COUNT, "count"),
    ("How many strings does a standard bass guitar have?", "4", COUNT, "count"),
    ("How many sides does a stop sign have in the United States?", "8", COUNT, "count"),
    ("How many wives did King Henry VIII of England have?", "6", COUNT, "count"),
    ("How many books are in the Torah (the Pentateuch)?", "5", COUNT, "count"),
    ("How many presidents' faces are carved into Mount Rushmore?", "4", COUNT, "count"),
    ("How many points is a field goal worth in American football?", "3", COUNT, "count"),
    ("How many players does each team have on the field in polo?", "4", COUNT, "count"),
    ("How many different coin denominations does the euro have?", "8", COUNT, "count"),
    ("How many arms does an octopus have?", "8", COUNT, "count"),
    ("How many compartments does a cow's stomach have?", "4", COUNT, "count"),
    ("How many years does a silver jubilee celebrate?", "25", COUNT, "count"),
    ("How many years does a diamond jubilee celebrate?", "60", COUNT, "count"),
    ("How many stickers are on one face of a standard 3x3x3 Rubik's Cube?", "9", COUNT, "count"),
    ("What is the length of a marathon in kilometres?", "42.195", "A number only, in kilometres, e.g. 10.5.", "measure"),
    ("At what temperature in degrees Fahrenheit does water boil at standard sea-level pressure?", "212",
     "A number only, in degrees Fahrenheit.", "measure"),
    ("At what temperature in degrees Fahrenheit does water freeze at standard pressure?", "32",
     "A number only, in degrees Fahrenheit.", "measure"),
    ("What is absolute zero in degrees Celsius?", "-273.15", "A number only, in degrees Celsius, e.g. -40.5.", "measure"),
    ("How many centimetres are in one inch, exactly?", "2.54", "A number only, in centimetres.", "measure"),
]

# ---------------------------------------------------------------------------
# Names: (question, accepted answers, group). The group sets the answer format.
# ---------------------------------------------------------------------------
NAMES: list[tuple[str, list[str], str]] = [
    ("What is the capital of Australia?", ["Canberra"], "capital"),
    ("What is the capital of Canada?", ["Ottawa"], "capital"),
    ("What is the capital of Brazil?", ["Brasília"], "capital"),
    ("What is the capital of Turkey?", ["Ankara"], "capital"),
    ("What is the capital of New Zealand?", ["Wellington"], "capital"),
    ("What is the capital of Norway?", ["Oslo"], "capital"),
    ("What is the capital of Portugal?", ["Lisbon"], "capital"),
    ("What is the capital of Peru?", ["Lima"], "capital"),
    ("What is the capital of Thailand?", ["Bangkok"], "capital"),
    ("What is the capital of South Korea?", ["Seoul"], "capital"),
    ("What is the capital of Nigeria?", ["Abuja"], "capital"),
    ("What is the capital of Morocco?", ["Rabat"], "capital"),
    ("What is the capital of Pakistan?", ["Islamabad"], "capital"),
    ("What is the capital of Saudi Arabia?", ["Riyadh"], "capital"),
    ("What is the capital of Colombia?", ["Bogotá"], "capital"),
    ("What is the capital of Poland?", ["Warsaw"], "capital"),
    ("What is the capital of Hungary?", ["Budapest"], "capital"),
    ("What is the capital of the Czech Republic?", ["Prague"], "capital"),
    ("What is the capital of Austria?", ["Vienna"], "capital"),
    ("What is the capital of Finland?", ["Helsinki"], "capital"),
    ("What is the capital of Kenya?", ["Nairobi"], "capital"),
    ("What is the capital of Argentina?", ["Buenos Aires"], "capital"),
    ("What is the capital of Cuba?", ["Havana"], "capital"),
    ("What is the capital of Ethiopia?", ["Addis Ababa"], "capital"),
    ("What is the capital of Iceland?", ["Reykjavík"], "capital"),
    ("What is the capital of the Philippines?", ["Manila"], "capital"),
    ("What is the capital of Uruguay?", ["Montevideo"], "capital"),
    ("What is the capital of Ecuador?", ["Quito"], "capital"),
    ("What is the capital of Bangladesh?", ["Dhaka"], "capital"),
    ("What is the capital of Cambodia?", ["Phnom Penh"], "capital"),
    ("Who wrote the novel Pride and Prejudice?", ["Austen"], "author"),
    ("Who wrote the novel Nineteen Eighty-Four?", ["Orwell"], "author"),
    ("Who wrote the novel Moby-Dick?", ["Melville"], "author"),
    ("Who wrote the novel Les Misérables?", ["Hugo"], "author"),
    ("Who wrote the novel The Great Gatsby?", ["Fitzgerald"], "author"),
    ("Who wrote The Prince (Il Principe)?", ["Machiavelli"], "author"),
    ("Who wrote the novel The Old Man and the Sea?", ["Hemingway"], "author"),
    ("Who wrote the novel Things Fall Apart?", ["Achebe"], "author"),
    ("Who wrote the novella The Metamorphosis?", ["Kafka"], "author"),
    ("Who wrote the novel Madame Bovary?", ["Flaubert"], "author"),
    ("Who wrote the novel Dracula?", ["Stoker"], "author"),
    ("Who wrote the novel Robinson Crusoe?", ["Defoe"], "author"),
    ("Who wrote Gulliver's Travels?", ["Swift"], "author"),
    ("Who wrote The Canterbury Tales?", ["Chaucer"], "author"),
    ("Who wrote the epic poem Paradise Lost?", ["Milton"], "author"),
    ("Who wrote The Hobbit?", ["Tolkien"], "author"),
    ("Who wrote the novel The Grapes of Wrath?", ["Steinbeck"], "author"),
    ("Who wrote the novel The Catcher in the Rye?", ["Salinger"], "author"),
    ("Who painted The Starry Night?", ["Van Gogh"], "artist"),
    ("Who painted Guernica?", ["Picasso"], "artist"),
    ("Who painted The Persistence of Memory?", ["Dalí"], "artist"),
    ("Who painted The Night Watch?", ["Rembrandt"], "artist"),
    ("Who painted Girl with a Pearl Earring?", ["Vermeer"], "artist"),
    ("Who painted The Scream?", ["Munch"], "artist"),
    ("Who painted the Water Lilies series of paintings?", ["Monet"], "artist"),
    ("Who painted The Birth of Venus?", ["Botticelli"], "artist"),
    ("Who sculpted The Thinker?", ["Rodin"], "artist"),
    ("Who painted the ceiling of the Sistine Chapel?", ["Michelangelo"], "artist"),
    ("Who painted The Kiss (1907-1908), covered in gold leaf?", ["Klimt"], "artist"),
    ("Who made the woodblock print The Great Wave off Kanagawa?", ["Hokusai"], "artist"),
    ("Who composed The Four Seasons?", ["Vivaldi"], "composer"),
    ("Who composed Boléro?", ["Ravel"], "composer"),
    ("Who composed The Rite of Spring?", ["Stravinsky"], "composer"),
    ("Who composed the oratorio Messiah?", ["Handel"], "composer"),
    ("Who composed the opera Carmen?", ["Bizet"], "composer"),
    ("Who composed the opera Aida?", ["Verdi"], "composer"),
    ("Who composed Rhapsody in Blue?", ["Gershwin"], "composer"),
    ("Who composed the orchestral suite The Planets?", ["Holst"], "composer"),
    ("Who composed the New World Symphony (Symphony No. 9 'From the New World')?", ["Dvořák"], "composer"),
    ("Who composed the opera Madama Butterfly?", ["Puccini"], "composer"),
    ("Who proposed the heliocentric model of the Solar System in De revolutionibus orbium coelestium?",
     ["Copernicus"], "scientist"),
    ("Who discovered the basic laws of inheritance through experiments on pea plants?", ["Mendel"], "scientist"),
    ("Who led the first expedition to reach the South Pole?", ["Amundsen"], "scientist"),
    ("Who formulated the uncertainty principle in quantum mechanics?", ["Heisenberg"], "scientist"),
    ("Who discovered electromagnetic induction in 1831?", ["Faraday"], "scientist"),
    ("Who formulated the three laws of planetary motion?", ["Kepler"], "scientist"),
    ("Who discovered the atomic nucleus through the gold foil experiment?", ["Rutherford"], "scientist"),
    ("What is the chemical symbol for gold?", ["Au"], "symbol"),
    ("What is the chemical symbol for silver?", ["Ag"], "symbol"),
    ("What is the chemical symbol for iron?", ["Fe"], "symbol"),
    ("What is the chemical symbol for lead?", ["Pb"], "symbol"),
    ("What is the chemical symbol for sodium?", ["Na"], "symbol"),
    ("What is the chemical symbol for potassium?", ["K"], "symbol"),
    ("What is the chemical symbol for mercury?", ["Hg"], "symbol"),
    ("What is the chemical symbol for tin?", ["Sn"], "symbol"),
    ("What is the currency of Japan?", ["yen"], "currency"),
    ("What is the currency of India?", ["rupee"], "currency"),
    ("What is the currency of South Africa?", ["rand"], "currency"),
    ("What is the currency of Brazil?", ["real"], "currency"),
    ("What is the currency of South Korea?", ["won"], "currency"),
    ("What is the currency of Poland?", ["złoty"], "currency"),
    ("What is the currency of Thailand?", ["baht"], "currency"),
    ("What is the currency of Hungary?", ["forint"], "currency"),
    ("What is the largest ocean on Earth?", ["Pacific"], "place"),
    ("What is the largest hot desert in the world?", ["Sahara"], "place"),
    ("What is the highest mountain on Earth above sea level?", ["Everest"], "place"),
    ("What is the largest island in the world that is not a continent?", ["Greenland"], "place"),
    ("Which river flows through Paris?", ["Seine"], "place"),
    ("Which river flows through London?", ["Thames"], "place"),
    ("Which river flows through both Vienna and Budapest?", ["Danube"], "place"),
    ("Which strait separates Spain from Morocco?", ["Gibraltar"], "place"),
    ("In which city is the Taj Mahal?", ["Agra"], "place"),
    ("In which country is Angkor Wat?", ["Cambodia"], "place"),
    ("In which country is the ancient city of Petra?", ["Jordan"], "place"),
    ("What is the largest moon of Saturn?", ["Titan"], "thing"),
    ("What is the largest moon of Jupiter?", ["Ganymede"], "thing"),
    ("What is the longest bone in the human body?", ["femur"], "thing"),
    ("Which gas makes up most of Earth's atmosphere?", ["nitrogen"], "thing"),
    ("What is the largest internal organ of the human body?", ["liver"], "thing"),
    ("What is the official language of Brazil?", ["Portuguese"], "thing"),
]

# ---------------------------------------------------------------------------
# Choices: (question, correct option, three wrong options). The correct option
# is placed at A, B, C, D in turn within each set, so in each set every letter is
# right a quarter of the time.
# ---------------------------------------------------------------------------
CHOICES: list[tuple[str, str, list[str]]] = [
    ("Which of these is a noble gas?", "Argon", ["Nitrogen", "Chlorine", "Hydrogen"]),
    ("Which of these animals is a mammal?", "Dolphin", ["Shark", "Trout", "Octopus"]),
    ("Which blood type is the universal donor for red blood cells?", "O negative", ["AB positive", "A positive", "B negative"]),
    ("Which planet has a day (one rotation) longer than its year?", "Venus", ["Mars", "Jupiter", "Saturn"]),
    ("Which organ produces insulin?", "Pancreas", ["Liver", "Kidney", "Spleen"]),
    ("Which vitamin does human skin make when exposed to sunlight?", "Vitamin D", ["Vitamin C", "Vitamin A", "Vitamin K"]),
    ("What is the SI unit of electrical resistance?", "Ohm", ["Volt", "Ampere", "Watt"]),
    ("What is the SI unit of force?", "Newton", ["Joule", "Pascal", "Watt"]),
    ("What is the SI unit of frequency?", "Hertz", ["Tesla", "Coulomb", "Henry"]),
    ("Which gas do plants take in for photosynthesis?", "Carbon dioxide", ["Oxygen", "Nitrogen", "Helium"]),
    ("What is the chemical formula of table salt?", "NaCl", ["KCl", "CaCO3", "NaHCO3"]),
    ("Which of these is not one of the three additive primary colours of light?", "Yellow", ["Red", "Green", "Blue"]),
    ("Which is the smallest country in the world by area?", "Vatican City", ["Monaco", "San Marino", "Liechtenstein"]),
    ("Which of these animals is native to Australia?", "Kangaroo", ["Giraffe", "Giant panda", "Jaguar"]),
    ("Which is the largest animal ever known to have lived?", "Blue whale", ["African elephant", "Argentinosaurus", "Sperm whale"]),
    ("Which is the fastest land animal?", "Cheetah", ["Lion", "Pronghorn", "Greyhound"]),
    ("Which of these birds cannot fly?", "Ostrich", ["Albatross", "Swift", "Peregrine falcon"]),
    ("Which of these animals is a marsupial?", "Koala", ["Giant panda", "Sloth", "Lemur"]),
    ("Which of these is a woodwind instrument?", "Clarinet", ["Trumpet", "Trombone", "Tuba"]),
    ("Which of these is a percussion instrument?", "Xylophone", ["Oboe", "Cello", "Bassoon"]),
    ("In which country is the city of Marrakesh?", "Morocco", ["Algeria", "Tunisia", "Egypt"]),
    ("Lake Titicaca lies on the border between Bolivia and which other country?", "Peru", ["Chile", "Argentina", "Brazil"]),
    ("Which language has the most native speakers?", "Mandarin Chinese", ["Spanish", "English", "Hindi"]),
    ("Which planet has the Great Red Spot, a giant storm?", "Jupiter", ["Saturn", "Neptune", "Mars"]),
    ("Which metal is liquid at room temperature?", "Mercury", ["Lead", "Tin", "Zinc"]),
    ("With which art movement is Claude Monet most associated?", "Impressionism", ["Cubism", "Surrealism", "Baroque"]),
    ("With which art movement is Pablo Picasso most associated?", "Cubism", ["Impressionism", "Pop art", "Rococo"]),
    ("Which of the Seven Wonders of the Ancient World still stands?", "Great Pyramid of Giza",
     ["Colossus of Rhodes", "Lighthouse of Alexandria", "Hanging Gardens of Babylon"]),
    ("In Greek mythology, who is the king of the gods?", "Zeus", ["Apollo", "Hermes", "Poseidon"]),
    ("Who is the Roman god of war?", "Mars", ["Jupiter", "Neptune", "Mercury"]),
    ("Who is the Norse god of thunder?", "Thor", ["Odin", "Loki", "Baldr"]),
    ("Which country hosted the 2016 Summer Olympics?", "Brazil", ["China", "United Kingdom", "Japan"]),
    ("Which sport is played with a shuttlecock?", "Badminton", ["Squash", "Tennis", "Table tennis"]),
    ("Which chess piece moves only diagonally?", "Bishop", ["Rook", "Knight", "Queen"]),
    ("In a eukaryotic cell, which structure holds most of the DNA?", "Nucleus", ["Ribosome", "Cell membrane", "Golgi apparatus"]),
    ("Which blood vessels carry blood away from the heart?", "Arteries", ["Veins", "Capillaries", "Venules"]),
    ("In which layer of the atmosphere is most of the ozone layer?", "Stratosphere", ["Troposphere", "Mesosphere", "Thermosphere"]),
    ("Marble is formed by the metamorphism of which rock?", "Limestone", ["Granite", "Basalt", "Sandstone"]),
    ("What does DNA stand for?", "Deoxyribonucleic acid",
     ["Diribonucleic acid", "Deoxyribose nitrate acid", "Dinucleotide acid"]),
    ("Which country gave the Statue of Liberty to the United States?", "France", ["United Kingdom", "Spain", "Italy"]),
    ("In which city is the Leaning Tower?", "Pisa", ["Florence", "Venice", "Rome"]),
    ("Which is the longest river in Europe?", "Volga", ["Danube", "Rhine", "Dnieper"]),
    ("Which mountain range is conventionally taken as part of the boundary between Europe and Asia?", "Ural Mountains",
     ["Alps", "Carpathians", "Pyrenees"]),
    ("Which desert in northern Chile is one of the driest places on Earth?", "Atacama", ["Gobi", "Kalahari", "Mojave"]),
    ("In which country is the city of Timbuktu?", "Mali", ["Niger", "Chad", "Sudan"]),
    ("The shores of which body of water are the lowest land on Earth?", "Dead Sea", ["Caspian Sea", "Red Sea", "Aral Sea"]),
    ("Who co-wrote The Communist Manifesto with Karl Marx?", "Friedrich Engels",
     ["Vladimir Lenin", "Leon Trotsky", "Georg Hegel"]),
    ("Which philosopher wrote The Republic?", "Plato", ["Aristotle", "Socrates", "Epicurus"]),
    ("Who was the tutor of Alexander the Great?", "Aristotle", ["Plato", "Socrates", "Diogenes"]),
    ("Which civilisation built Machu Picchu?", "Inca", ["Aztec", "Maya", "Olmec"]),
    ("Which civilisation built Chichén Itzá?", "Maya", ["Aztec", "Inca", "Olmec"]),
    ("Who was the first emperor of a unified China?", "Qin Shi Huang", ["Kublai Khan", "Sun Yat-sen", "Puyi"]),
    ("Which ship carried the Pilgrims to North America in 1620?", "Mayflower", ["Santa María", "Endeavour", "Beagle"]),
    ("Around which planet did Galileo discover four moons in 1610?", "Jupiter", ["Saturn", "Mars", "Uranus"]),
    ("Which element makes up most of the Sun's mass?", "Hydrogen", ["Helium", "Oxygen", "Carbon"]),
    ("What is the main component of natural gas?", "Methane", ["Propane", "Butane", "Ethane"]),
    ("Which acid is produced in the human stomach?", "Hydrochloric acid", ["Sulfuric acid", "Nitric acid", "Citric acid"]),
    ("Which cell fragments in the blood help it to clot?", "Platelets", ["Red blood cells", "White blood cells", "Antibodies"]),
    ("Nephrons are the working units of which organ?", "Kidney", ["Liver", "Lung", "Heart"]),
    ("Which is the largest artery in the human body?", "Aorta", ["Carotid artery", "Femoral artery", "Pulmonary artery"]),
    ("Which gland produces the hormone thyroxine?", "Thyroid", ["Adrenal gland", "Pituitary gland", "Pancreas"]),
    ("Which country's flag shows a red maple leaf?", "Canada", ["Lebanon", "Japan", "Switzerland"]),
    ("Which country's flag is a red disc on a white field?", "Japan", ["Bangladesh", "South Korea", "China"]),
    ("In which city is the headquarters of the United Nations?", "New York", ["Geneva", "Paris", "Washington, D.C."]),
    ("In which city does the International Court of Justice sit?", "The Hague", ["Geneva", "Brussels", "Strasbourg"]),
    ("Which of these organisations has its headquarters in Geneva?", "World Health Organization",
     ["UNESCO", "NATO", "International Monetary Fund"]),
    ("Which ocean lies between Africa and Australia?", "Indian Ocean", ["Atlantic Ocean", "Pacific Ocean", "Arctic Ocean"]),
    ("Which is the largest lake in Africa by area?", "Lake Victoria", ["Lake Tanganyika", "Lake Malawi", "Lake Chad"]),
    ("Which object was reclassified as a dwarf planet in 2006?", "Pluto", ["Neptune", "Uranus", "Mercury"]),
    ("Which metal is the best conductor of electricity?", "Silver", ["Copper", "Gold", "Aluminium"]),
    ("Which of these gemstones is a form of the mineral corundum?", "Ruby", ["Emerald", "Diamond", "Topaz"]),
    ("Which alphabet is used to write Russian?", "Cyrillic", ["Latin", "Greek", "Arabic"]),
    ("Which composer continued to compose after becoming almost completely deaf?", "Ludwig van Beethoven",
     ["Johann Sebastian Bach", "Frédéric Chopin", "Antonio Vivaldi"]),
    ("Who developed the general theory of relativity?", "Albert Einstein", ["Isaac Newton", "Niels Bohr", "Max Planck"]),
    ("Which bone protects the brain?", "Skull", ["Sternum", "Pelvis", "Scapula"]),
    ("Which planet is closest in size to Earth?", "Venus", ["Mars", "Mercury", "Neptune"]),
    ("Which planet is known as the Red Planet?", "Mars", ["Venus", "Mercury", "Saturn"]),
    ("Which of these is the hardest natural mineral?", "Diamond", ["Quartz", "Topaz", "Corundum"]),
    ("Which country is both the largest in the world by area and spans Europe and Asia?", "Russia",
     ["Kazakhstan", "Turkey", "China"]),
    ("What is the largest organ of the human body?", "Skin", ["Liver", "Brain", "Lungs"]),
]

SPLITS = ("explore", "confirm")
COUNTS = {"year": 120, "number": 90, "name": 110, "choice": 80}


def _year_text(y: int) -> str:
    return f"{-y} BC" if y < 0 else str(y)


def _year_tasks(years: list[tuple[str, int]] | None = None) -> list[dict[str, Any]]:
    out = []
    for prompt, y in YEARS if years is None else years:
        wrong = [_year_text(y + 1 if y != -1 else 1), _year_text(y - 10 if y - 10 != 0 else -10)]
        out.append({"category": "year", "prompt": prompt, "answer_format": YEAR_FMT,
                    "verifier": {"type": "none", "answer_type": "year"},
                    "accepted": [_year_text(y)], "distractors": wrong})
    return out


def _number_tasks(numbers: list[tuple[str, str, str, str]] | None = None) -> list[dict[str, Any]]:
    out = []
    for prompt, value, fmt, category in NUMBERS if numbers is None else numbers:
        v = float(value)
        wrong = [f"{v + 1:g}", f"{v + 10:g}"]
        out.append({"category": category, "prompt": prompt, "answer_format": fmt,
                    "verifier": {"type": "none", "answer_type": "number"},
                    "accepted": [value], "distractors": wrong})
    return out


def _name_tasks(names: list[tuple[str, list[str], str]] | None = None) -> list[dict[str, Any]]:
    names = NAMES if names is None else names
    out = []
    for i, (prompt, accepted, group) in enumerate(names):
        others = [a[0] for j, (_, a, g) in enumerate(names) if g == group and j != i]
        # Two other answers of the same kind, chosen by position so the output is deterministic.
        wrong = [others[i % len(others)], others[(i + 1) % len(others)]]
        out.append({"category": group, "prompt": prompt, "answer_format": NAME_FMT[group],
                    "verifier": {"type": "none", "answer_type": "name"},
                    "accepted": list(accepted), "distractors": wrong})
    return out


def _choice_tasks(choices: list[tuple[str, str, list[str]]] | None = None) -> list[dict[str, Any]]:
    out = []
    for i, (question, correct, wrong) in enumerate(CHOICES if choices is None else choices):
        # The sets take alternate questions, so the position follows i // 2: within each set
        # the correct answer cycles through A, B, C, D.
        position = (i // 2) % 4
        options = list(wrong)
        options.insert(position, correct)
        letters = "ABCD"
        prompt = question + "\n" + "\n".join(f"{letters[k]}) {o}" for k, o in enumerate(options))
        answer = letters[position]
        out.append({"category": "choice", "prompt": prompt, "answer_format": CHOICE_FMT,
                    "verifier": {"type": "none", "answer_type": "choice", "choices": "ABCD"},
                    "accepted": [answer], "distractors": [c for c in letters if c != answer][:2]})
    return out


def build(split: str) -> list[dict[str, Any]]:
    by_type = {"year": _year_tasks(), "number": _number_tasks(), "name": _name_tasks(), "choice": _choice_tasks()}
    for t, items in by_type.items():
        if len(items) != COUNTS[t]:
            raise SystemExit(f"{t}: {len(items)} questions, expected {COUNTS[t]}")
    prompts = [x["prompt"] for items in by_type.values() for x in items]
    if len(set(prompts)) != len(prompts):
        raise SystemExit("a question appears twice")
    offset = SPLITS.index(split)
    prefix = "e" if split == "explore" else "c"
    rows: list[dict[str, Any]] = []
    for items in by_type.values():
        for x in items[offset::2]:
            n = len(rows) + 1
            row = {"task_id": f"nocheck-{prefix}{n:03d}", "kind": "general", "category": x["category"],
                   "track": "no-check", "prompt": x["prompt"], "answer_format": x["answer_format"],
                   "verifier": x["verifier"], "reference": {"accepted_answers": x["accepted"]},
                   "mock": {"correct": x["accepted"][0], "distractors": x["distractors"]}}
            _validate(row)
            rows.append(row)
    return rows


def _validate(row: dict[str, Any]) -> None:
    task = Task.from_dict(row)  # refuses a reference answer that cannot be read as the declared type
    first = row["reference"]["accepted_answers"][0]
    for a in row["reference"]["accepted_answers"]:
        if answers_equivalent(task, a, first) is not True and row["verifier"]["answer_type"] != "name":
            raise SystemExit(f"{row['task_id']}: accepted answers {a!r} and {first!r} disagree")
    if answers_equivalent(task, row["mock"]["correct"], first) is not True:
        raise SystemExit(f"{row['task_id']}: the mock's correct answer does not agree with the reference")
    for d in row["mock"]["distractors"]:
        if any(answers_equivalent(task, d, a) is not False for a in row["reference"]["accepted_answers"]):
            raise SystemExit(f"{row['task_id']}: distractor {d!r} does not clearly disagree with the reference")


def main(argv: list[str]) -> None:
    if len(argv) != 1 or argv[0] not in SPLITS:
        raise SystemExit(f"usage: generate_nocheck.py {{{'|'.join(SPLITS)}}}")
    split = argv[0]
    rows = build(split)
    other = "confirm" if split == "explore" else "explore"
    print(f"// DGI benchmark of factual questions without an objective check ({split} set, {len(rows)} tasks): "
          f"generated by benchmarks/generate_nocheck.py {split}; do not edit by hand.")
    print(f"// Written for ADR 0002 §4. Shares no question with the {other} set. Every reference answer can be read "
          "as its answer_type; every mock distractor disagrees with it.")
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
