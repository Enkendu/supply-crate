/* ---------- INI model: edits lines in place so comments, order and unknown keys survive ---------- */

export class IniFile {
  constructor(text) {
    this.lines = text
      .replace(/^\uFEFF/, '')
      .replace(/\r\n?/g, '\n')
      .split('\n');
    if (this.lines.at(-1) === '') this.lines.pop();
    this.orig = this.text();
  }
  text() {
    return this.lines.join('\n') + '\n';
  }
  dirty() {
    return this.text() !== this.orig;
  }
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
  static kv(line) {
    const t = line.trim();
    if (!t || t[0] === ';' || t[0] === '#' || t[0] === '[') return null;
    const i = t.indexOf('=');
    if (i < 0) return null;
    return [t.slice(0, i).trim(), t.slice(i + 1).trim()];
  }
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
  get(sec, key) {
    const ix = this.idx(sec, key);
    return ix.length ? IniFile.kv(this.lines[ix[0]])[1] : undefined;
  }
  getAll(sec, key) {
    return this.idx(sec, key).map((i) => IniFile.kv(this.lines[i])[1]);
  }
  insertPoint(r) {
    let e = r[1];
    while (e > r[0] + 1 && !this.lines[e - 1].trim()) e--;
    return e;
  }
  set(sec, key, val) {
    const ix = this.idx(sec, key);
    if (ix.length) {
      const name = IniFile.kv(this.lines[ix[0]])[0];
      this.lines[ix[0]] = `${name}=${val}`;
      for (const i of ix.slice(1).reverse()) this.lines.splice(i, 1);
      return;
    }
    let r = this.range(sec);
    if (!r) {
      if (this.lines.length && this.lines.at(-1).trim()) this.lines.push('');
      this.lines.push(`[${sec}]`, `${key}=${val}`);
      return;
    }
    this.lines.splice(this.insertPoint(r), 0, `${key}=${val}`);
  }
  remove(sec, key) {
    for (const i of this.idx(sec, key).reverse()) this.lines.splice(i, 1);
  }
  setAll(sec, key, vals) {
    const ix = this.idx(sec, key);
    let at;
    if (ix.length && ix.length === vals.length) {
      ix.forEach((i, n) => {
        const name = IniFile.kv(this.lines[i])[0];
        if (IniFile.kv(this.lines[i])[1] !== vals[n]) this.lines[i] = `${name}=${vals[n]}`;
      });
      return;
    }
    if (ix.length) {
      at = ix[0];
      for (const i of ix.slice().reverse()) this.lines.splice(i, 1);
    } else {
      let r = this.range(sec);
      if (!r) {
        if (!vals.length) return;
        if (this.lines.length && this.lines.at(-1).trim()) this.lines.push('');
        this.lines.push(`[${sec}]`);
        r = this.range(sec);
      }
      at = this.insertPoint(r);
    }
    this.lines.splice(at, 0, ...vals.map((v) => `${key}=${v}`));
  }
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
  sections() {
    return this.lines
      .map((l) => l.trim())
      .filter((t) => t.startsWith('[') && t.endsWith(']'))
      .map((t) => t.slice(1, -1));
  }
}
export class EnvFile {
  constructor(text) {
    this.lines = text.replace(/\r\n?/g, '\n').split('\n');
    if (this.lines.at(-1) === '') this.lines.pop();
    this.orig = this.text();
  }
  text() {
    return this.lines.join('\n') + '\n';
  }
  dirty() {
    return this.text() !== this.orig;
  }
  find(k) {
    return this.lines.findIndex((l) => l.replace(/^\s*export\s+/, '').startsWith(k + '='));
  }
  get(k) {
    const i = this.find(k);
    return i < 0 ? undefined : this.lines[i].slice(this.lines[i].indexOf('=') + 1);
  }
  set(k, v) {
    const i = this.find(k);
    if (i < 0) this.lines.push(`${k}=${v}`);
    else this.lines[i] = `${k}=${v}`;
  }
}
