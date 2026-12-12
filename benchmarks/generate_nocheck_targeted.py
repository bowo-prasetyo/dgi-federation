"""Generate a benchmark of factual questions, of the kinds the pool got wrong, that have no objective check.

    python benchmarks/generate_nocheck_targeted.py > benchmarks/nocheck-targeted.jsonl

The first harder set (``generate_nocheck_hard.py``) did not turn out hard
enough: 84.5% of hypotheses were right before any rule was applied, above the
75% limit fixed in advance (docs/results/nocheck-hard.md). Its wrong answers
sat in a few kinds of question: authors of less-read works, discoverers,
composers, chromosome counts and polyhedra. Years, capitals, atomic numbers,
element symbols and multiple choice stayed easy for these models.

This set therefore asks only questions of the kinds that were hard, and none of
the kinds that were easy. Kinds were chosen from that recording; no question
is taken from it or from any other benchmark, and no question was chosen
because a model was seen to get it wrong.

One set of 200 tasks, ``nocheck-t001`` to ``nocheck-t200``: 120 names (45
authors, 40 scientists, 35 composers) and 80 numbers (30 chromosome counts, 25
polyhedra, 25 atom counts in a named molecule). The task builders, answer
formats and validation are those of ``generate_nocheck.py``. Every polyhedron
answer satisfies Euler's formula with the other two counts of the same solid
(checked below), and every atom count is read from the molecular formula given
in the comment. The reference answers were written by hand and need a human
spot-check before a recording.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_nocheck as base  # the shared task builders

COUNT = base.COUNT
COUNTS = {"number": 80, "name": 120}


def _chromosomes(organism: str, n: int) -> tuple[str, str, str, str]:
    return (f"How many chromosomes are in a typical body (diploid) cell of {organism}?", str(n), COUNT, "chromosomes")


CHROMOSOMES: list[tuple[str, str, str, str]] = [
    _chromosomes("a donkey", 62), _chromosomes("a domestic sheep", 54), _chromosomes("a domestic goat", 60),
    _chromosomes("a domestic chicken", 78), _chromosomes("a domestic turkey", 80),
    _chromosomes("the brown rat (Rattus norvegicus)", 42), _chromosomes("a European rabbit", 44),
    _chromosomes("a guinea pig", 64), _chromosomes("a golden (Syrian) hamster", 44),
    _chromosomes("a gorilla", 48), _chromosomes("an orangutan", 48),
    _chromosomes("a dromedary camel", 74), _chromosomes("an Asian elephant", 56),
    _chromosomes("the zebrafish (Danio rerio)", 50), _chromosomes("the African clawed frog (Xenopus laevis)", 36),
    _chromosomes("rice (Oryza sativa)", 24), _chromosomes("maize (Zea mays)", 20),
    _chromosomes("bread wheat (Triticum aestivum)", 42), _chromosomes("the cultivated potato (Solanum tuberosum)", 48),
    _chromosomes("the tomato (Solanum lycopersicum)", 24), _chromosomes("the garden pea (Pisum sativum)", 14),
    _chromosomes("barley (Hordeum vulgare)", 14), _chromosomes("the onion (Allium cepa)", 16),
    _chromosomes("the soybean (Glycine max)", 40), _chromosomes("upland cotton (Gossypium hirsutum)", 52),
    _chromosomes("the thale cress Arabidopsis thaliana", 10),
    _chromosomes("the malaria mosquito Anopheles gambiae", 6),
    ("How many chromosomes are in a typical body cell of a hermaphrodite of the nematode Caenorhabditis elegans?",
     "12", COUNT, "chromosomes"),
    ("How many chromosomes are in a typical body cell of a female (worker) honeybee?", "32", COUNT, "chromosomes"),
    ("How many chromosomes are in a typical body cell of the Cavendish banana, which is triploid?",
     "33", COUNT, "chromosomes"),
]

# (faces, edges, vertices) of each solid; Euler's formula F - E + V = 2 is checked in build().
SOLIDS: dict[str, tuple[int, int, int]] = {
    "truncated icosahedron": (32, 90, 60),
    "rhombicosidodecahedron": (62, 120, 60),
    "snub cube": (38, 60, 24),
    "truncated octahedron": (14, 36, 24),
    "cuboctahedron": (14, 24, 12),
    "icosidodecahedron": (32, 60, 30),
    "truncated tetrahedron": (8, 18, 12),
    "rhombicuboctahedron (small rhombicuboctahedron)": (26, 48, 24),
    "truncated cuboctahedron (great rhombicuboctahedron)": (26, 72, 48),
    "snub dodecahedron": (92, 150, 60),
}
_PARTS = {"faces": 0, "edges": 1, "vertices": 2}


def _solid(solid: str, part: str) -> tuple[str, str, str, str]:
    return (f"How many {part} does a {solid} have?", str(SOLIDS[solid][_PARTS[part]]), COUNT, "polyhedron")


POLYHEDRA: list[tuple[str, str, str, str]] = [
    _solid("truncated icosahedron", "edges"),
    _solid("rhombicosidodecahedron", "faces"), _solid("rhombicosidodecahedron", "edges"),
    _solid("rhombicosidodecahedron", "vertices"),
    _solid("snub cube", "faces"), _solid("snub cube", "edges"), _solid("snub cube", "vertices"),
    _solid("truncated octahedron", "faces"), _solid("truncated octahedron", "edges"),
    _solid("cuboctahedron", "faces"), _solid("cuboctahedron", "edges"), _solid("cuboctahedron", "vertices"),
    _solid("icosidodecahedron", "faces"), _solid("icosidodecahedron", "edges"),
    _solid("icosidodecahedron", "vertices"),
    _solid("truncated tetrahedron", "faces"), _solid("truncated tetrahedron", "edges"),
    _solid("truncated tetrahedron", "vertices"),
    _solid("rhombicuboctahedron (small rhombicuboctahedron)", "faces"),
    _solid("rhombicuboctahedron (small rhombicuboctahedron)", "edges"),
    _solid("rhombicuboctahedron (small rhombicuboctahedron)", "vertices"),
    _solid("truncated cuboctahedron (great rhombicuboctahedron)", "faces"),
    _solid("truncated cuboctahedron (great rhombicuboctahedron)", "edges"),
    _solid("truncated cuboctahedron (great rhombicuboctahedron)", "vertices"),
    _solid("snub dodecahedron", "faces"),
]


def _atoms(element: str, molecule: str, n: int) -> tuple[str, str, str, str]:
    return (f"How many {element} atoms are in one molecule of {molecule}?", str(n), COUNT, "atoms")


ATOMS: list[tuple[str, str, str, str]] = [
    _atoms("carbon", "caffeine", 8),            # C8H10N4O2
    _atoms("carbon", "aspirin (acetylsalicylic acid)", 9),  # C9H8O4
    _atoms("carbon", "cholesterol", 27),        # C27H46O
    _atoms("carbon", "nicotine", 10),           # C10H14N2
    _atoms("carbon", "ibuprofen", 13),          # C13H18O2
    _atoms("carbon", "paracetamol (acetaminophen)", 8),  # C8H9NO2
    _atoms("carbon", "dopamine", 8),            # C8H11NO2
    _atoms("carbon", "serotonin", 10),          # C10H12N2O
    _atoms("carbon", "adrenaline (epinephrine)", 9),  # C9H13NO3
    _atoms("carbon", "ascorbic acid (vitamin C)", 6),  # C6H8O6
    _atoms("carbon", "morphine", 17),           # C17H19NO3
    _atoms("carbon", "testosterone", 19),       # C19H28O2
    _atoms("carbon", "capsaicin", 18),          # C18H27NO3
    _atoms("carbon", "menthol", 10),            # C10H20O
    _atoms("carbon", "vanillin", 8),            # C8H8O3
    _atoms("carbon", "sucrose", 12),            # C12H22O11
    _atoms("carbon", "adenosine triphosphate (ATP)", 10),  # C10H16N5O13P3
    _atoms("hydrogen", "caffeine", 10),         # C8H10N4O2
    _atoms("hydrogen", "cholesterol", 46),      # C27H46O
    _atoms("hydrogen", "testosterone", 28),     # C19H28O2
    _atoms("hydrogen", "morphine", 19),         # C17H19NO3
    _atoms("hydrogen", "capsaicin", 27),        # C18H27NO3
    _atoms("hydrogen", "ibuprofen", 18),        # C13H18O2
    _atoms("hydrogen", "sucrose", 22),          # C12H22O11
    _atoms("hydrogen", "nicotine", 14),         # C10H14N2
]

NUMBERS = CHROMOSOMES + POLYHEDRA + ATOMS


def _novel(title: str, accepted: list[str]) -> tuple[str, list[str], str]:
    return (f"Who wrote the novel {title}?", accepted, "author")


AUTHORS: list[tuple[str, list[str], str]] = [
    _novel("The Leopard (Il Gattopardo)", ["Tomasi di Lampedusa", "Lampedusa", "di Lampedusa"]),
    _novel("The Man Without Qualities", ["Musil"]),
    _novel("Petersburg (1913)", ["Bely", "Belyi", "Biely"]),
    _novel("The Good Soldier Švejk", ["Hašek"]),
    _novel("Kristin Lavransdatter", ["Undset"]),
    _novel("Independent People", ["Laxness"]),
    _novel("The Radetzky March", ["Roth"]),
    _novel("Hunger (1890)", ["Hamsun"]),
    _novel("Nostromo", ["Conrad"]),
    _novel("The Way We Live Now", ["Trollope"]),
    _novel("Cold Comfort Farm", ["Gibbons"]),
    _novel("New Grub Street", ["Gissing"]),
    _novel("Zuleika Dobson", ["Beerbohm"]),
    _novel("The Ragged Trousered Philanthropists", ["Tressell", "Noonan"]),
    _novel("The Riddle of the Sands", ["Childers"]),
    _novel("South Riding", ["Holtby"]),
    _novel("Precious Bane", ["Webb"]),
    _novel("Main Street (1920)", ["Lewis"]),
    _novel("McTeague", ["Norris"]),
    _novel("Ethan Frome", ["Wharton"]),
    _novel("Season of Migration to the North", ["Salih"]),
    _novel("Palace Walk", ["Mahfouz"]),
    _novel("Pedro Páramo", ["Rulfo"]),
    _novel("Hopscotch (Rayuela)", ["Cortázar"]),
    _novel("Dom Casmurro", ["Machado de Assis", "Assis", "de Assis", "Machado"]),
    ("Who wrote The Book of Disquiet?", ["Pessoa", "Soares"], "author"),
    _novel("Snow Country", ["Kawabata"]),
    _novel("The Makioka Sisters", ["Tanizaki"]),
    _novel("Kokoro (1914)", ["Natsume", "Sōseki", "Natsume Sōseki"]),
    _novel("Quo Vadis", ["Sienkiewicz"]),
    _novel("The Peasants (Chłopi)", ["Reymont"]),
    _novel("The Bridge on the Drina", ["Andrić"]),
    _novel("Zorba the Greek", ["Kazantzakis"]),
    _novel("Berlin Alexanderplatz", ["Döblin", "Doeblin"]),
    _novel("Austerlitz (2001)", ["Sebald"]),
    _novel("Gösta Berling's Saga", ["Lagerlöf", "Lagerloef"]),
    _novel("Niels Lyhne", ["Jacobsen"]),
    _novel("Le Grand Meaulnes", ["Alain-Fournier", "Fournier"]),
    _novel("Adolphe (1816)", ["Constant"]),
    _novel("Les Liaisons dangereuses", ["Laclos", "Choderlos de Laclos", "de Laclos"]),
    _novel("The Betrothed (I promessi sposi)", ["Manzoni"]),
    _novel("Zeno's Conscience", ["Svevo", "Schmitz"]),
    _novel("The Garden of the Finzi-Continis", ["Bassani"]),
    _novel("The Family of Pascual Duarte", ["Cela"]),
    _novel("Fortunata y Jacinta", ["Pérez Galdós", "Galdós"]),
]

SCIENTISTS: list[tuple[str, list[str], str]] = [
    ("Who coined the biological term 'cell' in his book Micrographia (1665)?", ["Hooke"], "scientist"),
    ("Who first described bacteria, seen through microscopes he made himself, in the 1670s and 1680s?",
     ["Leeuwenhoek", "van Leeuwenhoek"], "scientist"),
    ("Who described the circulation of the blood in De Motu Cordis (1628)?", ["Harvey"], "scientist"),
    ("Who developed vaccination against smallpox using cowpox in 1796?", ["Jenner"], "scientist"),
    ("Who discovered the ABO blood groups in 1901?", ["Landsteiner"], "scientist"),
    ("Who identified the bacterium that causes tuberculosis in 1882?", ["Koch"], "scientist"),
    ("Who showed in 1897 that malaria parasites are carried by mosquitoes?", ["Ross"], "scientist"),
    ("Who discovered the malaria parasite in human blood in 1880?", ["Laveran"], "scientist"),
    ("Who first isolated sodium and potassium, by electrolysis, in 1807?", ["Davy"], "scientist"),
    ("Who first isolated elemental fluorine, in 1886?", ["Moissan"], "scientist"),
    ("Who identified hydrogen as a distinct substance ('inflammable air') in 1766?", ["Cavendish"], "scientist"),
    ("Who gave oxygen its name, in the late 1770s?", ["Lavoisier"], "scientist"),
    ("Who proposed the ring structure of benzene in 1865?", ["Kekulé"], "scientist"),
    ("Who discovered in 1820 that an electric current deflects a compass needle?",
     ["Ørsted", "Oersted", "Orsted"], "scientist"),
    ("Who first produced and detected radio waves in the laboratory, in experiments of 1886 to 1889?",
     ["Hertz"], "scientist"),
    ("Who discovered superconductivity, in mercury, in 1911?", ["Kamerlingh Onnes", "Onnes"], "scientist"),
    ("Who discovered cosmic rays in balloon flights in 1912?", ["Hess"], "scientist"),
    ("Who discovered the period-luminosity relation of Cepheid variable stars?", ["Leavitt"], "scientist"),
    ("Who devised the stellar spectral classification O, B, A, F, G, K, M at Harvard?", ["Cannon"], "scientist"),
    ("Who first isolated nucleic acid ('nuclein') from cell nuclei, in 1869?", ["Miescher"], "scientist"),
    ("Who showed with white-eyed fruit flies, from 1910, that genes are carried on chromosomes?",
     ["Morgan"], "scientist"),
    ("Who discovered transposable elements ('jumping genes') in maize?", ["McClintock"], "scientist"),
    ("Who first estimated the speed of light, from the timing of the eclipses of Jupiter's moon Io, in 1676?",
     ["Rømer", "Roemer", "Romer"], "scientist"),
    ("Who measured the circumference of the Earth from the Sun's angle at Syene and Alexandria?",
     ["Eratosthenes"], "scientist"),
    ("Who proposed a heliocentric model of the cosmos in the third century BC?", ["Aristarchus"], "scientist"),
    ("Who invented the mercury barometer, in 1643?", ["Torricelli"], "scientist"),
    ("Who published the invention of logarithms in 1614?", ["Napier"], "scientist"),
    ("Who discovered Ceres, the first asteroid found, in 1801?", ["Piazzi"], "scientist"),
    ("Who discovered Saturn's moon Titan in 1655?", ["Huygens"], "scientist"),
    ("Who first noticed the signal of a pulsar, in 1967, as a graduate student?",
     ["Bell Burnell", "Burnell", "Bell"], "scientist"),
    ("Who stated the law of partial pressures of gases in 1801?", ["Dalton"], "scientist"),
    ("Who studied 'animal electricity' by making the legs of dead frogs twitch, in the 1780s?",
     ["Galvani"], "scientist"),
    ("Who built the first electric battery, the pile, in 1800?", ["Volta"], "scientist"),
    ("Who introduced antiseptic surgery with carbolic acid in 1867?", ["Lister"], "scientist"),
    ("Who showed in Vienna in 1847 that hand washing cut deaths from puerperal fever?",
     ["Semmelweis"], "scientist"),
    (("Who arrived at the theory of evolution by natural selection independently of Darwin, publishing jointly "
      "with him in 1858?"), ["Wallace"], "scientist"),
    ("Who first isolated helium on Earth, from the mineral cleveite, in 1895?", ["Ramsay"], "scientist"),
    ("Who first liquefied hydrogen, in 1898?", ["Dewar"], "scientist"),
    ("Who coined the word 'electron', in 1891?", ["Stoney"], "scientist"),
    ("Who measured the charge of the electron with the oil-drop experiment, from 1909?", ["Millikan"], "scientist"),
]


def _work(kind: str, title: str, accepted: list[str]) -> tuple[str, list[str], str]:
    return (f"Who composed the {kind} {title}?", accepted, "composer")


COMPOSERS: list[tuple[str, list[str], str]] = [
    _work("opera", "Jenůfa", ["Janáček"]),
    _work("opera", "The Golden Cockerel", ["Rimsky-Korsakov", "Korsakov"]),
    _work("opera", "A Life for the Tsar", ["Glinka"]),
    _work("opera", "Halka", ["Moniuszko"]),
    _work("opera", "Bánk bán", ["Erkel"]),
    _work("incidental music to Ibsen's play", "Peer Gynt", ["Grieg"]),
    _work("opera", "Lakmé", ["Delibes"]),
    _work("opera", "Mignon (1866)", ["Thomas"]),
    _work("opera", "Louise (1900)", ["Charpentier"]),
    _work("opera", "Thaïs", ["Massenet"]),
    _work("opera", "Les Huguenots", ["Meyerbeer"]),
    _work("opera", "La Wally", ["Catalani"]),
    _work("opera", "Andrea Chénier", ["Giordano"]),
    _work("opera", "Cavalleria rusticana", ["Mascagni"]),
    _work("opera", "Pagliacci", ["Leoncavallo"]),
    _work("opera", "La Gioconda", ["Ponchielli"]),
    _work("opera", "Adriana Lecouvreur", ["Cilea"]),
    _work("opera", "Der Freischütz", ["Weber", "von Weber"]),
    _work("opera", "Hänsel und Gretel (1893)", ["Humperdinck"]),
    _work("operetta", "The Merry Widow", ["Lehár"]),
    _work("opera", "Wozzeck", ["Berg"]),
    _work("opera", "Mathis der Maler", ["Hindemith"]),
    _work("opera", "Moses und Aron", ["Schoenberg", "Schönberg"]),
    _work("opera", "The Love for Three Oranges", ["Prokofiev", "Prokofieff"]),
    _work("opera", "Peter Grimes", ["Britten"]),
    _work("opera", "Dido and Aeneas", ["Purcell"]),
    _work("ballet", "Appalachian Spring", ["Copland"]),
    _work("ballet", "Gayane, which contains the Sabre Dance", ["Khachaturian", "Khatchaturian"]),
    _work("series of suites", "Bachianas Brasileiras", ["Villa-Lobos"]),
    _work("work for piano and orchestra", "Nights in the Gardens of Spain", ["Falla", "de Falla"]),
    _work("piano suite", "Iberia (1905-1908)", ["Albéniz"]),
    _work("piano suite", "Goyescas", ["Granados"]),
    _work("guitar concerto", "Concierto de Aranjuez", ["Rodrigo"]),
    _work("symphonic poem", "The Sorcerer's Apprentice (L'apprenti sorcier)", ["Dukas"]),
    _work("orchestral rhapsody", "España (1883)", ["Chabrier"]),
]

NAMES = AUTHORS + SCIENTISTS + COMPOSERS


def build() -> list[dict[str, Any]]:
    for solid, (f, e, v) in SOLIDS.items():
        if f - e + v != 2:
            raise SystemExit(f"{solid}: {f} faces, {e} edges and {v} vertices do not satisfy Euler's formula")
    by_type = {"number": base._number_tasks(NUMBERS), "name": base._name_tasks(NAMES)}
    for t, items in by_type.items():
        if len(items) != COUNTS[t]:
            raise SystemExit(f"{t}: {len(items)} questions, expected {COUNTS[t]}")
    prompts = [x["prompt"] for items in by_type.values() for x in items]
    if len(set(prompts)) != len(prompts):
        raise SystemExit("a question appears twice")
    rows: list[dict[str, Any]] = []
    for items in by_type.values():
        for x in items:
            row = {"task_id": f"nocheck-t{len(rows) + 1:03d}", "kind": "general", "category": x["category"],
                   "track": "no-check", "prompt": x["prompt"], "answer_format": x["answer_format"],
                   "verifier": x["verifier"], "reference": {"accepted_answers": x["accepted"]},
                   "mock": {"correct": x["accepted"][0], "distractors": x["distractors"]}}
            base._validate(row)
            rows.append(row)
    return rows


def main(argv: list[str]) -> None:
    if argv:
        raise SystemExit("usage: generate_nocheck_targeted.py")
    rows = build()
    print(f"// DGI benchmark of factual questions, of the kinds the pool got wrong, without an objective check "
          f"({len(rows)} tasks): generated by benchmarks/generate_nocheck_targeted.py; do not edit by hand.")
    print("// Written for docs/results/nocheck-targeted.md. Shares no question with any other benchmark. Every "
          "reference answer can be read as its answer_type; every mock distractor disagrees with it.")
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
