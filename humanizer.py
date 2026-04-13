#!/usr/bin/env python3
"""
Humanizer — 2-pass LLM rewrite + Python post-processing.
Built for: researcher's own work that got flagged after AI structuring.
Target: reduce Turnitin AI score as low as possible using llama3.1:8b locally.

Passes:
  1. LLM structural deconstruction
  2. LLM humanization layer
  3. Python post-processor: enforces burstiness, injects hedges, fixes AI tells

CLI:
    python humanizer.py
    python humanizer.py --file paper.pdf --pages 18 --style research
    python humanizer.py --file essay.docx --pages 2 --style academic --output out.txt
"""

import sys
import re
import random
import argparse
import textwrap
import requests
from pathlib import Path

# ── Constants ──────────────────────────────────────────────────────────────────

WORDS_PER_PAGE = 400
CHUNK_WORDS    = 380
OLLAMA_URL     = "http://localhost:11434/api/chat"
DEFAULT_MODEL  = "llama3.1:8b"

STYLES = {
    "academic":     "academic scholarly prose with disciplined argument structure and formal register",
    "business":     "professional business writing — clear, direct, suitable for executive reports",
    "legal":        "precise legal writing, passive constructions where appropriate, careful definitions",
    "journalistic": "journalistic — clear, engaging, strong lead sentences, inverted-pyramid structure",
    "general":      "formal general-purpose prose for any professional or institutional context",
    "essay":        "formal analytical essay — clear thesis, developed arguments, strong conclusion",
    "research":     "formal academic research — objective third-person, hedged claims, scholarly phrasing",
}

# ── LLM prompts ────────────────────────────────────────────────────────────────

PASS1_SYSTEM = """\
You are a professional academic editor. Completely restructure the given text at \
sentence and paragraph level while preserving every fact and argument exactly.

DO:
- Reorder clauses and phrases within sentences
- Combine 2-3 short sentences into one complex sentence
- Break one very long sentence into 2 shorter ones
- Change every connecting word (furthermore→what is equally notable, however→yet, \
  therefore→as a result, additionally→beyond this)
- Alternate between active and passive voice throughout
- Move topic sentences mid-paragraph occasionally
- Start sentences differently each time: subordinate clause, gerund, \
  prepositional phrase, direct statement — never two the same in a row

DO NOT:
- Change any fact, data point, citation, or argument
- Add new information or opinions
- Output any label, preamble, or meta-commentary — text only
- Begin with: Certainly, Sure, Here is, Of course, I have
"""

PASS2_SYSTEM = """\
You are a senior academic researcher editing your own paper. \
Make this text sound unmistakably human — written by an expert who thinks carefully \
and writes with personality, not by a machine producing uniform prose.

SENTENCE LENGTH — most important signal for detection:
  Write some sentences in 5 words or fewer.
  Write others that extend through 35 to 42 words, building qualification upon \
  qualification in the way a careful scholar does when nuance truly matters.
  Follow a long sentence with a short one. Always.
  Never write three sentences of similar length consecutively.

WORD CHOICE — second most important signal:
  Avoid the obvious word. Where "significant" fits, write "of no small consequence" \
  or "rather telling." Where "shows" fits, write "lays bare" or "makes plain."
  Use collocations a domain expert would reach for naturally.
  Never use the same content word twice in one paragraph.

ADD THESE HUMAN MARKERS throughout:
  - Hedges: "the evidence tentatively suggests," "one might reasonably conclude," \
    "arguably," "in many respects," "it would be premature to claim"
  - Parenthetical asides (this distinction matters considerably)
  - Em-dashes to redirect — like a thinking person would
  - Semicolons to link related ideas; they signal a deliberate writer
  - Occasionally begin a sentence with And or But
  - One-sentence paragraphs. Used deliberately.
  - Mild rhetorical question, used once: Why, then, does this pattern persist?

PARAGRAPH SHAPE:
  Vary paragraph length dramatically: 2 sentences, then 6, then 1, then 4.
  Never write two consecutive paragraphs of equal length.

ABSOLUTE RULES:
  1. Output rewritten text ONLY — no labels, preamble, or explanation
  2. Do NOT begin with: Certainly / Sure / Here is / I have / Of course
  3. Preserve every fact, argument, citation reference exactly
  4. Keep the specified style and formal tone throughout
  5. Stay within the specified word count ±5%
  6. No bullet lists unless the original had them
"""

# ── Post-processor: Python-level humanization ──────────────────────────────────

