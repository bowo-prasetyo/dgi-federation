"""Hand-written code tasks for the hard benchmark (track "code").

Each task has:
  visible    tests the nodes see and the workflow runs (deliberately incomplete)
  hidden     extra edge-case tests used only for scoring
  reference  a correct solution
  plausible  a typical mistake that passes the visible tests but fails hidden ones
  broken     a solution that fails the visible tests

generate_hard.py checks all of this before writing the benchmark.
"""

from __future__ import annotations

from textwrap import dedent


def _t(prompt: str, difficulty: str, visible: str, hidden: str, reference: str, plausible: str, broken: str) -> dict:
    return {"category": "code", "prompt": prompt, "difficulty": difficulty, "visible": dedent(visible).lstrip(),
            "hidden": dedent(hidden).lstrip(), "reference": dedent(reference).lstrip(),
            "plausible": dedent(plausible).lstrip(), "broken": dedent(broken).lstrip()}


CODE_TASKS = [
    _t("Write roman_to_int(s: str) -> int that converts a Roman numeral (I, V, X, L, C, D, M; 1 to 3999, "
       "standard subtractive notation) to an integer.", "medium",
       """
       from solution import roman_to_int

       def test_visible():
           assert roman_to_int("III") == 3
           assert roman_to_int("LVIII") == 58
       """,
       """
       def test_subtractive():
           assert roman_to_int("IV") == 4 and roman_to_int("IX") == 9
           assert roman_to_int("MCMXCIV") == 1994 and roman_to_int("MMMCMXCIX") == 3999
       """,
       """
       def roman_to_int(s):
           v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
           total = 0
           for i, ch in enumerate(s):
               if i + 1 < len(s) and v[ch] < v[s[i + 1]]:
                   total -= v[ch]
               else:
                   total += v[ch]
           return total
       """,
       """
       def roman_to_int(s):
           v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
           return sum(v[ch] for ch in s)
       """,
       """
       def roman_to_int(s):
           return len(s)
       """),

    _t("Write merge_intervals(intervals: list[list[int]]) -> list[list[int]] that merges all overlapping "
       "intervals [start, end] and returns them sorted by start. Intervals that touch (end == next start) "
       "count as overlapping. The input may be unsorted.", "medium",
       """
       from solution import merge_intervals

       def test_visible():
           assert merge_intervals([[1, 3], [2, 6], [8, 10]]) == [[1, 6], [8, 10]]
       """,
       """
       def test_edges():
           assert merge_intervals([[8, 10], [1, 3], [2, 6]]) == [[1, 6], [8, 10]]
           assert merge_intervals([[1, 2], [2, 3]]) == [[1, 3]]
           assert merge_intervals([[1, 10], [2, 3], [4, 5]]) == [[1, 10]]
           assert merge_intervals([]) == []
       """,
       """
       def merge_intervals(intervals):
           out = []
           for s, e in sorted(intervals):
               if out and s <= out[-1][1]:
                   out[-1][1] = max(out[-1][1], e)
               else:
                   out.append([s, e])
           return out
       """,
       """
       def merge_intervals(intervals):
           out = []
           for s, e in intervals:
               if out and s < out[-1][1]:
                   out[-1][1] = max(out[-1][1], e)
               else:
                   out.append([s, e])
           return out
       """,
       """
       def merge_intervals(intervals):
           return intervals
       """),

    _t("Write compare_versions(a: str, b: str) -> int for dotted version strings such as '1.10.2'. Return -1 "
       "if a < b, 0 if equal, 1 if a > b. Components are compared as integers, and missing components count "
       "as 0 (so '1.0' equals '1.0.0').", "medium",
       """
       from solution import compare_versions

       def test_visible():
           assert compare_versions("1.2", "1.3") == -1
           assert compare_versions("2.0", "1.9") == 1
           assert compare_versions("1.4", "1.4") == 0
       """,
       """
       def test_edges():
           assert compare_versions("1.10", "1.9") == 1
           assert compare_versions("1.0", "1.0.0") == 0
           assert compare_versions("1.0.1", "1") == 1
           assert compare_versions("0.9.9", "1") == -1
       """,
       """
       def compare_versions(a, b):
           pa, pb = [int(p) for p in a.split(".")], [int(p) for p in b.split(".")]
           n = max(len(pa), len(pb))
           pa += [0] * (n - len(pa))
           pb += [0] * (n - len(pb))
           return (pa > pb) - (pa < pb)
       """,
       """
       def compare_versions(a, b):
           pa, pb = a.split("."), b.split(".")
           return (pa > pb) - (pa < pb)
       """,
       """
       def compare_versions(a, b):
           return 0
       """),

    _t("Write is_balanced(s: str) -> bool that returns True when every bracket in s ((), [], {}) is closed by "
       "the matching bracket in the right order. Other characters are ignored.", "easy",
       """
       from solution import is_balanced

       def test_visible():
           assert is_balanced("()[]{}")
           assert not is_balanced("(]")
       """,
       """
       def test_edges():
           assert not is_balanced("([)]")
           assert is_balanced("") and is_balanced("a(b[c]d)e")
           assert not is_balanced("((") and not is_balanced(")(")
       """,
       """
       def is_balanced(s):
           pairs = {")": "(", "]": "[", "}": "{"}
           stack = []
           for ch in s:
               if ch in "([{":
                   stack.append(ch)
               elif ch in pairs:
                   if not stack or stack.pop() != pairs[ch]:
                       return False
           return not stack
       """,
       """
       def is_balanced(s):
           if "(]" in s or "[)" in s or "{)" in s or "(}" in s or "[}" in s or "{]" in s:
               return False
           return s.count("(") == s.count(")") and s.count("[") == s.count("]") and s.count("{") == s.count("}")
       """,
       """
       def is_balanced(s):
           return True
       """),

    _t("Write nth_prime(n: int) -> int that returns the n-th prime number, counting from nth_prime(1) == 2.",
       "easy",
       """
       from solution import nth_prime

       def test_visible():
           assert nth_prime(1) == 2
           assert nth_prime(2) == 3
       """,
       """
       def test_edges():
           assert nth_prime(4) == 7 and nth_prime(5) == 11
           assert nth_prime(100) == 541 and nth_prime(1000) == 7919
       """,
       """
       def nth_prime(n):
           count, c = 0, 1
           while count < n:
               c += 1
               if all(c % d for d in range(2, int(c ** 0.5) + 1)):
                   count += 1
           return c
       """,
       """
       def nth_prime(n):
           count, c = 0, 1
           while count < n:
               c += 1
               if all(c % d for d in range(2, int(c ** 0.5))):
                   count += 1
           return c
       """,
       """
       def nth_prime(n):
           return 2 * n
       """),

    _t("Write days_between(a: str, b: str) -> int returning the absolute number of days between two dates in "
       "'YYYY-MM-DD' format (Gregorian calendar).", "medium",
       """
       from solution import days_between

       def test_visible():
           assert days_between("2023-01-01", "2023-01-31") == 30
           assert days_between("2023-03-10", "2023-03-01") == 9
       """,
       """
       def test_edges():
           assert days_between("2024-02-28", "2024-03-01") == 2
           assert days_between("1900-02-28", "1900-03-01") == 1
           assert days_between("2000-02-28", "2000-03-01") == 2
           assert days_between("1999-12-31", "2000-12-31") == 366
       """,
       """
       from datetime import date

       def days_between(a, b):
           return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
       """,
       """
       def _days(s):
           y, m, d = map(int, s.split("-"))
           months = [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
           total = sum(366 if yy % 4 == 0 else 365 for yy in range(1, y))
           return total + sum(months[: m - 1]) + d

       def days_between(a, b):
           return abs(_days(a) - _days(b))
       """,
       """
       def days_between(a, b):
           return abs(int(a[-2:]) - int(b[-2:])) + 1
       """),

    _t("Write to_base(n: int, base: int) -> str that writes the integer n in the given base (2 to 16), using "
       "digits 0-9 and upper-case A-F. Negative numbers get a leading '-', and 0 is '0'.", "easy",
       """
       from solution import to_base

       def test_visible():
           assert to_base(10, 2) == "1010"
           assert to_base(255, 16) == "FF"
       """,
       """
       def test_edges():
           assert to_base(0, 2) == "0" and to_base(0, 16) == "0"
           assert to_base(-5, 2) == "-101" and to_base(-255, 16) == "-FF"
           assert to_base(7, 7) == "10"
       """,
       """
       def to_base(n, base):
           if n == 0:
               return "0"
           digits = "0123456789ABCDEF"
           sign, n = ("-", -n) if n < 0 else ("", n)
           out = ""
           while n:
               n, r = divmod(n, base)
               out = digits[r] + out
           return sign + out
       """,
       """
       def to_base(n, base):
           digits = "0123456789ABCDEF"
           out = ""
           while n > 0:
               n, r = divmod(n, base)
               out = digits[r] + out
           return out
       """,
       """
       def to_base(n, base):
           return str(n)
       """),

    _t("Write flatten(items: list) -> list that flattens arbitrarily nested lists into one list, keeping order.",
       "easy",
       """
       from solution import flatten

       def test_visible():
           assert flatten([[1, 2], [3]]) == [1, 2, 3]
       """,
       """
       def test_edges():
           assert flatten([1, [2, [3, [4]]]]) == [1, 2, 3, 4]
           assert flatten([]) == [] and flatten([[], [[]]]) == []
       """,
       """
       def flatten(items):
           out = []
           for it in items:
               if isinstance(it, list):
                   out.extend(flatten(it))
               else:
                   out.append(it)
           return out
       """,
       """
       def flatten(items):
           out = []
           for it in items:
               if isinstance(it, list):
                   out.extend(it)
               else:
                   out.append(it)
           return out
       """,
       """
       def flatten(items):
           return items
       """),

    _t("Write second_largest(nums: list[int]) -> int | None returning the second largest DISTINCT value, or "
       "None if there are fewer than two distinct values.", "easy",
       """
       from solution import second_largest

       def test_visible():
           assert second_largest([1, 3, 2]) == 2
       """,
       """
       def test_edges():
           assert second_largest([5, 5, 4]) == 4
           assert second_largest([7, 7]) is None and second_largest([]) is None
           assert second_largest([-1, -2, -2]) == -2
       """,
       """
       def second_largest(nums):
           d = sorted(set(nums))
           return d[-2] if len(d) >= 2 else None
       """,
       """
       def second_largest(nums):
           return sorted(nums)[-2] if len(nums) >= 2 else None
       """,
       """
       def second_largest(nums):
           return max(nums)
       """),

    _t("Write median(nums: list[float]) -> float. For an even number of values return the mean of the two "
       "middle values. The input is not necessarily sorted and must not be modified.", "easy",
       """
       from solution import median

       def test_visible():
           assert median([1, 2, 3]) == 2
           assert median([5, 1, 9, 3, 7]) == 5
       """,
       """
       def test_edges():
           assert median([4, 1, 3, 2]) == 2.5
           data = [3, 1, 2]
           median(data)
           assert data == [3, 1, 2]
       """,
       """
       def median(nums):
           s = sorted(nums)
           m = len(s) // 2
           return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2
       """,
       """
       def median(nums):
           nums.sort()
           return nums[len(nums) // 2]
       """,
       """
       def median(nums):
           return nums[len(nums) // 2]
       """),

    _t("Write parse_duration(s: str) -> int that converts strings such as '1h30m15s' to seconds. Each of the "
       "parts h, m, s is optional, but those present appear in that order (e.g. '45s', '3m', '1h5s').", "medium",
       """
       from solution import parse_duration

       def test_visible():
           assert parse_duration("1h30m15s") == 5415
           assert parse_duration("2h0m0s") == 7200
       """,
       """
       def test_edges():
           assert parse_duration("45s") == 45 and parse_duration("3m") == 180
           assert parse_duration("1h5s") == 3605 and parse_duration("10h") == 36000
       """,
       """
       import re

       def parse_duration(s):
           m = re.fullmatch(r"(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?", s)
           h, mi, se = (int(g) if g else 0 for g in m.groups())
           return h * 3600 + mi * 60 + se
       """,
       """
       import re

       def parse_duration(s):
           h, mi, se = map(int, re.fullmatch(r"(\\d+)h(\\d+)m(\\d+)s", s).groups())
           return h * 3600 + mi * 60 + se
       """,
       """
       def parse_duration(s):
           return int("".join(ch for ch in s if ch.isdigit()))
       """),

    _t("Write rotate(matrix: list[list[int]]) -> list[list[int]] returning a new matrix rotated 90 degrees "
       "clockwise. The matrix may be rectangular; an empty matrix returns [].", "medium",
       """
       from solution import rotate

       def test_visible():
           assert rotate([[1, 2], [3, 4]]) == [[3, 1], [4, 2]]
       """,
       """
       def test_edges():
           assert rotate([[1, 2, 3], [4, 5, 6]]) == [[4, 1], [5, 2], [6, 3]]
           assert rotate([]) == []
           assert rotate([[1, 2, 3]]) == [[1], [2], [3]]
       """,
       """
       def rotate(matrix):
           return [list(row) for row in zip(*matrix[::-1])]
       """,
       """
       def rotate(matrix):
           n = len(matrix)
           return [[matrix[n - 1 - j][i] for j in range(n)] for i in range(n)]
       """,
       """
       def rotate(matrix):
           return [row[::-1] for row in matrix]
       """),

    _t("Write caesar(text: str, shift: int) -> str that shifts every letter by shift places in the alphabet, "
       "keeping case, wrapping around, and leaving other characters unchanged. shift may be negative or larger "
       "than 26.", "easy",
       """
       from solution import caesar

       def test_visible():
           assert caesar("abc", 1) == "bcd"
           assert caesar("xyz", 3) == "abc"
       """,
       """
       def test_edges():
           assert caesar("Hello, World!", 3) == "Khoor, Zruog!"
           assert caesar("abc", -1) == "zab" and caesar("abc", 27) == "bcd"
       """,
       """
       def caesar(text, shift):
           out = []
           for ch in text:
               if ch.isalpha() and ch.isascii():
                   base = ord("A") if ch.isupper() else ord("a")
                   out.append(chr((ord(ch) - base + shift) % 26 + base))
               else:
                   out.append(ch)
           return "".join(out)
       """,
       """
       def caesar(text, shift):
           return "".join(chr((ord(ch) - 97 + shift) % 26 + 97) if ch.islower() else ch for ch in text)
       """,
       """
       def caesar(text, shift):
           return "".join(chr(ord(ch) + shift) for ch in text)
       """),

    _t("Write count_islands(grid: list[list[int]]) -> int counting groups of 1s connected horizontally or "
       "vertically (not diagonally).", "medium",
       """
       from solution import count_islands

       def test_visible():
           assert count_islands([[1, 1, 0], [0, 0, 0], [0, 1, 1]]) == 2
       """,
       """
       def test_edges():
           assert count_islands([[1, 0], [0, 1]]) == 2
           assert count_islands([]) == 0 and count_islands([[0]]) == 0
           assert count_islands([[1, 0, 1], [0, 1, 0], [1, 0, 1]]) == 5
       """,
       """
       def count_islands(grid):
           seen, count = set(), 0
           for i, row in enumerate(grid):
               for j, v in enumerate(row):
                   if v == 1 and (i, j) not in seen:
                       count += 1
                       stack = [(i, j)]
                       while stack:
                           a, b = stack.pop()
                           if (a, b) in seen or not (0 <= a < len(grid) and 0 <= b < len(grid[a])) or grid[a][b] != 1:
                               continue
                           seen.add((a, b))
                           stack += [(a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)]
           return count
       """,
       """
       def count_islands(grid):
           seen, count = set(), 0
           for i, row in enumerate(grid):
               for j, v in enumerate(row):
                   if v == 1 and (i, j) not in seen:
                       count += 1
                       stack = [(i, j)]
                       while stack:
                           a, b = stack.pop()
                           if (a, b) in seen or not (0 <= a < len(grid) and 0 <= b < len(grid[a])) or grid[a][b] != 1:
                               continue
                           seen.add((a, b))
                           stack += [(a + da, b + db) for da in (-1, 0, 1) for db in (-1, 0, 1)]
           return count
       """,
       """
       def count_islands(grid):
           return sum(sum(row) for row in grid)
       """),

    _t("Write lcs_length(a: str, b: str) -> int returning the length of the longest common SUBSEQUENCE (not "
       "necessarily contiguous) of a and b.", "medium",
       """
       from solution import lcs_length

       def test_visible():
           assert lcs_length("abc", "abd") == 2
           assert lcs_length("abc", "xyz") == 0
       """,
       """
       def test_edges():
           assert lcs_length("abcde", "ace") == 3
           assert lcs_length("AGGTAB", "GXTXAYB") == 4
           assert lcs_length("", "abc") == 0
       """,
       """
       def lcs_length(a, b):
           prev = [0] * (len(b) + 1)
           for ca in a:
               cur = [0]
               for j, cb in enumerate(b):
                   cur.append(prev[j] + 1 if ca == cb else max(prev[j + 1], cur[j]))
               prev = cur
           return prev[-1]
       """,
       """
       def lcs_length(a, b):
           best = 0
           for i in range(len(a)):
               for j in range(len(b)):
                   k = 0
                   while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                       k += 1
                   best = max(best, k)
           return best
       """,
       """
       def lcs_length(a, b):
           return len(set(a) & set(b)) + 1
       """),

    _t("Write is_valid_ipv4(s: str) -> bool: exactly four decimal parts separated by dots, each 0-255, with no "
       "leading zeros (so '01' is invalid but '0' is valid), and nothing else in the string.", "medium",
       """
       from solution import is_valid_ipv4

       def test_visible():
           assert is_valid_ipv4("192.168.1.1")
           assert not is_valid_ipv4("1.2.3")
       """,
       """
       def test_edges():
           assert is_valid_ipv4("0.0.0.0") and is_valid_ipv4("255.255.255.255")
           assert not is_valid_ipv4("256.1.1.1") and not is_valid_ipv4("01.2.3.4")
           assert not is_valid_ipv4("1.2.3.4.5") and not is_valid_ipv4("a.b.c.d") and not is_valid_ipv4("")
           assert not is_valid_ipv4("1.2.3.-4") and not is_valid_ipv4(" 1.2.3.4")
       """,
       """
       def is_valid_ipv4(s):
           parts = s.split(".")
           if len(parts) != 4:
               return False
           for p in parts:
               if not p.isdigit() or not p.isascii() or (len(p) > 1 and p[0] == "0") or int(p) > 255:
                   return False
           return True
       """,
       """
       def is_valid_ipv4(s):
           parts = s.split(".")
           return len(parts) == 4 and all(p.strip().lstrip("-").isdigit() for p in parts)
       """,
       """
       def is_valid_ipv4(s):
           return s.count(".") >= 2
       """),

    _t("Write moving_average(xs: list[float], k: int) -> list[float] returning the mean of every window of k "
       "consecutive values, in order. If k is larger than len(xs), return [].", "easy",
       """
       from solution import moving_average

       def test_visible():
           assert moving_average([1, 2, 3, 4], 2) == [1.5, 2.5, 3.5]
       """,
       """
       def test_edges():
           assert moving_average([1, 2, 3], 3) == [2.0]
           assert moving_average([1, 2], 3) == []
           assert moving_average([5], 1) == [5.0]
       """,
       """
       def moving_average(xs, k):
           return [sum(xs[i:i + k]) / k for i in range(len(xs) - k + 1)]
       """,
       """
       def moving_average(xs, k):
           return [sum(xs[i:i + k]) / k for i in range(len(xs) - 1)]
       """,
       """
       def moving_average(xs, k):
           return [sum(xs) / len(xs)]
       """),

    _t("Write unique_paths(grid: list[list[int]]) -> int counting paths from the top-left to the bottom-right "
       "cell moving only right or down, where cells containing 1 are obstacles. If the start or end is an "
       "obstacle, there are 0 paths.", "medium",
       """
       from solution import unique_paths

       def test_visible():
           assert unique_paths([[0, 0, 0], [0, 1, 0], [0, 0, 0]]) == 2
       """,
       """
       def test_edges():
           assert unique_paths([[1, 0], [0, 0]]) == 0
           assert unique_paths([[0, 0], [0, 1]]) == 0
           assert unique_paths([[0]]) == 1
           assert unique_paths([[0, 0, 0, 0]]) == 1
       """,
       """
       def unique_paths(grid):
           rows, cols = len(grid), len(grid[0])
           ways = [[0] * cols for _ in range(rows)]
           for i in range(rows):
               for j in range(cols):
                   if grid[i][j] == 1:
                       continue
                   if i == 0 and j == 0:
                       ways[i][j] = 1
                   else:
                       ways[i][j] = (ways[i - 1][j] if i else 0) + (ways[i][j - 1] if j else 0)
           return ways[-1][-1]
       """,
       """
       def unique_paths(grid):
           rows, cols = len(grid), len(grid[0])
           ways = [[1] * cols for _ in range(rows)]
           for i in range(1, rows):
               for j in range(1, cols):
                   ways[i][j] = 0 if grid[i][j] == 1 else ways[i - 1][j] + ways[i][j - 1]
           return ways[-1][-1]
       """,
       """
       def unique_paths(grid):
           return len(grid) + len(grid[0]) - 2
       """),

    _t("Write word_wrap(text: str, width: int) -> list[str] that greedily packs words (split on any whitespace) "
       "into lines of at most width characters, words separated by single spaces. A word longer than width goes "
       "on its own line unbroken. Empty or blank text gives [].", "medium",
       """
       from solution import word_wrap

       def test_visible():
           assert word_wrap("the quick brown fox", 10) == ["the quick", "brown fox"]
       """,
       """
       def test_edges():
           assert word_wrap("", 5) == [] and word_wrap("   ", 5) == []
           assert word_wrap("a  b\\nc", 3) == ["a b", "c"]
           assert word_wrap("extraordinary is long", 5) == ["extraordinary", "is", "long"]
           assert word_wrap("ab cd", 5) == ["ab cd"]
       """,
       """
       def word_wrap(text, width):
           lines, cur = [], ""
           for w in text.split():
               if cur and len(cur) + 1 + len(w) <= width:
                   cur += " " + w
               else:
                   if cur:
                       lines.append(cur)
                   cur = w
           if cur:
               lines.append(cur)
           return lines
       """,
       """
       def word_wrap(text, width):
           lines, cur = [], ""
           for w in text.split(" "):
               if cur and len(cur) + 1 + len(w) < width:
                   cur += " " + w
               else:
                   if cur:
                       lines.append(cur)
                   cur = w
           lines.append(cur)
           return lines
       """,
       """
       def word_wrap(text, width):
           return [text[i:i + width] for i in range(0, len(text), width)]
       """),

    _t("Write run_length(s: str) -> list[tuple[str, int]] that returns the runs of repeated characters in order, "
       "e.g. 'aaab' -> [('a', 3), ('b', 1)]. The empty string gives [].", "easy",
       """
       from solution import run_length

       def test_visible():
           assert run_length("aaab") == [("a", 3), ("b", 1)]
       """,
       """
       def test_edges():
           assert run_length("") == []
           assert run_length("abba") == [("a", 1), ("b", 2), ("a", 1)]
           assert run_length("z") == [("z", 1)]
       """,
       """
       def run_length(s):
           out = []
           for ch in s:
               if out and out[-1][0] == ch:
                   out[-1] = (ch, out[-1][1] + 1)
               else:
                   out.append((ch, 1))
           return out
       """,
       """
       def run_length(s):
           counts = {}
           for ch in s:
               counts[ch] = counts.get(ch, 0) + 1
           return list(counts.items())
       """,
       """
       def run_length(s):
           return [(s[0], len(s))]
       """),
]
