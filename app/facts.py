"""Fact slots: the model writes [[name]], code checks the draft and puts in the value."""
import re

SLOT = re.compile(r"\[\[([^\[\]]+)\]\]")
LIST_NUMBER = re.compile(r"(?m)^\s*\d+[.)]\s")
DIGITS = re.compile(r"[\d½¼¾]+")
NUMBER_WORDS = re.compile(
    r"\b(twice|doubl\w+|tripl\w+|half|dozens?|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    r"|hundreds?|thousands?|millions?|billions?)\b", re.I)


def verify(draft: str, facts: dict[str, str]) -> list[str]:
    """Problems that stop a draft from being shown. An empty list means it is accepted."""
    if not draft.strip():
        return ["The answer is empty."]
    problems = [f"Unknown fact [[{name}]]." for name in SLOT.findall(draft) if name not in facts]
    text = LIST_NUMBER.sub("", SLOT.sub("", draft))
    if "[[" in text or "]]" in text:
        problems.append("A fact slot is not closed.")
    typed = DIGITS.findall(text) + NUMBER_WORDS.findall(text)
    if typed:
        problems.append(f"Typed numbers: {', '.join(typed)}. Use a fact slot, or leave the number out.")
    return problems


def render(text: str, facts: dict[str, str]) -> str:
    return SLOT.sub(lambda m: facts[m[1]], text)
