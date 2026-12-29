"""Catch tailored wording that says more than the record does.

These checks need no model: new numbers and new names are found by comparing text.
tailor.py adds a second model pass for what they can't see, such as "supported"
becoming "led". Anything that fails goes back to the original wording.
"""

import re

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(%|percent\b|million\b|billion\b|thousand\b|[kKmMbB]\b)?")
UNITS = {"percent": "%", "million": "m", "billion": "b", "thousand": "k"}
NUMBER_WORDS = {
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "dozen",
    "dozens",
    "hundred",
    "hundreds",
    "thousands",
    "millions",
    "billions",
    "double",
    "doubled",
    "doubling",
    "twice",
    "triple",
    "tripled",
    "tripling",
    "half",
    "halved",
    "halving",
}
WORD_VALUES = {
    w: str(n)
    for n, w in enumerate(
        ["two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"], 2
    )
}
WORD_VALUES |= {"twenty": "20", "thirty": "30", "forty": "40", "fifty": "50"}


def numbers(text: str) -> set[str]:
    """Every quantity in the text, spelled one way: '$20 million' and '20M' are both '20m'."""
    found = set()
    for match in NUMBER.finditer(text):
        unit = (match.group(1) or "").lower()
        digits = re.match(r"[\d,.]+", match.group()).group().replace(",", "").rstrip(".")
        found.add(digits + UNITS.get(unit, unit))
    for word in re.findall(r"[a-z]+", text.lower()):
        if word in NUMBER_WORDS:
            found.add(WORD_VALUES.get(word, word))
    return found


def names(text: str) -> set[str]:
    """Capitalized words that aren't just starting a sentence, plus acronyms and terms like 'ASP.NET'."""
    found = set()
    for sentence in re.split(r"(?<=[.!?:;])\s+", text):
        for position, word in enumerate(re.findall(r"[A-Za-z][\w.+#&'-]*", sentence)):
            word = re.sub(r"'s$", "", word).strip(".-'")
            word = re.sub(r"(?<=[A-Z]{2})s$", "", word)  # RCSAs is RCSA
            if sum(c.isupper() for c in word) >= 2 or (position and word[:1].isupper()):
                found.add(word)
    return found


def additions(text: str, record: str) -> list[str]:
    """Numbers and names in `text` that `record` doesn't contain."""
    problems = [f"number not in your record: {n}" for n in sorted(numbers(text) - numbers(record))]
    known = {w.lower() for w in re.findall(r"[A-Za-z][\w+#&]*", record)}
    for name in sorted(names(text)):
        parts = re.findall(r"[A-Za-z][\w+#&]*", name)
        if name.lower() not in record.lower() and not all(p.lower() in known for p in parts):
            problems.append(f"name not in your record: {name}")
    return problems