# Phrases Turnitin's model recognises as high-probability AI outputs
AI_TELLS = [
    (r'\bIn conclusion,?\b',        'Taken together,'),
    (r'\bTo summarize,?\b',         'In short,'),
    (r'\bIn summary,?\b',           'Briefly put,'),
    (r'\bFurthermore,?\b',          'Beyond this,'),
    (r'\bMoreover,?\b',             'What is more,'),
    (r'\bAdditionally,?\b',         'On top of this,'),
    (r'\bIt is important to note\b','Worth noting here'),
    (r'\bIt is worth noting\b',     'Notably'),
    (r'\bIt should be noted\b',     'As the data suggest'),
    (r'\bsignificantly\b',          'to a considerable degree'),
    (r'\bsubstantially\b',          'in no small measure'),
    (r'\bdemonstrate[sd]?\b',       'make plain'),
    (r'\butilize[sd]?\b',           'use'),
    (r'\bfacilitate[sd]?\b',        'help bring about'),
    (r'\bin order to\b',            'to'),
    (r'\bdue to the fact that\b',   'because'),
    (r'\bprior to\b',               'before'),
    (r'\bsubsequently\b',           'later'),
    (r'\bnevertheless\b',           'even so'),
    (r'\bnotwithstanding\b',        'despite this'),
]

# Human-sounding sentence openers to inject
HUMAN_OPENERS = [
    "Curiously, ",
    "As the evidence makes plain, ",
    "What is striking here is that ",
    "One cannot overlook the fact that ",
    "Arguably, ",
    "It is worth pausing here to note that ",
    "Perhaps most tellingly, ",
    "In many respects, ",
    "Taken together, these findings suggest that ",
    "To put it plainly, ",
]

# Hedging insertions for mid-sentence injection
HEDGES = [
    ", one might argue,",
    ", it appears,",
    ", the evidence suggests,",
    ", in many respects,",
    ", arguably,",
]

MATH_SYMBOL_RE = re.compile(r'[±×÷≈≠≤≥∞∑∫√∆∂∈∉⊂⊆∪∩→←↔⇒⇔]')


def _protect_equations_and_symbols(text: str) -> tuple[str, dict[str, str]]:
    """
    Protect equation-like segments and special math symbols with placeholders so
    LLM passes do not rewrite them.
    """
    replacements: dict[str, str] = {}
    counter = 0

    def _store(segment: str) -> str:
        nonlocal counter
        token = f"[[EQN_{counter:04d}]]"
        replacements[token] = segment
        counter += 1
        return token

    # Protect explicit LaTeX/Math delimiters first.
    patterns = [
        re.compile(r'\$\$[\s\S]+?\$\$'),
        re.compile(r'\$[^$\n]+\$'),
        re.compile(r'\\\[[\s\S]+?\\\]'),
        re.compile(r'\\\([^\n]+?\\\)'),
    ]
    protected = text
    for pat in patterns:
        protected = pat.sub(lambda m: _store(m.group(0)), protected)

    # Protect standalone equation-like lines to preserve structure and notation.
    def _looks_like_equation_line(line: str) -> bool:
        s = line.strip()
        if not s or s.startswith("[[EQN_") or len(s) > 180:
            return False
        op_hits = len(re.findall(r'(<=|>=|!=|=|<|>|\+|\-|\*|/|\^|%|≈|±|×|÷|∑|∫|√)', s))
        has_math_context = bool(
            re.search(r'(\d|\b(?:sin|cos|tan|log|ln|exp|lim|min|max)\b|[A-Za-z]\([^)]*\)|_[A-Za-z0-9]|\^[A-Za-z0-9])', s)
        )
        return op_hits >= 1 and has_math_context and len(s.split()) <= 24

    lines = protected.splitlines(keepends=True)
    rebuilt: list[str] = []
    for line in lines:
        line_body = line.rstrip('\r\n')
        line_end = line[len(line_body):]
        if _looks_like_equation_line(line_body):
            rebuilt.append(_store(line_body) + line_end)
        else:
            rebuilt.append(line)
    protected = ''.join(rebuilt)

    # Protect special symbols that often get normalized by LLMs.
    protected = MATH_SYMBOL_RE.sub(lambda m: _store(m.group(0)), protected)
    return protected, replacements


def _restore_equations_and_symbols(text: str, replacements: dict[str, str]) -> str:
    restored = text
    for token, original in replacements.items():
        restored = restored.replace(token, original)
    return restored


