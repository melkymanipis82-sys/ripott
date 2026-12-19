FLOW_ENGINE_JS = r"""
(() => {
  if (typeof window.__chdsAutoReportCleanup === 'function') {
    try { window.__chdsAutoReportCleanup(); } catch {}
  }

  const cfg = window.__CHDS_CONFIG__ || {
    targetMode: 'page',
    speedMode: 'turbo',
    initialReports: 0,
    initialLoops: 0,
    maxLoops: 0,
    autoStart: true
  };
  const HIGHLIGHT_CLICKS = false;
  const IS_MOBILE = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent);
  const CELEBRITY_TARGET_URL = 'https://www.facebook.com/MetaPH';

  const SPEED_PRESETS = {
    turbo: {
      poll: IS_MOBILE ? 60 : 45,
      domDebounce: IS_MOBILE ? 30 : 20,
      afterMenu: IS_MOBILE ? 60 : 40,
      afterStep: IS_MOBILE ? 60 : 40,
      afterAction: IS_MOBILE ? 90 : 65,
      afterDone: IS_MOBILE ? 50 : 35,
      afterInput: IS_MOBILE ? 160 : 110,
      betweenReports: IS_MOBILE ? 180 : 120,
      betweenLoops: IS_MOBILE ? 500 : 350,
      scrollInterval: IS_MOBILE ? 150 : 120,
      scrollStep: 380,
      metaConfirmWait: IS_MOBILE ? 450 : 350,
      metaRetypeDelay: 1800,
      stepTimeout: IS_MOBILE ? 15000 : 12000,
      optionalConfirmTicks: 2
    }
  };

  const getSpeed = () => SPEED_PRESETS.turbo;

  const emitEvent = (payload) => {
    try {
      if (typeof window.__chdsPyEvent === 'function') {
        window.__chdsPyEvent(payload);
      }
    } catch {}
  };

  const normalizeText = (str) =>
    (str || '')
      .replace(/[\u200B-\u200D\uFEFF]/g, '')
      .replace(/\s+/g, ' ')
      .trim()
      .toLowerCase()
      .replace(/[’‘`]/g, "'")
      .replace(/[“”]/g, '"')
      .replace(/\.+$/, '');

  const toNormalizedSet = (arr) => new Set((arr || []).map(normalizeText).filter(Boolean));

  const DIE_TITLE_INDICATORS = [
    "content isn't available",
    "this page isn't available",
    'page not found',
    "this content isn't available right now"
  ].map(normalizeText);

  const DIE_PAGE_TEXT_INDICATORS = [
    'sorry, something went wrong',
    "we're sorry, there's a technical problem with this feature",
    "we're working on getting it fixed",
    "this content isn't available right now",
    "this page isn't available",
    "content isn't available"
  ].map(normalizeText);

  const PAGE_INPUT_LABELS_SET = toNormalizedSet([
    'Facebook Page name or URL', 'Search for a Page', 'Search by name or URL', 'Type a name'
  ]);

  const IGNORED_OPTION_TEXTS = new Set([
    'close', 'clear', 'remove', 'back', 'cancel', 'next', 'submit', 'done',
    'search', 'loading', 'no results', 'no results found'
  ]);

  const CLOSE_LABELS_SET = toNormalizedSet(['Close', '閉じる']);

  const KEYWORDS = {
    menu: ['Profile settings see more options', 'See options', 'More'],
    reportPage: ['Report Page', 'プロフィールを報告'],
    reportProfile: ['Report profile', 'プロフィールを報告'],
    somethingAboutPage: ['Something about this Page'],
    somethingAboutProfile: ['Something about this profile'],
    fakePage: ['Fake Page'],
    fakeProfile: ['Fake profile'],
    notRealPerson: ["They're not a real person", 'Not a real person'],
    me: ['Me'],
    celebrity: ['A celebrity or public figure', 'Celebrity or public figure', 'A celebrity'],
    under18: ['Problem involving someone under 18'],
    physicalAbuse: ['Physical abuse'],
    bullyingOrHarassment: ['Bullying or harassment'],
    violent: ['Violent, hateful or disturbing content'],
    credibleThreat: ['Credible threat to safety', 'Credible threat'],
    terrorism: ['Seems like terrorism', 'Terrorism'],
    scamFraud: ['Scam, fraud or false information'],
    fraudOrScam: ['Fraud or scam'],
    falseInfo: ['Sharing false information'],
    spam: ['Spam'],
    somethingElse: ['Something else'],
    restrictedItems: ['Selling or promoting restricted items', 'Sale of regulated goods'],
    drugs: ['Drugs'],
    addictiveDrugs: ['Highly addictive drugs like cocaine, heroin or fentanyl', 'Highly addictive drugs'],
    weapons: ['Weapons'],
    alcohol: ['Alcohol'],
    tobacco: ['Tobacco'],
    gambling: ['Gambling'],
    animals: ['Animals'],
    nudeThreatUnder18: ['Threatening to share my nude images'],
    sexualExploitationUnder18: ['Seems like sexual exploitation'],
    adultContent: ['Adult content'],
    adultProstitution: ['Seems like prostitution'],
    submit: ['Submit', 'Send'],
    next: ['Next'],
    done: ['Done']
  };

  const KEYWORD_SETS = Object.fromEntries(
    Object.entries(KEYWORDS).map(([key, list]) => [key, toNormalizedSet(list)])
  );

  const CATEGORY_SCREEN_MARKERS_SET = toNormalizedSet([
    ...KEYWORDS.fakePage, ...KEYWORDS.fakeProfile, ...KEYWORDS.under18,
    ...KEYWORDS.violent, ...KEYWORDS.scamFraud, ...KEYWORDS.adultContent,
    ...KEYWORDS.restrictedItems, ...KEYWORDS.somethingElse
  ]);

  const enrichStep = (step) => {
    if (step.keywordSet instanceof Set) return step;
    if (step.keywords && step.keywords.length) {
      const set = toNormalizedSet(step.keywords);
      let maxLen = 0;
      for (const kw of set) if (kw.length > maxLen) maxLen = kw.length;
      return { ...step, keywordSet: set, maxKeywordLen: maxLen };
    }
    return step;
  };

  const makeSteps = (targetMode, categorySteps, includeSubmitAndNext = true) => {
    const isPage = targetMode === 'page';
    const steps = [
      { name: 'Menu (3 dots)', special: 'menu', scope: 'document' },
      { name: isPage ? 'Report Page' : 'Report profile', keywords: isPage ? KEYWORDS.reportPage : KEYWORDS.reportProfile, scope: 'dropdown' },
      { name: isPage ? 'Something about this Page' : 'Something about this profile', keywords: isPage ? KEYWORDS.somethingAboutPage : KEYWORDS.somethingAboutProfile, optional: true, isSomethingAbout: true, scope: 'dialog' },
      ...categorySteps.map((s) => ({ scope: 'dialog', ...s }))
    ];
    if (includeSubmitAndNext) {
      steps.push(
        { name: 'Submit', keywords: KEYWORDS.submit, action: true, canAdvanceToDone: true, scope: 'dialog' },
        { name: 'Next', keywords: KEYWORDS.next, action: true, optional: true, scope: 'dialog' }
      );
    } else {
      steps.push({ name: 'Next', keywords: KEYWORDS.next, action: true, optional: true, scope: 'dialog' });
    }
    steps.push({ name: 'Done', keywords: KEYWORDS.done, action: true, done: true, scope: 'dialog' });
    return steps.map(enrichStep);
  };

  const buildFlowsForMode = (mode) => {
    const isPage = mode === 'page';
    const fakeLabel = isPage ? 'Fake Page' : 'Fake profile';
    const fakeKeywords = isPage ? KEYWORDS.fakePage : KEYWORDS.fakeProfile;
    return [
      { name: 'Scam - Fraud or scam', steps: makeSteps(mode, [{ name: 'Scam, fraud', keywords: KEYWORDS.scamFraud, scrollable: true }, { name: 'Fraud or scam', keywords: KEYWORDS.fraudOrScam, scrollable: true }]) },
      { name: 'Scam - Sharing false information', steps: makeSteps(mode, [{ name: 'Scam, fraud', keywords: KEYWORDS.scamFraud, scrollable: true }, { name: 'Sharing false information', keywords: KEYWORDS.falseInfo, scrollable: true }], false) },
      { name: 'Scam - Spam', steps: makeSteps(mode, [{ name: 'Scam, fraud', keywords: KEYWORDS.scamFraud, scrollable: true }, { name: 'Spam', keywords: KEYWORDS.spam, scrollable: true }], false) },
      { name: 'Violent - Credible threat to safety', steps: makeSteps(mode, [{ name: 'Violent, hateful content', keywords: KEYWORDS.violent, scrollable: true }, { name: 'Credible threat to safety', keywords: KEYWORDS.credibleThreat, scrollable: true }]) },
      { name: 'Violent - Seems like terrorism', steps: makeSteps(mode, [{ name: 'Violent, hateful content', keywords: KEYWORDS.violent, scrollable: true }, { name: 'Seems like terrorism', keywords: KEYWORDS.terrorism, scrollable: true }]) },
      { name: 'Fake - Not a real person', steps: makeSteps(mode, [{ name: fakeLabel, keywords: fakeKeywords }, { name: "They're not a real person", keywords: KEYWORDS.notRealPerson }]) },
      { name: 'Fake - Me', steps: makeSteps(mode, [{ name: fakeLabel, keywords: fakeKeywords }, { name: 'Me', keywords: KEYWORDS.me }]) },
      { name: 'Fake - Celebrity or public figure', steps: makeSteps(mode, [{ name: fakeLabel, keywords: fakeKeywords }, { name: 'A celebrity or public figure', keywords: KEYWORDS.celebrity, scrollable: true }, { name: 'Type MetaPH URL', inputData: CELEBRITY_TARGET_URL, special: 'input' }, { name: 'Select MetaPH', inputData: CELEBRITY_TARGET_URL, special: 'meta' }, { name: 'Next', keywords: KEYWORDS.next, action: true, optional: true }]) },
      { name: 'Under 18 - Physical abuse', steps: makeSteps(mode, [{ name: 'Problem involving someone under 18', keywords: KEYWORDS.under18, scrollable: true }, { name: 'Physical abuse', keywords: KEYWORDS.physicalAbuse, scrollable: true }]) },
      { name: 'Under 18 - Bullying or harassment', steps: makeSteps(mode, [{ name: 'Problem involving someone under 18', keywords: KEYWORDS.under18, scrollable: true }, { name: 'Bullying or harassment', keywords: KEYWORDS.bullyingOrHarassment, scrollable: true }]) },
      { name: 'Something else', steps: makeSteps(mode, [{ name: 'Something else', keywords: KEYWORDS.somethingElse, scrollable: true }], false) },
      { name: 'Restricted - Highly addictive drugs', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Drugs', keywords: KEYWORDS.drugs, scrollable: true }, { name: 'Highly addictive drugs like cocaine, heroin or fentanyl', keywords: KEYWORDS.addictiveDrugs, scrollable: true }]) },
      { name: 'Restricted - Weapons', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Weapons', keywords: KEYWORDS.weapons, scrollable: true }]) },
      { name: 'Restricted - Alcohol', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Alcohol', keywords: KEYWORDS.alcohol, scrollable: true }]) },
      { name: 'Restricted - Tobacco', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Tobacco', keywords: KEYWORDS.tobacco, scrollable: true }]) },
      { name: 'Restricted - Gambling', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Gambling', keywords: KEYWORDS.gambling, scrollable: true }]) },
      { name: 'Restricted - Animals', steps: makeSteps(mode, [{ name: 'Selling or promoting restricted items', keywords: KEYWORDS.restrictedItems, scrollable: true }, { name: 'Animals', keywords: KEYWORDS.animals, scrollable: true }]) },
      { name: 'Under 18 - Threatening nude images', steps: makeSteps(mode, [{ name: 'Problem involving someone under 18', keywords: KEYWORDS.under18, scrollable: true }, { name: 'Threatening to share my nude images', keywords: KEYWORDS.nudeThreatUnder18, scrollable: true }]) },
      { name: 'Under 18 - Sexual exploitation', steps: makeSteps(mode, [{ name: 'Problem involving someone under 18', keywords: KEYWORDS.under18, scrollable: true }, { name: 'Seems like sexual exploitation', keywords: KEYWORDS.sexualExploitationUnder18, scrollable: true }]) },
      { name: 'Adult - Prostitution', steps: makeSteps(mode, [{ name: 'Adult content', keywords: KEYWORDS.adultContent, scrollable: true }, { name: 'Seems like prostitution', keywords: KEYWORDS.adultProstitution, scrollable: true }]) }
    ];
  };

  let dieCheckInterval = null;
  let domObserver = null;
  let domWakeTimer = null;
  let lastDieCheckTs = 0;
  let lastDieResult = null;
  let isRunning = false;
  let isStopped = false;
  let dieTriggered = false;
  let sessionToken = 0;
  let totalReports = Math.max(0, Number(cfg.initialReports) || 0);
  let loopCount = Math.max(0, Number(cfg.initialLoops) || 0);
  let maxLoopsLimit = Math.max(0, Number(cfg.maxLoops) || 0);

  const activeSleepResolvers = new Set();
  const domWaitResolvers = new Set();
  const scrollableCache = new WeakMap();

  const isSessionAlive = (activeSession) => !isStopped && !dieTriggered && sessionToken === activeSession;

  const wakeAllWaiters = () => {
    for (const r of [...activeSleepResolvers]) { activeSleepResolvers.delete(r); r(); }
    for (const r of [...domWaitResolvers]) { domWaitResolvers.delete(r); r(); }
  };

  const wakeDomWaiters = () => {
    for (const r of [...domWaitResolvers]) { domWaitResolvers.delete(r); r(); }
  };

  const sleep = (ms, activeSession = null) => {
    if (ms <= 0) return Promise.resolve();
    if (activeSession !== null && !isSessionAlive(activeSession)) return Promise.resolve();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        activeSleepResolvers.delete(finish);
        resolve();
      };
      const timer = setTimeout(finish, ms);
      activeSleepResolvers.add(finish);
    });
  };

  const waitNextTick = (maxMs, activeSession) => {
    if (!isSessionAlive(activeSession)) return Promise.resolve();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        domWaitResolvers.delete(finish);
        activeSleepResolvers.delete(finish);
        resolve();
      };
      const timer = setTimeout(finish, maxMs);
      domWaitResolvers.add(finish);
      activeSleepResolvers.add(finish);
    });
  };

  function isElementVisible(el) {
    if (!el || !el.isConnected) return false;
    if (el.closest('[aria-hidden="true"]')) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = window.getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden' && parseFloat(style.opacity) !== 0;
  }

  function isElementDisabled(el) {
    return !el || Boolean(el.closest('[aria-disabled="true"], [disabled]'));
  }

  function resolveClickableTarget(el, root) {
    let curr = el;
    while (curr && curr !== document.body && curr !== document.documentElement) {
      if (root !== document && !root.contains(curr)) break;
      if (window.getComputedStyle(curr).pointerEvents !== 'none') return curr;
      curr = curr.parentElement;
    }
    return el;
  }

  function getVisibleContainersOrdered(selector) {
    const raw = document.querySelectorAll(selector);
    if (!raw.length) return [];
    const visible = [];
    for (let i = 0; i < raw.length; i++) if (isElementVisible(raw[i])) visible.push(raw[i]);
    if (visible.length <= 1) return visible;
    return visible
      .map((node, index) => {
        const z = parseInt(window.getComputedStyle(node).zIndex, 10);
        return { node, index, z: Number.isNaN(z) ? 0 : z };
      })
      .sort((a, b) => (b.z !== a.z ? b.z - a.z : b.index - a.index))
      .map((item) => item.node);
  }

  function getTopmostVisibleContainer(selector) {
    const ordered = getVisibleContainersOrdered(selector);
    return ordered.length > 0 ? ordered[0] : null;
  }

  function getActiveScopes(scopeType) {
    if (scopeType === 'document') return [document];
    if (scopeType === 'dropdown') {
      const menus = getVisibleContainersOrdered('[role="menu"], [role="listbox"]');
      return menus.length > 0 ? menus : getVisibleContainersOrdered('[role="dialog"]');
    }
    if (scopeType === 'dialog') return getVisibleContainersOrdered('[role="dialog"]');
    return [document];
  }

  const LOADING_SELECTOR = '[role="progressbar"], [aria-busy="true"], img[src*="loading"], i[class*="loading"]';

  function hasVisibleLoaderIn(root) {
    if (!root) return false;
    const nodes = root.querySelectorAll(LOADING_SELECTOR);
    for (let i = 0; i < nodes.length; i++) if (isElementVisible(nodes[i])) return true;
    return false;
  }

  function isContainerLoadingOrBlank(container) {
    if (!container || !isElementVisible(container)) return true;
    if (hasVisibleLoaderIn(container)) return true;
    return (container.textContent || '').trim().length < 2;
  }

  function isScopeLoadingOrBlank(scopeType) {
    if (scopeType === 'document') return !document.body || (document.body.textContent || '').trim().length < 2;
    const scopes = getActiveScopes(scopeType);
    if (!scopes.length) return true;
    for (let i = 0; i < scopes.length; i++) if (!isContainerLoadingOrBlank(scopes[i])) return false;
    return true;
  }

  function getScrollablesForDialog(dialog) {
    const cached = scrollableCache.get(dialog);
    if (cached && cached.length > 0) {
      const stillValid = cached.filter((el) => el.isConnected && el.scrollHeight > el.clientHeight + 10);
      if (stillValid.length > 0) return stillValid;
    }
    const found = [];
    const nodes = [dialog, ...dialog.querySelectorAll('div')];
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      if (el.scrollHeight > el.clientHeight + 10 && isElementVisible(el)) {
        if (/(auto|scroll)/.test(window.getComputedStyle(el).overflowY)) found.push(el);
      }
    }
    if (found.length > 0) scrollableCache.set(dialog, found);
    return found;
  }

  function scrollActiveDialog(stepPx = 380) {
    const dialogs = getVisibleContainersOrdered('[role="dialog"]');
    for (let i = 0; i < dialogs.length; i++) {
      const scrollables = getScrollablesForDialog(dialogs[i]);
      if (scrollables.length > 0) {
        let moved = false;
        for (let j = 0; j < scrollables.length; j++) {
          const sc = scrollables[j];
          const prevTop = sc.scrollTop;
          sc.scrollTop = Math.min(sc.scrollHeight, sc.scrollTop + stepPx);
          if (sc.scrollTop > prevTop + 2) moved = true;
        }
        return moved;
      }
    }
    return false;
  }

  function resetActiveDialogScroll() {
    const dialogs = getVisibleContainersOrdered('[role="dialog"]');
    for (let i = 0; i < dialogs.length; i++) {
      const scrollables = getScrollablesForDialog(dialogs[i]);
      for (let j = 0; j < scrollables.length; j++) scrollables[j].scrollTop = 0;
    }
  }

  function simulateClick(el, highlight = HIGHLIGHT_CLICKS, shouldFocus = true) {
    if (!el || !isElementVisible(el) || isElementDisabled(el)) return false;
    const rectBefore = el.getBoundingClientRect();
    if (rectBefore.top < 0 || rectBefore.bottom > window.innerHeight || rectBefore.left < 0 || rectBefore.right > window.innerWidth) {
      try { el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); }
      catch { el.scrollIntoView({ block: 'center' }); }
    }
    const rect = el.getBoundingClientRect();
    const clientX = rect.left + rect.width / 2;
    const clientY = rect.top + rect.height / 2;
    if (shouldFocus && typeof el.focus === 'function') {
      try { el.focus({ preventScroll: true }); } catch { el.focus(); }
    }
    const commonOpts = { bubbles: true, cancelable: true, composed: true, view: window, clientX, clientY, button: 0, buttons: 1 };
    try {
      if (typeof PointerEvent === 'function') {
        el.dispatchEvent(new PointerEvent('pointerdown', { ...commonOpts, pointerId: 1, pointerType: IS_MOBILE ? 'touch' : 'mouse', isPrimary: true }));
      }
      el.dispatchEvent(new MouseEvent('mousedown', commonOpts));
      if (typeof PointerEvent === 'function') {
        el.dispatchEvent(new PointerEvent('pointerup', { ...commonOpts, buttons: 0, pointerId: 1, pointerType: IS_MOBILE ? 'touch' : 'mouse', isPrimary: true }));
      }
      el.dispatchEvent(new MouseEvent('mouseup', { ...commonOpts, buttons: 0 }));
      if (shouldFocus && typeof el.click === 'function') el.click();
      else el.dispatchEvent(new MouseEvent('click', { ...commonOpts, buttons: 0 }));
    } catch {
      if (typeof el.click === 'function') el.click();
    }
    return true;
  }

  const INTERACTIVE_SELECTOR = 'button, [role="button"], [role="menuitem"], [role="option"], [role="radio"], label, a[href], [tabindex="0"]';

  function getMaxLen(set) {
    let max = 0;
    for (const s of set) if (s.length > max) max = s.length;
    return max;
  }

  function findExactInRoot(root, normalizedSet, actionOnly, maxKeywordLen = 0) {
    const lenLimit = (maxKeywordLen || getMaxLen(normalizedSet)) + 32;
    const candidates = root.querySelectorAll(actionOnly ? `${INTERACTIVE_SELECTOR}, span` : `${INTERACTIVE_SELECTOR}, span, li, p, div`);
    const interactiveMatches = [];
    const fallbackMatches = [];

    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      const raw = el.textContent;
      if (!raw || raw.length > lenLimit) continue;
      const text = normalizeText(raw);
      if (!text || !normalizedSet.has(text) || !isElementVisible(el)) continue;

      let hasMatchingChild = false;
      for (let c = 0; c < el.children.length; c++) {
        if (normalizeText(el.children[c].textContent || '') === text && isElementVisible(el.children[c])) {
          hasMatchingChild = true;
          break;
        }
      }
      if (hasMatchingChild) continue;

      const closestInteractive = el.closest(INTERACTIVE_SELECTOR);
      if (closestInteractive && isElementVisible(closestInteractive) && !isElementDisabled(closestInteractive) && (root === document || root.contains(closestInteractive))) {
        const chosen = closestInteractive.getBoundingClientRect().height > 200 ? el : closestInteractive;
        const finalTarget = resolveClickableTarget(chosen, root);
        if (finalTarget && isElementVisible(finalTarget) && !isElementDisabled(finalTarget)) {
          interactiveMatches.push(finalTarget);
          continue;
        }
      }

      if (!actionOnly) {
        const finalTarget = resolveClickableTarget(el, root);
        if (finalTarget && isElementVisible(finalTarget) && !isElementDisabled(finalTarget)) fallbackMatches.push(finalTarget);
      }
    }

    if (interactiveMatches.length > 0) {
      const unique = [...new Set(interactiveMatches)];
      return unique[unique.length - 1];
    }
    if (fallbackMatches.length > 0) {
      const unique = [...new Set(fallbackMatches)];
      return unique[unique.length - 1];
    }
    return null;
  }

  function findExactVisibleElement(keywordsOrSet, scopeType = 'dialog', actionOnly = false, maxKeywordLen = 0) {
    const normalizedSet = keywordsOrSet instanceof Set
      ? keywordsOrSet
      : Array.isArray(keywordsOrSet) && keywordsOrSet.length
      ? toNormalizedSet(keywordsOrSet)
      : null;
    if (!normalizedSet || !normalizedSet.size) return null;
    const roots = getActiveScopes(scopeType);
    for (let i = 0; i < roots.length; i++) {
      const match = findExactInRoot(roots[i], normalizedSet, actionOnly, maxKeywordLen);
      if (match) return match;
    }
    return null;
  }

  function findProfileMenuButton() {
    const normalizedLabels = KEYWORD_SETS.menu;
    const candidates = document.querySelectorAll('[aria-label]');
    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      const ariaLabel = normalizeText(el.getAttribute('aria-label') || '');
      if (!ariaLabel || !normalizedLabels.has(ariaLabel)) continue;
      if (el.closest('[role="dialog"]') || !isElementVisible(el) || isElementDisabled(el)) continue;
      return resolveClickableTarget(el.closest('button, [role="button"]') || el, document);
    }
    return null;
  }

  function findPageInputElement() {
    const dialogs = getActiveScopes('dialog');
    for (let i = 0; i < dialogs.length; i++) {
      const root = dialogs[i];
      const inputs = root.querySelectorAll('input, textarea');
      for (let j = 0; j < inputs.length; j++) {
        const input = inputs[j];
        const ariaLabel = normalizeText(input.getAttribute('aria-label') || '');
        const placeholder = normalizeText(input.getAttribute('placeholder') || '');
        if ((PAGE_INPUT_LABELS_SET.has(ariaLabel) || PAGE_INPUT_LABELS_SET.has(placeholder)) && isElementVisible(input) && !isElementDisabled(input)) return input;
      }
      const fallbackInput = root.querySelector('input[role="combobox"], input[type="search"], input[type="text"], input:not([type])');
      if (fallbackInput && isElementVisible(fallbackInput) && !isElementDisabled(fallbackInput)) return fallbackInput;
    }
    return null;
  }

  function setReactInputValue(inputEl, value) {
    if (!inputEl || !isElementVisible(inputEl) || isElementDisabled(inputEl)) return false;
    try { inputEl.focus({ preventScroll: true }); } catch { inputEl.focus(); }
    const lastValue = inputEl.value;
    const proto = inputEl.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const nativeSetter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (nativeSetter) nativeSetter.call(inputEl, value);
    else inputEl.value = value;
    if (inputEl._valueTracker) inputEl._valueTracker.setValue(lastValue);
    try { inputEl.dispatchEvent(new InputEvent('input', { bubbles: true, cancelable: true, data: value, inputType: 'insertText' })); }
    catch { inputEl.dispatchEvent(new Event('input', { bubbles: true })); }
    inputEl.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  }

  function getTypeaheadContainers(inputEl) {
    const containers = [];
    const seen = new Set();
    const addIfValid = (node) => {
      if (!node || seen.has(node) || !isElementVisible(node)) return;
      seen.add(node);
      containers.push(node);
    };
    if (inputEl && inputEl.isConnected) {
      for (const attr of [inputEl.getAttribute('aria-controls'), inputEl.getAttribute('aria-owns')]) {
        if (!attr) continue;
        for (const id of attr.split(/\s+/)) if (id) addIfValid(document.getElementById(id));
      }
    }
    for (const lb of getVisibleContainersOrdered('[role="listbox"], ul[role="listbox"]')) addIfValid(lb);
    return containers;
  }

  function isValidTypeaheadCandidate(el, inputEl) {
    if (!el || !isElementVisible(el) || isElementDisabled(el)) return false;
    if (inputEl && (el === inputEl || el.contains(inputEl))) return false;
    if (el.querySelector('input, textarea')) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width < 60 || rect.height < 24 || rect.height > 140) return false;
    const aria = normalizeText(el.getAttribute('aria-label') || '');
    const txt = normalizeText(el.textContent || '');
    if (!txt && !el.querySelector('img, image')) return false;
    return !(IGNORED_OPTION_TEXTS.has(aria) || IGNORED_OPTION_TEXTS.has(txt));
  }

  function pickFirstOrderedCandidate(elements, inputEl, root) {
    const valid = [];
    for (let i = 0; i < elements.length; i++) {
      const el = elements[i];
      if (!isValidTypeaheadCandidate(el, inputEl)) continue;
      const target = resolveClickableTarget(el, root);
      if (!isValidTypeaheadCandidate(target, inputEl)) continue;
      valid.push({ el: target, top: target.getBoundingClientRect().top, text: normalizeText(target.textContent || '') });
    }
    if (!valid.length) return null;
    valid.sort((a, b) => a.top - b.top);
    const metaMatch = valid.find((item) => item.text.includes('metaph') || item.text.includes('meta philippines')) || valid.find((item) => item.text.includes('meta'));
    return (metaMatch || valid[0]).el;
  }

  function findFirstTypeaheadOption(inputEl) {
    const containers = getTypeaheadContainers(inputEl);
    for (const container of containers) {
      const matchedRole = pickFirstOrderedCandidate(container.querySelectorAll('[role="option"]'), inputEl, container);
      if (matchedRole) return matchedRole;
      const matchedRow = pickFirstOrderedCandidate(container.querySelectorAll('li, [role="button"], button, a[href], [tabindex="0"], [tabindex="-1"]'), inputEl, container);
      if (matchedRow) return matchedRow;
    }
    return null;
  }

  function isTypeaheadSelectionConfirmed(inputEl, clickedOption) {
    if (findExactVisibleElement(KEYWORD_SETS.next, 'dialog', true)) return true;
    if (findExactVisibleElement(KEYWORD_SETS.submit, 'dialog', true)) return true;
    if (inputEl && (!inputEl.isConnected || !isElementVisible(inputEl))) return true;
    if (clickedOption && (!clickedOption.isConnected || !isElementVisible(clickedOption)) && !findFirstTypeaheadOption(inputEl)) return true;
    return false;
  }

  async function waitForTypeaheadConfirmation(inputEl, optionEl, maxWaitMs, activeSession) {
    const deadline = Date.now() + maxWaitMs;
    while (Date.now() < deadline && isSessionAlive(activeSession)) {
      if (checkAndHandleDie()) return false;
      if (isTypeaheadSelectionConfirmed(inputEl, optionEl)) return true;
      await waitNextTick(getSpeed().poll, activeSession);
    }
    return isTypeaheadSelectionConfirmed(inputEl, optionEl);
  }

  async function runInputStep(step, activeSession) {
    const deadline = Date.now() + getSpeed().stepTimeout;
    while (isSessionAlive(activeSession)) {
      if (checkAndHandleDie()) return false;
      if (Date.now() > deadline) return 'timeout';
      const inputEl = findPageInputElement();
      if (inputEl) {
        simulateClick(inputEl, false, true);
        await sleep(50, activeSession);
        if (setReactInputValue(inputEl, step.inputData)) {
          await sleep(getSpeed().afterInput, activeSession);
          return true;
        }
      }
      await waitNextTick(getSpeed().poll, activeSession);
    }
    return false;
  }

  async function runMetaSelectStep(step, activeSession) {
    const baseUrl = (step.inputData || CELEBRITY_TARGET_URL).replace(/\/+$/, '');
    const startTs = Date.now();
    let lastRetypeTs = startTs;
    let toggleSlash = true;
    let clickAttempts = 0;
    const deadline = startTs + getSpeed().stepTimeout;

    while (isSessionAlive(activeSession)) {
      if (checkAndHandleDie()) return false;
      if (Date.now() > deadline) return 'timeout';
      const speed = getSpeed();
      const inputEl = findPageInputElement();
      const optionEl = findFirstTypeaheadOption(inputEl);
      if (optionEl) {
        clickAttempts++;
        simulateClick(optionEl, HIGHLIGHT_CLICKS, false);
        if (await waitForTypeaheadConfirmation(inputEl, optionEl, speed.metaConfirmWait, activeSession)) return true;
        if (clickAttempts >= 2 && inputEl && isElementVisible(inputEl)) {
          inputEl.focus();
          inputEl.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
          await sleep(90, activeSession);
          inputEl.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
          if (await waitForTypeaheadConfirmation(inputEl, optionEl, speed.metaConfirmWait, activeSession)) return true;
        }
      } else if (Date.now() - lastRetypeTs >= speed.metaRetypeDelay && inputEl && isElementVisible(inputEl)) {
        setReactInputValue(inputEl, toggleSlash ? `${baseUrl}/` : baseUrl);
        toggleSlash = !toggleSlash;
        lastRetypeTs = Date.now();
      }
      await waitNextTick(speed.poll, activeSession);
    }
    return false;
  }

  function matchDieIndicator(rawText) {
    if (!rawText) return null;
    const text = normalizeText(rawText);
    if (!text) return null;
    for (let i = 0; i < DIE_PAGE_TEXT_INDICATORS.length; i++) {
      if (text.includes(DIE_PAGE_TEXT_INDICATORS[i])) return DIE_PAGE_TEXT_INDICATORS[i];
    }
    return null;
  }

  function detectDieState() {
    const title = normalizeText(document.title || '');
    for (let i = 0; i < DIE_TITLE_INDICATORS.length; i++) {
      if (title.includes(DIE_TITLE_INDICATORS[i])) return DIE_TITLE_INDICATORS[i];
    }
    for (const selector of ['[role="dialog"], [role="alertdialog"], [role="alert"]', 'h1, h2, h3, [role="heading"]', '[role="main"]']) {
      const nodes = document.querySelectorAll(selector);
      for (let i = 0; i < nodes.length; i++) {
        const node = nodes[i];
        if (!isElementVisible(node)) continue;
        const txt = node.innerText || node.textContent || '';
        if (txt.length > 4000) continue;
        const matched = matchDieIndicator(txt);
        if (matched) return matched;
      }
    }
    return null;
  }

  function stopObservers() {
    if (dieCheckInterval) { clearInterval(dieCheckInterval); dieCheckInterval = null; }
    if (domObserver) { domObserver.disconnect(); domObserver = null; }
    if (domWakeTimer) { clearTimeout(domWakeTimer); domWakeTimer = null; }
  }

  function triggerDieStop(reason) {
    if (dieTriggered) return true;
    dieTriggered = true;
    isStopped = true;
    isRunning = false;
    sessionToken++;
    wakeAllWaiters();
    stopObservers();
    emitEvent({ type: 'dead', reason: reason || 'unavailable', reports: totalReports, loops: loopCount });
    return true;
  }

  function checkAndHandleDie(force = false) {
    if (dieTriggered) return true;
    const now = Date.now();
    if (!force && now - lastDieCheckTs < 220) return Boolean(lastDieResult);
    lastDieCheckTs = now;
    lastDieResult = detectDieState();
    if (lastDieResult) return triggerDieStop(lastDieResult);
    return false;
  }

  function startObservers() {
    stopObservers();
    lastDieCheckTs = 0;
    lastDieResult = null;
    if (checkAndHandleDie(true)) return;
    dieCheckInterval = setInterval(() => {
      if (!isRunning || isStopped) { stopObservers(); return; }
      checkAndHandleDie(true);
    }, 350);
    if (typeof MutationObserver === 'function' && document.body) {
      domObserver = new MutationObserver(() => {
        if (!isRunning || isStopped) { stopObservers(); return; }
        if (!domWakeTimer) {
          domWakeTimer = setTimeout(() => {
            domWakeTimer = null;
            if (!isRunning || isStopped) return;
            checkAndHandleDie(false);
            wakeDomWaiters();
          }, getSpeed().domDebounce);
        }
      });
      domObserver.observe(document.body, { childList: true, subtree: true, attributes: true });
    }
  }

  function locateStepElement(step) {
    if (!step) return null;
    if (step.special === 'menu') return findProfileMenuButton();
    if (step.special === 'input') return findPageInputElement();
    return findExactVisibleElement(step.keywordSet || step.keywords, step.scope || 'dialog', Boolean(step.action), step.maxKeywordLen || 0);
  }

  function isAlreadyPastStep(step, nextStep) {
    if (step.optional) {
      if (nextStep && !nextStep.special && locateStepElement(nextStep)) return true;
      if (step.isSomethingAbout && findExactVisibleElement(CATEGORY_SCREEN_MARKERS_SET, 'dialog', false)) return true;
    }
    if (step.canAdvanceToDone && findExactVisibleElement(KEYWORD_SETS.done, 'dialog', true)) return true;
    return false;
  }

  async function closeStuckDialogs(activeSession) {
    for (let attempt = 0; attempt < 3 && isSessionAlive(activeSession); attempt++) {
      const dialog = getTopmostVisibleContainer('[role="dialog"]');
      if (!dialog) return;
      const closeBtn = findExactInRoot(dialog, CLOSE_LABELS_SET, true, 16);
      if (closeBtn) simulateClick(closeBtn, false, true);
      else document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await sleep(250, activeSession);
    }
  }

  async function waitForStepTarget(step, nextStep, activeSession) {
    let lastScrollTime = 0;
    let loadedSince = 0;
    let nextVisibleStreak = 0;
    let atBottomStreak = 0;
    const startTs = Date.now();
    while (isSessionAlive(activeSession)) {
      if (checkAndHandleDie()) return null;
      const el = locateStepElement(step);
      if (el) return { element: el };
      const speed = getSpeed();
      if (isScopeLoadingOrBlank(step.scope || 'dialog')) {
        loadedSince = 0;
        if (Date.now() - startTs > speed.stepTimeout + 5000) return { timedOut: true };
        await waitNextTick(speed.poll, activeSession);
        continue;
      }
      if (!loadedSince) loadedSince = Date.now();
      if (Date.now() - loadedSince > speed.stepTimeout) return { timedOut: true };
      if (step.optional || step.canAdvanceToDone) {
        if (isAlreadyPastStep(step, nextStep)) {
          nextVisibleStreak++;
          if (nextVisibleStreak >= speed.optionalConfirmTicks) return { proceedToNext: true };
        } else nextVisibleStreak = 0;
      }
      if (step.scrollable && Date.now() - loadedSince >= 140) {
        const now = Date.now();
        if (now - lastScrollTime >= speed.scrollInterval) {
          lastScrollTime = now;
          if (!scrollActiveDialog(speed.scrollStep)) {
            atBottomStreak++;
            if (atBottomStreak >= 2) { resetActiveDialogScroll(); atBottomStreak = 0; }
          } else atBottomStreak = 0;
          continue;
        }
      }
      await waitNextTick(speed.poll, activeSession);
    }
    return null;
  }

  async function waitForPostClickTransition(step, nextStep, clickedEl, activeSession) {
    const speed = getSpeed();
    if (step.special === 'menu') { await sleep(speed.afterMenu, activeSession); return; }
    if (step.done) { await sleep(speed.afterDone, activeSession); return; }
    if (step.action) { await sleep(speed.afterAction, activeSession); return; }
    await sleep(speed.afterStep, activeSession);
  }

  async function runReportFlow(flow, activeSession) {
    for (let i = 0; i < flow.steps.length; i++) {
      if (!isSessionAlive(activeSession) || checkAndHandleDie()) return false;
      const step = flow.steps[i];
      const nextStep = i + 1 < flow.steps.length ? flow.steps[i + 1] : null;
      if (step.special === 'input') {
        const ok = await runInputStep(step, activeSession);
        if (ok === 'timeout') { await closeStuckDialogs(activeSession); return false; }
        if (!ok) return false;
        continue;
      }
      if (step.special === 'meta') {
        const ok = await runMetaSelectStep(step, activeSession);
        if (ok === 'timeout') { await closeStuckDialogs(activeSession); return false; }
        if (!ok) return false;
        continue;
      }
      let clicked = false;
      while (!clicked && isSessionAlive(activeSession)) {
        if (checkAndHandleDie()) return false;
        const result = await waitForStepTarget(step, nextStep, activeSession);
        if (!result || !isSessionAlive(activeSession) || checkAndHandleDie()) return false;
        if (result.timedOut) { await closeStuckDialogs(activeSession); return false; }
        if (result.proceedToNext) { clicked = true; break; }
        clicked = simulateClick(result.element);
        if (clicked) await waitForPostClickTransition(step, nextStep, result.element, activeSession);
        else await waitNextTick(getSpeed().poll, activeSession);
      }
    }
    if (!isSessionAlive(activeSession) || checkAndHandleDie()) return false;
    totalReports += 1;
    emitEvent({ type: 'progress', reports: totalReports, loops: loopCount, flow: flow.name });
    return true;
  }

  async function startEngine(selectedMode) {
    if (isRunning) return;
    sessionToken++;
    const activeSession = sessionToken;
    totalReports = Math.max(totalReports, Number(window.__CHDS_CONFIG__?.initialReports) || 0);
    loopCount = Math.max(0, Number(window.__CHDS_CONFIG__?.initialLoops) || 0);
    maxLoopsLimit = Math.max(0, Number(window.__CHDS_CONFIG__?.maxLoops) || 0);
    isStopped = false;
    dieTriggered = false;
    isRunning = true;

    startObservers();
    if (dieTriggered) return;

    const flows = buildFlowsForMode(selectedMode === 'profile' ? 'profile' : 'page');
    emitEvent({ type: 'progress', reports: totalReports, loops: loopCount, flow: 'ENGINE_START' });

    while (isSessionAlive(activeSession)) {
      if (maxLoopsLimit > 0 && loopCount >= maxLoopsLimit) {
        emitEvent({ type: 'loop_limit_reached', reports: totalReports, loops: loopCount, maxLoops: maxLoopsLimit });
        break;
      }
      for (let idx = 0; idx < flows.length; idx++) {
        if (!isSessionAlive(activeSession) || checkAndHandleDie()) break;
        await runReportFlow(flows[idx], activeSession);
        if (isSessionAlive(activeSession)) await sleep(getSpeed().betweenReports, activeSession);
      }
      if (isSessionAlive(activeSession)) {
        loopCount += 1;
        emitEvent({ type: 'progress', reports: totalReports, loops: loopCount, flow: 'LOOP_DONE' });
        if (maxLoopsLimit > 0 && loopCount >= maxLoopsLimit) {
          emitEvent({ type: 'loop_limit_reached', reports: totalReports, loops: loopCount, maxLoops: maxLoopsLimit });
          break;
        }
        await sleep(getSpeed().betweenLoops, activeSession);
      }
    }

    stopObservers();
    if (!dieTriggered) {
      isRunning = false;
      emitEvent({ type: 'stopped', reports: totalReports, loops: loopCount });
    }
  }

  window.__chdsGetStats = () => ({
    reports: Math.max(0, Number(totalReports) || 0),
    loops: Math.max(0, Number(loopCount) || 0)
  });

  window.__chdsAutoReportCleanup = () => {
    emitEvent({ type: 'stats_sync', reports: totalReports, loops: loopCount });
    isStopped = true;
    isRunning = false;
    dieTriggered = false;
    sessionToken++;
    wakeAllWaiters();
    stopObservers();
  };

  if (cfg.autoStart) startEngine(cfg.targetMode || 'page');
})();
"""
