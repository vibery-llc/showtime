// The presenter's operator page: the service on the left, the chosen item's slides in the middle,
// what is on screen and what is next on the right. A click on a slide puts it on screen. Keys:
// Space, Right, Down, Page Down next; Left, Up, Page Up previous; F1 (or .) clear all, F2 clear
// the slide, F3 clear the media. In a song, C, B, P, T, I, O, E, R jump to the next chorus,
// bridge, pre-chorus, tag, intro, outro, ending or refrain, and 1 to 9 to that verse.
(function () {
  'use strict';
  var token = location.hash.slice(1);
  try { if (token) localStorage.setItem('kit-remote:token', token); else token = localStorage.getItem('kit-remote:token') || ''; } catch (e) {}
  var $ = function (id) { return document.getElementById(id); };
  var state = null, chosen = null, since = 0, busy = false, editing = null, cueFor = null, backgroundsKnown = [];
  var serviceNow = null;   // the presenter item that is the service order's current item (topbar.js)

  function note(text) { $('status').textContent = text || ''; $('status').title = text || ''; }
  if (!token) note('This page is not paired. Open it from the address the spine prints, with presenter.html in place of stage.html.');

  function call(method, path, body, raw) {
    var headers = { 'X-Kit-Token': token, 'X-Kit-Source': 'page' };
    var options = { method: method, headers: headers, cache: 'no-store' };
    if (raw) { options.body = raw; headers['Content-Type'] = 'application/octet-stream'; }
    else if (body !== undefined) { options.body = JSON.stringify(body); headers['Content-Type'] = 'application/json'; }
    return fetch(path, options).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error(data.error || ('The spine answered ' + r.status + '.'));
        return data;
      });
    });
  }

  function act(asked) {
    return call('POST', '/api/presenter', asked).then(function (s) { note(''); show(s); return s; })
      .catch(function (e) { note(e.message); throw e; });
  }

  function media(name) { return '/api/presenter/media?name=' + encodeURIComponent(name) + '&key=' + encodeURIComponent(state ? state.outputKey : ''); }
  function item(id) { return state && state.service.items.filter(function (i) { return i.id === id; })[0]; }
  function isLive(itemId, slide) { var l = state.live; return l.showing && !l.black && l.itemId === itemId && l.slide === slide; }

  // The slide after what is live, across items, as the spine works it out.
  function upNext() {
    var items = state.service.items.filter(function (i) { return i.slides.length; });
    if (!items.length) return null;
    var l = state.live, at = -1;
    items.forEach(function (i, n) { if (i.id === l.itemId) at = n; });
    if (at >= 0 && l.slide === null && (items[at].deckVersion || items[at].type === 'text')) return { itemId: l.itemId, slide: 0 };
    if (at < 0 || l.slide === null) return { itemId: items[0].id, slide: 0 };
    if (l.slide + 1 < items[at].slides.length) return { itemId: l.itemId, slide: l.slide + 1 };
    return at + 1 < items.length ? { itemId: items[at + 1].id, slide: 0 } : null;
  }

  // the theme with a song's look laid over it, as the audience screen draws it
  function themeFor(lookName, looks) {
    var theme = state.settings.theme, look = (looks || state.settings.looks || []).filter(function (l) { return l.name === lookName; })[0];
    return look ? Object.assign({}, theme, look) : theme;
  }

  function cueText(cue) { return cue ? '♪ ' + cue.channel + ':' + cue.note : ''; }

  // ---- drawing ----
  var browsing = false;
  function show(s) {
    var first = !state;
    if (first) $('songLibrary').open = !s.service.items.length;
    state = s;
    $('mediaWarning').hidden = !(s.live.media || s.settings.theme.backgroundMedia);
    if (chosen && !item(chosen)) { chosen = null; browsing = false; }
    if (s.live.itemId === chosen) browsing = false;
    if (!browsing && s.live.tracks && s.live.showing && item(s.live.itemId) &&
        !document.querySelector('dialog[open]') && !$('itemhead').contains(document.activeElement)) {
      chosen = s.live.itemId;
    }
    // On first load the service order wins over whatever is still on screen from before.
    if (first && !s.live.tracks && serviceNow && item(serviceNow)) chosen = serviceNow;
    if (!chosen && s.live.itemId) chosen = s.live.itemId;
    if (!chosen && serviceNow && item(serviceNow)) chosen = serviceNow;   // the item the service order is on
    if (!chosen && s.service.items.length) chosen = s.service.items[0].id;
    drawService(); drawLibrary(); drawItem(); drawRight(); drawHeard();
  }

  // Setup actions stay separate from browsing and taking slides.
  var editService = $('editService'), addItems = $('addItems');
  function editOrder(editingOrder) {
    $('serviceTools').open = false;
    $('serviceTools').hidden = !editingOrder;
    editService.setAttribute('aria-pressed', String(editingOrder));
    editService.textContent = editingOrder ? 'Done' : 'Edit';
  }
  editService.onclick = function () {
    editOrder($('serviceTools').hidden);
    drawService();
  };
  $('chooseSong').onclick = function () {
    $('songLibrary').open = true;
    $('search').focus();
  };
  document.addEventListener('click', function (e) {
    if (!addItems.contains(e.target) || e.target.closest('#addChoices button')) addItems.open = false;
  });
  addItems.addEventListener('focusout', function (e) {
    if (e.relatedTarget && !addItems.contains(e.relatedTarget)) addItems.open = false;
  });

  var symbols = {
    song: 'M6 12V4l8-2v9M6 6l8-2M6 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M14 11a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    text: 'M2 4h12M2 8h12M2 12h8',
    pictures: 'M2 3h12v10H2zM2 11l4-4 3 3 2-2 3 3M11 5.5h.1',
    video: 'M2 4h8v8H2zM10 7l4-2v6l-4-2',
    countdown: 'M8 2a6 6 0 1 1 0 12 6 6 0 1 1 0-12M8 5v3l2 1',
    rename: 'M3 10L11 2l3 3-8 8-4 1zM9 4l3 3',
    bible: 'M3 2.5h8a2 2 0 0 1 2 2v9H5a2 2 0 0 1-2-2zM3 11.5a2 2 0 0 1 2-2h8M8 4.5v4M6.5 6h3'
  };
  function serviceIcon(type) {
    var ns = 'http://www.w3.org/2000/svg', icon = document.createElementNS(ns, 'svg');
    icon.setAttribute('width', '16'); icon.setAttribute('height', '16');
    icon.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', symbols[type] || symbols.text);
    path.setAttribute('fill', 'none'); path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '1.4'); path.setAttribute('stroke-linejoin', 'round');
    icon.appendChild(path);
    return icon;
  }

  function itemActions(it, n) {
    var tools = document.createElement('div');
    tools.className = 'itemActions';
    function action(label, title, disabled, run) {
      var control = button(label, '', run);
      control.setAttribute('aria-label', title + ': ' + it.title);
      control.disabled = disabled;
      tools.appendChild(control);
    }
    function move(to) {
      act({ command: 'service.move', id: it.id, to: to }).catch(function () {});
    }
    action('↑ Up', 'Move up', n === 0, function () { move(n - 1); });
    action('↓ Down', 'Move down', n === state.service.items.length - 1, function () { move(n + 1); });
    action('Remove', 'Remove from the service', state.live.showing && state.live.itemId === it.id, function () {
      ask('Remove “' + it.title + '” from this service?', 'Remove', function () {
        // The row that opened the dialog is about to disappear.
        editService.focus();
        act({command:'service.remove', id:it.id, textVersion:it.textVersion, deckVersion:it.deckVersion}).catch(function () {});
      });
    });
    return tools;
  }

  function drawService() {
    var list = $('service'), items = state.service.items;
    var active = document.activeElement;
    var playing = !!(state.live.showing || state.live.media);
    $('planbutton').disabled = $('newservice').disabled = playing;
    $('replaceHint').textContent = playing ? 'Clear slides and media before replacing this service.' :
      'Both options replace the running order. Songs stay in your library.';
    var focused = list.contains(active) && active.closest('li');
    var control = focused && Array.from(focused.querySelectorAll('button')).indexOf(active);
    var reveal = list.dataset.chosen !== chosen;
    list.dataset.chosen = chosen || '';
    $('serviceCount').textContent = items.length + (items.length === 1 ? ' item' : ' items');
    list.replaceChildren();
    if (!items.length) {
      var empty = document.createElement('li');
      empty.className = 'empty'; empty.textContent = 'Use Add to start the service or Edit to load a plan.';
      list.appendChild(empty);
    }
    items.forEach(function (it, n) {
      var selected = it.id === chosen, live = isLive(it.id, state.live.slide);
      var li = document.createElement('li');
      li.className = (selected ? 'chosen ' : '') + (live ? 'onair ' : '') + (it.missing ? 'missing' : '');
      li.dataset.id = it.id;
      var kind = it.type === 'pictures' ? 'slides' : it.type;
      var browse = button('', it.title + ' · ' + kind, function () {
        browsing = it.id !== state.live.itemId;
        chosen = it.id;
        drawService(); drawItem();
      });
      browse.className = 'browse';
      browse.setAttribute('aria-current', String(selected));
      function part(cls, text) {
        var span = document.createElement('span');
        span.className = cls; span.textContent = text;
        browse.appendChild(span);
      }
      part('position', String(n + 1).padStart(2, '0'));
      browse.appendChild(serviceIcon(it.type));
      part('name', it.title);
      var key = it.key || (it.song && it.song.key);
      if (key) part('songKey', key);
      if (live) part('liveLabel', 'On screen');
      else if (it.id === serviceNow) part('serviceNow', 'Now in the service');
      browse.setAttribute('aria-label', (n + 1) + '. ' + it.title + ', ' + kind +
        (key ? ', key ' + key : '') + (live ? ', on screen' : it.id === serviceNow ? ', now in the service' : ''));
      li.appendChild(browse);
      if (selected && !$('serviceTools').hidden) li.appendChild(itemActions(it, n));
      list.appendChild(li);
      if (focused && focused.dataset.id === it.id) {
        var target = li.querySelectorAll('button')[control];
        (target && !target.disabled ? target : browse).focus({preventScroll:true});
      }
    });
    if (reveal || !$('serviceTools').hidden) revealSelection();
  }

  // Keep the selected row above the library and service controls as they expand.
  new ResizeObserver(revealSelection).observe($('service'));
  function revealSelection() {
    var list = $('service'), current = list.querySelector('.chosen');
    if (current) {
      var bounds = list.getBoundingClientRect(), row = current.getBoundingClientRect();
      if (row.top < bounds.top) list.scrollTop += row.top - bounds.top;
      else if (row.bottom > bounds.bottom) list.scrollTop += row.bottom - bounds.bottom;
    }
  }

  function drawLibrary() {
    $('songCount').textContent = '(' + state.library.length + ')';
    var list = $('library'), find = $('search').value.trim().toLowerCase();
    list.replaceChildren();
    var songs = state.library.filter(function (s) {
      return !find || (s.title + ' ' + s.author + ' ' + s.ccli).toLowerCase().indexOf(find) >= 0;
    });
    if (!state.library.length) {
      var li = document.createElement('li'); li.className = 'hint'; li.textContent = 'No songs yet. Import OpenLyrics, SongPro, SongSelect or ChordPro files, or make a new song.';
      list.appendChild(li);
    }
    songs.slice(0, 300).forEach(function (s) {
      var li = document.createElement('li');
      var name = document.createElement('span'); name.className = 'name'; name.textContent = s.title;
      if (s.author) { var by = document.createElement('small'); by.textContent = s.author; name.appendChild(document.createElement('br')); name.appendChild(by); }
      var add = document.createElement('button'); add.type = 'button'; add.textContent = 'Add'; add.title = 'Add to the service'; add.setAttribute('aria-label', 'Add ' + s.title + ' to the service');
      add.addEventListener('click', function () { act({ command: 'service.add', type: 'song', songId: s.id }).then(function (r) { chosen = r.made; drawService(); drawItem(); }); });
      var edit = document.createElement('button'); edit.type = 'button'; edit.textContent = 'Edit'; edit.setAttribute('aria-label', 'Edit ' + s.title);
      edit.addEventListener('click', function () { openSong(s.id); });
      li.append(name, add, edit);
      list.appendChild(li);
    });
  }

  function drawItem() {
    var it = chosen && item(chosen), head = $('itemhead'), grid = $('grid');
    // A redraw comes with every change, MIDI included; keep an order the operator is still typing.
    var focus = document.activeElement;
    var typing = focus && (focus.id === 'orderinput' || focus.id === 'advanceinput') && head.dataset.item === chosen
      ? { id: focus.id, value: focus.value, start: focus.selectionStart, end: focus.selectionEnd } : null;
    // A background refresh must not turn Space on an editor control into Next.
    var restore = focus && head.contains(focus) && head.dataset.item === chosen;
    var expanded = head.dataset.item === chosen && head.querySelector('details[open]');
    head.dataset.item = chosen || '';
    head.replaceChildren();
    var h = document.createElement('h2'); h.id = 'itemtitle';
    if (it && state.live.showing && !state.live.black && it.id !== state.live.itemId) h.className = 'browsing';
    h.textContent = it ? it.title : 'Choose an item in the service';
    $('takeHint').hidden = !it || !it.slides.length;
    if (it) {
      var context = document.createElement('div'); context.className = 'context';
      context.textContent = (it.deckVersion ? 'PowerPoint' : it.type) + ' · ' + it.slides.length +
        (it.slides.length === 1 ? ' slide' : ' slides') + (it.look ? ' / ' + it.look : '');
      head.appendChild(context);
    }
    head.appendChild(h);
    function options(label) {
      var details = document.createElement('details'), summary = document.createElement('summary');
      summary.textContent = label;
      var fields = document.createElement('div'); fields.className = 'optionFields';
      details.open = !!expanded;
      details.append(summary, fields);
      head.appendChild(details);
      return fields;
    }
    grid.replaceChildren();
    drawSections(it);
    if (!it) return;
    if (it.type === 'song') {
      var fields = options('Edit section order & settings');
      drawSongHead(it, fields, typing);
      head.insertBefore(fields.querySelector('.editSong'), fields.parentElement);
    } else if (it.type === 'text' || it.type === 'pictures') {
      if (it.type === 'text') {
        var change = document.createElement('button'); change.type = 'button'; change.textContent = 'Edit text';
        change.id = 'editText';
        change.disabled = state.live.showing && state.live.itemId === it.id;
        if (change.disabled) change.title = 'Clear this slide or show another item to edit the text.';
        change.addEventListener('click', function () { openText(it); });
        head.appendChild(change);
      }
      if (it.deckVersion) drawDeckUpdate(it, head);
      var every = document.createElement('label'); every.className = 'row';
      var secs = document.createElement('input'); secs.type = 'number'; secs.min = 0; secs.max = 3600; secs.style.width = '5em'; secs.value = it.advance || 0;
      secs.id = 'advanceinput'; secs.setAttribute('aria-label', 'Seconds before the next slide');
      secs.addEventListener('change', function () { act({ command: 'service.update', id: it.id, advance: Math.max(0, Math.min(3600, parseInt(secs.value, 10) || 0)) }); });
      every.append(document.createTextNode('Next slide every '), secs, document.createTextNode(' s'));
      var round = document.createElement('label'); round.className = 'row';
      var again = document.createElement('input'); again.type = 'checkbox'; again.checked = !!it.loop; again.id = 'loopinput';
      again.addEventListener('change', function () { act({ command: 'service.update', id: it.id, loop: again.checked }); });
      round.append(again, document.createTextNode(' Loop'));
      options(it.advance ? 'Slide options · ' + it.advance + 's' : 'Slide options').append(every, round);
      if (typing && typing.id === 'advanceinput') { secs.value = typing.value; secs.focus(); }
    } else if (it.type === 'countdown') {
      var set = document.createElement('button'); set.type = 'button'; set.textContent = 'Edit countdown';
      set.addEventListener('click', function () { openCountdown(it); });
      head.appendChild(set);
    } else if (it.type === 'video') {
      var loop = document.createElement('label'); loop.className = 'row';
      var box = document.createElement('input'); box.type = 'checkbox'; box.checked = !!it.loop;
      box.addEventListener('change', function () { act({ command: 'service.update', id: it.id, loop: box.checked }); });
      loop.append(box, document.createTextNode(' Loop'));
      head.appendChild(loop);
    }
    if (restore && !typing) {
      var target = focus.id && $(focus.id);
      if (!target || target.disabled) target = head.querySelector('summary');
      if (target) target.focus({preventScroll:true});
    }
    var next = upNext();
    if (!it.slides.length) {
      var empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = it.missing ? 'This song is no longer in the library.' : 'This item has no slides.';
      grid.appendChild(empty);
    }
    var theme = it.type === 'text' ? themeFor(it.look, state.textLooks) : themeFor(it.song && it.song.look);
    it.slides.forEach(function (slide, n) {
      var tile = document.createElement('button');
      tile.type = 'button';
      tile.className = 'tile' + (isLive(it.id, n) ? ' onair' : next && next.itemId === it.id && next.slide === n ? ' upnext' : '');
      tile.setAttribute('aria-label', 'Slide ' + (n + 1) + ', ' + slide.label + (slide.text ? ', ' + slide.text : '') + (isLive(it.id, n) ? ', on screen' : ''));
      var pic = document.createElement('div'); pic.className = 'pic';
      pic.style.background = theme.background; pic.style.color = theme.color; if (theme.font) pic.style.fontFamily = theme.font;
      if (slide.image) { var img = document.createElement('img'); img.src = media(slide.image); img.alt = ''; img.loading = 'lazy'; pic.appendChild(img); }
      else if (slide.video) { pic.textContent = '▶ ' + slide.label + (slide.loop ? ' (loops)' : ''); }
      else if (slide.countdown) { pic.textContent = '⏱ to ' + slide.countdown + (slide.text ? '\n' + slide.text : '') + (slide.then === 'next' ? '\nthen next' : ''); }
      else if (slide.lower) { pic.classList.add('lowertile'); pic.textContent = slide.text; }
      else if (slide.parallel) {
        pic.classList.add('parallel');
        slide.parallel.forEach(function (p) { var col = document.createElement('div'); var b = document.createElement('b'); b.textContent = p.name; col.append(b, document.createTextNode(p.text)); pic.appendChild(col); });
      }
      else { pic.textContent = theme.uppercase ? slide.text.toUpperCase() : slide.text; }
      var bar = document.createElement('div'); bar.className = 'bar'; bar.style.borderColor = slide.color;
      var label = document.createElement('span'); label.textContent = slide.label + ' '; var num = document.createElement('span'); num.className = 'n'; num.textContent = n + 1; label.appendChild(num);
      var cue = document.createElement('span'); cue.className = 'cue'; cue.textContent = cueText(slide.cue) || '♪+'; cue.title = 'Set the lighting cue';
      cue.addEventListener('click', function (e) { e.stopPropagation(); openCue(it, n, slide); });
      var indicator = document.createElement('span'); indicator.className = 'indicator';
      indicator.textContent = tile.classList.contains('onair') ? 'On screen' : tile.classList.contains('upnext') ? 'Up next' : '';
      bar.append(label, indicator, cue);
      if (it.type === 'song' && !it.missing) {
        var pen = document.createElement('span'); pen.className = 'pen'; pen.textContent = '✎'; pen.title = 'Edit this slide\'s words';
        pen.addEventListener('click', function (e) { e.stopPropagation(); openSlide(it, slide); });
        bar.appendChild(pen);
      }
      tile.append(pic, bar);
      tile.addEventListener('click', function () { act({ command: 'take', itemId: it.id, slide: n, deckVersion: it.deckVersion, textVersion: it.textVersion }).catch(function () {}); });
      tile.addEventListener('contextmenu', function (e) { e.preventDefault(); openCue(it, n, slide); });
      grid.appendChild(tile);
    });
    var live = grid.querySelector('.onair');
    if (live && live.scrollIntoViewIfNeeded) live.scrollIntoViewIfNeeded(false);
    fitText(grid);
  }

  // A slide with many lines is drawn smaller in its tile, so every line shows, as it does on screen.
  function fitText(box) {
    requestAnimationFrame(function () {
      box.querySelectorAll('.pic').forEach(function (pic) {
        if (pic.querySelector('img')) return;
        pic.style.fontSize = '';
        var size = parseFloat(getComputedStyle(pic).fontSize) || 12;
        while ((pic.scrollHeight > pic.clientHeight + 1 || pic.scrollWidth > pic.clientWidth + 1) && size > 5) {
          size -= 0.5; pic.style.fontSize = size + 'px';
        }
      });
    });
  }
  var fitTimer;
  window.addEventListener('resize', function () {
    clearTimeout(fitTimer);
    fitTimer = setTimeout(function () { ['grid', 'songpreview'].forEach(function (id) { if ($(id)) fitText($(id)); }); }, 150);
  });

  function drawSections(it) {
    var box = $('songSections'), previous = box.dataset.item === chosen;
    var focus = box.contains(document.activeElement) && previous ? document.activeElement.id : '';
    var scroll = previous ? box.scrollTop : 0;
    box.replaceChildren();
    box.dataset.item = chosen || '';
    box.hidden = !it || !it.song || !it.slides.length;
    if (box.hidden) return;
    var active = state.live.itemId === it.id && state.live.showing && !state.live.black && it.slides[state.live.slide];
    var order = sungOrder(it), locked = state.live.showing && item(state.live.itemId)?.songId === it.songId;
    it.slides.forEach(function (slide, n) {
      if (slide.piece !== 0) return;
      var number = slide.part + 1, label = number + ' · ' + slide.label;
      var row = document.createElement('div');
      row.className = 'part';
      row.style.setProperty('--part', slide.color);
      var take = button('', 'Show section ' + label, function (event) {
        if (event.detail) take.blur();
        act({ command: 'take', itemId: it.id, slide: n }).catch(function () {});
      });
      take.className = 'partTake'; take.id = 'partTake' + number;
      var index = document.createElement('b'); index.textContent = number;
      take.append(index, document.createTextNode(slide.label));
      take.setAttribute('aria-label', 'Show section ' + label);
      if (active && active.part === slide.part) take.setAttribute('aria-current', 'true');
      var rename = button('', locked ? 'Clear the song before renaming' : 'Rename this section wherever it appears',
        function () { renameSection(it, slide, order); });
      rename.className = 'partRename'; rename.id = 'partRename' + number;
      rename.setAttribute('aria-label', 'Rename section ' + label);
      rename.appendChild(serviceIcon('rename'));
      rename.disabled = !!locked;
      row.append(take, rename);
      box.appendChild(row);
    });
    box.scrollTop = scroll;
    if (focus && $(focus)) $(focus).focus({preventScroll:true});
    var current = box.querySelector('[aria-current]');
    if (current && !focus) {
      var bounds = box.getBoundingClientRect(), rect = current.getBoundingClientRect();
      if (rect.top < bounds.top) box.scrollTop += rect.top - bounds.top;
      else if (rect.bottom > bounds.bottom) box.scrollTop += rect.bottom - bounds.bottom;
    }
  }

  function renameSection(it, slide, order) {
    var box = $('renameSection'), field = $('newSectionLabel'), form = $('renameForm');
    var count = order.filter(function (section) { return section === slide.section; }).length;
    $('renameHint').textContent = 'Changes the library song “' + it.title + '” and all its arrangements. ' +
      (count === 1 ? 'This section appears once here.' : 'All ' + count + ' repeats here share the new name.');
    field.value = slide.label;
    $('renameError').textContent = '';
    var submit = form.querySelector('.primary'), cancel = form.querySelector('[value=cancel]');
    box.oncancel = function (e) { if (submit.disabled) e.preventDefault(); };
    form.onsubmit = function (e) {
      e.preventDefault();
      if (submit.disabled) return;
      submit.disabled = cancel.disabled = field.disabled = true;
      act({ command: 'section.rename', itemId: it.id, songId: it.songId, section: slide.section,
        was: slide.label, label: field.value.trim(), order: order })
        .then(function () { box.close(); })
        .catch(function (err) { $('renameError').textContent = err.message; })
        .finally(function () { submit.disabled = cancel.disabled = field.disabled = false; });
    };
    box.showModal();
    field.select();
  }

  // A song's head: which arrangement this service sings, its sections as chips to drag into a new
  // order, and the song's own lines per slide and look. Arrangements and the song's own order are
  // kept with the song, so every later service can choose them.
  function sungOrder(it) {
    var order = [];
    it.slides.forEach(function (sl) { if (order.length === sl.part) order.push(sl.section); });
    return order;
  }
  function orderText(song, indexes) { return indexes.map(function (i) { return song.sections[i].label; }).join(', '); }
  function button(text, title, then) {
    var b = document.createElement('button'); b.type = 'button'; b.textContent = text; if (title) b.title = title;
    b.addEventListener('click', then); return b;
  }

  function drawSongHead(it, head, typing) {
    var edit = button('Edit song', 'All the words, in the song editor', function () { openSong(it.songId); });
    edit.className = 'editSong';
    if (it.missing || !it.song) { head.appendChild(edit); return; }
    var song = it.song, names = Object.keys(song.arrangements);
    var pickBox = document.createElement('label'); pickBox.className = 'row';
    var pickList = document.createElement('select'); pickList.id = 'arrangementpick'; pickList.setAttribute('aria-label', 'Arrangement for this service');
    pickList.appendChild(new Option('The song\'s own order', ''));
    names.forEach(function (n) { pickList.appendChild(new Option(n, n)); });
    if (it.order && !it.arrangement) pickList.appendChild(new Option('Changed for this service', '*'));
    pickList.value = it.arrangement || (it.order ? '*' : '');
    pickList.addEventListener('change', function () {
      if (pickList.value !== '*') act({ command: 'service.update', id: it.id, arrangement: pickList.value }).catch(function () {});
    });
    pickBox.append(document.createTextNode('Arrangement '), pickList);
    var keep = button('Save as…', 'Keep this order under a name, to choose in later services', function () { openArrangement(it); });
    var key = document.createElement('select');
    key.setAttribute('aria-label', 'Key for this service');
    Confidence.options(key, song.key, it.key);
    key.addEventListener('change', function () {
      act({ command: 'service.update', id: it.id, key: key.value });
    });
    var keyBox = document.createElement('label');
    keyBox.className = 'row';
    keyBox.append('Stage key ', key);
    head.append(pickBox, keep, keyBox);
    if (it.arrangement) {
      head.appendChild(button('Delete', 'Delete the arrangement "' + it.arrangement + '" from the song', function () {
        ask('Delete the arrangement "' + it.arrangement + '" from this song? This service keeps singing the same order.', 'Delete', function () {
          act({ command: 'arrangement.delete', songId: it.songId, name: it.arrangement }).catch(function () {});
        });
      }));
    }
    if (it.order) {
      head.appendChild(button('Make it the song\'s order', 'Every service that has not chosen an arrangement sings this order', function () {
        act({ command: 'song.set', songId: it.songId, order: it.order }).then(function () {
          return act({ command: 'service.update', id: it.id, arrangement: '' });
        }).catch(function () {});
      }));
    }
    var lines = document.createElement('select'); lines.id = 'songlines'; lines.setAttribute('aria-label', 'Lines per slide for this song');
    [['0', 'Lines: the service\'s setting'], ['-1', 'Lines: as written']].concat([1, 2, 3, 4, 5, 6, 8].map(function (n) { return [String(n), 'Lines: ' + n]; }))
      .forEach(function (o) { lines.appendChild(new Option(o[1], o[0])); });
    lines.value = String(song.lines || 0);
    lines.addEventListener('change', function () { act({ command: 'song.set', songId: it.songId, lines: +lines.value }).catch(function () { lines.value = String(song.lines || 0); }); });
    var look = document.createElement('select'); look.id = 'songlook'; look.setAttribute('aria-label', 'Look for this song');
    look.appendChild(new Option('Look: the theme', ''));
    (state.settings.looks || []).forEach(function (l) { look.appendChild(new Option('Look: ' + l.name, l.name)); });
    look.value = song.look || '';
    look.addEventListener('change', function () { act({ command: 'song.set', songId: it.songId, look: look.value }).catch(function () {}); });
    head.append(lines, look, edit);

    // the order as chips: drag one to move it, × takes it out, a section below adds it at the end
    var current = sungOrder(it);
    var chips = document.createElement('div'); chips.id = 'chips'; chips.className = 'chips';
    var dragged = null;
    function send(indexes, places) {
      if (!indexes.length) { note('A song needs at least one section in its order.'); return; }
      act({ command: 'tracks.order', itemId: it.id, songId: it.songId, order: current,
        was: current.map(function (i) { return song.sections[i].label; }),
        next: indexes, places: places, recordingRepeats: it.recordingRepeats || [] }).catch(function () {});
    }
    var positions = current.map(function (_, i) { return i; });
    current.forEach(function (index, place) {
      var section = song.sections[index];
      var chip = document.createElement('span'); chip.className = 'chip'; chip.draggable = true; chip.style.background = section.color;
      chip.dataset.place = place; chip.title = section.label + ': drag to move it';
      chip.textContent = section.label;
      var out = document.createElement('button'); out.type = 'button'; out.textContent = '×'; out.setAttribute('aria-label', 'Take ' + section.label + ' out of the order at place ' + (place + 1));
      out.addEventListener('click', function () { var next = current.slice(); next.splice(place, 1); send(next, positions.filter(function (i) { return i !== place; })); });
      chip.appendChild(out);
      chip.addEventListener('dragstart', function (e) { dragged = place; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(place)); });
      chip.addEventListener('dragover', function (e) { e.preventDefault(); chip.classList.add('over'); });
      chip.addEventListener('dragleave', function () { chip.classList.remove('over'); });
      chip.addEventListener('drop', function (e) {
        e.preventDefault(); chip.classList.remove('over');
        var from = dragged !== null ? dragged : +e.dataTransfer.getData('text/plain');
        if (from === place || isNaN(from)) return;
        var next = current.slice(), moved = next.splice(from, 1)[0];
        next.splice(place, 0, moved);
        var places = positions.slice();
        places.splice(place, 0, places.splice(from, 1)[0]);
        send(next, places);
      });
      chips.appendChild(chip);
    });
    var adds = document.createElement('span'); adds.className = 'adds';
    song.sections.forEach(function (section, index) {
      var add = button('+ ' + section.label, 'Add ' + section.label + ' at the end', function () { send(current.concat([index]), positions.concat([null])); });
      add.className = 'add';
      adds.appendChild(add);
    });
    var orderBox = document.createElement('input'); orderBox.id = 'orderinput'; orderBox.value = it.order || ''; orderBox.size = 24; orderBox.className = 'orderbox';
    orderBox.placeholder = 'or type an order: V1 C V2 C'; orderBox.setAttribute('aria-label', 'Order for this service');
    orderBox.addEventListener('change', function () { act({ command: 'service.update', id: it.id, order: orderBox.value }).catch(function () {}); });
    var row = document.createElement('div'); row.className = 'chiprow';
    var guide = document.createElement('div'); guide.className = 'hint';
    guide.textContent = 'Drag to reorder for this service. × removes one occurrence. + adds a section at the end.';
    row.append(guide, chips, adds, orderBox);
    head.appendChild(row);
    if (typing && typing.id === 'orderinput') { orderBox.value = typing.value; orderBox.focus(); orderBox.setSelectionRange(typing.start, typing.end); }
  }

  // Navigation only. Never take a slide or fire its cues.
  $('locate').addEventListener('click', function () {
    if (main.classList.contains('enlarged')) enlarge(false);
    browsing = false;
    chosen = state.live.itemId;
    drawService(); drawItem();
    var tile = $('grid').querySelector('.onair');
    if (tile) tile.scrollIntoView({ block: 'nearest' });
    $('locate').blur();
  });

  function cueLabel(it, slide, index) {
    return (index + 1) + ' of ' + it.slides.length + (slide.label ? ' · ' + slide.label : '');
  }

  function drawRight() {
    var l = state.live, liveItem = l.itemId && item(l.itemId);
    var key = encodeURIComponent(state.outputKey);
    function monitor(frame, screen) {
      var src = '/obs/pages/presenter-output.html?screen=' + screen + '&muted=1#' + key;
      if (frame.getAttribute('src') !== src) frame.setAttribute('src', src);
    }
    monitor($('liveframe'), 'audience');
    monitor($('stageframe'), 'stage');
    var slide = liveItem && l.slide !== null ? liveItem.slides[l.slide] : null;
    $('livebox').classList.toggle('active', !!slide && l.showing && !l.black);
    $('locate').hidden = !slide || !l.showing || l.black;
    $('livelabel').textContent = l.black ? 'Cleared' : slide && l.showing ?
      liveItem.title + ' · ' + cueLabel(liveItem, slide, l.slide) : slide ? 'Slide cleared' : '';
    var n = upNext(), nextItem = n && item(n.itemId), nextSlide = nextItem && nextItem.slides[n.slide];
    $('nextlabel').textContent = nextSlide ? '· ' + (nextItem.id !== l.itemId ? nextItem.title + ' · ' : '') + cueLabel(nextItem, nextSlide, n.slide) : '';
    $('nexttext').textContent = nextSlide ? (nextSlide.text || (nextSlide.image ? '(picture)' : nextSlide.video ? '(video)' : '')) : 'End of the service';
    if (document.activeElement !== $('message')) $('message').value = l.message || '';
    // backgrounds: what the service uses, plus anything added this session
    var choices = backgroundsKnown.slice();
    var current = l.media ? l.media.file : '';
    if (current && choices.indexOf(current) < 0) choices.push(current);
    var select = $('backgrounds');
    select.replaceChildren(new Option('None', ''));
    choices.forEach(function (f, i) { select.appendChild(new Option('Background ' + (i + 1) + (/\.(mp4|m4v|mov|webm)$/.test(f) ? ' (video)' : ''), f)); });
    select.value = current;
    drawMidi();
    var base = location.origin + '/obs/pages/presenter-output.html?screen=';
    var links = $('outputlinks'); links.replaceChildren();
    [['audience', 'Audience screen (ATEM input 17, the LED wall)'], ['stage', 'Stage display (ATEM input 20, or an iPad on stage)'], ['lyrics', 'Lyrics over a clear background (an OBS Browser Source)'], ['fill', 'Lyrics and lower thirds on black, the key fill (ATEM input 18)'], ['key', 'The key matte for them (ATEM input 19)']].forEach(function (o) {
      var p = document.createElement('p'); var a = document.createElement('a'); a.href = base + o[0] + '#' + key; a.target = '_blank'; a.textContent = a.href;
      p.append(document.createTextNode(o[1] + ': '), document.createElement('br'), a);
      links.appendChild(p);
    });
  }

  function drawMidi() {
    var m = state.midi, s = state.settings.midi, box = $('midistate');
    box.replaceChildren();
    function line(text, cls) { var p = document.createElement('small'); p.textContent = text; if (cls) p.className = cls; box.appendChild(p); return p; }
    if (!m.available) { line(m.why || 'MIDI is not available on this computer.', 'err'); return; }
    line('Out: ' + (s.output || 'none chosen') + (s.output && m.outputs.filter(function (o) { return o.toLowerCase().indexOf(s.output.toLowerCase()) >= 0; }).length === 0 ? ' (not found)' : ''));
    line('In: ' + (s.input || 'none chosen') + (s.inputMode === 'index' ? ', picks slides' : ''));
    if (m.why) line(m.why, 'err');
    var last = m.sent[m.sent.length - 1];
    if (last) line('Last cue ' + last.at + ': ' + last.channel + ':' + last.note + (last.error ? ' failed: ' + last.error : ' sent'), last.error ? 'err' : 'sent');
    if (m.heard) {
      var h = m.heard;
      var p = line('Heard ' + h.at + ': ' + h.type + ' ' + h.number + ' on channel ' + h.channel + (h.value !== undefined ? ', value ' + h.value : '') + (h.did ? ' → ' + h.did : '') + (h.error ? ' (' + h.error + ')' : ''));
      if (h.type === 'note') {
        var row = document.createElement('span'); row.className = 'row';
        ['next', 'back', 'clear'].forEach(function (command) {
          var b = document.createElement('button'); b.type = 'button'; b.textContent = 'Map to ' + command;
          b.addEventListener('click', function () {
            var map = (s.map || []).filter(function (e) { return !(e.channel === h.channel && e.note === h.number); });
            map.push({ channel: h.channel, note: h.number, command: command });
            act({ command: 'settings.save', settings: { midi: { map: map } } });
          });
          row.appendChild(b);
        });
        box.appendChild(row);
      }
    }
  }

  // ---- changing ----
  // Presses that come while one is on its way are kept and sent after it, each from where the
  // last one left the screens, so a fast clicker moves as many slides as it was pressed.
  var queued = 0;
  function step(by) {
    if (!state) return;
    if (busy) { queued += by; return; }
    busy = true;
    act({ command: by > 0 ? 'next' : 'back', from: { itemId: state.live.itemId, slide: state.live.slide } })
      .then(function () { var l = state.live; if (l.itemId && l.itemId !== chosen) { chosen = l.itemId; drawService(); drawItem(); } })
      .catch(function () { queued = 0; })
      .then(function () {
        busy = false;
        if (queued) { var more = queued > 0 ? 1 : -1; queued -= more; step(more); }
      });
  }
  function clear(layer) { act({ command: 'clear', layer: layer }).catch(function () {}); }

  function jump(kind, number) {
    var it = state.live.itemId && item(state.live.itemId);
    if (!it || it.type !== 'song') it = chosen && item(chosen);
    if (!it || it.type !== 'song' || !it.slides.length) return;
    var start = it.id === state.live.itemId && state.live.slide !== null ? state.live.slide : -1;
    var want = function (s) {
      var label = s.label.toLowerCase().replace(/[\s-]+/g, '');
      if (number) return label === 'verse' + number || (number === 1 && label === 'verse');
      return label.indexOf(kind) === 0;
    };
    for (var k = 1; k <= it.slides.length; k++) {
      var n = (start + k) % it.slides.length, s = it.slides[n];
      var first = n === 0 || it.slides[n - 1].part !== s.part;
      if (first && want(s)) { act({ command: 'take', itemId: it.id, slide: n }).catch(function () {}); return; }
    }
    note('This song has no ' + (number ? 'verse ' + number : kind) + '.');
  }

  var main = document.querySelector('main');
  function enlarge(on) {
    main.classList.toggle('enlarged', on);
    $('zoomMonitors').setAttribute('aria-expanded', String(on));
    $('zoomMonitors').setAttribute('aria-label', on ? 'Restore monitors' : 'Enlarge monitors');
    $('zoomMonitors').textContent = on ? 'Restore ↙' : 'Enlarge ↗';
    main.scrollTop = $('right').scrollTop = 0;
    $('monitors').scrollIntoView({ block: 'nearest' });
  }
  $('zoomMonitors').addEventListener('click', function () { enlarge(!main.classList.contains('enlarged')); });

  document.addEventListener('keydown', function (e) {
    var t = e.target;
    if (e.key === 'Escape' && main.classList.contains('enlarged') && !document.querySelector('dialog[open]')) {
      enlarge(false);
      $('zoomMonitors').focus();
      return;
    }
    if (document.querySelector('dialog[open]') || (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT'))) return;
    if (t && t.closest && t.closest('.stb')) return;   // the shared bar's buttons and links keep their own keys
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var k = e.key;
    if (k === 'F1' || k === '.') { e.preventDefault(); clear('all'); return; }
    if (k === 'F2') { e.preventDefault(); clear('slide'); return; }
    if (k === 'F3') { e.preventDefault(); clear('media'); return; }
    if (addItems.open) {
      if (k === 'Escape') { addItems.open = false; addItems.querySelector('summary').focus(); }
      return;
    }
    if ($('left').contains(t) && (k === ' ' || !$('serviceTools').hidden)) return;
    // Let Space activate the focused navigation or update button without advancing output.
    if (k === ' ' && t.closest && t.closest('summary, button, a')) return;
    if (k === ' ' || k === 'ArrowRight' || k === 'ArrowDown' || k === 'PageDown') { e.preventDefault(); step(1); }
    else if (k === 'ArrowLeft' || k === 'ArrowUp' || k === 'PageUp') { e.preventDefault(); step(-1); }
    else if (/^[1-9]$/.test(k)) { e.preventDefault(); jump('verse', +k); }
    else {
      var kinds = { c: 'chorus', b: 'bridge', p: 'prechorus', t: 'tag', i: 'intro', o: 'outro', e: 'ending', r: 'refrain' };
      if (kinds[k.toLowerCase()]) { e.preventDefault(); jump(kinds[k.toLowerCase()]); }
    }
  });
  // After a pointer click Space resumes advancing. Keyboard users keep button focus.
  ['zoomMonitors', 'back', 'back2', 'next', 'next2', 'clearslide', 'clearmedia', 'clearall'].forEach(function (id) {
    $(id).addEventListener('click', function (event) { if (event.detail) this.blur(); });
  });
  $('next').addEventListener('click', function () { step(1); });
  $('next2').addEventListener('click', function () { step(1); });
  $('back').addEventListener('click', function () { step(-1); });
  $('back2').addEventListener('click', function () { step(-1); });
  $('clearall').addEventListener('click', function () { clear('all'); });
  $('clearslide').addEventListener('click', function () { clear('slide'); });
  $('clearmedia').addEventListener('click', function () { clear('media'); });
  $('search').addEventListener('input', drawLibrary);
  $('messageform').addEventListener('submit', function (e) { e.preventDefault(); act({ command: 'message', text: $('message').value }); if (this.contains(document.activeElement)) document.activeElement.blur(); });
  $('clearmessage').addEventListener('click', function () { $('message').value = ''; act({ command: 'message', text: '' }); });
  $('newservice').addEventListener('click', function () {
    var start = function () {
      act({ command: 'service.new', title: '' }).then(function () {
        editOrder(false);
        $('songLibrary').open = true;
      });
    };
    var count = state.service.items.length;
    ask('Start an empty service? This removes ' + count + (count === 1 ? ' item' : ' items') +
        ' from the running order. Songs stay in your library.', 'Start empty', start);
  });

  $('planbutton').addEventListener('click', function () {
    if (!state.planningCenter) { note('Planning Center is not set up on this computer: put PCO_APP_ID, PCO_SECRET and PCO_SERVICE_TYPE_ID in pco.env in the presenter folder.'); return; }
    ask('Make the next Planning Center plan the service? This service is replaced and the screens clear. Songs already in the library are used as they are.', 'Use the plan', function () {
      if (state.live.showing || state.live.media) { note('Clear slides and media before replacing this service.'); return; }
      note('Reading the plan from Planning Center…');
      call('POST', '/api/presenter/plan').then(function (r) {
        editOrder(false);
        $('songLibrary').open = false;
        show(r);
        var p = r.plan, parts = [p.songs + (p.songs === 1 ? ' song' : ' songs') + (p.new ? ' (' + p.new + ' new to the library)' : '')];
        if (p.slots) parts.push(p.slots + (p.slots === 1 ? ' other item' : ' other items') + ' to fill');
        if (p.nolyrics.length) parts.push('no lyrics in Planning Center for ' + p.nolyrics.join(', '));
        note('From Planning Center: ' + parts.join('; ') + '.');
      }).catch(function (e) { note(e.message); });
    });
  });

  // The page asks its own questions: SHOWTIME.app's web view answers window.confirm with Cancel.
  // Cancel does not submit, so Enter in a dialog's field saves it instead of throwing it away.
  document.querySelectorAll('dialog button[type=button][value=cancel]').forEach(function (b) {
    b.addEventListener('click', function () { b.closest('dialog').close('cancel'); });
  });
  function ask(text, yes, then) {
    var box = $('askdialog');
    $('asktext').textContent = text;
    $('askyes').textContent = yes;
    box.returnValue = '';
    box.onclose = function () { box.onclose = null; if (box.returnValue === 'yes') then(); };
    box.showModal();
    box.querySelector('button[value=cancel]').focus();
  }

  // ---- files ----
  function upload(kind, file, replace) {
    note('Importing ' + file.name + '…');
    return file.arrayBuffer().then(function (data) {
      var target = replace ? '&replace=' + encodeURIComponent(replace.id) + '&version=' + encodeURIComponent(replace.deckVersion) : '';
      return call('POST', '/api/presenter/import?kind=' + kind + '&name=' + encodeURIComponent(file.name) + target, undefined, data);
    }).then(function (r) { note(''); if (r.rev) show(r); return r; })
      .catch(function (e) { note(file.name + ': ' + e.message); throw e; });
  }
  // The Mac app's file chooser reads window.showtimeAccept to show only the kinds this input takes.
  function pick(button, input) { $(button).addEventListener('click', function () { window.showtimeAccept = $(input).accept; $(input).click(); }); }
  pick('importbutton', 'importsongs'); pick('addmediabutton', 'addmedia'); pick('addpptxbutton', 'addpptx'); pick('adddeckbutton', 'adddeck'); pick('backgroundbutton', 'backgroundfile');
  $('importsongs').addEventListener('change', function (e) {
    var files = Array.prototype.slice.call(e.target.files), done = 0;
    files.reduce(function (p, f) { return p.then(function () { return upload('song', f).then(function () { done++; }, function () {}); }); }, Promise.resolve())
      .then(function () { if (files.length > 1) note(done + ' of ' + files.length + ' songs imported.'); e.target.value = ''; });
  });
  $('addmedia').addEventListener('change', function (e) {
    var files = Array.prototype.slice.call(e.target.files);
    files.reduce(function (p, f) {
      return p.then(function () {
        return upload('media', f).then(function (r) {
          var video = /\.(mp4|m4v|mov|webm)$/i.test(f.name);
          return act({ command: 'service.add', type: video ? 'video' : 'picture', file: r.file, title: f.name.replace(/\.[^.]+$/, '') });
        }).catch(function () {});
      });
    }, Promise.resolve()).then(function () { e.target.value = ''; });
  });
  // Capture the item before the picker opens. The service may advance while the dialog is open.
  var replaceDeck = null;
  function drawDeckUpdate(it, head) {
    var row = document.createElement('div'); row.className = 'deckUpdate';
    var update = button('Update PowerPoint', '', function () {
      replaceDeck = it;
      window.showtimeAccept = $('updatepptx').accept;
      $('updatepptx').click();
    });
    var live = state.live.itemId === it.id && state.live.showing;
    var cued = Object.keys(it.cues || {}).length > 0;
    update.disabled = live || cued;
    var hint = document.createElement('small'); hint.className = 'hint'; hint.id = 'deckHint';
    hint.textContent = live ? 'Clear the screen or show another item first.'
      : cued ? 'Remove the slide cues first. Reassign them after updating.'
      : 'Replace slides and notes with a revised .pptx. Keep this title and service position.';
    update.setAttribute('aria-describedby', hint.id);
    row.append(update, hint);
    head.appendChild(row);
  }
  $('updatepptx').addEventListener('change', function (e) {
    var file = e.target.files[0], target = replaceDeck;
    e.target.value = '';
    if (!file || !target) return;
    ask('Replace the slides and notes in “' + target.title + '” with “' + file.name + '”? The service order and timing stay the same.',
      'Replace slides', function () {
        upload('pptx', file, target).then(function () { note('Updated ' + target.title + '.'); }).catch(function () {});
      });
  });
  $('addpptx').addEventListener('change', function (e) {
    var f = e.target.files[0];
    if (f) upload('pptx', f).then(function (r) { chosen = r.made; drawService(); drawItem(); }).catch(function () {}).then(function () { e.target.value = ''; });
  });
  $('adddeck').addEventListener('change', function (e) {
    var f = e.target.files[0];
    if (f) upload('deck', f).then(function (r) {
      chosen = r.made; drawService(); drawItem();
      if (r.missing) note(r.missing + (r.missing === 1 ? ' picture or video was' : ' pictures or videos were') + ' not in the file. Those slides show text only.');
    }).catch(function () {}).then(function () { e.target.value = ''; });
  });
  $('backgroundfile').addEventListener('change', function (e) {
    var f = e.target.files[0];
    if (!f) return;
    upload('media', f).then(function (r) {
      if (backgroundsKnown.indexOf(r.file) < 0) backgroundsKnown.push(r.file);
      try { localStorage.setItem('presenter:backgrounds', JSON.stringify(backgroundsKnown)); } catch (x) {}
      return act({ command: 'media', file: r.file });
    }).catch(function () {}).then(function () { e.target.value = ''; });
  });
  try { backgroundsKnown = JSON.parse(localStorage.getItem('presenter:backgrounds') || '[]'); } catch (x) { backgroundsKnown = []; }
  $('backgrounds').addEventListener('change', function () { act({ command: 'media', file: $('backgrounds').value || null }); });

  // ---- the song editor ----
  var TEMPLATE = 'Title: \nAuthor: \nCCLI: \nCopyright: \nOrder: V1 C V2 C B C\n\n[Verse 1]\n\n\n[Chorus]\n\n\n[Verse 2]\n\n\n[Bridge]\n';
  function openSong(id) {
    $('songerror').textContent = '';
    if (!id) {
      editing = null; $('songheading').textContent = 'New song'; $('songtext').value = TEMPLATE; $('deletesong').hidden = true;
      $('songdialog').showModal(); previewSong(); return;
    }
    call('GET', '/api/presenter/song?id=' + encodeURIComponent(id)).then(function (r) {
      editing = id; $('songheading').textContent = r.song.title; $('songtext').value = r.song.text; $('deletesong').hidden = false;
      $('songdialog').showModal(); previewSong();
    }).catch(function (e) { note(e.message); });
  }
  // Reflow: the whole song as one text, with the slides it makes drawn beside it as it is typed.
  var previewTimer = null, previewAsked = 0;
  function previewSong() {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(function () {
      var mine = ++previewAsked;
      call('POST', '/api/presenter/preview', { text: $('songtext').value }).then(function (r) {
        if (mine !== previewAsked) return;
        var song = editing && state ? state.library.filter(function (x) { return x.id === editing; })[0] : null;
        var box = $('songpreview'), theme = state ? themeFor(song ? song.look : '') : { background: '#000', color: '#fff' };
        box.replaceChildren();
        $('previewcount').textContent = r.slides.length ? '· ' + r.slides.length : '';
        if (r.error) { var p = document.createElement('p'); p.className = 'problem'; p.textContent = r.error; box.appendChild(p); }
        r.slides.forEach(function (sl) {
          var mini = document.createElement('div'); mini.className = 'mini';
          var pic = document.createElement('div'); pic.className = 'pic'; pic.style.background = theme.background; pic.style.color = theme.color;
          if (theme.font) pic.style.fontFamily = theme.font;
          pic.textContent = theme.uppercase ? sl.text.toUpperCase() : sl.text;
          var bar = document.createElement('div'); bar.className = 'bar'; bar.style.background = sl.color; bar.textContent = sl.label;
          mini.append(pic, bar); box.appendChild(mini);
        });
        fitText(box);
      }).catch(function () {});
    }, 250);
  }
  $('songtext').addEventListener('input', previewSong);
  $('songdialog').addEventListener('close', function () { clearTimeout(previewTimer); previewAsked++; });
  $('newsong').addEventListener('click', function () { openSong(null); });
  $('songform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    var song = { text: $('songtext').value };
    if (editing) song.id = editing;
    call('POST', '/api/presenter', { command: 'song.save', song: song }).then(function (s) {
      show(s); $('songdialog').close();
      if (s.dropped && s.dropped.length) note('These arrangements named a section that is gone, so they were removed: ' + s.dropped.join(', ') + '.');
    })
      .catch(function (err) { $('songerror').textContent = err.message; });
  });
  $('deletesong').addEventListener('click', function () {
    if (!editing) return;
    ask('Delete this song from the library?', 'Delete', function () {
      call('POST', '/api/presenter', { command: 'song.delete', id: editing }).then(function (s) { show(s); $('songdialog').close(); })
        .catch(function (err) { $('songerror').textContent = err.message; });
    });
  });

  // ---- a slide's words ----
  // The change goes into the section, so every time the section is sung, here and in later
  // services, it shows the new words.
  var slideFor = null, slideWas = '';
  function openSlide(it, slide) {
    slideFor = { songId: it.songId, section: slide.section, piece: slide.piece };
    $('slideerror').textContent = '';
    var repeats = it.slides.filter(function (s) { return s.section === slide.section && s.piece === slide.piece; }).length;
    $('slideheading').textContent = it.title + ' · ' + slide.label;
    $('slidehint').textContent = 'This changes the ' + slide.label + ' in the song' + (repeats > 1 ? ', so all ' + repeats + ' times it is sung in this service show it' : '') +
      ', and every later service gets it too. A blank line splits the slide in two.';
    // a blank slide (it clears the words there) is kept as "(blank)", so saving it unchanged keeps it
    $('slidetext').value = (!slide.borrowed && slide.chart) || slide.text || (slide.blank || /blank/i.test(slide.label) ? '(blank)' : '');
    slideWas = $('slidetext').value;
    $('slidedialog').showModal();
    $('slidetext').focus();
  }
  function slideAct(asked) {
    return call('POST', '/api/presenter', Object.assign({ songId: slideFor.songId, section: slideFor.section, piece: slideFor.piece }, asked))
      .then(function (s) { show(s); $('slidedialog').close(); }).catch(function (err) { $('slideerror').textContent = err.message; });
  }
  $('slideform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    slideAct({ command: 'slide.edit', text: $('slidetext').value });
  });
  $('slidemerge').addEventListener('click', function () {
    if ($('slidetext').value !== slideWas) { $('slideerror').textContent = 'Save the words you changed first, then join.'; return; }
    slideAct({ command: 'slide.merge' });
  });
  $('slidesplit').addEventListener('click', function () {
    // a blank line before the cursor's line, saved with any other change made in the box
    var box = $('slidetext'), rows = box.value.split('\n'), line = box.value.slice(0, box.selectionStart).split('\n').length - 1;
    if (line < 1 || line >= rows.length) { $('slideerror').textContent = 'Put the cursor on the line the new slide starts with.'; return; }
    rows.splice(line, 0, '');
    slideAct({ command: 'slide.edit', text: rows.join('\n') });
  });

  // ---- arrangements ----
  var arrangeFor = null;
  function openArrangement(it) {
    arrangeFor = it;
    $('arrangeerror').textContent = '';
    $('arrangename').value = it.arrangement || '';
    $('arrangeorder').textContent = sungOrder(it).map(function (i) { return it.song.sections[i].short; }).join('  ');
    $('arrangedialog').showModal();
  }
  $('arrangeform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    var it = arrangeFor;
    call('POST', '/api/presenter', { command: 'arrangement.save', songId: it.songId, itemId: it.id, name: $('arrangename').value, order: orderText(it.song, sungOrder(it)) })
      .then(function (s) { show(s); $('arrangedialog').close(); }).catch(function (err) { $('arrangeerror').textContent = err.message; });
  });

  // ---- text items ----
  // A draft belongs to the dialog, independent of selection and live poll redraws.
  var textItem, draftSlides, draftIndex, draftUndo;
  var textBody = $('textbody'), textDialog = $('textdialog'), textLook = $('textlook');
  function previewText() {
    if (!textDialog.open) return;
    var theme = themeFor(textLook.value, state.textLooks);
    var box = $('textpreview'), words = document.createElement('div'), text = draftSlides[draftIndex];
    box.style.backgroundColor = theme.background;
    box.replaceChildren(words);
    if ($('textstyle').value === 'lower') {
      $('texthelp').textContent = 'Put the name on the first line and the details below.';
      var lines = text.split('\n'), label = document.createElement('span'), name = document.createElement('b');
      words.className = 'lower';
      name.textContent = lines.shift();
      label.append(name, lines.join('\n'));
      words.append(label);
      return;
    }
    $('texthelp').textContent = 'Paste multiple slides separated by blank lines.';
    words.textContent = theme.uppercase ? text.toUpperCase() : text;
    words.style.color = theme.color;
    words.style.fontFamily = theme.font;
    if (theme.shadow) words.style.textShadow = '0 .06em .18em rgba(0,0,0,.85)';
    words.style.alignContent = { top: 'start', bottom: 'end' }[theme.position] || 'center';
    if (theme.position === 'bottom') words.style.paddingBottom = '9cqh';
    // Match the audience screen's fit using the preview height in place of vh.
    var size = theme.size || 7;
    words.style.fontSize = size + 'cqh';
    for (var i = 0; i < 40 && (words.scrollHeight > words.clientHeight + 1 || words.scrollWidth > words.clientWidth + 1); i++) {
      size *= .93;
      words.style.fontSize = size + 'cqh';
    }
  }
  new ResizeObserver(previewText).observe($('textpreview'));
  textLook.onchange = $('textstyle').onchange = previewText;

  function slideOption(index) {
    return (index + 1) + ' · ' + (draftSlides[index].trim().slice(0, 45) || 'Empty slide');
  }
  function editTextAt(index) {
    draftIndex = index;
    textBody.value = draftSlides[index];
    var jump = $('textjump');
    jump.replaceChildren();
    draftSlides.forEach(function (_, i) { jump.add(new Option(slideOption(i), i)); });
    jump.selectedIndex = index;
    $('textposition').textContent = 'Slide ' + (index + 1) + ' of ' + draftSlides.length;
    $('textprev').disabled = $('textearlier').disabled = index === 0;
    $('textnext').disabled = $('textlater').disabled = index === draftSlides.length - 1;
    $('textdelete').disabled = draftSlides.length === 1;
    $('textundo').disabled = !draftUndo.length;
    previewText();
  }
  function rememberSlides() {
    if (draftUndo.length >= 30) draftUndo.shift();
    draftUndo.push({ slides: draftSlides.slice(), index: draftIndex });
    $('textundo').disabled = false;
  }
  $('textundo').onclick = function () {
    var previous = draftUndo.pop();
    draftSlides = previous.slides;
    editTextAt(previous.index);
  };
  textBody.oninput = function (event) {
    rememberSlides();
    var slides = textBody.value.split(/\n\s*\n/).filter(function (s) { return s.trim(); });
    // A typed blank line continues on the new slide. Pasted outlines start on the first.
    var split = event.inputType === 'insertLineBreak' && slides.length && /\n\s*\n$/.test(textBody.value);
    if (split) slides.push('');
    if (slides.length > 1) {
      draftSlides.splice(draftIndex, 1, ...slides);
      editTextAt(draftIndex + (split ? 1 : 0));
    } else {
      draftSlides[draftIndex] = textBody.value;
      $('textjump').options[draftIndex].text = slideOption(draftIndex);
      previewText();
    }
  };
  $('textjump').onchange = function () { editTextAt(this.selectedIndex); };
  $('textprev').onclick = function () { editTextAt(draftIndex - 1); };
  $('textnext').onclick = function () { editTextAt(draftIndex + 1); };
  $('textinsert').onclick = $('textduplicate').onclick = function () {
    rememberSlides();
    draftSlides.splice(draftIndex + 1, 0, this.id === 'textinsert' ? '' : draftSlides[draftIndex]);
    editTextAt(draftIndex + 1);
    textBody.focus();
  };
  $('textdelete').onclick = function () {
    rememberSlides();
    draftSlides.splice(draftIndex, 1);
    editTextAt(Math.min(draftIndex, draftSlides.length - 1));
  };
  $('textearlier').onclick = $('textlater').onclick = function () {
    rememberSlides();
    var to = draftIndex + (this.id === 'textearlier' ? -1 : 1);
    draftSlides.splice(to, 0, draftSlides.splice(draftIndex, 1)[0]);
    editTextAt(to);
  };

  function openText(it) {
    textItem = it;
    draftUndo = [];
    draftSlides = it && it.slides.length ? it.slides.map(function (s) { return s.text; }) : [''];
    $('texterror').textContent = '';
    $('textheading').textContent = it ? 'Edit slides' : 'New text slides';
    $('texttitle').value = it ? it.title : '';
    $('textstyle').value = it && it.style === 'lower' ? 'lower' : 'full';
    textLook.replaceChildren(new Option('Service default', ''));
    state.textLooks.forEach(function (look) { textLook.add(new Option(look.name, look.name)); });
    if (it && it.look) textLook.value = it.look;
    textDialog.showModal();
    editTextAt(0);
  }
  $('addtext').addEventListener('click', function () { openText(null); });
  $('textcancel').onclick = function () { textDialog.close(); };
  textDialog.oncancel = function (e) { if ($('textsave').disabled) e.preventDefault(); };
  $('textform').addEventListener('submit', function (e) {
    e.preventDefault();
    if ($('textsave').disabled) return;
    var empty = draftSlides.findIndex(function (s) { return !s.trim(); });
    if (empty >= 0) {
      editTextAt(empty);
      $('texterror').textContent = 'Add text to slide ' + (empty + 1) + ' or delete it before saving.';
      textBody.focus();
      return;
    }
    var asked = textItem ? { command: 'service.update', id: textItem.id, textVersion: textItem.textVersion }
                         : { command: 'service.add', type: 'text' };
    asked.title = $('texttitle').value;
    asked.text = draftSlides.join('\n\n');
    asked.style = $('textstyle').value;
    asked.look = textLook.value;
    $('draftfields').disabled = $('textsave').disabled = $('textcancel').disabled = true;
    call('POST', '/api/presenter', asked).then(function (s) { if (s.made) chosen = s.made; show(s); textDialog.close(); })
      .catch(function (err) { $('texterror').textContent = err.message; })
      .finally(function () { $('draftfields').disabled = $('textsave').disabled = $('textcancel').disabled = false; });
  });

  // ---- Bible passages ----
  function bibleChoices() {
    var bibles = state.bibles || [], saved = [];
    try { saved = JSON.parse(localStorage.getItem('presenter:bibles') || '[]'); } catch (e) {}
    var known = bibles.map(function (b) { return b.id; });
    saved = saved.filter(function (id) { return known.indexOf(id) >= 0; });
    if (!saved.length && bibles.length) saved = [bibles[0].id];
    return saved;
  }
  function fillBibles() {
    var bibles = state.bibles || [], chosenNow = bibleChoices();
    var first = $('biblefirst'), second = $('biblesecond');
    first.replaceChildren(); second.replaceChildren(new Option('none', ''));
    bibles.forEach(function (b) { first.add(new Option(b.name + ' (' + b.abbreviation + ')', b.id)); second.add(new Option(b.name + ' (' + b.abbreviation + ')', b.id)); });
    first.value = chosenNow[0] || ''; second.value = chosenNow[1] || '';
    first.disabled = second.disabled = !bibles.length;
    $('bibleremove').hidden = !bibles.length;
    $('biblehint').textContent = bibles.length ? 'Write a passage like John 3:16-18 or Psalm 23. Choose a second translation to show the two side by side.'
                                               : 'There is no Bible on this computer yet. Import one first.';
  }
  function openBible(ref) {
    $('bibleerror').textContent = '';
    $('bibleref').value = ref || '';
    fillBibles();
    $('bibledialog').showModal();
    $('bibleref').focus();
  }
  function addBible(ref, chosenBibles, per) {
    var asked = { command: 'service.add', type: 'bible', ref: ref, bibles: chosenBibles, perSlide: per || 0 };
    return call('POST', '/api/presenter', asked).then(function (s) {
      try { localStorage.setItem('presenter:bibles', JSON.stringify(chosenBibles)); } catch (e) {}
      if (s.made) chosen = s.made; show(s); return s;
    });
  }
  $('addbible').addEventListener('click', function () { $('addItems').open = false; openBible(''); });
  pick('bibleimportbutton', 'bibleimport');
  $('bibleimport').addEventListener('change', function (e) {
    var f = e.target.files[0];
    if (f) upload('bible', f).then(function (r) {
      var list = [$('biblefirst').value, $('biblesecond').value].filter(Boolean);
      $('bibleerror').textContent = '';
      if (list.indexOf(r.made) < 0) list = list.length ? [list[0], r.made] : [r.made];
      try { localStorage.setItem('presenter:bibles', JSON.stringify(list.slice(0, 2))); } catch (err) {}
      fillBibles();
    }, function (err) { $('bibleerror').textContent = err.message; }).then(function () { e.target.value = ''; });
  });
  $('bibleremove').addEventListener('click', function () {
    var id = $('biblefirst').value, bible = (state.bibles || []).filter(function (b) { return b.id === id; })[0];
    if (!bible) return;
    ask('Remove ' + bible.name + ' from this computer?', 'Remove', function () {
      call('POST', '/api/presenter', { command: 'bible.remove', id: id }).then(function (s) { show(s); $('bibleerror').textContent = ''; fillBibles(); })
        .catch(function (err) { $('bibleerror').textContent = err.message; });
    });
  });
  $('bibleform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    var list = [$('biblefirst').value, $('biblesecond').value].filter(function (id, n, all) { return id && all.indexOf(id) === n; });
    addBible($('bibleref').value, list, parseInt($('bibleper').value, 10) || 0)
      .then(function () { $('bibledialog').close(); }, function (err) { $('bibleerror').textContent = err.message; });
  });
  // Passages named in the transcript are offered here. Adding one puts it in the service; nothing goes on screen.
  function drawHeard() {
    var box = $('heard'), list = state.heard || [];
    box.hidden = !list.length;
    box.replaceChildren();
    if (!list.length) return;
    var what = document.createElement('span'); what.className = 'what'; what.textContent = 'Heard in the service:';
    box.appendChild(what);
    list.slice(0, 3).forEach(function (h) {
      var ref = document.createElement('span'); ref.className = 'ref'; ref.title = '“' + h.heard + '”';
      var add = document.createElement('button'); add.type = 'button'; add.textContent = 'Add ' + h.ref;
      add.addEventListener('click', function () {
        var list = bibleChoices();
        if (!list.length) { openBible(h.ref); return; }
        addBible(h.ref, list, 0).catch(function (err) { note(err.message); });
      });
      var no = document.createElement('button'); no.type = 'button'; no.textContent = '×'; no.setAttribute('aria-label', 'Not now: ' + h.ref);
      no.addEventListener('click', function () {
        call('POST', '/api/presenter', { command: 'heard.dismiss', ref: h.ref }).then(show, function (err) { note(err.message); });
      });
      ref.append(add, no);
      box.appendChild(ref);
    });
  }

  // ---- countdowns ----
  var countItem = null;
  function openCountdown(it) {
    countItem = it || null;
    $('counterror').textContent = '';
    $('counttitle').value = it ? it.title : 'Countdown';
    $('countto').value = it ? it.to : '';
    $('countwords').value = it ? it.text : '';
    $('countthen').value = it ? it.then : 'stay';
    $('countdialog').showModal();
  }
  $('addcountdown').addEventListener('click', function () { openCountdown(null); });
  $('countform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    var fields = { title: $('counttitle').value, to: $('countto').value, text: $('countwords').value, then: $('countthen').value };
    var asked = countItem ? Object.assign({ command: 'service.update', id: countItem.id }, fields) : Object.assign({ command: 'service.add', type: 'countdown' }, fields);
    call('POST', '/api/presenter', asked).then(function (s) { if (s.made) chosen = s.made; show(s); $('countdialog').close(); })
      .catch(function (err) { $('counterror').textContent = err.message; });
  });

  // ---- cues ----
  function openCue(it, n, slide) {
    cueFor = { itemId: it.id, slide: n, deckVersion: it.deckVersion, textVersion: it.textVersion };
    $('cueerror').textContent = '';
    $('cuehint').textContent = it.type === 'song'
      ? 'This cue belongs to the song\'s ' + slide.label + ': it goes out each time the ' + slide.label + ' starts, in every service.'
      : 'This cue goes out each time slide ' + (n + 1) + ' goes on screen.';
    var cue = slide.cue || { channel: 1, note: 60, velocity: 127 };
    $('cuechannel').value = cue.channel; $('cuenote').value = cue.note; $('cuevelocity').value = cue.velocity;
    $('cueremove').hidden = !slide.cue;
    $('cuedialog').showModal();
  }
  function cueValue() { return { channel: +$('cuechannel').value, note: +$('cuenote').value, velocity: +$('cuevelocity').value }; }
  $('cueform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    call('POST', '/api/presenter', { command: 'cue.set', itemId: cueFor.itemId, slide: cueFor.slide, deckVersion: cueFor.deckVersion, textVersion: cueFor.textVersion, cue: cueValue() })
      .then(function (s) { show(s); $('cuedialog').close(); }).catch(function (err) { $('cueerror').textContent = err.message; });
  });
  $('cueremove').addEventListener('click', function () {
    call('POST', '/api/presenter', { command: 'cue.set', itemId: cueFor.itemId, slide: cueFor.slide, deckVersion: cueFor.deckVersion, textVersion: cueFor.textVersion, cue: null })
      .then(function (s) { show(s); $('cuedialog').close(); }).catch(function (err) { $('cueerror').textContent = err.message; });
  });
  $('cuetest').addEventListener('click', function () {
    call('POST', '/api/presenter', { command: 'cue.test', cue: cueValue() }).then(function (s) {
      show(s); var last = s.midi.sent[s.midi.sent.length - 1];
      $('cueerror').textContent = last && last.error ? last.error : 'Sent.';
    }).catch(function (err) { $('cueerror').textContent = err.message; });
  });

  // ---- settings ----
  function hex(color, fallback) { return /^#[0-9a-f]{6}$/i.test(color) ? color : fallback; }
  $('settings').addEventListener('click', function () {
    var s = state.settings, t = s.theme, l = s.lyrics, m = s.midi;
    $('settingserror').textContent = '';
    $('s-lines').value = s.linesPerSlide; $('s-ccli').value = s.ccliLicense;
    $('s-font').value = t.font; $('s-size').value = t.size; $('s-color').value = hex(t.color, '#ffffff'); $('s-background').value = hex(t.background, '#000000');
    $('s-position').value = t.position; $('s-uppercase').checked = t.uppercase; $('s-shadow').checked = t.shadow;
    $('l-size').value = l.size; $('l-color').value = hex(l.color, '#ffffff'); $('l-band').value = l.band; $('l-position').value = l.position;
    $('m-output').value = m.output; $('m-input').value = m.input; $('m-mode').value = m.inputMode; $('m-from').value = m.slideFrom;
    $('m-channel').value = m.inputChannel; $('m-base').value = String(m.base);
    $('m-map').value = (m.map || []).map(function (e) { return e.channel + ' ' + e.note + ' ' + e.command; }).join('\n');
    looksDraft = (s.looks || []).map(function (l) { return Object.assign({}, l); });
    $('s-lookname').value = ''; drawLooks();
    var outs = $('midiouts'), ins = $('midiins'); outs.replaceChildren(); ins.replaceChildren();
    state.midi.outputs.forEach(function (n) { outs.appendChild(new Option(n)); });
    state.midi.inputs.forEach(function (n) { ins.appendChild(new Option(n)); });
    $('settingsdialog').showModal();
  });
  var looksDraft = [];
  function audienceFields() {
    return { font: $('s-font').value, size: +$('s-size').value, color: $('s-color').value, background: $('s-background').value,
             position: $('s-position').value, uppercase: $('s-uppercase').checked, shadow: $('s-shadow').checked };
  }
  function drawLooks() {
    var list = $('looklist'); list.replaceChildren();
    if (!looksDraft.length) { var none = document.createElement('small'); none.className = 'hint'; none.textContent = 'No looks yet.'; list.appendChild(none); }
    looksDraft.forEach(function (l, n) {
      var row = document.createElement('span'); row.className = 'lookchip';
      row.textContent = l.name + ' · ' + (l.font || 'theme font') + ', ' + (l.size || '') + (l.uppercase ? ', capitals' : '') + ' ';
      var out = document.createElement('button'); out.type = 'button'; out.textContent = '×'; out.setAttribute('aria-label', 'Delete the look ' + l.name);
      out.addEventListener('click', function () { looksDraft.splice(n, 1); drawLooks(); });
      row.appendChild(out); list.appendChild(row);
    });
  }
  $('s-lookadd').addEventListener('click', function () {
    var name = $('s-lookname').value.trim();
    if (!name) { $('settingserror').textContent = 'Give the look a name.'; return; }
    $('settingserror').textContent = '';
    looksDraft = looksDraft.filter(function (l) { return l.name.toLowerCase() !== name.toLowerCase(); });
    looksDraft.push(Object.assign({ name: name }, audienceFields()));
    $('s-lookname').value = ''; drawLooks();
  });
  $('settingsform').addEventListener('submit', function (e) {
    if (e.submitter && e.submitter.value === 'cancel') return;
    e.preventDefault();
    var map = [], bad = null;
    $('m-map').value.split('\n').forEach(function (line) {
      var parts = line.trim().split(/\s+/);
      if (!line.trim()) return;
      if (parts.length !== 3 || isNaN(+parts[0]) || isNaN(+parts[1])) { bad = line; return; }
      map.push({ channel: +parts[0], note: +parts[1], command: parts[2] });
    });
    if (bad !== null) { $('settingserror').textContent = 'This mapping line is not "channel note action": ' + bad; return; }
    var settings = {
      linesPerSlide: +$('s-lines').value, ccliLicense: $('s-ccli').value.trim(),
      theme: { font: $('s-font').value, size: +$('s-size').value, color: $('s-color').value, background: $('s-background').value,
               position: $('s-position').value, uppercase: $('s-uppercase').checked, shadow: $('s-shadow').checked },
      looks: looksDraft,
      lyrics: { size: +$('l-size').value, color: $('l-color').value, band: $('l-band').value, position: $('l-position').value },
      midi: { output: $('m-output').value.trim(), input: $('m-input').value.trim(), inputMode: $('m-mode').value, slideFrom: $('m-from').value,
              inputChannel: +$('m-channel').value, base: +$('m-base').value, map: map }
    };
    call('POST', '/api/presenter', { command: 'settings.save', settings: settings }).then(function (s) { show(s); $('settingsdialog').close(); })
      .catch(function (err) { $('settingserror').textContent = err.message; });
  });

  // ---- keeping up ----
  // The live call waits until something changes, then the whole state is read again.
  function load() { return call('GET', '/api/presenter').then(function (s) { since = s.rev; show(s); }); }
  // Both muted previews share this long poll. Independent output tabs still poll on their own.
  // Opening several screens otherwise consumes the browser's six connections and can stall Next.
  var snapshot = null, receivedAt = 0;
  function publish(live) {
    snapshot = live;
    receivedAt = Date.now();
    ['liveframe', 'stageframe'].forEach(function (id) {
      var target = $(id).contentDocument;
      if (target) target.dispatchEvent(new CustomEvent('showtime:monitor', { detail: live }));
    });
  }
  window.monitorSnapshot = function () {
    if (!snapshot || typeof snapshot.now !== 'number') return snapshot;
    // A late or reloaded frame reads an older snapshot while the long poll waits.
    return Object.assign({}, snapshot, { now: snapshot.now + (Date.now() - receivedAt) / 1000 });
  };
  function watch() {
    fetch('/api/presenter/live?since=' + (snapshot ? snapshot.rev : 0), { headers: { 'X-Kit-Token': token }, cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (live) {
        if (!snapshot || snapshot.rev !== live.rev) publish(live);
        if (live.rev !== since) return load();
      })
      .then(watch, function () { publish(null); note('Lost the spine. Trying again…'); setTimeout(function () { load().then(function () { note(''); }, function () {}).then(watch); }, 1500); });
  }
  // Next service item moves every station: when the service order moves on, Presenter opens the item
  // that goes with it, ready to show. Nothing goes on the screens until someone takes a slide.
  window.addEventListener('showtime:station', function (e) {
    var now = e.detail.service && e.detail.service.now, id = now ? now.presenterItem : null;
    if (id === serviceNow) return;
    serviceNow = id;
    if (!state) return;
    if (id && item(id) && document.querySelector('dialog[open]')) { servicePending = id; drawService(); return; }
    servicePending = null;
    if (id && item(id)) { chosen = id; drawService(); drawItem(); }
    else drawService();
  });
  // A move made while a dialog was open is applied when the last dialog closes.
  var servicePending = null;
  document.addEventListener('close', function (e) {
    if (!(e.target instanceof HTMLDialogElement) || !servicePending || document.querySelector('dialog[open]')) return;
    var id = servicePending; servicePending = null;
    if (state && id === serviceNow && item(id)) { chosen = id; drawService(); drawItem(); }
  }, true);

  if (token) load().then(watch, function (e) { note(e.message); setTimeout(function () { location.reload(); }, 3000); });
})();
