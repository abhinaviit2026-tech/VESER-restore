// Send complete spoken clauses to Fish without changing the model's punctuation.
export class NaturalClauseChunker {
  constructor() { this.pending = ''; }

  push(delta) {
    this.pending += delta;
    const ready = [];
    let start = 0;
    for (const match of this.pending.matchAll(/[,;.!?\u0964\u0965]+["'\u201d\u2019)]*(?=\s|$)/gu)) {
      const end = match.index + match[0].length;
      const phrase = this.pending.slice(start, end).trim();
      if (!phrase) continue;
      const lastWord = phrase.match(/(?:^|\s)(\S+)\.$/)?.[1];
      if (lastWord && /^(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e)$/i.test(lastWord)) continue;
      // A short opening such as "Well," belongs with the following clause.
      if (/^[,;]/.test(match[0]) && phrase.split(/\s+/u).length < 4) continue;
      ready.push(phrase);
      start = end;
    }
    this.pending = this.pending.slice(start).trimStart();
    return ready;
  }

  finish() {
    const tail = this.pending.trim();
    this.pending = '';
    return tail ? [tail] : [];
  }
}
