// Both stage views use the same spelling and chord positions. Charts stay in their written key.
window.Confidence = (() => {
  const sharp = 'C C# D D# E F F# G G# A A# B'.split(' ');
  const flat = 'C Db D Eb E F Gb G Ab A Bb B'.split(' ');
  const roots = 'C C# Db D D# Eb E F F# Gb G G# Ab A A# Bb B'.split(' ');
  const pitch = note => {
    const [letter, accidental] = note;
    return sharp.indexOf(letter) + (accidental === '#' ? 1 : accidental === 'b' ? -1 : 0);
  };
  function transpose(chord, from, to) {
    if (!from || !to || from === to) return chord;
    const scale = /b|^F$|^[CDG]m$/.test(to) ? flat : sharp;
    const shift = pitch(to) - pitch(from);
    return chord.replace(/(^|\/)([A-G][#b]?)/g, (_, prefix, note) =>
      prefix + scale[(pitch(note) + shift + 24) % 12]);
  }
  function options(select, source, key) {
    const choices = source ? roots.map(n => source.endsWith('m') ? n + 'm' : n)
      : roots.concat(roots.map(n => n + 'm'));
    if (key && !choices.includes(key)) choices.push(key);
    select.replaceChildren(new Option(source ? 'Original · ' + source : 'Unset', ''),
      ...choices.map(n => new Option(n, n)));
    select.value = key || '';
  }
  const tag = /\[([A-G][#b]?(?:maj|min|dim|aug|sus|add|omit|no|alt|[mM0-9#b+°()/-])*(?:\/[A-G][#b]?)?)\]/g;
  function matches(chart, text) {
    return typeof chart === 'string' && chart.replace(tag, '') === text;
  }
  function render(box, slide) {
    box.textContent = slide?.text || '';
    if (!slide?.chart || !matches(slide.chart, slide.text)) return;
    box.replaceChildren();
    for (const line of slide.chart.split('\n')) {
      const row = document.createElement('div');
      const parts = line.split(tag);
      row.append(parts[0]);
      for (let i = 1; i < parts.length; i += 2) {
        const span = document.createElement('span');
        span.style.cssText = 'display:inline-block;vertical-align:baseline;white-space:pre';
        const chord = document.createElement('b');
        chord.style.cssText = 'display:block;font:700 .72em/1.1 system-ui;color:#73ead4;text-align:left;padding-right:.25em';
        chord.textContent = transpose(parts[i], slide.sourceKey, slide.key);
        const [, word, rest] = parts[i+1].match(/^(\S*)(.*)$/u);
        span.append(chord, word || '\u200b');
        row.append(span, rest);
      }
      box.append(row);
    }
  }
  return { render, options, matches };
})();
