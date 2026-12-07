/* ---------- INI model: edits lines in place so comments, order and unknown keys survive ---------- */

/** A text file as lines (Windows line ends become \n), and whether it changed since it was opened or saved. */
class LineFile {
  /** @param {string} text  the file's text */
  constructor(text) {
    this.lines = text.replace(/\r\n?/g, '\n').split('\n');
    if (this.lines.at(-1) === '') this.lines.pop();
    this.orig = this.text();
  }
  /**
   * The file's text now, ending with a line end.
   * @returns {string}
   */
  text() {
    return this.lines.join('\n') + '\n';
  }
  /**
   * Whether the text differs from `orig` (the text when opened or last saved).
   * @returns {boolean}
   */
  dirty() {
    return this.text() !== this.orig;
  }
}

/**
 * An INI file (GameUserSettings.ini or Game.ini) as lines. Keys are found case-insensitively; edits
 * change only the lines they must, so comments, order and unknown keys are kept.
 */
export class IniFile extends LineFile {
  /** @param {string} text  the file's text (a BOM and Windows line ends are dropped) */
  constructor(text) {
    super(text.replace(/^\uFEFF/, ''));
  }
  /**
   * Where section sec is: [its header line, the line after its last], or null.
   * @param {string} sec
   * @returns {[number, number] | null}
   */
  range(sec) {
    let a = -1;
    const s = sec.toLowerCase();
    for (let i = 0; i < this.lines.length; i++) {
      const t = this.lines[i].trim();
      if (t.startsWith('[') && t.endsWith(']')) {
        if (a >= 0) return [a, i];
        if (t.slice(1, -1).toLowerCase() === s) a = i;
      }
    }
    return a >= 0 ? [a, this.lines.length] : null;
  }
  /**
   * A line's [key, value], or null for a blank, comment or section line.
   * @param {string} line
   * @returns {[string, string] | null}
   */
  static kv(line) {
    const t = line.trim();
    if (!t || t[0] === ';' || t[0] === '#' || t[0] === '[') return null;
    const i = t.indexOf('=');
    if (i < 0) return null;
    return [t.slice(0, i).trim(), t.slice(i + 1).trim()];
  }
  /**
   * The line numbers of key in section sec.
   * @param {string} sec
   * @param {string} key
   * @returns {number[]}
   */
  idx(sec, key) {
    const r = this.range(sec);
    if (!r) return [];
    const k = key.toLowerCase(),
      out = [];
    for (let i = r[0] + 1; i < r[1]; i++) {
      const kv = IniFile.kv(this.lines[i]);
      if (kv && kv[0].toLowerCase() === k) out.push(i);
    }
    return out;
  }
  /**
   * The value of key in section sec (the first if it is listed more than once), or undefined.
   * @param {string} sec
   * @param {string} key
   * @returns {string | undefined}
   */
  get(sec, key) {
    const ix = this.idx(sec, key);
    return ix.length ? this.entry(ix[0])[1] : undefined;
  }
  /**
   * Every value of key in section sec, in file order.
   * @param {string} sec
   * @param {string} key
   * @returns {string[]}
   */
  getAll(sec, key) {
    return this.idx(sec, key).map((i) => this.entry(i)[1]);
  }
  /**
   * The [key, value] of line i, which idx() found, so it is a key line.
   * @param {number} i
   * @returns {[string, string]}
   */
  entry(i) {
    return /** @type {[string, string]} */ (IniFile.kv(this.lines[i]));
  }
  /** Add a blank line before a new section, unless the file is empty or already ends with one. */
  endWithBlankLine() {
    if (this.lines.length && this.lines[this.lines.length - 1].trim()) this.lines.push('');
  }
  /**
   * Where a new line goes in a section: after its last line that isn't blank.
   * @param {[number, number]} r  the section's range
   * @returns {number}
   */
  insertPoint(r) {
    let e = r[1];
    // Stryker disable next-line ConditionalExpression,EqualityOperator,ArithmeticOperator: the header line above stops it anyway
    while (e > r[0] + 1 && !this.lines[e - 1].trim()) e--;
    return e;
  }
  /**
   * Set key in section sec to val: changes the first line in place and drops repeats; adds the key
   * (and the section) when missing.
   * @param {string} sec
   * @param {string} key
   * @param {string | number | boolean} val
   */
  set(sec, key, val) {
    const ix = this.idx(sec, key);
    if (ix.length) {
      const name = this.entry(ix[0])[0];
      this.lines[ix[0]] = `${name}=${val}`;
      for (const i of ix.slice(1).reverse()) this.lines.splice(i, 1);
      return;
    }
    const r = this.range(sec);
    if (!r) {
      this.endWithBlankLine();
      this.lines.push(`[${sec}]`, `${key}=${val}`);
      return;
    }
    this.lines.splice(this.insertPoint(r), 0, `${key}=${val}`);
  }
  /**
   * Drop every line of key in section sec.
   * @param {string} sec
   * @param {string} key
   */
  remove(sec, key) {
    for (const i of this.idx(sec, key).reverse()) this.lines.splice(i, 1);
  }
  /**
   * Make key in section sec a list of values (one line each), changing lines in place when the count
   * is the same.
   * @param {string} sec
   * @param {string} key
   * @param {string[]} vals
   */
  setAll(sec, key, vals) {
    const ix = this.idx(sec, key);
    let at;
    if (ix.length && ix.length === vals.length) {
      ix.forEach((i, n) => {
        const [name, old] = this.entry(i);
        if (old !== vals[n]) this.lines[i] = `${name}=${vals[n]}`;
      });
      return;
    }
    if (ix.length) {
      at = ix[0];
      // Stryker disable next-line MethodExpression: ix is not used after this
      for (const i of ix.slice().reverse()) this.lines.splice(i, 1);
    } else {
      const r = this.range(sec);
      if (r) at = this.insertPoint(r);
      else {
        if (!vals.length) return;
        this.endWithBlankLine();
        this.lines.push(`[${sec}]`);
        at = this.lines.length; // right after the new section's header
      }
    }
    this.lines.splice(at, 0, ...vals.map((v) => `${key}=${v}`));
  }
  /**
   * Every [key, value] of section sec, in file order.
   * @param {string} sec
   * @returns {[string, string][]}
   */
  entries(sec) {
    const r = this.range(sec);
    if (!r) return [];
    const out = [];
    for (let i = r[0] + 1; i < r[1]; i++) {
      const kv = IniFile.kv(this.lines[i]);
      if (kv) out.push(kv);
    }
    return out;
  }
  /**
   * The names of the file's sections, in file order.
   * @returns {string[]}
   */
  sections() {
    return this.lines
      .map((l) => l.trim())
      .filter((t) => t.startsWith('[') && t.endsWith(']'))
      .map((t) => t.slice(1, -1));
  }
}
/** A server.env file (KEY=value lines, `export` allowed) as lines; edits change only their own line. */
export class EnvFile extends LineFile {
  /**
   * The line number of key k, or -1.
   * @param {string} k
   * @returns {number}
   */
  find(k) {
    // Stryker disable next-line Regex: without ^ only text before "export" would be left, which no key starts with
    return this.lines.findIndex((l) => l.replace(/^\s*export\s+/, '').startsWith(k + '='));
  }
  /**
   * The value of key k (as written, quotes kept), or undefined.
   * @param {string} k
   * @returns {string | undefined}
   */
  get(k) {
    const i = this.find(k);
    return i < 0 ? undefined : this.lines[i].slice(this.lines[i].indexOf('=') + 1);
  }
  /**
   * Set key k to v: changes its line, or adds one at the end.
   * @param {string} k
   * @param {string} v
   */
  set(k, v) {
    const i = this.find(k);
    if (i < 0) this.lines.push(`${k}=${v}`);
    else this.lines[i] = `${k}=${v}`;
  }
}
