"""Fact slots: the model writes [[name]], code checks the draft and puts in the value."""
import re

SLOT = re.compile(r"\[\[([^\[\]]+)\]\]")
LIST_NUMBER = re.compile(r"(?m)^\s*\d+[.)]\s")
DIGITS = re.compile(r"[\d½¼¾]+")
SMALL = r"(?:one|two|three|four|five|six|seven|eight|nine|ten)"
# Small counts such as "two airports" are allowed, because plain sentences need them.
NUMBER_WORDS = re.compile(
    r"\b(twice|doubl\w+|tripl\w+|half|dozens?|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty"
    rf"|ninety|hundreds?|thousands?|millions?|billions?|{SMALL}fold|one in {SMALL}"
    rf"|{SMALL}[ -](?:times|percent\w*|points?|minutes?|hours?|miles|(?:third|quarter|fifth|tenth)s?)"
    r"|an? (?:third|quarter|fifth|tenth) (?:of|more|less|fewer|higher|lower))\b", re.I)
LABELS = {    # recommendation by the code: how an answer may word it
    "Strong candidate": r"(strong|clear)(est)? candidate", "Possible candidate": r"possible candidate",
    "Strong demand, solve the other limit first": r"solve the other limit first",
    "Not on its own": r"not on its own", "Not a candidate now": r"not a candidate now"}
NEGATION = re.compile(r"(\b(no|not|none|neither|nor|never|without|short of|rather than|instead of)\b|n['’]t\b)"
                      r"[^.;:\n]{0,60}$", re.I)
VERB = re.compile(r"\b(is|are|was|were|has|have|had|leads?|ranks?|scores?|comes?)\b", re.I)
CONTRAST = re.compile(r"\b(although|though|while|whereas|but(?! also)|yet)\b", re.I)
INTRO = re.compile(r"\W*(with|for|of|among|between|without|unlike)\b", re.I)


def wrong_labels(text: str, labels: list[list[str]]) -> list[str]:
    """Sentences that give an airport another recommendation than the code did."""
    known, problems = {}, []
    for name, label in labels:    # by code and by city; a what-if can give two labels
        for key in (name[-4:-1], name.split(",")[0]):
            known.setdefault(key, set()).add(label)
    airport = rf"({'|'.join(map(re.escape, known))})(, [A-Z]{{2}})?( \([A-Z]{{3}}\))?"
    for sentence in re.split(r"(?<=[.!?])(?<!\bSt\.)\s+|\n+", text):
        # Blank out "not on its own": its "not" does not negate the words after it.
        rest = re.sub("not on its own|not a candidate now", lambda m: " " * len(m[0]), sentence, flags=re.I)
        said = sorted((m.start(), label) for label, words in LABELS.items()
                      for m in re.finditer(words, sentence if label.startswith("Not") else rest, re.I)
                      if label.startswith("Not") or not NEGATION.search(rest[:m.start()]))
        # "With Spokane in place of Boise, Portland is a strong candidate": only Portland, the subject, has the label.
        subject = INTRO.match(sentence) and re.search(rf"\b({airport} and )?{airport} {VERB.pattern}", sentence)
        start = subject.start() if subject else 0
        found = {name: m.start() for name in known
                 if (m := re.compile(rf"\b{re.escape(name)}\b").search(sentence, start))}
        for name, place in found.items():
            # "Boston has a strong case, and Portland is a possible candidate": the label is Portland's.
            end = min((p for p in found.values() if p > place and VERB.search(sentence[place:p])),
                      default=len(sentence))
            # "It is a strong candidate, although Seattle scores higher": the label is not Seattle's.
            before = [label for at, label in said if at < place and not CONTRAST.search(sentence[at:place])]
            claimed = set([label for at, label in said if place < at < end][:1])
            if before and said[0][0] < min(found.values()):    # "Strong candidates: Orlando, Denver"
                claimed.add(before[-1])
            if claimed and not claimed & known[name]:
                right = " or ".join(sorted(known[name]))
                problems.append(f'{name}: the code says {right}, the answer says "{sentence}"')
                break    # the same sentence would be reported again for the city or the next airport
    return problems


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
    ratings = [[facts[name.removesuffix("recommendation") + "name"], label] for name, label in facts.items()
               if name.endswith(".recommendation")]
    return problems or wrong_labels(render(draft, facts), ratings)


def render(text: str, facts: dict[str, str]) -> str:
    return SLOT.sub(lambda m: facts[m[1]], text)
