/*
 * Ranks the search results (html_search_scorer in conf.py).
 *
 * Sphinx's own scoring puts every Python object whose name contains the words first, and then every page that
 * contains them, in alphabetical order. A search for "Smarter extension" listed 19 Python attributes first, and the
 * page about Extensions 58th.
 *
 * Here, a page whose title holds the words comes first, then the pages that contain them, and then the Python
 * objects. A search that looks like code, e.g. ExtensionToolkit or smarter.apps.backoffice.llmtool, keeps the objects first.
 */
var SmarterSearch = {
  // "smarter" is in almost every page, so it says nothing about which one is wanted.
  IGNORED_WORDS: ["smarter", "a", "an", "and", "the", "of", "in", "to", "for", "with", "how", "is", "what", "do", "i"],
  TITLE_HOLDS_THE_WORDS: 40,
  TITLE_HOLDS_LITTLE_ELSE: 20,
  OBJECT: -60,
  // pages that are rarely what a search is for, when another page matches as well.
  LOWER_FOLDERS: [
    ["smarter-instructors/example-courses/", -12],
    ["smarter-framework/smarter-sdks/", -6],
    ["smarter-framework/developer-reference/", -6],
    ["adr/", -6],
  ],

  query: () => new URLSearchParams(window.location.search).get("q") || "",

  // the words of a text, in lower case and in the singular. A name such as create_api_key is one word.
  words: (text) => {
    const found = text.toLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
    const singular = found.map((word) => (word.length > 3 ? word.replace(/s$/, "") : word));
    return singular.filter((word) => !SmarterSearch.IGNORED_WORDS.includes(word));
  },

  looksLikeCode: (query) => /[._]|[a-z][A-Z]|[A-Z]{2,}[a-z]{2,}/.test(query.trim()),

  titlePoints: (title, query) => {
    const wanted = SmarterSearch.words(query);
    const held = SmarterSearch.words(title);
    if (wanted.length === 0 || held.length === 0) return 0;
    const matched = wanted.filter((word) => held.includes(word)).length;
    const coverage = matched / wanted.length;
    const precision = Math.min(1, matched / held.length);
    return SmarterSearch.TITLE_HOLDS_THE_WORDS * coverage + SmarterSearch.TITLE_HOLDS_LITTLE_ELSE * precision;
  },
};

var Scorer = {
  // Sphinx's defaults.
  objNameMatch: 11,
  objPartialMatch: 6,
  objPrio: { 0: 15, 1: 5, 2: -5 },
  objPrioDefault: 0,
  title: 15,
  partialTitle: 7,
  term: 5,
  partialTerm: 2,

  // called for each result, to adjust its score.
  score: (result) => {
    const [docname, title, , , score, , kind] = result;
    const query = SmarterSearch.query();
    if (kind === "object") {
      return SmarterSearch.looksLikeCode(query) ? score + 100 : score + SmarterSearch.OBJECT;
    }
    let points = score + SmarterSearch.titlePoints(title, query);
    SmarterSearch.LOWER_FOLDERS.forEach(([folder, penalty]) => {
      if (docname.startsWith(folder)) points += penalty;
    });
    return points;
  },
};