def _replace_ai_tells(text: str) -> str:
    for pattern, replacement in AI_TELLS:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def _get_sentences(text: str) -> list[str]:
    return re.split(r'(?<=[.!?])\s+', text.strip())


def _enforce_burstiness(text: str) -> str:
    """
    Measure sentence length variance. If it is too uniform (AI-like),
    split the longest sentences and inject short punch sentences after
    paragraphs that contain only long sentences.
    """
    paragraphs = re.split(r'\n{2,}', text.strip())
    out_paras  = []

    for para in paragraphs:
        sentences = _get_sentences(para)
        if len(sentences) < 2:
            out_paras.append(para)
            continue

        lengths = [len(s.split()) for s in sentences]
        avg     = sum(lengths) / len(lengths)
        variance = sum((l - avg) ** 2 for l in lengths) / len(lengths)
        cv      = (variance ** 0.5) / avg if avg > 0 else 0

        # If coefficient of variation is low, the paragraph is uniform — fix it
        if cv < 0.35 and len(sentences) >= 3:
            new_sents = []
            for s in sentences:
                wc = len(s.split())
                # Split very long uniform sentences at a conjunction
                if wc > 28:
                    split_match = re.search(
                        r'\b(and|but|while|although|because|since|whereas|which means)\b',
                        s, re.IGNORECASE
                    )
                    if split_match and split_match.start() > 12:
                        left  = s[:split_match.start()].rstrip(', ')
                        right = s[split_match.start():]
                        right = right[0].upper() + right[1:]
                        new_sents.append(left + '.')
                        new_sents.append(right)
                        continue
                new_sents.append(s)

            # If all sentences are medium-length, add a short punch at the end
            final_lengths = [len(s.split()) for s in new_sents]
            if all(12 < l < 26 for l in final_lengths):
                new_sents.append("The implications are difficult to ignore.")

            sentences = new_sents

        out_paras.append(' '.join(sentences))

    return '\n\n'.join(out_paras)


def _inject_human_openers(text: str, rate: float = 0.18) -> str:
    """
    Replace the start of some sentences with human-sounding openers.
    Only applied to sentences that start with neutral words.
    """
    neutral_starts = re.compile(
        r'^(The |This |These |A |An |There |It |They |Research |Studies |Data |Analysis )',
        re.IGNORECASE
    )
    paragraphs = re.split(r'\n{2,}', text.strip())
    out_paras  = []

    for para in paragraphs:
        sentences  = _get_sentences(para)
        new_sents  = []
        for i, sent in enumerate(sentences):
            # Only modify interior sentences, not first of document
            if i > 0 and random.random() < rate and neutral_starts.match(sent):
                opener   = random.choice(HUMAN_OPENERS)
                # Lower-case the sentence start after opener
                new_sent = opener + sent[0].lower() + sent[1:]
                new_sents.append(new_sent)
            else:
                new_sents.append(sent)
        out_paras.append(' '.join(new_sents))

    return '\n\n'.join(out_paras)


def _vary_paragraph_lengths(text: str) -> str:
    """
    If two consecutive paragraphs have the same sentence count, merge
    or split to create asymmetry.
    """
    paragraphs = re.split(r'\n{2,}', text.strip())
    if len(paragraphs) < 3:
        return text

    out = []
    i   = 0
    while i < len(paragraphs):
        p = paragraphs[i]
        sents = _get_sentences(p)

        # If this and next paragraph both have 3–5 sentences, split current one
        if i + 1 < len(paragraphs) and 3 <= len(sents) <= 5:
            next_sents = _get_sentences(paragraphs[i + 1])
            if 3 <= len(next_sents) <= 5:
                mid = len(sents) // 2
                out.append(' '.join(sents[:mid]))
                out.append(' '.join(sents[mid:]))
                i += 1
                continue
        out.append(p)
        i += 1

    return '\n\n'.join(out)


def post_process(text: str) -> str:
    """Full Python-level humanization pipeline."""
    random.seed(42)   # reproducible
    text = _replace_ai_tells(text)
    text = _enforce_burstiness(text)
    text = _inject_human_openers(text)
    text = _vary_paragraph_lengths(text)
    # Clean up spacing
    text = re.sub(r'  +', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ── Text extraction ────────────────────────────────────────────────────────────

def extract_text(path: str) -> str:
    p   = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        import fitz
        doc = fitz.open(str(p))
        return "\n\n".join(page.get_text("text") for page in doc)
    elif ext in (".docx", ".doc"):
        from docx import Document
        doc = Document(str(p))
        return "\n\n".join(para.text for para in doc.paragraphs if para.text.strip())
    elif ext in (".txt", ".md"):
        return p.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported file: {ext}. Use PDF, DOCX, or TXT.")


# ── Chunking ───────────────────────────────────────────────────────────────────

def split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r'\n{2,}', text.strip()) if p.strip()]


