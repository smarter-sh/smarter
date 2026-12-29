"""
Matching of a plugin's search terms with a person's prompt.

:func:`does_refer_to` decides whether a prompt refers to a search term. It tries whole words, then typos, then synonyms
from the WordNet thesaurus. A plugin's selector uses it to decide whether to offer the plugin's tool to the LLM.
"""

import re
import string
from functools import lru_cache
from typing import TYPE_CHECKING, Optional

import Levenshtein

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

from .signals import search_term_matched

if TYPE_CHECKING:
    from nltk.corpus.reader.wordnet import WordNetCorpusReader

logger = logging.getSmarterLogger(__name__)

PLURAL_SUFFIXES = ("s", "es")
"""Suffixes with which a prompt's word still matches a search term's word, e.g. Gobstoppers and Gobstopper."""

THESAURUS_MAX_SENSES = 2
"""
The number of a word's most common senses from which its synonyms come.

A word has many senses in WordNet, ordered from the most to the least common. For example,
the fifth noun sense of ``car`` is an elevator car. Synonyms of rare senses would select
plugins for prompts that have nothing to do with them. For the same reason, a word that is a
noun only has the synonyms of its noun senses: the verb ``image`` means ``see``, so that
``let me see the code`` would otherwise refer to ``image``.
"""

THESAURUS_MIN_WORD_LENGTH = 3
"""
Search term words shorter than this are matched exactly, never by synonym.

Short words are mostly pronouns and abbreviations, whose WordNet senses are rarely the
intended ones. For example, ``me`` is the abbreviation of Maine.
"""

WORDNET_DOWNLOAD_HELP = "Install it with: python -m nltk.downloader wordnet. The Docker image installs it into /home/smarter_user/nltk_data."
"""How to install WordNet, for the log entry that says that it is missing."""


class MatchMethod:
    """How :func:`does_refer_to` matched a search term.

    Sent as the ``method`` of :data:`search_term_matched`.
    """

    EXACT = "exact"
    """Every word of the search term is in the prompt.

    See :func:`simple_search`.
    """
    FUZZY = "fuzzy"
    """The search term is in the prompt, with a typo or two.

    See :func:`within_levenshtein_distance`.
    """
    THESAURUS = "thesaurus"
    """The search term, or a synonym of each of its words, is in the prompt.

    See :func:`thesaurus_match`.
    """


def clean_prompt(prompt: str) -> str:
    """
    Return a prompt without punctuation, and with a space before each capitalized word or run of capitals.

    Words that are written together, e.g. ``WhoIs``, are so separated. A name that starts with ``Mc`` is not split.

    .. code-block:: python

        clean_prompt("WhoIsLawrenceMcDaniel")
        # 'Who Is Lawrence McDaniel'

    :param prompt: The prompt.
    :returns: The cleaned prompt.
    """
    pattern = r"(?<!Mc)([A-Z][a-z]+)|(?<!Mc)([A-Z]+)"
    split_words: list[str] = []
    for word in prompt.split():
        word = word.translate(str.maketrans("", "", string.punctuation))
        words = re.sub(pattern, r" \1\2", word).split()
        split_words.extend(words)
    retval = " ".join(split_words)
    return retval


def lower_case_splitter(string_of_words: str) -> list:
    """
    Split text on whitespace, into lowercase words.

    .. code-block:: python

        lower_case_splitter("The Quick Brown Fox")
        # ['the', 'quick', 'brown', 'fox']

    :param string_of_words: The text.
    :returns: The words, punctuation included. :func:`normalized_words` removes it.
    """
    return [word.lower() for word in string_of_words.split()]


def normalized_words(text: str) -> list[str]:
    """
    Split a string into lowercase words, without punctuation.

    :param text: The input string.

    :returns: List of lowercase words, from which punctuation is removed.

    **Example usage**:

    .. code-block:: python

        from smarter.apps.backoffice.llmtool.nlp import normalized_words

        print(normalized_words("Who is Lawrence P. McDaniel?"))
        # Output: ['who', 'is', 'lawrence', 'p', 'mcdaniel']
    """
    words = [word.translate(str.maketrans("", "", string.punctuation)) for word in lower_case_splitter(text)]
    return [word for word in words if word]


def word_matches(prompt_word: str, term_word: str) -> bool:
    """
    Check if a prompt's word matches a search term's word.

    The words match if they are equal, or if one is the plural of the other, formed
    with one of :data:`PLURAL_SUFFIXES`. Both words are expected to be normalized, as
    by :func:`normalized_words`.

    :param prompt_word: A word of the prompt.
    :param term_word: A word of the search term.

    :returns: `True` if the words match, otherwise `False`.

    **Example usage**:

    .. code-block:: python

        from smarter.apps.backoffice.llmtool.nlp import word_matches

        print(word_matches("gobstoppers", "gobstopper"))  # True
        print(word_matches("concatenate", "cat"))          # False
    """
    if prompt_word == term_word:
        return True
    return any(prompt_word == term_word + suffix or term_word == prompt_word + suffix for suffix in PLURAL_SUFFIXES)


