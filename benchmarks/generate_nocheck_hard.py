"""Generate a benchmark of harder factual questions that have no objective check.

    python benchmarks/generate_nocheck_hard.py > benchmarks/nocheck-hard.jsonl

The two sets made by ``generate_nocheck.py`` turned out easy for the six-model
pool: about 93% of answers were right before any rule was applied
(docs/results/nocheck-agreement.md). That confirmed ADR 0002 Part B on easy
questions but could not show how *agreed* behaves where models are often
wrong. This set asks about facts that are just as stable and well documented,
but less often repeated: lesser-known battles and treaties, heavier elements,
chromosome counts, polyhedra, capitals of smaller countries, and so on.

"Harder" is a judgement made before any recording, not a measurement. The test
page (docs/results/nocheck-hard.md) fixes in advance how hard the set must turn
out to be for its result to speak to hard questions.

One set of 200 tasks, ``nocheck-h001`` to ``nocheck-h200``, with the same mix
of answer types as the earlier sets (60 years, 45 numbers, 55 names, 40
multiple-choice). It shares no question with any other benchmark. The task
builders, answer formats and validation are those of ``generate_nocheck.py``:
every reference answer must be readable as its type, the mock's correct answer
must agree with it and every mock distractor must disagree. The reference
answers were written by hand and need a human spot-check before a recording.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_nocheck as base  # the shared task builders

ATOMIC, COUNT = base.ATOMIC, base.COUNT
COUNTS = {"year": 60, "number": 45, "name": 55, "choice": 40}

YEARS: list[tuple[str, int]] = [
    ("In which year did the Edict of Milan grant toleration to Christians in the Roman Empire?", 313),
    ("In which year was the First Council of Nicaea held?", 325),
    ("In which year was the Battle of Adrianople fought, in which the Goths killed Emperor Valens?", 378),
    ("In which year did the Visigoths under Alaric sack Rome?", 410),
    ("In which year was the Battle of the Yarmuk fought between the Byzantine Empire and the Rashidun Caliphate?", 636),
    ("In which year did Charles Martel defeat an Umayyad army at the Battle of Tours (Poitiers)?", 732),
    ("In which year was the Battle of Talas fought between the Abbasid Caliphate and Tang China?", 751),
    ("In which year was the Treaty of Verdun, dividing the Carolingian Empire, signed?", 843),
    ("In which year did Otto I defeat the Magyars at the Battle of Lechfeld?", 955),
    ("In which year did the East-West Schism between the Roman and Eastern churches take place?", 1054),
    ("In which year was the Battle of Manzikert fought?", 1071),
    ("In which year did the armies of the First Crusade capture Jerusalem?", 1099),
    ("In which year did Saladin defeat the crusaders at the Battle of Hattin?", 1187),
    ("In which year was the Battle of Bouvines fought?", 1214),
    ("In which year did the Mongols defeat the Hungarians at the Battle of Mohi?", 1241),
    ("In which year did the Mamluks defeat the Mongols at the Battle of Ain Jalut?", 1260),
    ("In which year was the Battle of Bannockburn fought?", 1314),
    ("In which year was the Battle of Crécy fought?", 1346),
    ("In which year was the Battle of Kosovo fought between the Serbs and the Ottomans?", 1389),
    ("In which year was the Battle of Grunwald (Tannenberg) fought against the Teutonic Knights?", 1410),
    ("In which year was the Battle of Varna fought?", 1444),
    ("In which year was the Treaty of Tordesillas signed?", 1494),
    ("In which year did Martin Luther appear before the Diet of Worms?", 1521),
    ("In which year was the Battle of Mohács fought, in which King Louis II of Hungary was killed?", 1526),
    ("In which year was the Peace of Augsburg concluded?", 1555),
    ("In which year was the naval Battle of Lepanto fought?", 1571),
    ("In which year did the St. Bartholomew's Day massacre take place in Paris?", 1572),
    ("In which year did Henry IV of France issue the Edict of Nantes?", 1598),
    ("In which year was the Battle of White Mountain fought near Prague?", 1620),
    ("In which year was the Battle of Lützen fought, in which King Gustavus Adolphus of Sweden was killed?", 1632),
    ("In which year was the Treaty of the Pyrenees between France and Spain signed?", 1659),
    ("In which year was the Ottoman siege of Vienna broken at the Battle of Vienna (Kahlenberg)?", 1683),
    ("In which year did the Glorious Revolution in England take place?", 1688),
    ("In which year was the Treaty of Nerchinsk between Russia and Qing China signed?", 1689),
    ("In which year was the Treaty of Karlowitz signed?", 1699),
    ("In which year was the Battle of Blenheim fought?", 1704),
    ("In which year did the Acts of Union create the Kingdom of Great Britain?", 1707),
    ("In which year did Peter the Great defeat Charles XII of Sweden at the Battle of Poltava?", 1709),
    ("In which year was the Treaty of Utrecht, ending the War of the Spanish Succession, first signed?", 1713),
    ("In which year was the Treaty of Nystad, ending the Great Northern War, signed?", 1721),
    ("In which year was the Battle of Culloden fought?", 1746),
    ("In which year did Robert Clive win the Battle of Plassey?", 1757),
    ("In which year was the Treaty of Küçük Kaynarca between Russia and the Ottoman Empire signed?", 1774),
    ("In which year did the British army surrender after the Battles of Saratoga?", 1777),
    ("In which year was the Battle of Valmy fought?", 1792),
    ("In which year did Nelson defeat the French fleet at the Battle of the Nile (Aboukir Bay)?", 1798),
    ("In which year was the Battle of Austerlitz fought?", 1805),
    ("In which year was the Battle of Borodino fought?", 1812),
    ("In which year was the Battle of Leipzig (the Battle of the Nations) fought?", 1813),
    ("In which year was the naval Battle of Navarino fought?", 1827),
    ("In which year was the Treaty of Waitangi signed in New Zealand?", 1840),
    ("In which year was the Treaty of Nanking, ending the First Opium War, signed?", 1842),
    ("In which year was the Convention of Kanagawa between the United States and Japan signed?", 1854),
    ("In which year was the Battle of Solferino fought?", 1859),
    ("In which year was the Battle of Königgrätz (Sadowa) fought?", 1866),
    ("In which year did the Meiji Restoration take place in Japan?", 1868),
    ("In which year was Napoleon III captured at the Battle of Sedan?", 1870),
    ("In which year did Ethiopia defeat Italy at the Battle of Adwa?", 1896),
    ("In which year was the naval Battle of Tsushima fought?", 1905),
    ("In which year was the Treaty of Brest-Litovsk between Soviet Russia and the Central Powers signed?", 1918),
]


def _atomic(element: str, z: int) -> tuple[str, str, str, str]:
    return (f"What is the atomic number of {element}?", str(z), ATOMIC, "atomic-number")


def _chromosomes(organism: str, n: int) -> tuple[str, str, str, str]:
    return (f"How many chromosomes are in a typical body (diploid) cell of {organism}?", str(n), COUNT, "chromosomes")


NUMBERS: list[tuple[str, str, str, str]] = [
    _atomic("scandium", 21), _atomic("vanadium", 23), _atomic("chromium", 24), _atomic("manganese", 25),
    _atomic("cobalt", 27), _atomic("gallium", 31), _atomic("germanium", 32), _atomic("arsenic", 33),
    _atomic("selenium", 34), _atomic("rubidium", 37), _atomic("strontium", 38), _atomic("zirconium", 40),
    _atomic("molybdenum", 42), _atomic("palladium", 46), _atomic("cadmium", 48), _atomic("antimony", 51),
    _atomic("tellurium", 52), _atomic("caesium", 55), _atomic("iridium", 77), _atomic("osmium", 76),
    _atomic("platinum", 78), _atomic("bismuth", 83), _atomic("radon", 86), _atomic("thorium", 90),
    _atomic("plutonium", 94),
    _chromosomes("a domestic dog", 78), _chromosomes("a domestic cat", 38), _chromosomes("a horse", 64),
    _chromosomes("a chimpanzee", 48), _chromosomes("domestic cattle", 60), _chromosomes("a domestic pig", 38),
    _chromosomes("a house mouse", 40), _chromosomes("the fruit fly Drosophila melanogaster", 8),
    ("How many vertices does a regular dodecahedron have?", "20", COUNT, "polyhedron"),
    ("How many edges does a regular dodecahedron have?", "30", COUNT, "polyhedron"),
    ("How many vertices does a regular icosahedron have?", "12", COUNT, "polyhedron"),
    ("How many edges does a regular octahedron have?", "12", COUNT, "polyhedron"),
    ("How many faces does a truncated icosahedron (the shape of a classic football) have?", "32", COUNT, "polyhedron"),
    ("How many vertices does a truncated icosahedron have?", "60", COUNT, "polyhedron"),
    ("How many surahs (chapters) does the Quran have?", "114", COUNT, "count"),
    ("How many cantos are in Dante's Inferno, the introductory canto included?", "34", COUNT, "count"),
    ("How many psalms are in the Book of Psalms in Protestant Bibles?", "150", COUNT, "count"),
    ("How many numbered symphonies did Joseph Haydn write?", "104", COUNT, "count"),
    ("How many players does each team have on the field in Australian rules football?", "18", COUNT, "count"),
    ("How many players does each team have on the field in rugby league?", "13", COUNT, "count"),
]

NAMES: list[tuple[str, list[str], str]] = [
    ("What is the capital of Burkina Faso?", ["Ouagadougou"], "capital"),
    ("What is the capital of Bhutan?", ["Thimphu"], "capital"),
    ("What is the capital of Kyrgyzstan?", ["Bishkek"], "capital"),
    ("What is the capital of Tajikistan?", ["Dushanbe"], "capital"),
    ("What is the capital of Mongolia?", ["Ulaanbaatar", "Ulan Bator"], "capital"),
    ("What is the capital of Laos?", ["Vientiane"], "capital"),
    ("What is the capital of Paraguay?", ["Asunción"], "capital"),
    ("What is the capital of Honduras?", ["Tegucigalpa"], "capital"),
    ("What is the capital of Suriname?", ["Paramaribo"], "capital"),
    ("What is the capital of Namibia?", ["Windhoek"], "capital"),
    ("What is the capital of Botswana?", ["Gaborone"], "capital"),
    ("What is the capital of Malawi?", ["Lilongwe"], "capital"),
    ("What is the capital of Mauritania?", ["Nouakchott"], "capital"),
    ("What is the official capital of Côte d'Ivoire?", ["Yamoussoukro"], "capital"),
    ("What is the official capital of Tanzania?", ["Dodoma"], "capital"),
    ("What is the chemical symbol for tungsten?", ["W"], "symbol"),
    ("What is the chemical symbol for antimony?", ["Sb"], "symbol"),
    ("What is the chemical symbol for hafnium?", ["Hf"], "symbol"),
    ("What is the chemical symbol for niobium?", ["Nb"], "symbol"),
    ("What is the chemical symbol for ytterbium?", ["Yb"], "symbol"),
    ("What is the chemical symbol for tantalum?", ["Ta"], "symbol"),
    ("What is the chemical symbol for ruthenium?", ["Ru"], "symbol"),
    ("What is the chemical symbol for dysprosium?", ["Dy"], "symbol"),
    ("Who wrote the novel Buddenbrooks?", ["Mann"], "author"),
    ("Who wrote the novel Dead Souls?", ["Gogol"], "author"),
    ("Who wrote the novel The Master and Margarita?", ["Bulgakov"], "author"),
    ("Who wrote the novel Oblomov?", ["Goncharov"], "author"),
    ("Who wrote the novel Effi Briest?", ["Fontane"], "author"),
    ("Who wrote the novel Germinal?", ["Zola"], "author"),
    ("Who wrote the novel Le Père Goriot?", ["Balzac"], "author"),
    ("Who wrote the novel The Red and the Black (Le Rouge et le Noir)?", ["Stendhal"], "author"),
    ("Who wrote the novel The Life and Opinions of Tristram Shandy, Gentleman?", ["Sterne"], "author"),
    ("Who wrote The Pilgrim's Progress?", ["Bunyan"], "author"),
    ("Who composed the cantata Carmina Burana?", ["Orff"], "composer"),
    ("Who composed the tone poem Finlandia?", ["Sibelius"], "composer"),
    ("Who composed the cycle of symphonic poems Má vlast, which includes Vltava (The Moldau)?", ["Smetana"], "composer"),
    ("Who composed the piano suite Pictures at an Exhibition?", ["Mussorgsky", "Musorgsky", "Moussorgsky"], "composer"),
    ("Who composed the Symphonie fantastique?", ["Berlioz"], "composer"),
    ("Who composed the opera Prince Igor?", ["Borodin"], "composer"),
    ("Who composed the three Gymnopédies for piano?", ["Satie"], "composer"),
    ("Who discovered the neutron in 1932?", ["Chadwick"], "scientist"),
    ("Who discovered X-rays in 1895?", ["Röntgen", "Roentgen"], "scientist"),
    ("Who discovered radioactivity in uranium salts in 1896?", ["Becquerel"], "scientist"),
    ("Who proposed the theory of continental drift in 1912?", ["Wegener"], "scientist"),
    ("Who formulated the exclusion principle for electrons in 1925?", ["Pauli"], "scientist"),
    ("Who discovered Pluto in 1930?", ["Tombaugh"], "scientist"),
    ("Who discovered the positron in 1932?", ["Anderson"], "scientist"),
    ("Who synthesised urea from inorganic starting materials in 1828?", ["Wöhler", "Woehler"], "scientist"),
    ("Who discovered the planet Uranus in 1781?", ["Herschel"], "scientist"),
    ("What is the highest mountain in South America?", ["Aconcagua"], "place"),
    ("What is the longest river in Asia?", ["Yangtze", "Chang Jiang"], "place"),
    ("Which strait runs through Istanbul, linking the Black Sea to the Sea of Marmara?", ["Bosporus", "Bosphorus"], "place"),
    ("Which river flows through Baghdad?", ["Tigris"], "place"),
    ("Into which sea does the Volga flow?", ["Caspian"], "place"),
    ("What is the highest mountain in Africa?", ["Kilimanjaro"], "place"),
]

CHOICES: list[tuple[str, str, list[str]]] = [
    ("Which element has the highest electronegativity?", "Fluorine", ["Oxygen", "Chlorine", "Nitrogen"]),
    ("In which part of a cell are proteins synthesised?", "Ribosome", ["Golgi apparatus", "Lysosome", "Mitochondrion"]),
    ("Which gas makes up most of the atmosphere of Mars?", "Carbon dioxide", ["Nitrogen", "Argon", "Oxygen"]),
    ("Which planet does the moon Triton orbit?", "Neptune", ["Uranus", "Saturn", "Jupiter"]),
    ("Which of these minerals is hardest on the Mohs scale?", "Topaz", ["Quartz", "Orthoclase feldspar", "Apatite"]),
    ("Which of these languages is not Indo-European?", "Hungarian", ["Polish", "Persian", "Welsh"]),
    ("Who wrote the Critique of Pure Reason?", "Immanuel Kant", ["Georg Hegel", "David Hume", "Gottfried Leibniz"]),
    ("Who painted The Garden of Earthly Delights?", "Hieronymus Bosch",
     ["Pieter Bruegel the Elder", "Jan van Eyck", "Albrecht Dürer"]),
    ("Which Chinese dynasty built most of the Great Wall as it stands today?", "Ming", ["Qin", "Han", "Tang"]),
    ("Which Roman emperor began the wall across northern Britain in AD 122?", "Hadrian",
     ["Trajan", "Antoninus Pius", "Claudius"]),
    ("Who proved Fermat's Last Theorem in the 1990s?", "Andrew Wiles",
     ["Grigori Perelman", "David Hilbert", "Carl Friedrich Gauss"]),
    ("Which gland secretes the hormone melatonin?", "Pineal gland", ["Pituitary gland", "Thyroid gland", "Adrenal gland"]),
    ("A deficiency of which vitamin causes beriberi?", "Vitamin B1 (thiamine)", ["Vitamin C", "Vitamin D", "Vitamin B12"]),
    ("A deficiency of which vitamin causes pellagra?", "Vitamin B3 (niacin)", ["Vitamin A", "Vitamin K", "Vitamin E"]),
    ("Which of these noble gases is radioactive?", "Radon", ["Xenon", "Krypton", "Neon"]),
    ("Which planet has the shortest day (one rotation)?", "Jupiter", ["Saturn", "Earth", "Mars"]),
    ("Which organ produces bile?", "Liver", ["Gallbladder", "Pancreas", "Spleen"]),
    ("Which part of the brain chiefly coordinates balance and fine movement?", "Cerebellum",
     ["Medulla oblongata", "Hypothalamus", "Thalamus"]),
    ("Which particle carries the electromagnetic force?", "Photon", ["Gluon", "W boson", "Higgs boson"]),
    ("Which quark has the largest mass?", "Top", ["Bottom", "Charm", "Strange"]),
    ("What is the SI unit of magnetic flux?", "Weber", ["Tesla", "Henry", "Gauss"]),
    ("What is the SI unit of electrical capacitance?", "Farad", ["Henry", "Siemens", "Coulomb"]),
    ("What is the SI unit of illuminance?", "Lux", ["Lumen", "Candela", "Nit"]),
    ("What is the SI unit of absorbed dose of ionising radiation?", "Gray", ["Sievert", "Becquerel", "Roentgen"]),
    ("Which river forms much of the border between the United States and Mexico?", "Rio Grande",
     ["Colorado", "Pecos", "Gila"]),
    ("Which of these countries is landlocked?", "Paraguay", ["Uruguay", "Chile", "Peru"]),
    ("Who composed the opera Fidelio?", "Ludwig van Beethoven",
     ["Wolfgang Amadeus Mozart", "Carl Maria von Weber", "Joseph Haydn"]),
    ("Who wrote Leviathan (1651)?", "Thomas Hobbes", ["John Locke", "David Hume", "Francis Bacon"]),
    ("Which planet has the highest average surface temperature?", "Venus", ["Mercury", "Mars", "Jupiter"]),
    ("Which white blood cells give rise to the cells that make antibodies?", "B lymphocytes",
     ["T lymphocytes", "Neutrophils", "Eosinophils"]),
    ("Who wrote Thus Spoke Zarathustra?", "Friedrich Nietzsche",
     ["Arthur Schopenhauer", "Søren Kierkegaard", "Martin Heidegger"]),
    ("Who wrote The Social Contract (1762)?", "Jean-Jacques Rousseau", ["Voltaire", "Montesquieu", "Denis Diderot"]),
    ("In which country is the city of Samarkand?", "Uzbekistan", ["Turkmenistan", "Kazakhstan", "Afghanistan"]),
    ("In which country are the ruins of Persepolis?", "Iran", ["Iraq", "Turkey", "Syria"]),
    ("Into which sea does the Danube flow?", "Black Sea", ["Adriatic Sea", "Aegean Sea", "Caspian Sea"]),
    ("Which is the highest mountain in North America?", "Denali", ["Mount Logan", "Mount Whitney", "Mount Rainier"]),
    ("Which element is the most abundant in Earth's crust by mass?", "Oxygen", ["Silicon", "Aluminium", "Iron"]),
    ("Which of these metals has the highest melting point?", "Tungsten", ["Iron", "Titanium", "Platinum"]),
    ("Who discovered the electron in 1897?", "J. J. Thomson", ["Ernest Rutherford", "Niels Bohr", "James Chadwick"]),
    ("Which emperor commissioned the Hagia Sophia that stands in Istanbul today, completed in 537?", "Justinian I",
     ["Constantine I", "Theodosius II", "Basil II"]),
]


def build() -> list[dict[str, Any]]:
    by_type = {"year": base._year_tasks(YEARS), "number": base._number_tasks(NUMBERS),
               "name": base._name_tasks(NAMES), "choice": base._choice_tasks(CHOICES)}
    for t, items in by_type.items():
        if len(items) != COUNTS[t]:
            raise SystemExit(f"{t}: {len(items)} questions, expected {COUNTS[t]}")
    prompts = [x["prompt"] for items in by_type.values() for x in items]
    if len(set(prompts)) != len(prompts):
        raise SystemExit("a question appears twice")
    rows: list[dict[str, Any]] = []
    for items in by_type.values():
        for x in items:
            row = {"task_id": f"nocheck-h{len(rows) + 1:03d}", "kind": "general", "category": x["category"],
                   "track": "no-check", "prompt": x["prompt"], "answer_format": x["answer_format"],
                   "verifier": x["verifier"], "reference": {"accepted_answers": x["accepted"]},
                   "mock": {"correct": x["accepted"][0], "distractors": x["distractors"]}}
            base._validate(row)
            rows.append(row)
    return rows


def main(argv: list[str]) -> None:
    if argv:
        raise SystemExit("usage: generate_nocheck_hard.py")
    rows = build()
    print(f"// DGI benchmark of harder factual questions without an objective check ({len(rows)} tasks): "
          "generated by benchmarks/generate_nocheck_hard.py; do not edit by hand.")
    print("// Written for docs/results/nocheck-hard.md. Shares no question with any other benchmark. Every reference "
          "answer can be read as its answer_type; every mock distractor disagrees with it.")
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
