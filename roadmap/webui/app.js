/* Map-gen 图形界面：所有后端调用都走 window.pywebview.api */
(function () {
  'use strict';

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  var api = null;
  var poolCache = [];
  var historyCache = [];
  var scanItems = [];
  var modalOnClose = null;
  var toastTimer = null;
  var generating = false;

  var PAGE_META = {
    generate: ['生成路线', '输入想学的方向，先澄清歧义，再生成可以照着学的路线。'],
    history: ['我的路线', 'output 目录里已生成的路线：打开、换种格式导出，或者清理掉。'],
    overview: ['学习总览', '所有路线的完成情况、本周勾选和知识池规模。'],
    pool: ['知识池', '勾选过的知识点会沉淀在这里，生成时自动跳过并归入前置知识。'],
    index: ['入口索引', '把多份路线 HTML 合成一个导航页，双击即可跳转。'],
    export: ['导出 / 校验', '把已有 JSON 渲染成 HTML、Markdown 或 PDF，也可以先校验数据。'],
    settings: ['设置', '配置模型接口，密钥保存在项目根目录的 .env。']
  };

  var FORMAT_LABEL = { html: 'HTML', pdf: 'PDF', md: 'Markdown', json: 'JSON' };

  // ---------- 基础工具 ----------

  function ready() {
    return new Promise(function (resolve) {
      if (window.pywebview && window.pywebview.api) {
        resolve(window.pywebview.api);
        return;
      }
      window.addEventListener('pywebviewready', function () {
        resolve(window.pywebview.api);
      }, { once: true });
    });
  }

  async function call(method) {
    if (!api) throw new Error('界面尚未就绪');
    var args = Array.prototype.slice.call(arguments, 1);
    try {
      return await api[method].apply(api, args);
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err) };
    }
  }

  function toast(text, kind) {
    var box = $('#toast');
    box.textContent = text;
    box.className = 'toast is-on' + (kind === 'error' ? ' is-error' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { box.className = 'toast'; }, 2600);
  }

  function addLog(text, kind) {
    var box = $('#log');
    var empty = box.querySelector('.log-empty');
    if (empty) empty.remove();
    var line = document.createElement('p');
    if (kind === 'error') line.className = 'is-error';
    var time = document.createElement('span');
    time.className = 'time';
    time.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    line.appendChild(time);
    line.appendChild(document.createTextNode(text));
    box.appendChild(line);
    box.scrollTop = box.scrollHeight;
  }

  window.mapgenEvent = function (payload) {
    if (payload && payload.text) addLog(payload.text);
  };

  function handleError(res) {
    var message = (res && res.error) || '未知错误';
    message.split('\n').forEach(function (line) { addLog(line, 'error'); });
    toast(message.split('\n')[0], 'error');
    if (res && res.needKey) goPage('settings');
  }

  function formatLabel(fmt) {
    return { html: 'HTML', mobile: 'HTML 移动版', pdf: 'PDF', markdown: 'Markdown' }[fmt] || '';
  }

  // ---------- 弹窗 ----------

  function openModal(title, body, buttons, onClose) {
    $('#modal-title').textContent = title;
    var bodyEl = $('#modal-body');
    bodyEl.innerHTML = '';
    if (typeof body === 'string') {
      var p = document.createElement('p');
      p.textContent = body;
      bodyEl.appendChild(p);
    } else {
      bodyEl.appendChild(body);
    }
    var foot = $('#modal-foot');
    foot.innerHTML = '';
    buttons.forEach(function (item) {
      var el = document.createElement('button');
      el.type = 'button';
      el.className = item.className || 'btn ghost';
      el.textContent = item.text;
      el.disabled = !!item.disabled;
      el.addEventListener('click', item.onClick);
      foot.appendChild(el);
    });
    modalOnClose = onClose || null;
    $('#modal').hidden = false;
  }

  function closeModal() {
    $('#modal').hidden = true;
    var fn = modalOnClose;
    modalOnClose = null;
    if (fn) fn();
  }

  function promptModal(options) {
    return new Promise(function (resolve) {
      var wrap = document.createElement('div');
      var field = document.createElement('div');
      field.className = 'field';
      var label = document.createElement('label');
      label.textContent = options.label;
      var input = document.createElement('input');
      input.type = 'text';
      input.value = options.value || '';
      input.placeholder = options.placeholder || '';
      field.appendChild(label);
      field.appendChild(input);
      wrap.appendChild(field);

      var settled = false;
      function finish(value) {
        if (settled) return;
        settled = true;
        modalOnClose = null;
        closeModal();
        resolve(value);
      }

      openModal(options.title, wrap, [
        { text: '取消', className: 'btn ghost', onClick: function () { finish(null); } },
        { text: options.confirmText || '确定', className: 'btn primary', onClick: function () { finish(input.value.trim() || null); } }
      ], function () { resolve(null); });

      setTimeout(function () { input.focus(); input.select(); }, 40);
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') finish(input.value.trim() || null);
      });
    });
  }

  function confirmModal(message) {
    return new Promise(function (resolve) {
      var p = document.createElement('p');
      p.textContent = message;
      var settled = false;
      function finish(value) {
        if (settled) return;
        settled = true;
        modalOnClose = null;
        closeModal();
        resolve(value);
      }
      openModal('确认', p, [
        { text: '取消', className: 'btn ghost', onClick: function () { finish(false); } },
        { text: '删除', className: 'btn danger', onClick: function () { finish(true); } }
      ], function () { resolve(false); });
    });
  }

  // 澄清问题：选项按钮 + 自由输入，返回拼好的 notes 行
  function askQuestions(questions) {
    return new Promise(function (resolve) {
      var body = document.createElement('div');
      var fields = [];

      questions.forEach(function (question, index) {
        var wrap = document.createElement('div');
        wrap.className = 'question';
        var title = document.createElement('h4');
        title.textContent = (index + 1) + '. ' + question.question;
        wrap.appendChild(title);

        var chosen = '';
        var options = question.options || [];
        if (options.length) {
          var optionRow = document.createElement('div');
          optionRow.className = 'options';
          options.forEach(function (option) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'option';
            button.textContent = option;
            button.addEventListener('click', function () {
              var turnOn = !button.classList.contains('is-on');
              $$('.option', optionRow).forEach(function (other) { other.classList.remove('is-on'); });
              chosen = turnOn ? option : '';
              if (turnOn) {
                button.classList.add('is-on');
                input.value = '';
              }
            });
            optionRow.appendChild(button);
          });
          wrap.appendChild(optionRow);
        }

        var input = document.createElement('input');
        input.type = 'text';
        input.placeholder = options.length ? '也可以直接描述，留空跳过' : '直接描述，留空跳过';
        input.addEventListener('input', function () {
          if (input.value.trim()) {
            chosen = '';
            $$('.option', wrap).forEach(function (other) { other.classList.remove('is-on'); });
          }
        });
        wrap.appendChild(input);
        body.appendChild(wrap);
        fields.push({ question: question.question, input: input, chosen: function () { return chosen; } });
      });

      var settled = false;
      function finish(value) {
        if (settled) return;
        settled = true;
        modalOnClose = null;
        closeModal();
        resolve(value);
      }

      openModal('补充信息', body, [
        { text: '取消', className: 'btn ghost', onClick: function () { finish(null); } },
        {
          text: '继续生成',
          className: 'btn primary',
          onClick: function () {
            var answers = fields.map(function (item) {
              var answer = (item.chosen() || item.input.value).trim();
              return answer ? '- ' + item.question + '\n  ' + answer : '';
            }).filter(Boolean);
            finish(answers);
          }
        }
      ], function () { resolve(null); });

      setTimeout(function () {
        var first = body.querySelector('input[type="text"]');
        if (first) first.focus();
      }, 40);
    });
  }

  // ---------- 页面切换 ----------

  function goPage(name) {
    $$('.nav-item').forEach(function (btn) {
      btn.classList.toggle('is-active', btn.dataset.page === name);
    });
    $$('.page').forEach(function (page) {
      page.classList.toggle('is-active', page.id === 'page-' + name);
    });
    var meta = PAGE_META[name] || PAGE_META.generate;
    $('#page-title').textContent = meta[0];
    $('#page-sub').textContent = meta[1];
    if (name === 'history') loadHistory();
    if (name === 'overview') loadOverview();
    if (name === 'pool') loadPool();
    if (name === 'settings') refreshSettings();
  }

  function setBusy(busy) {
    $('#spinner').hidden = !busy;
    $('#btn-generate').disabled = busy;
    $('#btn-generate-fast').disabled = busy;
    $('#btn-cancel').disabled = !busy;
  }

  // ---------- 设置 ----------

  function applySettings(settings) {
    $('#api-base').value = settings.base || '';
    $('#api-model').value = settings.model || '';
    $('#foot-model').textContent = '模型：' + (settings.has_key ? settings.model : '未配置 Key');
    $('#dot-model').className = 'dot' + (settings.has_key ? ' is-on' : ' is-warn');
    $('#key-hint').textContent = settings.has_key
      ? '当前已配置：' + (settings.masked || '已配置') + '；重新填写会覆盖。密钥保存在项目根目录的 .env。'
      : '还没有配置密钥，保存后即可生成。密钥保存在项目根目录的 .env。';
    var hint = $('#model-hint');
    if (hint) {
      hint.textContent = '单次回复上限 ' + (settings.max_tokens || '-') + ' tokens；要改更大，在 .env 里调整 LLM_MAX_TOKENS。';
    }
  }

  async function refreshSettings() {
    var res = await call('get_settings');
    if (!res.ok) { handleError(res); return; }
    applySettings(res.settings);
  }

  // ---------- 生成 ----------

  async function startGenerate(skipClarify) {
    if (generating) return;
    var topic = $('#topic').value.trim();
    if (!topic) {
      toast('先填写学习主题');
      $('#topic').focus();
      return;
    }
    var notes = $('#notes').value.trim();
    generating = true;
    setBusy(true);
    var startedAt = Date.now();
    var timer = setInterval(function () {
      addLog('模型仍在生成，已等待 ' + Math.round((Date.now() - startedAt) / 1000) + ' 秒…');
    }, 10000);
    try {
      if (!skipClarify) {
        addLog('正在判断主题是否需要补充信息…');
        var clarify = await call('clarify', topic);
        if (!clarify.ok) { handleError(clarify); return; }
        if (clarify.questions && clarify.questions.length) {
          addLog('有 ' + clarify.questions.length + ' 个问题需要确认');
          var answers = await askQuestions(clarify.questions);
          if (!answers) { addLog('已取消生成'); return; }
          notes = [notes].concat(answers).filter(Boolean).join('\n');
        } else {
          addLog('主题足够明确，直接开始生成');
        }
      }

      var res = await call('generate', topic, $('#audience').value.trim(), $('#duration').value.trim(),
        notes, $('#format').value, $('#out-dir').value, $('#plan-kind').value, $('#start-date').value);
      if (!res.ok) {
        if (/^已取消/.test(res.error || '')) {
          addLog('已取消本次生成');
          toast('已取消');
          return;
        }
        handleError(res);
        return;
      }
      showResult($('#generate-result'), res);
      addResultActions($('#generate-result'), [
        { text: '再生成一版', className: 'btn ghost', onClick: function () { startGenerate(true); } }
      ]);
      toast('已生成：' + (res.title || '路线'));
    } finally {
      clearInterval(timer);
      generating = false;
      setBusy(false);
    }
  }

  function addResultActions(container, buttons) {
    var actions = container.querySelector('.result-actions');
    if (!actions) {
      actions = document.createElement('div');
      actions.className = 'result-actions';
      container.appendChild(actions);
    }
    buttons.forEach(function (item) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = item.className || 'btn ghost';
      button.textContent = item.text;
      button.addEventListener('click', item.onClick);
      actions.appendChild(button);
    });
  }

  function showResult(container, data) {
    container.hidden = false;
    container.innerHTML = '';

    var head = document.createElement('div');
    head.className = 'result-head';
    var title = document.createElement('h3');
    title.textContent = data.title || '已完成';
    head.appendChild(title);
    if (data.format) {
      var badge = document.createElement('span');
      badge.className = 'badge ok';
      badge.textContent = formatLabel(data.format);
      head.appendChild(badge);
    }

    var stats = data.stats || {};
    var meta = document.createElement('p');
    meta.className = 'result-meta';
    if (stats.kp_total) {
      meta.textContent = stats.kp_total + ' 个知识点（必备 ' + stats.kp_must + '）· ' +
        stats.books + ' 本书 · ' + stats.videos + ' 门课';
    } else if (data.count) {
      meta.textContent = '收录 ' + data.count + ' 个入口';
    }
    container.appendChild(head);
    if (meta.textContent) container.appendChild(meta);

    if (data.path) {
      var path = document.createElement('p');
      path.className = 'result-path';
      path.textContent = data.path;
      container.appendChild(path);

      var actions = document.createElement('div');
      actions.className = 'result-actions';
      var open = document.createElement('button');
      open.className = 'btn primary';
      open.textContent = '打开';
      open.addEventListener('click', function () { openPath(data.path); });
      var reveal = document.createElement('button');
      reveal.className = 'btn ghost';
      reveal.textContent = '所在文件夹';
      reveal.addEventListener('click', async function () {
        var res = await call('reveal', data.path);
        if (!res.ok) toast(res.error, 'error');
      });
      actions.appendChild(open);
      actions.appendChild(reveal);
      container.appendChild(actions);
    }
  }

  async function openPath(path) {
    var res = await call('open_path', path);
    if (!res.ok) { toast(res.error, 'error'); return; }
    if (res.url) {
      var address = res.url.replace(/^https?:\/\//, '').split('/')[0];
      $('#foot-service').textContent = '本地服务：' + address;
      $('#dot-service').className = 'dot is-on';
      toast('已在浏览器打开，进度会写入知识池');
    }
  }

  // ---------- 学习总览 ----------

  async function loadOverview() {
    var res = await call('overview');
    if (!res.ok) { handleError(res); return; }
    var items = res.items || [];
    renderMetrics(res.summary || {});
    var body = $('#overview-body');
    body.innerHTML = '';

    items.forEach(function (item) {
      var tr = document.createElement('tr');
      var name = document.createElement('td');
      name.className = 'name';
      name.textContent = item.title;
      var slug = document.createElement('div');
      slug.className = 'muted';
      slug.textContent = item.slug;
      name.appendChild(slug);

      var progress = document.createElement('td');
      var bar = document.createElement('div');
      bar.className = 'bar';
      var fill = document.createElement('i');
      fill.style.width = (item.percent || 0) + '%';
      bar.appendChild(fill);
      var label = document.createElement('div');
      label.className = 'bar-label';
      label.textContent = item.percent === null || item.percent === undefined ? '—' : item.percent + '%';
      progress.appendChild(bar);
      progress.appendChild(label);

      var done = document.createElement('td');
      done.className = 'muted';
      done.textContent = item.total ? item.done + ' / ' + item.total : item.done + ' 个';

      var updated = document.createElement('td');
      updated.className = 'muted';
      updated.textContent = item.updated || '-';

      tr.appendChild(name);
      tr.appendChild(progress);
      tr.appendChild(done);
      tr.appendChild(updated);
      body.appendChild(tr);
    });

    $('#overview-count').textContent = '共 ' + items.length + ' 条路线';
    $('#overview-empty').hidden = items.length > 0;
  }

  function renderMetrics(summary) {
    var box = $('#overview-metrics');
    box.innerHTML = '';
    [
      ['路线', summary.routes || 0],
      ['已掌握知识点', summary.done || 0],
      ['本周勾选', summary.week || 0],
      ['知识池', summary.pool || 0]
    ].forEach(function (pair) {
      var card = document.createElement('div');
      card.className = 'metric';
      var value = document.createElement('b');
      value.textContent = pair[1];
      var label = document.createElement('span');
      label.textContent = pair[0];
      card.appendChild(value);
      card.appendChild(label);
      box.appendChild(card);
    });
  }

  async function exportOverview() {
    var res = await call('overview_export');
    if (!res.ok) { toast(res.error, 'error'); return; }
    toast('已导出 CSV');
    addLog('总览已导出：' + res.path);
  }

  // ---------- 我的路线 ----------

  async function loadHistory() {
    var res = await call('history_list');
    if (!res.ok) { handleError(res); return; }
    historyCache = res.items || [];
    $('#history-folder').textContent = '目录：' + res.folder;
    renderHistory();
  }

  function renderHistory() {
    var keyword = $('#history-search').value.trim().toLowerCase();
    var body = $('#history-body');
    body.innerHTML = '';
    var items = historyCache.filter(function (item) {
      return !keyword ||
        item.title.toLowerCase().indexOf(keyword) !== -1 ||
        item.slug.toLowerCase().indexOf(keyword) !== -1;
    });

    items.forEach(function (item) {
      var tr = document.createElement('tr');

      var name = document.createElement('td');
      name.className = 'name';
      name.textContent = item.title;
      var slug = document.createElement('div');
      slug.className = 'muted';
      slug.textContent = item.slug;
      name.appendChild(slug);

      var formats = document.createElement('td');
      (item.formats || []).forEach(function (fmt) {
        var badge = document.createElement('span');
        badge.className = 'badge' + (fmt === 'html' ? ' ok' : '');
        badge.textContent = FORMAT_LABEL[fmt] || fmt;
        badge.style.marginRight = '4px';
        formats.appendChild(badge);
      });

      var updated = document.createElement('td');
      updated.className = 'muted';
      updated.textContent = item.updated;

      var actionsCell = document.createElement('td');
      actionsCell.className = 'col-actions';
      var actions = document.createElement('div');
      actions.className = 'row-actions';

      var target = (item.paths && (item.paths.html || item.paths.pdf || item.paths.json)) || '';
      if (target) {
        var open = document.createElement('button');
        open.className = 'link';
        open.textContent = '打开';
        open.addEventListener('click', function () { openPath(target); });
        actions.appendChild(open);
      }
      if (item.paths && item.paths.json) {
        ['pdf', 'markdown'].forEach(function (fmt) {
          var convert = document.createElement('button');
          convert.className = 'link';
          convert.textContent = '转 ' + FORMAT_LABEL[fmt === 'markdown' ? 'md' : fmt];
          convert.addEventListener('click', function () { historyRender(item.slug, fmt); });
          actions.appendChild(convert);
        });
      }

      var remove = document.createElement('button');
      remove.className = 'link danger';
      remove.textContent = '删除';
      remove.addEventListener('click', function () { historyDelete(item.slug, item.title); });
      actions.appendChild(remove);

      actionsCell.appendChild(actions);
      tr.appendChild(name);
      tr.appendChild(formats);
      tr.appendChild(updated);
      tr.appendChild(actionsCell);
      body.appendChild(tr);
    });

    $('#history-count').textContent = keyword
      ? '筛选出 ' + items.length + ' / ' + historyCache.length + ' 条'
      : '共 ' + historyCache.length + ' 条';
    $('#history-empty').hidden = historyCache.length > 0;
  }

  async function historyRender(slug, fmt) {
    var res = await call('history_render', slug, fmt);
    if (!res.ok) { handleError(res); return; }
    showResult($('#history-result'), res);
    toast('已生成 ' + formatLabel(fmt));
    loadHistory();
  }

  async function historyDelete(slug, title) {
    var ok = await confirmModal('删除「' + title + '」的全部文件（HTML / PDF / Markdown / JSON）？');
    if (!ok) return;
    var res = await call('history_delete', slug);
    if (!res.ok) { toast(res.error, 'error'); return; }
    $('#history-result').hidden = true;
    toast('已删除');
    loadHistory();
  }

  // ---------- 知识池 ----------

  async function loadPool() {
    var res = await call('pool_list');
    if (!res.ok) { handleError(res); return; }
    poolCache = res.items || [];
    renderPool();
  }

  function renderPool() {
    var keyword = $('#pool-search').value.trim().toLowerCase();
    var body = $('#pool-body');
    body.innerHTML = '';
    var items = poolCache.filter(function (item) {
      return !keyword || item.name.toLowerCase().indexOf(keyword) !== -1;
    });

    items.forEach(function (item) {
      var tr = document.createElement('tr');
      var name = document.createElement('td');
      name.className = 'name';
      name.textContent = item.name;
      var source = document.createElement('td');
      source.className = 'muted';
      source.textContent = item.source || '-';
      var created = document.createElement('td');
      created.className = 'muted';
      created.textContent = item.created_at;
      var actionsCell = document.createElement('td');
      actionsCell.className = 'col-actions';
      var actions = document.createElement('div');
      actions.className = 'row-actions';

      var rename = document.createElement('button');
      rename.className = 'link';
      rename.textContent = '重命名';
      rename.addEventListener('click', function () { renamePool(item.name); });

      var remove = document.createElement('button');
      remove.className = 'link danger';
      remove.textContent = '删除';
      remove.addEventListener('click', function () { removePool([item.name]); });

      actions.appendChild(rename);
      actions.appendChild(remove);
      actionsCell.appendChild(actions);
      tr.appendChild(name);
      tr.appendChild(source);
      tr.appendChild(created);
      tr.appendChild(actionsCell);
      body.appendChild(tr);
    });

    $('#pool-count').textContent = keyword
      ? '筛选出 ' + items.length + ' / ' + poolCache.length + ' 条'
      : '共 ' + poolCache.length + ' 条';
    $('#pool-empty').hidden = poolCache.length > 0;
  }

  async function addPool() {
    var name = await promptModal({
      title: '添加知识点',
      label: '知识点名称',
      placeholder: '例如：闭包与装饰器',
      confirmText: '添加'
    });
    if (!name) return;
    var res = await call('pool_add', name);
    if (!res.ok) { toast(res.error, 'error'); return; }
    toast('已加入知识池');
    loadPool();
  }

  async function renamePool(oldName) {
    var name = await promptModal({
      title: '重命名',
      label: '新的名称',
      value: oldName,
      confirmText: '保存'
    });
    if (!name || name === oldName) return;
    var res = await call('pool_rename', oldName, name);
    if (!res.ok) { toast(res.error, 'error'); return; }
    toast('已重命名');
    loadPool();
  }

  async function removePool(names) {
    var ok = await confirmModal('从知识池删除这 ' + names.length + ' 条？');
    if (!ok) return;
    var res = await call('pool_remove', names);
    if (!res.ok) { toast(res.error, 'error'); return; }
    toast('已删除');
    loadPool();
  }

  async function exportPool(fmt) {
    var res = await call('pool_export', fmt);
    if (!res.ok) {
      if (res.error !== '已取消导出') toast(res.error, 'error');
      return;
    }
    toast('已导出 ' + res.count + ' 条');
    addLog('知识池已导出：' + res.path);
  }

  // ---------- 入口索引 ----------

  async function scanIndex() {
    var folder = $('#index-dir').value;
    if (!folder) { toast('先选择目录'); return; }
    var res = await call('scan_html', folder);
    if (!res.ok) { handleError(res); return; }
    scanItems = res.items || [];
    if (!scanItems.length) toast('这个目录里没有 HTML');
    if (!$('#index-out').value) $('#index-out').value = res.folder;
    renderScan();
  }

  function renderScan() {
    var list = $('#index-files');
    list.innerHTML = '';
    scanItems.forEach(function (item, index) {
      var li = document.createElement('li');
      li.className = 'file-item';
      var checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.index = String(index);
      checkbox.checked = true;
      checkbox.addEventListener('change', updateIndexCount);
      var title = document.createElement('span');
      title.className = 'file-title';
      title.textContent = item.title;
      var path = document.createElement('span');
      path.className = 'file-path';
      path.textContent = item.path;
      li.appendChild(checkbox);
      li.appendChild(title);
      li.appendChild(path);
      list.appendChild(li);
    });
    updateIndexCount();
  }

  function selectedHtml() {
    return $$('#index-files input[type="checkbox"]:checked').map(function (checkbox) {
      return scanItems[Number(checkbox.dataset.index)].path;
    });
  }

  function updateIndexCount() {
    var picked = selectedHtml().length;
    $('#index-count').textContent = scanItems.length ? '已选 ' + picked + ' / ' + scanItems.length : '尚未扫描';
    $('#index-build').disabled = picked === 0;
    $('#index-all').checked = scanItems.length > 0 && picked === scanItems.length;
  }

  async function buildIndex() {
    var paths = selectedHtml();
    if (!paths.length) { toast('先勾选要收录的 HTML'); return; }
    var outDir = $('#index-out').value || $('#index-dir').value;
    var res = await call('build_index', paths, outDir, $('#index-title').value);
    if (!res.ok) { handleError(res); return; }
    res.title = $('#index-title').value.trim() || '学习路线合集';
    showResult($('#index-result'), res);
    toast('入口页已生成');
  }

  // ---------- 导出 / 校验 ----------

  async function validateJson() {
    var path = $('#json-path').value;
    if (!path) { toast('先选择 JSON 文件'); return; }
    var res = await call('validate_json', path);
    if (!res.ok) { handleError(res); return; }
    $('#export-hint').textContent = '校验通过：' + res.title + '（' + res.stats.kp_total + ' 个知识点）';
    toast('校验通过');
  }

  async function renderJson() {
    var path = $('#json-path').value;
    if (!path) { toast('先选择 JSON 文件'); return; }
    $('#export-hint').textContent = '正在渲染…';
    var res = await call('render_json', path, $('#export-format').value, $('#export-out').value);
    if (!res.ok) {
      $('#export-hint').textContent = '';
      handleError(res);
      return;
    }
    $('#export-hint').textContent = '';
    showResult($('#export-result'), res);
    toast('已生成：' + (res.title || ''));
  }

  // ---------- 事件绑定 ----------

  function bindNav() {
    $$('.nav-item').forEach(function (btn) {
      btn.addEventListener('click', function () { goPage(btn.dataset.page); });
    });
  }

  function bindGenerate() {
    $('#btn-generate').addEventListener('click', function () { startGenerate(false); });
    $('#btn-generate-fast').addEventListener('click', function () { startGenerate(true); });
    $('#btn-cancel').addEventListener('click', async function () {
      $('#btn-cancel').disabled = true;
      addLog('正在取消…');
      var res = await call('cancel_generate');
      if (!res.ok) toast(res.error, 'error');
    });
    $('#clear-log').addEventListener('click', function () {
      $('#log').innerHTML = '<p class="log-empty">等待开始…</p>';
    });
    $('#topic').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') startGenerate(false);
    });
    $('#pick-out').addEventListener('click', async function () {
      var res = await call('choose_folder', $('#out-dir').value || '');
      if (res.ok && res.path) $('#out-dir').value = res.path;
    });
    $('#plan-kind').addEventListener('change', function () {
      $('#start-field').hidden = $('#plan-kind').value !== 'timeline';
    });
    var startDate = $('#start-date');
    if (startDate && !startDate.value) {
      var today = new Date();
      var month = String(today.getMonth() + 1).padStart(2, '0');
      var day = String(today.getDate()).padStart(2, '0');
      startDate.value = today.getFullYear() + '-' + month + '-' + day;
    }
  }

  function bindOverview() {
    $('#overview-refresh').addEventListener('click', async function () {
      await loadOverview();
      toast('已刷新总览');
    });
    $('#overview-export').addEventListener('click', exportOverview);
  }

  function bindHistory() {
    $('#history-search').addEventListener('input', renderHistory);
    $('#history-refresh').addEventListener('click', async function () {
      await loadHistory();
      toast('已刷新列表');
    });
  }

  function bindPool() {
    $('#pool-search').addEventListener('input', renderPool);
    $('#pool-add').addEventListener('click', addPool);
    $('#pool-refresh').addEventListener('click', async function () {
      await loadPool();
      toast('已刷新知识池');
    });
    $('#pool-dedupe').addEventListener('click', async function () {
      var res = await call('pool_dedupe');
      if (!res.ok) { toast(res.error, 'error'); return; }
      var count = (res.merged || []).length;
      toast(count ? '已合并 ' + count + ' 条相近知识点' : '没有需要合并的重复项');
      loadPool();
    });
    $('#pool-import').addEventListener('click', async function () {
      var res = await call('pool_import');
      if (!res.ok) {
        if (res.error !== '已取消导入') toast(res.error, 'error');
        return;
      }
      toast('新增 ' + res.added + ' 条，跳过 ' + res.skipped + ' 条');
      loadPool();
    });
    $('#pool-export').addEventListener('click', function () {
      var body = document.createElement('p');
      body.textContent = 'JSON 便于以后重新导入；Markdown 适合阅读或分享。';
      openModal('导出知识池', body, [
        { text: '取消', className: 'btn ghost', onClick: closeModal },
        { text: 'Markdown', className: 'btn ghost', onClick: function () { closeModal(); exportPool('markdown'); } },
        { text: 'JSON', className: 'btn primary', onClick: function () { closeModal(); exportPool('json'); } }
      ]);
    });
  }

  function bindIndex() {
    $('#index-pick').addEventListener('click', async function () {
      var res = await call('choose_folder', $('#index-dir').value || '');
      if (!res.ok || !res.path) return;
      $('#index-dir').value = res.path;
      $('#index-scan').disabled = false;
      scanIndex();
    });
    $('#index-scan').addEventListener('click', scanIndex);
    $('#index-out-pick').addEventListener('click', async function () {
      var res = await call('choose_folder', $('#index-out').value || $('#index-dir').value || '');
      if (res.ok && res.path) $('#index-out').value = res.path;
    });
    $('#index-all').addEventListener('change', function () {
      var checked = $('#index-all').checked;
      $$('#index-files input[type="checkbox"]').forEach(function (checkbox) { checkbox.checked = checked; });
      updateIndexCount();
    });
    $('#index-build').addEventListener('click', buildIndex);
  }

  function bindExport() {
    $('#json-pick').addEventListener('click', async function () {
      var res = await call('choose_json', $('#json-path').value || '');
      if (res.ok && res.path) $('#json-path').value = res.path;
    });
    $('#export-out-pick').addEventListener('click', async function () {
      var res = await call('choose_folder', $('#export-out').value || '');
      if (res.ok && res.path) $('#export-out').value = res.path;
    });
    $('#export-validate').addEventListener('click', validateJson);
    $('#export-render').addEventListener('click', renderJson);
  }

  function bindSettings() {
    $('#save-key').addEventListener('click', async function () {
      var key = $('#api-key').value.trim();
      if (!key) { toast('先填写 API Key'); $('#api-key').focus(); return; }
      var res = await call('save_key', key);
      if (!res.ok) { toast(res.error, 'error'); return; }
      applySettings(res.settings);
      $('#api-key').value = '';
      $('#settings-hint').textContent = '已保存到 .env，可以开始生成。';
      toast('已保存');
    });
    $('#save-model').addEventListener('click', async function () {
      var res = await call('save_model', $('#api-base').value.trim(), $('#api-model').value.trim());
      if (!res.ok) { toast(res.error, 'error'); return; }
      applySettings(res.settings);
      $('#settings-hint').textContent = '接口配置已保存到 .env。';
      toast('已保存');
    });
  }

  function bindModal() {
    $('#modal-close').addEventListener('click', closeModal);
    $('#modal').addEventListener('click', function (event) {
      if (event.target === $('#modal')) closeModal();
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !$('#modal').hidden) closeModal();
    });
  }

  async function init() {
    bindNav();
    bindGenerate();
    bindOverview();
    bindHistory();
    bindPool();
    bindIndex();
    bindExport();
    bindSettings();
    bindModal();

    api = await ready();
    await refreshSettings();
    addLog('界面已就绪，输入学习主题开始生成。');
    $('#topic').focus();
  }

  init();
})();