def simple_search(prompt: str, search_term: str) -> bool:
    """
    Return whether a prompt contains every word of a search term.

    Whole words are compared, in any order, without case or punctuation. A word also matches its plural, but not a
    longer word that contains it: ``concatenate`` doesn't match ``cat``.

    .. code-block:: python

        prompt = "Find all weather plugins for New York"
        simple_search(prompt, "Weather plugin")
        # True
        simple_search(prompt, "California")
        # False

    :param prompt: The prompt.
    :param search_term: The search term.
    :returns: True if it does. An empty search term is never found.
    """
    term_words = normalized_words(search_term)
    if not term_words:
        return False
    prompt_words = normalized_words(prompt)
    for term_word in term_words:
        if not any(word_matches(prompt_word, term_word) for prompt_word in prompt_words):
            return False
    return True


def allowed_distance(search_term: str) -> int:
    """
    Return the number of typos to tolerate in a search term.

    Longer search terms tolerate more typos, and short ones none, because a short
    word is only a few edits away from many unrelated words. For example, ``API`` is
    within three edits of ``and``, ``the`` and ``any``.

    - Search terms of fewer than 5 characters: 0.
    - Search terms of 5 to 8 characters: 1.
    - Longer search terms: 2.

    Spaces are not counted.

    :param search_term: The search term.

    :returns: The maximum Levenshtein distance at which the search term still matches.
    """
    length = len(search_term.replace(" ", ""))
    if length < 5:
        return 0
    return 1 if length <= 8 else 2


def within_levenshtein_distance(prompt: str, search_term: str, threshold: Optional[int] = None) -> bool:
    """
    Return whether a prompt contains a search term, allowing for typos.

    The search term is compared, without case or punctuation, with each run of as many consecutive words in the prompt.
    It matches a run within its :func:`allowed_distance`, measured as Levenshtein distance.

    .. code-block:: python

        within_levenshtein_distance("Who is Lawrance McDaniel?", "Lawrence McDaniel")
        # True
        within_levenshtein_distance("any ideas?", "API")
        # False

    :param prompt: The prompt.
    :param search_term: The search term.
    :param threshold: A maximum distance, which can only make the match stricter than :func:`allowed_distance`.
    :returns: True if it does. A search term of fewer than 5 characters never matches, because it tolerates no typos.
    """
    term_words = normalized_words(search_term)
    if not term_words:
        return False
    term = " ".join(term_words)
    limit = allowed_distance(term)
    if threshold is not None:
        limit = min(limit, threshold)
    if limit <= 0:
        return False
    words = normalized_words(prompt)
    size = len(term_words)
    for i in range(len(words) - size + 1):
        if Levenshtein.distance(term, " ".join(words[i : i + size])) <= limit:
            return True
    return False


@lru_cache(maxsize=1)
def wordnet() -> Optional["WordNetCorpusReader"]:
    """
    Return the WordNet corpus reader, loading the corpus on first use.

    `WordNet <https://wordnet.princeton.edu/>`__ is the thesaurus of :func:`thesaurus_match`.
    It is read with `NLTK <https://www.nltk.org/>`__, whose corpus data must be installed
    separately. If it is not installed, a warning is logged once, and thesaurus matching is
    disabled.

    :returns: The ``nltk.corpus.wordnet`` reader, or None if the corpus is not installed.
    """
    # pylint: disable=import-outside-toplevel
    from nltk.corpus import wordnet as wn

    try:
        wn.ensure_loaded()
    except LookupError:
        logger.warning(
            "The NLTK WordNet corpus is not installed, so thesaurus matching is disabled. %s", WORDNET_DOWNLOAD_HELP
        )
        return None
    return wn


