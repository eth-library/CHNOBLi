"""
Lookup-table checks applied to one person span after tagging.

The detail model has no title label, so offices, courtesy titles and
company suffixes land in the name slots. These rules move the obvious
cases out of the name, or drop the span, before the name is queried.
"""

import re
import unicodedata
from dataclasses import dataclass, field

_HYPHEN_INITIALS = re.compile(r"^([A-Za-zÄÖÜäöü])-([A-Za-zÄÖÜäöü])\.?$")
_GENITIVE_S = re.compile(r"^(.+[a-zäöüéèàáâêëïîôùû])S$")

# Folded forms. Lookup uses normalize(), which strips accents.
TITLES = frozenset(
    {
        "herr",
        "herrn",
        "frau",
        "fraulein",
        "graf",
        "grafen",
        "grafin",
        "freiherr",
        "freyherr",
        "baron",
        "comte",
        "comtesse",
        "marquis",
        "prince",
        "princesse",
        "herzog",
        "lord",
        "marchese",
        "monsieur",
        "monfieur",
        "messieurs",
        "meflieurs",
        "madame",
        "abbe",
        "labbe",
        "hr",
        "hrn",
        "hru",
        "hm",
        "mr",
        "mme",
        "mrs",
        "dr",
        "prof",
        "m",
        "mu",
    }
)

OFFICES = frozenset(
    {
        "pfarrer",
        "pfr",
        "pf",
        "pasteur",
        "pafteur",
        "pfarrherr",
        "pfarherr",
        "diakon",
        "prediger",
        "hauptmann",
        "hnupkmann",
        "baillif",
        "ballif",
        "seigneur",
        "landvogt",
        "sekretar",
        "secretaire",
        "capitaine",
        "lieutenant",
        "major",
        "obrist",
        "prasident",
        "prefident",
        "abt",
        "doktor",
        "docteur",
        "dodeur",
        "professor",
        "professeur",
        "negt",
        "negociant",
        "rathsmeister",
        "rathsmeifier",
        "zunftmeister",
        "oberstzunftmeister",
        "oberstzunftmeifter",
        "generalkommissar",
    }
)

LEGAL_FORMS = frozenset(
    {
        "ag",
        "gmbh",
        "mbh",
        "sarl",
        "sa",
        "kg",
        "ohg",
        "eg",
        "ev",
        "se",
        "ltd",
        "inc",
        "plc",
        "llc",
        "nv",
        "bv",
        "spa",
        "sas",
    }
)

# Occupation-slot tokens that are given-name abbreviations, not offices.
GIVEN_ABBR = frozenset({"joh", "ioh", "lud", "sam", "sig", "jac", "jak"})

# Used only to split a token that is exactly two of these glued together.
GIVEN_NAMES = frozenset(
    {
        "gottlieb",
        "ludwig",
        "johann",
        "johannes",
        "friedrich",
        "wilhelm",
        "heinrich",
        "karl",
        "carl",
        "georg",
        "george",
        "jean",
        "louis",
        "pierre",
        "hans",
        "ulrich",
        "samuel",
        "jakob",
        "jacob",
        "michael",
        "michel",
        "ernst",
        "david",
        "albert",
        "albrecht",
        "rudolf",
        "nikolaus",
        "nicolaus",
        "emanuel",
        "bernhard",
        "vincenz",
        "christoph",
        "sigmund",
        "theophil",
        "theophile",
        "anton",
        "peter",
        "charles",
        "henri",
        "henry",
        "franz",
        "francois",
        "daniel",
        "abraham",
        "elias",
        "elie",
        "xavier",
        "joseph",
        "alexander",
        "alexandre",
        "benjamin",
        "imbert",
        "victor",
        "viktor",
    }
)

_NAME_ROLES = frozenset({"LN", "FN", "AB"})
_GIVEN_BY_LENGTH = sorted(GIVEN_NAMES, key=len, reverse=True)


@dataclass
class Part:
    """One token in a tagged person span.

    :param surface: The token text, kept in its original form unless a rule
        explicitly rewrites it.
    :param role: The tag subtype, such as ``"LN"`` for a last name or ``"FN"``
        for a first name.
    :param payload: Optional data carried through sanitization unchanged.
    :Example: ``Part("Müller", "LN")`` represents a surname token.
    """

    surface: str
    role: str
    payload: object = field(default=None, compare=False)


def normalize(token: str) -> str:
    """Normalize a token for comparisons against the lookup tables.

    Lowercases the text, maps long ``ſ`` to ``s``, folds accents, and removes
    whitespace, punctuation, and other non-alphanumeric characters.

    :param token: Text to normalize.
    :return: The folded alphanumeric text.
    :Example: ``normalize("  Mäder, ")`` -> ``"mader"``
    """
    text = token.strip().lower().replace("ſ", "s")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return "".join(ch for ch in text if ch.isalnum())


def _with_period(surface: str) -> str:
    """Trim a token and ensure it ends with a period.

    :param surface: Token text to format as an abbreviation.
    :return: The trimmed text, ending in a period.
    :Example: ``_with_period(" M ")`` -> ``"M."``
    """
    surface = surface.strip()
    if surface.endswith("."):
        return surface
    return surface + "."


