// protobench snapshots - verifies a version snapshot directory before permanent removal.
// Reads window.ProtobenchConfig.versions. Only registry entries can reach the filesystem;
// the UI never accepts a path from the user.
(() => {
  'use strict';
  const requireMatch = (ok, message) => { if (!ok) throw new Error(message); };
  const t = (key, fallback) => {
    try {
      const api = window.ProtobenchI18n;
      const value = api && typeof api.t === 'function' ? api.t(key) : '';
      if (typeof value === 'string' && value && value !== key) return value;
    } catch { /* ignore */ }
    return fallback;
  };
  const changed = () => t('snapshotChanged', '版本清单或文件内容不一致，已停止。');
  const wrongRoot = () => t('snapshotWrongRoot', '目录不匹配，请选择当前打开的工作台目录。');
  const config = window.ProtobenchConfig;
  const registry = Array.isArray(config?.versions) ? config.versions : [];
  let folder = '';
  try {
    folder = decodeURIComponent(new URL('.', location.href).pathname.split('/').at(-2));
  } catch { folder = ''; }

  const validId = value => typeof value === 'string' && /^v[1-9][0-9]*$/.test(value);
  const valid = v => validId(v?.id) && registry.filter(x => x.id === v.id).length === 1;
  if (registry.length) requireMatch(registry.every(valid), t('snapshotInvalidId', '请使用唯一的 v 加数字版本号'));

  // showDirectoryPicker needs a secure context: file:// works in Edge/Chrome, and
  // http://127.0.0.1 / http://localhost are secure contexts per the spec.
  function canPickDirectory() {
    if (!window.showDirectoryPicker) return false;
    if (location.protocol === 'file:') return true;
    if (location.protocol !== 'http:' && location.protocol !== 'https:') return false;
    const host = location.hostname;
    return host === '127.0.0.1' || host === 'localhost' || host === '[::1]';
  }

  async function exists(dir, name) {
    for await (const key of dir.keys()) if (key === name) return true;
    return false;
  }

  // A byte-identical copy can have the same folder name. Only this document's
  // relative file URL must be able to load the one-time stylesheet we create.
  async function bind(dir, id) {
    const nonce = crypto.randomUUID();
    const name = 'pb-check-' + nonce + '.css';
    const css = ':root{--pb-check:' + 'n' + nonce + '}';
    requireMatch(!await exists(dir, name), changed());
    const handle = await dir.getFileHandle(name, { create: true });
    const link = document.createElement('link');
    let timer;
    let failed = false;
    try {
      requireMatch(!(await handle.getFile()).size, changed());
      const writer = await handle.createWritable();
      try { await writer.write(css); await writer.close(); }
      catch (error) { await writer.abort().catch(() => {}); throw error; }
      link.rel = 'stylesheet';
      link.href = 'versions/' + id + '/' + name;
      const ok = await new Promise(resolve => {
        link.onload = () => resolve(true);
        link.onerror = () => resolve(false);
        timer = setTimeout(() => resolve(false), 4000);
        document.head.append(link);
      });
      requireMatch(ok && getComputedStyle(document.documentElement).getPropertyValue('--pb-check').trim() === 'n' + nonce, wrongRoot());
    } catch (error) {
      failed = true;
      throw error;
    } finally {
      clearTimeout(timer);
      link.remove();
      try {
        const probe = await dir.getFileHandle(name);
        const content = await (await probe.getFile()).text();
        requireMatch(await handle.isSameEntry(probe) && (content === '' || content === css), changed());
        await dir.removeEntry(name);
        requireMatch(!await exists(dir, name), changed());
      } catch (error) {
        // Never mask the primary error thrown inside try: only report a
        // cleanup failure when the main verification succeeded.
        if (!failed) throw new Error(t('snapshotCleanupFail', '无法安全移除临时校验文件') + ' ' + name);
        void error;
      }
    }
  }

  const read = async handle => {
    const file = await handle.getFile();
    requireMatch(file.size > 0 && file.size < 8000000, changed());
    return new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer()).replaceAll('\r\n', '\n');
  };

  async function checkNames(dir, expected) {
    const names = [];
    for await (const [name, entry] of dir.entries()) {
      requireMatch(entry.kind === 'file' && expected.includes(name), t('snapshotExtraFile', '目录内有额外文件或子目录，已停止。'));
      names.push(name);
    }
    requireMatch(names.length === expected.length, changed());
  }

  // digest = SHA-256 of UTF-8 JSON.stringify([[name, LF-normalized text], ...]) in files order.
  async function inspect(dir, version) {
    const { files, digest } = version;
    await checkNames(dir, files);
    const entries = [];
    for (const name of files) {
      const handle = await dir.getFileHandle(name);
      const text = await read(handle);
      if (name === 'index.html') {
        requireMatch(text.includes('<meta name="protobench-version" content="' + version.id + '">'), changed());
      }
      entries.push({ name, handle, text });
    }
    const bytes = new TextEncoder().encode(JSON.stringify(entries.map(e => [e.name, e.text])));
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    requireMatch(Array.from(hash, b => b.toString(16).padStart(2, '0')).join('') === digest, changed());
    return entries;
  }

  function validate(version) {
    const { files, digest } = version;
    requireMatch(registry.includes(version) && valid(version) && /^[a-f0-9]{64}$/.test(digest) &&
      files.includes('index.html') && files.every(name => /^[a-z][a-z0-9_-]*[.](html|css|js)$/.test(name)) &&
      new Set(files).size === files.length, changed());
  }

  async function remove(version, retained, canRemove) {
    validate(version);
    validate(retained);
    const { files, id } = version;
    requireMatch(retained.id !== id, changed());
    requireMatch(canPickDirectory(), t('snapshotNeedLocal', '请用支持目录授权的 Edge 或 Chrome 在本地打开工作台。'));
    const guard = () => requireMatch(canRemove(), t('snapshotStateChanged', '版本状态已变化，请刷新后重试。'));
    guard();
    const root = await window.showDirectoryPicker({ mode: 'readwrite' });
    requireMatch(root.name === folder, wrongRoot());
    requireMatch(await root.queryPermission({ mode: 'readwrite' }) === 'granted', t('snapshotNoPerm', '没有目录读写权限。'));
    const entry = await read(await root.getFileHandle('index.html'));
    requireMatch(entry.includes('<meta name="protobench-shell" content="protobench-v1">'), wrongRoot());
    const parent = await root.getDirectoryHandle('versions');
    const dir = await parent.getDirectoryHandle(id);
    await inspect(dir, version);
    await bind(dir, id);
    const items = await inspect(dir, version);
    // An already loaded preview can survive deletion of its backing files.
    try {
      await inspect(await parent.getDirectoryHandle(retained.id), retained);
    } catch { throw new Error(t('snapshotRetainedBroken', '无法确认保留版') + ' ' + retained.id + ' ' + t('snapshotRetainedBrokenTail', '完整，未删除快照。')); }
    // Keep the entry page until last. Never remove a tree, even after a partial failure.
    items.push(items.splice(files.indexOf('index.html'), 1)[0]);
    let removed = 0;
    try {
      for (const item of items) {
        requireMatch(await dir.isSameEntry(await parent.getDirectoryHandle(id)), changed());
        await checkNames(dir, items.slice(removed).map(e => e.name));
        const handle = await dir.getFileHandle(item.name);
        requireMatch(await handle.isSameEntry(item.handle) && await read(handle) === item.text, changed());
        guard();
        await dir.removeEntry(item.name);
        removed++;
      }
      await checkNames(dir, []);
      requireMatch(await dir.isSameEntry(await parent.getDirectoryHandle(id)), changed());
      guard();
      await parent.removeEntry(id);
      requireMatch(!await exists(parent, id), changed());
    } catch (error) {
      if (removed) {
        const partial = new Error(t('snapshotPartial', '清理未完成，已移除') + ' ' + removed + '/' + files.length + ' ' + t('snapshotPartialTail', '个文件，请检查版本目录。'));
        partial.partialRemoval = true;
        throw partial;
      }
      throw error;
    }
  }

  window.ProtobenchSnapshots = { folder, canPickDirectory, remove };
})();