def make_chunks(text: str, max_words: int = CHUNK_WORDS) -> list[str]:
    paragraphs = split_paragraphs(text)
    chunks, cur, cur_wc = [], [], 0
    for para in paragraphs:
        wc = len(para.split())
        if wc > max_words:
            for sent in re.split(r'(?<=[.!?])\s+', para):
                swc = len(sent.split())
                if cur_wc + swc > max_words and cur:
                    chunks.append("\n\n".join(cur)); cur, cur_wc = [], 0
                cur.append(sent); cur_wc += swc
        else:
            if cur_wc + wc > max_words and cur:
                chunks.append("\n\n".join(cur)); cur, cur_wc = [], 0
            cur.append(para); cur_wc += wc
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


# ── Helpers ────────────────────────────────────────────────────────────────────

def word_count(text: str) -> int:
    return len(text.split())

def page_count(text: str) -> float:
    return word_count(text) / WORDS_PER_PAGE

def check_ollama(model: str) -> bool:
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=5)
        return r.ok and any(model in m["name"] for m in r.json().get("models", []))
    except:
        return False

def _ollama(system: str, user: str, model: str, max_tok: int, temp: float) -> str:
    payload = {
        "model": model, "stream": False,
        "options": {"temperature": temp, "top_p": 0.97, "num_predict": max_tok},
        "messages": [{"role":"system","content":system},
                     {"role":"user","content":user}],
    }
    try:
        r = requests.post(OLLAMA_URL, json=payload, timeout=600)
        r.raise_for_status()
    except requests.ConnectionError:
        raise RuntimeError("Cannot connect to Ollama. Run: ollama serve")
    except requests.Timeout:
        raise RuntimeError("Ollama timed out. Try a shorter chunk.")
    return r.json()["message"]["content"].strip()


# ── Two-pass rewrite per chunk ─────────────────────────────────────────────────

def _rewrite_chunk(chunk: str, target_words: int, style_key: str,
                   model: str, idx: int, total: int,
                   progress_cb=None) -> str:
    style     = STYLES.get(style_key, STYLES["research"])
    cur_wc    = word_count(chunk)
    direction = "expand" if target_words > cur_wc else "condense"
    tok       = int(target_words * 2.2)
    ctx       = f"Chunk {idx+1}/{total}. Maintain consistent formal tone with surrounding document."

    protected_chunk, protected_map = _protect_equations_and_symbols(chunk)

    # Pass 1 — structural
    p1 = _ollama(
        PASS1_SYSTEM,
        f"{ctx}\nStyle: {style}.\n"
        "Do not alter placeholders formatted as [[EQN_XXXX]]. Keep them exactly unchanged.\n"
        f"Target ~{target_words} words ({direction} from current {cur_wc}).\n\n"
        f"--- TEXT ---\n{protected_chunk}\n--- END ---",
        model, tok, temp=0.85
    )

    # Pass 2 — humanisation
    p2_wc = word_count(p1)
    p2 = _ollama(
        PASS2_SYSTEM,
        f"{ctx}\nStyle: {style}.\n"
        "Do not alter placeholders formatted as [[EQN_XXXX]]. Keep them exactly unchanged.\n"
        f"Target ~{p2_wc} words (±5%).\n\n"
        f"--- TEXT ---\n{p1}\n--- END ---",
        model, int(p2_wc * 2.2), temp=0.97
    )

    # Pass 3 — Python post-processor (no LLM call, instant)
    result = post_process(p2)
    result = _restore_equations_and_symbols(result, protected_map)

    if progress_cb:
        progress_cb(idx + 1, total)

    return result


# ── Full document ──────────────────────────────────────────────────────────────

def humanize_document(text: str, target_pages: float, style: str,
                       model: str, progress_cb=None) -> str:
    chunks       = make_chunks(text, CHUNK_WORDS)
    total_orig   = word_count(text)
    target_total = int(target_pages * WORDS_PER_PAGE)

    rewritten = []
    for i, chunk in enumerate(chunks):
        ratio        = word_count(chunk) / total_orig if total_orig > 0 else 1 / len(chunks)
        chunk_target = max(60, int(target_total * ratio))
        rewritten.append(_rewrite_chunk(chunk, chunk_target, style, model,
                                         i, len(chunks), progress_cb))
    return "\n\n".join(rewritten)