@lru_cache(maxsize=4096)
def synonyms(phrase: str, nouns_only: bool = False) -> frozenset[str]:
    """
    Return the synonyms of a word or phrase, from the most common senses of WordNet.

    Synonyms come from the first :data:`THESAURUS_MAX_SENSES` noun senses of the phrase, or, if it is not a noun, from
    the first senses of each of its other parts of speech. They are lower case, and multi-word synonyms have spaces,
    e.g. ``motor vehicle``. The phrase itself is not included.

    :param phrase: A lower case word, e.g. ``car``, or phrase, e.g. ``black and white``.
    :param nouns_only: Whether a phrase that is not a noun has no synonyms, rather than those of its other parts of
        speech.

    :returns: The synonyms, which are empty if WordNet is not installed, or does not know the phrase.

    **Example usage**:

    .. code-block:: python

        from smarter.apps.backoffice.llmtool.nlp import synonyms

        print(sorted(synonyms("car")))
        # Output: ['auto', 'automobile', 'machine', 'motorcar', 'railcar', 'railroad car', 'railway car']
        print(sorted(synonyms("image")))
        # Output: ['mental image', 'persona']
    """
    wn = wordnet()
    if wn is None or not phrase:
        return frozenset()
    key = phrase.replace(" ", "_")
    synsets = wn.synsets(key, pos=wn.NOUN)[:THESAURUS_MAX_SENSES]
    if not synsets and not nouns_only:
        for pos in (wn.VERB, wn.ADJ, wn.ADV):
            synsets += wn.synsets(key, pos=pos)[:THESAURUS_MAX_SENSES]
    retval: set[str] = set()
    for synset in synsets:
        if synset is None:
            # nltk types synset_from_pos_and_offset() as Optional, though synsets() only looks up indexed offsets.
            continue
        retval.update(lemma.name().replace("_", " ").lower() for lemma in synset.lemmas())
    retval.discard(phrase)
    return frozenset(retval)


def contains_phrase(prompt_words: list[str], phrase: str) -> bool:
    """
    Check if a list of words contains a phrase, as consecutive words.

    Each word matches with :func:`word_matches`, so plurals match, e.g. ``motor vehicles``
    contains the phrase ``motor vehicle``.

    :param prompt_words: The prompt's words, as returned by :func:`normalized_words`.
    :param phrase: A lower case word or phrase.

    :returns: `True` if the words contain the phrase, otherwise `False`.
    """
    phrase_words = normalized_words(phrase)
    if not phrase_words:
        return False
    size = len(phrase_words)
    last_start = len(prompt_words) - size
    for start in range(last_start + 1):
        window = prompt_words[start : start + size]
        if all(word_matches(prompt_word, phrase_word) for prompt_word, phrase_word in zip(window, phrase_words)):
            return True
    return False


def thesaurus_match(prompt: str, search_term: str) -> Optional[str]:
    """
    Check if the prompt contains the search term, or synonyms of it, from the WordNet thesaurus.

    The prompt matches if it contains a synonym of the whole search term, e.g. ``monochrome``
    for ``black and white``, or if, for each word of the search term, it contains the word, one
    of its :func:`synonyms`, e.g. ``automobile`` for ``car``, or a noun of which it is a
    synonym. WordNet's synonyms are not symmetric: ``image`` is a synonym of ``picture``, but
    ``picture`` is not a synonym of the noun ``image``. Only nouns count in this direction,
    since ``weather`` is a synonym of the verb ``endure``. Words shorter than
    :data:`THESAURUS_MIN_WORD_LENGTH` must match exactly. Synonyms come only from each word's
    most common senses, to keep plugin selection precise.

    :param prompt: The input string to search within.
    :param search_term: The target string or phrase to look for.

    :returns: The words of the prompt that matched, e.g. ``automobile``, or None if the prompt
        does not match, or WordNet is not installed.

    .. seealso::

        - :func:`synonyms`
        - :func:`does_refer_to`

    **Example usage**:

    .. code-block:: python

        from smarter.apps.backoffice.llmtool.nlp import thesaurus_match

        print(thesaurus_match("I want to buy an automobile", "car"))  # 'automobile'
        print(thesaurus_match("show me a picture of a cat", "image"))  # 'picture'
        print(thesaurus_match("what is the weather", "car"))           # None
    """
    term_words = normalized_words(search_term)
    prompt_words = normalized_words(prompt)
    if not term_words or not prompt_words or wordnet() is None:
        return None
    if len(term_words) > 1:
        phrase_synonym = _phrase_synonym_in_prompt(term_words, prompt_words)
        if phrase_synonym is not None:
            return phrase_synonym
    matched: list[str] = []
    for term_word in term_words:
        if any(word_matches(prompt_word, term_word) for prompt_word in prompt_words):
            matched.append(term_word)
            continue
        if len(term_word) < THESAURUS_MIN_WORD_LENGTH:
            return None
        # a synonym of the search term's word that is in the prompt
        synonym = _synonym_in_prompt(term_word, prompt_words)
        # else, a word of the prompt that has the search term's word as a synonym
        if synonym is None:
            synonym = _prompt_word_with_synonym(term_word, prompt_words)
        if synonym is None:
            return None
        matched.append(synonym)
    return " ".join(matched)