def _letter_run_is_legal(tokens: list[str]) -> bool:
    """Check whether the first tokens form a legal form from single letters.

    At most the first four tokens are considered; scanning stops at the first
    token that does not normalize to one alphabetic character.

    :param tokens: Tokens to inspect, typically following a person span.
    :return: ``True`` when at least two consecutive letters form a legal form.
    :Example: ``_letter_run_is_legal(["G", "m", "b", "H"])`` -> ``True``
    """
    letters = []
    for token in tokens[:4]:
        folded = normalize(token)
        if len(folded) == 1 and folded.isalpha():
            letters.append(folded)
        else:
            break
    return len(letters) >= 2 and "".join(letters) in LEGAL_FORMS


def is_organisation(parts: list[Part], following: list[str]) -> bool:
    """Determine whether a tagged span belongs to an organization.

    A span is recognized if its final token is a legal form, its final
    single-letter tokens spell one, or the tokens immediately following the
    span begin with one.

    :param parts: Tagged tokens inside the candidate span.
    :param following: Tokens immediately after the span.
    :return: ``True`` if a legal form is present at the span's end or just
        after it.
    :Example: ``is_organisation([Part("Beispiel", "LN")], ["GmbH"])``
        -> ``True``
    """
    surfaces = [part.surface for part in parts]
    if surfaces and (normalize(surfaces[-1]) in LEGAL_FORMS):
        return True
    tail = []
    for surface in reversed(surfaces):
        folded = normalize(surface)
        if len(folded) == 1 and folded.isalpha():
            tail.append(folded)
        else:
            break
    tail.reverse()
    if len(tail) >= 2 and "".join(tail) in LEGAL_FORMS:
        return True
    if following and (normalize(following[0]) in LEGAL_FORMS):
        return True
    return bool(_letter_run_is_legal(following))


def _split_glued_given_name(surface: str) -> tuple[str, str] | None:
    """Split a token made by joining two recognized given names.

    The normalized token must not already be a known name. The first matching
    split is chosen from known names ordered longest-first; both resulting
    pieces must be at least four characters long.

    This list is based on our own dataset and can be expanded at will.

    :param surface: Candidate given-name token.
    :return: The two original-text pieces, or ``None`` if no known split
        applies.
    :Example: ``_split_glued_given_name("Gottliebludwig")``
        -> ``("Gottlieb", "ludwig")``
    """
    folded = normalize(surface)
    if folded in GIVEN_NAMES or len(folded) < 8:
        return None
    for prefix in _GIVEN_BY_LENGTH:
        if len(prefix) < 4 or not folded.startswith(prefix):
            continue
        suffix = folded[len(prefix) :]
        if len(suffix) >= 4 and suffix in GIVEN_NAMES:
            # Keep the original casing boundary by slicing the raw token
            # at the prefix length. The token is one alphabetic word.
            cut = len(prefix)
            return surface[:cut], surface[cut:]
    return None


def sanitize_parts(parts: list[Part], following: list[str] | None = None) -> list[Part] | None:
    """Clean up the tokens and roles in one tagged person span.

    Moves recognized titles and offices out of name roles, converts known
    occupation abbreviations and hyphenated initials, removes recognized
    genitive ``S`` endings, and splits recognized glued given names. A span identified
    as an organization (being followed by a ``"Sarl"`` or ``"GmbH"``) is
    discarded.

    :param parts: Tagged tokens inside the span.
    :param following: Tokens immediately after the span, used to detect a
        trailing company legal form. Defaults to an empty list.
    :return: Rewritten tokens, or ``None`` if the span is an organization or
        no last name, first name, or abbreviation remains.
    :Example: ``sanitize_parts([Part("Herr", "LN"), Part("Müller", "LN")])``
        -> ``[Part("Herr", "TL"), Part("Müller", "LN")]``
    """
    following = following or []
    if not parts:
        return None
    if is_organisation(parts, following):
        return None

    rewritten: list[Part] = []
    for part in parts:
        folded = normalize(part.surface)
        role = part.role
        surface = part.surface
        if role in _NAME_ROLES and folded in TITLES:
            role = "TL"
        elif role in _NAME_ROLES and folded in OFFICES:
            role = "OC"
        elif part.role == "OC" and folded in GIVEN_ABBR:
            role = "AB"
            surface = _with_period(surface)
        rewritten.append(Part(surface, role, part.payload))

    index = 0
    while index < len(rewritten) - 1:
        particle = normalize(rewritten[index].surface)
        if (
            rewritten[index].role in _NAME_ROLES
            and particle in {"le", "la"}
            and rewritten[index + 1].role in {"TL", "OC"}
        ):
            del rewritten[index]
            continue
        index += 1

    expanded: list[Part] = []
    for part in rewritten:
        match = _HYPHEN_INITIALS.match(part.surface.strip())
        if part.role in _NAME_ROLES and match:
            for letter in match.groups():
                expanded.append(Part(_with_period(letter.upper()), "AB", part.payload))
            continue
        if part.role in {"LN", "FN"}:
            genitive = _GENITIVE_S.match(part.surface)
            if genitive:
                part = Part(genitive.group(1), part.role, part.payload)
        if part.role == "FN":
            glued = _split_glued_given_name(part.surface)
            if glued:
                expanded.append(Part(glued[0], "FN", part.payload))
                expanded.append(Part(glued[1], "FN", part.payload))
                continue
        if part.role == "AB":
            part = Part(_with_period(part.surface), "AB", part.payload)
        expanded.append(part)

    # Hyphen splits run after the first title pass, so "M-B." becomes "M." "B."
    # and the new "M." has to be checked again.
    expanded = [
        Part(part.surface, "TL", part.payload)
        if part.role in _NAME_ROLES and normalize(part.surface) in TITLES
        else part
        for part in expanded
    ]

    if not any(part.role in _NAME_ROLES for part in expanded):
        return None
    return expanded