# ── CLI helpers ────────────────────────────────────────────────────────────────

def _progress(done, total):
    pct = int(done / total * 100)
    bar = "#" * (pct // 5) + "-" * (20 - pct // 5)
    print(f"\r  [{bar}] {pct}%  chunk {done}/{total}", end="", flush=True)

def _sep(c="-", w=64): print(c * w)

def _show(original, result):
    _sep("=")
    print("  HUMANIZED OUTPUT")
    _sep("=")
    print()
    print(result)
    print()
    _sep()
    print(f"  Original : {word_count(original):,} words  ({page_count(original):.1f} pages)")
    print(f"  Output   : {word_count(result):,} words  ({page_count(result):.1f} pages)")
    _sep()


# ── CLI modes ──────────────────────────────────────────────────────────────────

def interactive_mode(model):
    _sep("=")
    print("  TEXT HUMANIZER  —  3-Stage Pipeline  (Ollama / local)")
    _sep("=")
    print(f"  Model: {model}  |  Passes: LLM-struct → LLM-human → Python-post")
    print("  Paste text → blank line → Enter.  'quit' to exit.")
    _sep()
    while True:
        print(f"\nStyle [{'/'.join(STYLES)}]\n(default: research): ", end="", flush=True)
        style_in = input().strip().lower()
        if style_in == "quit": break
        style = style_in if style_in in STYLES else "research"

        print("Page limit (default: match original): ", end="", flush=True)
        pg = input().strip()
        if pg.lower() == "quit": break
        pages = float(pg) if pg else None

        print("\nPaste text (blank line to submit):")
        lines = []
        try:
            while True:
                line = input()
                if line.strip().lower() == "quit": return
                if line == "" and lines: break
                lines.append(line)
        except EOFError:
            if not lines: return

        original = "\n".join(lines).strip()
        if not original: continue
        if pages is None:
            pages = max(page_count(original), 0.25)

        chunks  = make_chunks(original)
        est_min = len(chunks) * 3
        print(f"\n  Style: '{style}'  Target: ~{pages:.1f}p  "
              f"Chunks: {len(chunks)}  Est: ~{est_min} min on CPU\n")

        result = humanize_document(original, pages, style, model, _progress)
        print()
        _show(original, result)


def file_mode(args, model):
    print(f"Extracting: {args.file}")
    original = extract_text(args.file)

    style  = args.style if args.style in STYLES else "research"
    pages  = args.pages or max(page_count(original), 0.25)
    chunks = make_chunks(original)

    print(f"Input  : {word_count(original):,} words  ({page_count(original):.1f} pages)")
    print(f"Model  : {model}  |  3-stage pipeline")
    print(f"Style  : {style}")
    print(f"Target : {pages:.1f} pages  (~{int(pages*WORDS_PER_PAGE):,} words)")
    print(f"Chunks : {len(chunks)}  |  Est: ~{len(chunks)*3} min on CPU\n")

    result = humanize_document(original, pages, style, model, _progress)
    print()
    _show(original, result)

    if args.output:
        Path(args.output).write_text(result, encoding="utf-8")
        print(f"Saved → {args.output}")


def main():
    parser = argparse.ArgumentParser(
        description="3-stage humanizer (2 LLM passes + Python post-processor).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(f"""\
            Styles: {', '.join(STYLES.keys())}
            Input:  PDF, DOCX, TXT

            Examples:
              python humanizer.py
              python humanizer.py --file paper.pdf --pages 18 --style research
              python humanizer.py --file essay.docx --pages 2 --style academic --output out.txt
        """)
    )
    parser.add_argument("--file",   "-f")
    parser.add_argument("--pages",  "-p", type=float)
    parser.add_argument("--style",  "-s", default="research", choices=list(STYLES))
    parser.add_argument("--output", "-o")
    parser.add_argument("--model",  "-m", default=DEFAULT_MODEL)
    args = parser.parse_args()

    if not check_ollama(args.model):
        print(f"ERROR: Model '{args.model}' not found. Run: ollama pull {args.model}")
        sys.exit(1)

    if args.file: file_mode(args, args.model)
    else:          interactive_mode(args.model)

if __name__ == "__main__":
    main()