def _phrase_synonym_in_prompt(term_words: list[str], prompt_words: list[str]) -> Optional[str]:
    """
    Return the first synonym, in alphabetical order, of a whole search term that the prompt contains.

    :param term_words: The words of the search term, e.g. ``["black", "and", "white"]``.
    :param prompt_words: The prompt's words, as returned by :func:`normalized_words`.
    :returns: The synonym, e.g. ``monochrome``, or None if the prompt contains none.
    """
    for phrase_synonym in sorted(synonyms(" ".join(term_words))):
        if contains_phrase(prompt_words, phrase_synonym):
            return phrase_synonym
    return None


def _synonym_in_prompt(term_word: str, prompt_words: list[str]) -> Optional[str]:
    """
    Return the first synonym, in alphabetical order, of a word of the search term that the prompt contains.

    :param term_word: A word of the search term, e.g. ``car``.
    :param prompt_words: The prompt's words, as returned by :func:`normalized_words`.
    :returns: The synonym, e.g. ``automobile``, or None if the prompt contains none.
    """
    for candidate in sorted(synonyms(term_word)):
        if contains_phrase(prompt_words, candidate):
            return candidate
    return None


def _prompt_word_with_synonym(term_word: str, prompt_words: list[str]) -> Optional[str]:
    """
    Return the first word of the prompt that is a noun with a word of the search term among its synonyms.

    Words shorter than :data:`THESAURUS_MIN_WORD_LENGTH` are skipped.

    :param term_word: A word of the search term, e.g. ``image``.
    :param prompt_words: The prompt's words, as returned by :func:`normalized_words`.
    :returns: The prompt's word, e.g. ``picture``, or None if there is none.
    """
    for prompt_word in prompt_words:
        if len(prompt_word) < THESAURUS_MIN_WORD_LENGTH:
            continue
        prompt_word_synonyms = synonyms(prompt_word, nouns_only=True)
        if any(word_matches(term_word, word) for word in prompt_word_synonyms):
            return prompt_word
    return None


def does_refer_to(
    prompt: str,
    search_term: str,
    threshold: Optional[int] = None,
    fuzzy: Optional[bool] = None,
    use_thesaurus: Optional[bool] = None,
) -> bool:
    """
    Return whether a prompt refers to a search term.

    The prompt is cleaned with :func:`clean_prompt`, and then searched in this order, until one matches:

    1. :func:`simple_search`: whole words;
    2. :func:`within_levenshtein_distance`: typos, if ``fuzzy``;
    3. :func:`thesaurus_match`: synonyms, if ``use_thesaurus``.

    A match sends the signal ``search_term_matched``, with the :class:`MatchMethod` that found it. Typos, and synonyms
    still more, select plugins more often, so each has a waffle switch.

    .. code-block:: python

        does_refer_to("WhoIsLawranceMcDaniel", "Lawrence McDaniel", fuzzy=True)
        # True
        does_refer_to("WhoIsLawranceMcDaniel", "Lawrence McDaniel", fuzzy=False)
        # False
        does_refer_to("buy an automobile", "car", use_thesaurus=True)
        # True

    :param prompt: The prompt.
    :param search_term: The search term.
    :param threshold: A maximum Levenshtein distance, for :func:`within_levenshtein_distance`.
    :param fuzzy: Whether to tolerate typos. The default is the waffle switch enable_plugin_fuzzy_matching.
    :param use_thesaurus: Whether to match synonyms. The default is the waffle switch enable_plugin_thesaurus_matching.
    :returns: True if it does.
    """

    original_prompt = prompt
    prompt = clean_prompt(prompt)

    def matched(method: str, matched_text: Optional[str] = None) -> bool:
        """
        Send the signal ``search_term_matched``, for the method that found the match.

        :param method: The :class:`MatchMethod`.
        :param matched_text: The text of the prompt that matched, if the method reports it.
        :returns: True, so that the caller can return the call's result.
        """
        search_term_matched.send(
            sender=does_refer_to,
            prompt=original_prompt,
            search_term=search_term,
            method=method,
            matched_text=matched_text,
        )
        return True

    if simple_search(prompt=prompt, search_term=search_term):
        return matched(MatchMethod.EXACT)

    if fuzzy is None:
        fuzzy = switch_is_active(SmarterWaffleSwitches.ENABLE_PLUGIN_FUZZY_MATCHING)
    if fuzzy and within_levenshtein_distance(prompt=prompt, search_term=search_term, threshold=threshold):
        return matched(MatchMethod.FUZZY)

    if use_thesaurus is None:
        use_thesaurus = switch_is_active(SmarterWaffleSwitches.ENABLE_PLUGIN_THESAURUS_MATCHING)
    if use_thesaurus:
        synonym = thesaurus_match(prompt=prompt, search_term=search_term)
        if synonym is not None:
            return matched(MatchMethod.THESAURUS, synonym)

    # bust. we didn't find the target string in the prompt
    return False
