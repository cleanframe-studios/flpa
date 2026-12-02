(function () {
    'use strict';

    var contentArea = document.getElementById('main-content-area');
    var mobileNav = document.getElementById('bottom-app-nav');
    if (!contentArea || !mobileNav || window.__portalNavigationInitialized) return;
    window.__portalNavigationInitialized = true;

    var progressBar = document.getElementById('portal-navigation-progress');
    var announcer = document.getElementById('portal-navigation-announcer');
    var pageTitle = document.getElementById('page-title');
    var pageCache = new Map();
    var cacheLimit = 6;
    var requestController = null;
    var requestSequence = 0;
    var entrySequence = 0;
    var filterRequests = new WeakMap();
    var filterSequences = new WeakMap();
    var currentEntryKey;
    var activeRouteHead = '';
    var lastTarget = window.location.href;

    function createEntryKey() {
        entrySequence += 1;
        return Date.now().toString(36) + '-' + entrySequence.toString(36);
    }

    function currentHistoryState() {
        var state = window.history.state;
        return state && typeof state === 'object' ? state : {};
    }

    function ensureHistoryEntry() {
        var state = currentHistoryState();
        if (!state.portalNavigationKey) {
            state.portalNavigationKey = createEntryKey();
            window.history.replaceState(state, '', window.location.href);
        }
        currentEntryKey = state.portalNavigationKey;
    }

    function currentScrollPosition() {
        return {
            main: contentArea.scrollTop,
            window: window.scrollY || 0
        };
    }

    function saveCurrentPage(updateHistoryEntry) {
        if (!currentEntryKey || contentArea.dataset.portalNavigationState === 'loading' ||
            contentArea.dataset.portalNavigationState === 'error') return;

        var scroll = currentScrollPosition();
        if (updateHistoryEntry !== false) {
            var state = currentHistoryState();
            state.portalNavigationKey = currentEntryKey;
            state.portalScroll = scroll;
            state.portalPageTitle = document.title;
            window.history.replaceState(state, '', window.location.href);
        }

        var fragment = document.createDocumentFragment();
        while (contentArea.firstChild) fragment.appendChild(contentArea.firstChild);
        pageCache.delete(currentEntryKey);
        pageCache.set(currentEntryKey, {
            fragment: fragment,
            title: document.title,
            heading: pageTitle ? pageTitle.textContent : '',
            head: activeRouteHead,
            scroll: scroll,
            messages: document.getElementById('portal-global-messages') ?
                document.getElementById('portal-global-messages').innerHTML : ''
        });

        while (pageCache.size > cacheLimit) {
            pageCache.delete(pageCache.keys().next().value);
        }
    }

    function setProgress(value, active) {
        if (!progressBar) return;
        progressBar.classList.toggle('is-active', Boolean(active));
        progressBar.style.transform = 'scaleX(' + value + ')';
        progressBar.setAttribute('aria-hidden', active ? 'false' : 'true');
    }

    function beginProgress() {
        setProgress(0, true);
        requestAnimationFrame(function () { setProgress(0.68, true); });
    }

    function finishProgress() {
        setProgress(1, true);
        window.setTimeout(function () { setProgress(0, false); }, 220);
    }

    function escapeHTML(value) {
        var element = document.createElement('span');
        element.textContent = value;
        return element.innerHTML;
    }

    function skeletonRows(count, columns) {
        var rows = '';
        for (var row = 0; row < count; row += 1) {
            rows += '<div class="portal-skeleton-row">';
            for (var column = 0; column < columns; column += 1) {
                rows += '<span class="portal-skeleton-block portal-skeleton-cell"></span>';
            }
            rows += '</div>';
        }
        return rows;
    }

    function skeletonMarkup(url, label) {
        var path = url.pathname.toLowerCase();
        var headingBlock = '<div class="portal-skeleton-block portal-skeleton-heading"></div>' +
            '<div class="portal-skeleton-block portal-skeleton-copy"></div>';
        var summaryCards = '<div class="portal-skeleton-grid portal-skeleton-grid-3">' +
            '<div class="portal-skeleton-card">' + headingBlock + '<span class="portal-skeleton-block portal-skeleton-stat"></span></div>' +
            '<div class="portal-skeleton-card">' + headingBlock + '<span class="portal-skeleton-block portal-skeleton-stat"></span></div>' +
            '<div class="portal-skeleton-card">' + headingBlock + '<span class="portal-skeleton-block portal-skeleton-stat"></span></div></div>';
        var table = '<div class="portal-skeleton-card portal-skeleton-table">' +
            '<div class="portal-skeleton-block portal-skeleton-heading"></div>' +
            skeletonRows(5, 4) + '</div>';
        var content;

        if (/dashboard/.test(path)) {
            content = '<div class="portal-skeleton-card portal-skeleton-dashboard-hero">' + headingBlock +
                '<div class="portal-skeleton-controls"><span class="portal-skeleton-avatar"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-button"></span></div></div>' +
                summaryCards + '<div class="portal-skeleton-grid portal-skeleton-grid-2">' +
                '<div class="portal-skeleton-card"><div class="portal-skeleton-block portal-skeleton-heading"></div>' +
                '<span class="portal-skeleton-block portal-skeleton-chart"></span></div>' +
                '<div class="portal-skeleton-card"><div class="portal-skeleton-block portal-skeleton-heading"></div>' +
                skeletonRows(4, 1) + '</div></div>' + table;
        } else if (/attend/.test(path)) {
            content = '<div class="portal-skeleton-grid portal-skeleton-grid-2">' +
                '<div class="portal-skeleton-card">' + headingBlock + '<div class="portal-skeleton-controls">' +
                '<span class="portal-skeleton-block"></span><span class="portal-skeleton-block"></span></div></div>' +
                '<div class="portal-skeleton-card">' + headingBlock + '<span class="portal-skeleton-block portal-skeleton-stat"></span></div></div>' + table;
        } else if (/bursary|fee|payment|payroll|salary|defaulter|ledger|invoice/.test(path)) {
            content = '<div class="portal-skeleton-card"><div class="portal-skeleton-controls">' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-search"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-button"></span></div></div>' +
                summaryCards + table;
        } else if (/student|parent|teacher|staff|directory/.test(path)) {
            content = '<div class="portal-skeleton-card"><div class="portal-skeleton-controls">' +
                '<span class="portal-skeleton-block portal-skeleton-search"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-button"></span></div></div>' + table;
        } else if (/result|report|broadsheet|grade|exam/.test(path)) {
            content = '<div class="portal-skeleton-controls">' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span></div>' + summaryCards + table;
        } else if (/inbox|messag|notification/.test(path)) {
            var conversations = '';
            for (var item = 0; item < 6; item += 1) {
                conversations += '<div class="portal-skeleton-conversation"><span class="portal-skeleton-avatar"></span>' +
                    '<span class="portal-skeleton-block portal-skeleton-copy"></span>' +
                    '<span class="portal-skeleton-block portal-skeleton-time"></span></div>';
            }
            content = '<div class="portal-skeleton-card">' + conversations + '</div>';
        } else if (/profile|setting|role|access/.test(path)) {
            content = '<div class="portal-skeleton-grid portal-skeleton-grid-2">' +
                '<div class="portal-skeleton-card">' + headingBlock + skeletonRows(4, 1) + '</div>' +
                '<div class="portal-skeleton-card">' + headingBlock + skeletonRows(3, 1) + '</div></div>';
        } else {
            content = '<div class="portal-skeleton-card"><div class="portal-skeleton-controls">' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-select"></span>' +
                '<span class="portal-skeleton-block portal-skeleton-button"></span></div></div>' +
                summaryCards +
                '<div class="portal-skeleton-grid portal-skeleton-grid-2">' +
                '<div class="portal-skeleton-card"><div class="portal-skeleton-block portal-skeleton-heading"></div>' +
                '<span class="portal-skeleton-block portal-skeleton-chart"></span></div>' +
                '<div class="portal-skeleton-card"><div class="portal-skeleton-block portal-skeleton-heading"></div>' +
                skeletonRows(4, 1) + '</div></div>';
        }

        return '<section class="portal-navigation-skeleton" role="status" aria-label="Loading destination page">' +
            '<header class="portal-skeleton-header" aria-hidden="true"><div><p class="portal-skeleton-block portal-skeleton-eyebrow"></p>' +
            '<div class="portal-skeleton-block portal-skeleton-heading"></div><p class="portal-skeleton-block portal-skeleton-copy"></p></div>' +
            '<span class="portal-skeleton-block portal-skeleton-button"></span></header>' + content + '</section>';
    }

    function showLoading(url, label) {
        contentArea.dataset.portalNavigationState = 'loading';
        contentArea.setAttribute('aria-busy', 'true');
        contentArea.innerHTML = skeletonMarkup(url, label);
        if (announcer) announcer.textContent = 'Loading ' + (label || 'page');
        beginProgress();
    }

    function showError(message, target, signInUrl) {
        contentArea.dataset.portalNavigationState = 'error';
        contentArea.removeAttribute('aria-busy');
        var signIn = signInUrl ? '<a class="portal-navigation-signin" data-portal-navigation="off" href="' +
            escapeHTML(signInUrl) + '">Sign in</a>' : '';
        contentArea.innerHTML = '<section class="portal-navigation-error" role="alert">' +
            '<div class="portal-navigation-error-icon" aria-hidden="true">!</div>' +
            '<h2>We couldn’t load this page</h2><p>' + escapeHTML(message) + '</p>' +
            '<div class="portal-navigation-error-actions">' +
            '<button type="button" class="portal-navigation-retry" data-portal-retry>Try again</button>' +
            signIn + '</div></section>';
        contentArea.dataset.portalRetryUrl = target;
        if (announcer) announcer.textContent = message;
        finishProgress();
    }

    function routeMatches(link, targetURL) {
        var href = link.getAttribute('href');
        if (!href) return false;
        try {
            var linkURL = new URL(href, window.location.href);
            return linkURL.origin === targetURL.origin && linkURL.pathname.replace(/\/+$/, '') ===
                targetURL.pathname.replace(/\/+$/, '');
        } catch (error) {
            return false;
        }
    }

    function setCurrentNavigationLink(link, active) {
        link.classList.toggle('is-current', active);
        if (link.classList.contains('standalone-app-tab')) link.classList.toggle('is-active', active);
        if (active) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    }

    function updateActiveNavigation(target) {
        var targetURL = new URL(target, window.location.href);
        var sidebar = document.getElementById('sidebar');
        if (sidebar) {
            var sidebarLinks = Array.from(sidebar.querySelectorAll('a[href]'));
            sidebarLinks.forEach(function (link) {
                var active = routeMatches(link, targetURL);
                link.classList.remove('bg-blue-600', 'text-white', 'border-l-4', 'border-cyan-400', 'border-blue-300', 'shadow-md');
                setCurrentNavigationLink(link, active);
                if (link.classList.contains('submenu-link')) link.classList.toggle('submenu-active', active);
            });
            sidebar.querySelectorAll('.group > button').forEach(function (button) {
                var group = button.parentElement;
                var active = Array.from(group.querySelectorAll('a[href]')).some(function (link) {
                    return routeMatches(link, targetURL);
                });
                button.classList.remove('bg-blue-600', 'text-white', 'border-l-4', 'border-cyan-400', 'border-blue-300', 'shadow-md');
                button.classList.toggle('is-current', active);
                button.removeAttribute('aria-current');
            });
        }

        document.querySelectorAll('#app-more-drawer a.app-command-link[href], #staff-more-drawer a.app-command-link[href]')
            .forEach(function (link) {
                setCurrentNavigationLink(link, routeMatches(link, targetURL));
            });

        var tabs = Array.from(mobileNav.querySelectorAll('.standalone-app-tab[href]'));
        var activeTab = null;
        tabs.forEach(function (tab) {
            var active = routeMatches(tab, targetURL);
            setCurrentNavigationLink(tab, active);
            if (active) activeTab = tab;
        });

        var moreButton = mobileNav.querySelector('[aria-controls="app-more-drawer"], [aria-controls="staff-more-drawer"]');
        var drawerHasRoute = Array.from(document.querySelectorAll('#app-more-drawer a[href], #staff-more-drawer a[href]'))
            .some(function (link) { return routeMatches(link, targetURL); });
        if (!activeTab && drawerHasRoute && moreButton) {
            moreButton.classList.add('is-active');
            moreButton.setAttribute('aria-current', 'page');
        } else if (moreButton) {
            moreButton.classList.remove('is-active');
            moreButton.removeAttribute('aria-current');
        }
        moveActiveIndicator(activeTab || (drawerHasRoute ? moreButton : null));
    }

    function moveActiveIndicator(tab) {
        var indicator = mobileNav.querySelector('.nav-active-indicator');
        if (!indicator || !tab) return;
        var navRect = mobileNav.getBoundingClientRect();
        var tabRect = tab.getBoundingClientRect();
        mobileNav.style.setProperty('--nav-active-x', (tabRect.left - navRect.left) + 'px');
        mobileNav.style.setProperty('--nav-active-width', tabRect.width + 'px');
    }

    function resolveRelativeAttributes(root, baseURL) {
        Array.from(root.querySelectorAll('[href], [src], [action]')).forEach(function (element) {
            ['href', 'src', 'action'].forEach(function (attribute) {
                var value = element.getAttribute(attribute);
                if (!value || /^(#|\/|[a-z][a-z0-9+.-]*:)/i.test(value)) return;
                try {
                    element.setAttribute(attribute, new URL(value, baseURL).href);
                } catch (error) {
                    console.warn('A page asset URL could not be resolved:', value, error);
                }
            });
        });
    }

    function applyRouteHead(markup, baseURL) {
        document.querySelectorAll('[data-portal-route-resource]').forEach(function (resource) {
            resource.remove();
        });
        activeRouteHead = markup || '';
        var template = document.createElement('template');
        template.innerHTML = activeRouteHead;
        resolveRelativeAttributes(template.content, baseURL || window.location.href);
        var scripts = [];
        var stylesheets = [];

        Array.from(template.content.querySelectorAll('style, link[rel~="stylesheet"], script'))
            .forEach(function (node) {
                if (node.tagName === 'SCRIPT') {
                    if (isExecutableScript(node)) scripts.push(node);
                    node.remove();
                    return;
                }
                node.setAttribute('data-portal-route-resource', '');
                document.head.appendChild(node);
                if (node.tagName === 'LINK') {
                    stylesheets.push(new Promise(function (resolve) {
                        if (node.sheet) return resolve();
                        node.addEventListener('load', resolve, { once: true });
                        node.addEventListener('error', resolve, { once: true });
                        window.setTimeout(resolve, 1200);
                    }));
                }
            });

        return Promise.all(stylesheets).then(function () { return scripts; });
    }

    function isExecutableScript(script) {
        var type = (script.getAttribute('type') || '').trim().toLowerCase();
        return !type || type === 'module' || /^(text|application)\/(java|ecma)script$/.test(type);
    }

    function callCapturedListener(registration) {
        var event = new Event(registration.type);
        if (typeof registration.listener === 'function') {
            return registration.listener.call(registration.target, event);
        }
        if (registration.listener && typeof registration.listener.handleEvent === 'function') {
            return registration.listener.handleEvent(event);
        }
        return undefined;
    }

    function createScriptLifecycle() {
        var registrations = [];
        var nativeDocumentAdd = document.addEventListener;
        var nativeDocumentRemove = document.removeEventListener;
        var nativeWindowAdd = window.addEventListener;
        var nativeWindowRemove = window.removeEventListener;
        var scriptErrors = [];

        function capturedTarget(target, type) {
            return type === 'DOMContentLoaded' || (target === window && type === 'load');
        }

        function capture(target, nativeAdd, type, listener, options) {
            if (capturedTarget(target, type)) {
                registrations.push({ target: target, type: type, listener: listener });
                return;
            }
            return nativeAdd.call(target, type, listener, options);
        }

        function removeCaptured(target, type, listener, nativeRemove, options) {
            if (capturedTarget(target, type)) {
                registrations = registrations.filter(function (item) {
                    return item.target !== target || item.type !== type || item.listener !== listener;
                });
                return;
            }
            return nativeRemove.call(target, type, listener, options);
        }

        function onScriptError(event) {
            scriptErrors.push(event.error || new Error(event.message || 'A page script failed.'));
        }

        return {
            start: function () {
                document.addEventListener = function (type, listener, options) {
                    return capture(document, nativeDocumentAdd, type, listener, options);
                };
                document.removeEventListener = function (type, listener, options) {
                    return removeCaptured(document, type, listener, nativeDocumentRemove, options);
                };
                window.addEventListener = function (type, listener, options) {
                    return capture(window, nativeWindowAdd, type, listener, options);
                };
                window.removeEventListener = function (type, listener, options) {
                    return removeCaptured(window, type, listener, nativeWindowRemove, options);
                };
                nativeWindowAdd.call(window, 'error', onScriptError, true);
            },
            finish: function (dispatchCallbacks) {
                document.addEventListener = nativeDocumentAdd;
                document.removeEventListener = nativeDocumentRemove;
                window.addEventListener = nativeWindowAdd;
                window.removeEventListener = nativeWindowRemove;
                nativeWindowRemove.call(window, 'error', onScriptError, true);
                if (dispatchCallbacks !== false) {
                    registrations.forEach(function (registration) {
                        try {
                            callCapturedListener(registration);
                        } catch (error) {
                            scriptErrors.push(error);
                        }
                    });
                }
                return scriptErrors;
            }
        };
    }

    function executeScript(source, target) {
        return new Promise(function (resolve, reject) {
            var script = document.createElement('script');
            Array.from(source.attributes).forEach(function (attribute) {
                script.setAttribute(attribute.name, attribute.value);
            });
            try {
                if (source.src || script.type === 'module') {
                    script.async = false;
                    script.addEventListener('load', resolve, { once: true });
                    script.addEventListener('error', function () {
                        reject(new Error('A page script could not be loaded: ' + (source.src || 'inline module')));
                    }, { once: true });
                    if (source.src) script.src = source.src;
                    else script.textContent = source.textContent;
                    target.appendChild(script);
                } else {
                    script.textContent = source.hasAttribute('data-portal-script-scope') ?
                        scopedPageScript(source.textContent, target) : source.textContent;
                    target.appendChild(script);
                    window.setTimeout(resolve, 0);
                }
            } catch (error) {
                reject(error);
            }
        });
    }

    function scopedPageScript(source, target) {
        var declarations = new Set();
        var functions = /\bfunction\s+([A-Za-z_$][\w$]*)\s*\(/g;
        var variables = /\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=/g;
        var match;

        while ((match = functions.exec(source))) declarations.add(match[1]);
        while ((match = variables.exec(source))) declarations.add(match[1]);
        if (!declarations.size) return source;

        var usedByInlineHandler = new Set();
        var calls = /(^|[^.$\w])([A-Za-z_$][\w$]*)\s*\(/g;
        target.querySelectorAll('*').forEach(function (element) {
            Array.from(element.attributes).forEach(function (attribute) {
                if (!/^on/i.test(attribute.name)) return;
                calls.lastIndex = 0;
                var call;
                while ((call = calls.exec(attribute.value))) {
                    if (declarations.has(call[2])) usedByInlineHandler.add(call[2]);
                }
            });
        });

        var exports = Array.from(usedByInlineHandler).map(function (name) {
            return 'if (typeof ' + name + ' === "function") window[' +
                JSON.stringify(name) + '] = ' + name + ';';
        }).join('\n');
        return '(function () {\n' + source + '\n' + exports + '\n}).call(window);';
    }

    async function executeScripts(scripts, sequence, target) {
        var errors = [];
        var lifecycle = createScriptLifecycle();
        var scriptTarget = target || contentArea;
        lifecycle.start();
        for (var index = 0; index < scripts.length; index += 1) {
            if (sequence !== undefined && sequence !== requestSequence) break;
            try {
                await executeScript(scripts[index], scriptTarget);
            } catch (error) {
                errors.push(error);
                console.error('Portal page script failed to initialize:', error);
            }
        }
        errors = errors.concat(lifecycle.finish(sequence === undefined || sequence === requestSequence));
        errors.forEach(function (error) {
            console.error('Portal page script failed to initialize:', error);
        });
        return errors;
    }

    function prepareFragment(markup, baseURL) {
        var template = document.createElement('template');
        template.innerHTML = markup || '';
        resolveRelativeAttributes(template.content, baseURL || window.location.href);
        var scripts = Array.from(template.content.querySelectorAll('script')).filter(isExecutableScript);
        scripts.forEach(function (script) { script.remove(); });
        contentArea.replaceChildren(template.content);
        return scripts;
    }

    function replaceGlobalMessages(markup) {
        var messages = document.getElementById('portal-global-messages');
        if (!messages) return;
        messages.innerHTML = markup || '';
        messages.querySelectorAll('.toast-message').forEach(function (toast) {
            toast.classList.remove('opacity-0', 'translate-x-4');
            toast.classList.add('opacity-100', 'translate-x-0');
            window.setTimeout(function () {
                toast.classList.add('opacity-0', 'translate-x-4');
                window.setTimeout(function () { toast.remove(); }, 300);
            }, 5000);
        });
    }

    function setPageTitle(data) {
        if (pageTitle && data.pageTitle) pageTitle.textContent = data.pageTitle;
        if (data.title) document.title = data.title;
    }

    function showScriptWarning(errors) {
        if (!errors.length) return;
        var warning = document.createElement('div');
        warning.className = 'portal-navigation-script-warning';
        warning.setAttribute('role', 'status');
        warning.textContent = 'This page opened, but some interactive controls could not be initialized. Reload the page if a control is unavailable.';
        contentArea.prepend(warning);
        if (announcer) announcer.textContent = warning.textContent;
    }

    function restoreScroll(scroll) {
        window.requestAnimationFrame(function () {
            contentArea.scrollTop = scroll && typeof scroll.main === 'number' ? scroll.main : 0;
            if (scroll && typeof scroll.window === 'number') window.scrollTo(0, scroll.window);
            else window.scrollTo(0, 0);
        });
    }

    async function restoreCachedPage(key, url, scroll, sequence) {
        var cached = pageCache.get(key);
        if (!cached) return false;
        pageCache.delete(key);
        pageCache.set(key, cached);
        await applyRouteHead(cached.head, url);
        if (sequence !== requestSequence) return false;
        contentArea.replaceChildren(cached.fragment);
        contentArea.dataset.portalNavigationState = 'ready';
        contentArea.removeAttribute('aria-busy');
        if (pageTitle) pageTitle.textContent = cached.heading;
        document.title = cached.title;
        replaceGlobalMessages(cached.messages);
        updateActiveNavigation(url);
        contentArea.classList.remove('portal-content-enter');
        requestAnimationFrame(function () { contentArea.classList.add('portal-content-enter'); });
        restoreScroll(cached.scroll || scroll);
        if (announcer) announcer.textContent = cached.heading + ' loaded';
        finishProgress();
        return true;
    }

    function showDestinationError(status, target) {
        if (status === 401 || status === 403) {
            showError('You do not have permission to open this page. Your account access has not been changed.', target);
        } else if (status >= 500) {
            showError('The school portal encountered a server error. Please try again.', target);
        } else {
            showError('The requested page could not be found or is no longer available.', target);
        }
    }

    async function loadDestination(target, options) {
        options = options || {};
        if (requestController) requestController.abort();
        requestController = new AbortController();
        var controller = requestController;
        requestSequence += 1;
        var sequence = requestSequence;
        var url = new URL(target, window.location.href);
        lastTarget = url.href;

        if (options.loading !== false) showLoading(url, options.label);
        updateActiveNavigation(url.href);

        try {
            var response = await fetch(url.href, {
                method: 'GET',
                credentials: 'same-origin',
                cache: 'no-store',
                headers: {
                    'Accept': 'application/json',
                    'X-Portal-Navigation': '1'
                },
                signal: controller.signal
            });
            if (sequence !== requestSequence) return;

            var finalURL = new URL(response.url || url.href, window.location.href);
            if (response.redirected && /\/login\/?$/.test(finalURL.pathname) &&
                !/\/login\/?$/.test(url.pathname)) {
                showError('Your session has expired. Sign in again to continue.', url.href, finalURL.href);
                return;
            }
            if (!response.ok) {
                showDestinationError(response.status, url.href);
                return;
            }

            var contentType = response.headers.get('content-type') || '';
            if (!contentType.toLowerCase().includes('application/json')) {
                window.location.assign(finalURL.href);
                return;
            }
            var data = await response.json();
            if (sequence !== requestSequence) return;
            if (data.version !== 1 || data.fullNavigation) {
                window.location.assign(finalURL.href);
                return;
            }

            if (finalURL.href !== url.href) {
                var state = currentHistoryState();
                state.portalNavigationKey = currentEntryKey;
                window.history.replaceState(state, '', finalURL.href);
                lastTarget = finalURL.href;
                url = finalURL;
            }

            var responseURL = data.url || finalURL.href;
            var headScripts = await applyRouteHead(data.head, responseURL);
            if (sequence !== requestSequence) return;
            var contentScripts = prepareFragment(data.content, responseURL);
            var extraScriptsTemplate = document.createElement('template');
            extraScriptsTemplate.innerHTML = data.scripts || '';
            resolveRelativeAttributes(extraScriptsTemplate.content, responseURL);
            var extraScripts = Array.from(extraScriptsTemplate.content.querySelectorAll('script'))
                .filter(isExecutableScript);
            var scriptErrors = await executeScripts(headScripts.concat(contentScripts, extraScripts), sequence);
            if (sequence !== requestSequence) return;

            setPageTitle(data);
            replaceGlobalMessages(data.messages);
            contentArea.dataset.portalNavigationState = 'ready';
            contentArea.removeAttribute('aria-busy');
            contentArea.classList.remove('portal-content-enter');
            requestAnimationFrame(function () { contentArea.classList.add('portal-content-enter'); });
            updateActiveNavigation(url.href);
            restoreScroll(options.scroll || null);
            showScriptWarning(scriptErrors);
            if (announcer) announcer.textContent = (data.pageTitle || 'Page') + ' loaded';
            finishProgress();
        } catch (error) {
            if (error.name === 'AbortError' || sequence !== requestSequence) return;
            console.error('Portal navigation request failed:', error);
            showError('A network problem prevented this page from loading. Check your connection and try again.', url.href);
        }
    }

    function navigate(url, label) {
        if (url.href === window.location.href) return;
        closeNavigationOverlays();
        saveCurrentPage();
        var state = {
            portalNavigationKey: createEntryKey(),
            portalScroll: { main: 0, window: 0 }
        };
        currentEntryKey = state.portalNavigationKey;
        window.history.pushState(state, '', url.href);
        updateActiveNavigation(url.href);
        loadDestination(url.href, { label: label, scroll: { main: 0, window: 0 } });
    }

    function shouldIntercept(link, event) {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
            event.shiftKey || event.altKey || link.target === '_blank' || link.hasAttribute('download') ||
            link.hasAttribute('data-portal-confirm-link') || link.dataset.portalNavigation === 'off' ||
            link.relList.contains('external') || link.closest('[data-portal-navigation="off"]')) return false;
        var url;
        try {
            url = new URL(link.href, window.location.href);
        } catch (error) {
            return false;
        }
        if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol) || url.hash) return false;
        if (/\.(pdf|docx?|xlsx?|pptx?|zip|csv|png|jpe?g|gif|webp|mp4|mp3)$/i.test(url.pathname)) return false;
        return url;
    }

    function handleClick(event) {
        var link = event.target instanceof Element ? event.target.closest('a[href]') : null;
        if (!link) return;
        var url = shouldIntercept(link, event);
        if (!url) return;
        event.preventDefault();
        navigate(url, link.textContent.trim());
    }

    function getGetFormURL(form, submitter) {
        if (!form || !contentArea.contains(form) || form.dataset.portalNavigation === 'off' ||
            form.closest('[data-portal-navigation="off"]') ||
            form.querySelector('input[type="file"]:not(:disabled)')) return null;

        var method = ((submitter && submitter.hasAttribute('formmethod') ?
            submitter.formMethod : form.method) || 'get').toLowerCase();
        var target = (submitter && submitter.hasAttribute('formtarget') ?
            submitter.formTarget : form.target) || '_self';
        if (method !== 'get' || (target && target.toLowerCase() !== '_self')) return null;

        var action = submitter && submitter.hasAttribute('formaction') ?
            submitter.formAction : (form.action || window.location.href);
        var url;
        try {
            url = new URL(action, window.location.href);
        } catch (error) {
            return null;
        }
        if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol)) return null;

        var entries = [];
        var names = new Set();
        new FormData(form).forEach(function (value, name) {
            if (typeof value !== 'string') return;
            entries.push([name, value]);
            names.add(name);
        });
        if (submitter && submitter.name && !submitter.disabled) {
            entries.push([submitter.name, submitter.value]);
            names.add(submitter.name);
        }
        names.forEach(function (name) { url.searchParams.delete(name); });
        entries.forEach(function (entry) { url.searchParams.append(entry[0], entry[1]); });
        url.hash = '';
        return url;
    }

    function handleGetForm(form, submitter, event) {
        if (event && event.defaultPrevented) return false;
        var url = getGetFormURL(form, submitter);
        if (!url) return false;
        if (event) event.preventDefault();
        if (form.hasAttribute('data-portal-filter-target')) {
            refreshFilterResults(form, url);
            return true;
        }
        navigate(url, 'filtered results');
        return true;
    }

    function showFilterError(target, message) {
        var error = target.querySelector('[data-portal-filter-error]');
        if (!error) {
            error = document.createElement('p');
            error.className = 'portal-filter-error';
            error.setAttribute('data-portal-filter-error', '');
            error.setAttribute('role', 'alert');
            target.prepend(error);
        }
        error.textContent = message;
    }

    async function refreshFilterResults(form, url) {
        var selector = form.dataset.portalFilterTarget;
        var target = selector ? contentArea.querySelector(selector) : null;
        if (!target) {
            console.error('Portal filter target was not found:', selector);
            return;
        }
        var requestedSelectors = [selector].concat(
            (form.dataset.portalFilterSyncTargets || '').split(',').map(function (value) {
                return value.trim();
            }).filter(Boolean)
        );
        var requestedTargets = requestedSelectors.map(function (targetSelector) {
            return contentArea.querySelector(targetSelector);
        });
        if (requestedTargets.some(function (item) { return !item; })) {
            console.error('A portal filter sync target was not found:', requestedSelectors);
            return;
        }
        var targetSelectors = [];
        var targets = [];
        requestedTargets.forEach(function (item, index) {
            if (targets.indexOf(item) !== -1 || (item !== target && target.contains(item))) return;
            targetSelectors.push(requestedSelectors[index]);
            targets.push(item);
        });

        var previousRequest = filterRequests.get(form);
        if (previousRequest) previousRequest.abort();
        var controller = new AbortController();
        filterRequests.set(form, controller);
        var sequence = (filterSequences.get(form) || 0) + 1;
        filterSequences.set(form, sequence);
        target.setAttribute('aria-busy', 'true');
        target.classList.add('portal-filter-pending');
        var oldError = target.querySelector('[data-portal-filter-error]');
        if (oldError) oldError.remove();

        try {
            var response = await fetch(url.href, {
                method: 'GET',
                credentials: 'same-origin',
                cache: 'no-store',
                headers: {
                    'Accept': 'application/json',
                    'X-Portal-Navigation': '1'
                },
                signal: controller.signal
            });
            if (filterSequences.get(form) !== sequence) return;
            if (!form.isConnected || !contentArea.contains(target)) return;

            var finalURL = new URL(response.url || url.href, window.location.href);
            if (response.redirected && /\/login\/?$/.test(finalURL.pathname)) {
                window.location.assign(finalURL.href);
                return;
            }
            if (!response.ok) throw new Error('The filtered results could not be loaded.');

            var contentType = response.headers.get('content-type') || '';
            if (!contentType.toLowerCase().includes('application/json')) {
                throw new Error('This filter response cannot update results without reloading the page.');
            }
            var data = await response.json();
            if (filterSequences.get(form) !== sequence) return;
            if (data.version !== 1 || data.fullNavigation || typeof data.content !== 'string') {
                throw new Error('This filter response does not contain an updateable results block.');
            }

            var fragment = document.createElement('template');
            fragment.innerHTML = data.content;
            var responseURL = data.url || finalURL.href;
            resolveRelativeAttributes(fragment.content, responseURL);
            var updatedTargets = targetSelectors.map(function (targetSelector) {
                return fragment.content.querySelector(targetSelector);
            });
            if (updatedTargets.some(function (item) { return !item; })) {
                throw new Error('A filtered results block was not returned.');
            }
            var scriptsByTarget = updatedTargets.map(function (updatedTarget) {
                var scripts = Array.from(updatedTarget.querySelectorAll('script')).filter(isExecutableScript);
                scripts.forEach(function (script) { script.remove(); });
                updatedTarget.setAttribute('aria-busy', 'false');
                updatedTarget.classList.remove('portal-filter-pending');
                return scripts;
            });
            targets.forEach(function (currentTarget, index) {
                currentTarget.replaceWith(updatedTargets[index]);
            });
            target = updatedTargets[0];

            for (var index = 0; index < updatedTargets.length; index += 1) {
                var scriptErrors = await executeScripts(scriptsByTarget[index], undefined, updatedTargets[index]);
                if (scriptErrors.length) {
                    var warning = document.createElement('div');
                    warning.className = 'portal-navigation-script-warning';
                    warning.setAttribute('role', 'status');
                    warning.textContent = 'The results updated, but some controls in this block could not be initialized.';
                    updatedTargets[index].prepend(warning);
                }
            }
            initializePage();

            if (form.isConnected && window.location.href !== url.href) {
                var state = currentHistoryState();
                state.portalNavigationKey = currentEntryKey;
                window.history.replaceState(state, '', url.href);
                lastTarget = url.href;
            }
        } catch (error) {
            if (error.name === 'AbortError' || filterSequences.get(form) !== sequence) return;
            console.error('Portal filter update failed:', error);
            showFilterError(target, 'Could not update these results. Your current results are still shown; please try again.');
        } finally {
            if (filterSequences.get(form) === sequence) {
                target.setAttribute('aria-busy', 'false');
                target.classList.remove('portal-filter-pending');
                filterRequests.delete(form);
            }
        }
    }

    function handleFilterControlChange(event) {
        var control = event.target;
        var isSelect = control instanceof HTMLSelectElement;
        var isFilterCombobox = control instanceof HTMLInputElement &&
            control.type === 'hidden' && control.classList.contains('combobox-hidden-input');
        if (!isSelect && !isFilterCombobox) return;

        var form = control.closest('form[data-portal-filter-target]');
        if (!form) return;
        Promise.resolve().then(function () {
            if (form.isConnected) handleGetForm(form);
        });
    }

    function handleFormSubmit(event) {
        handleGetForm(event.target, event.submitter, event);
    }

    function handleRetry(event) {
        var retry = event.target instanceof Element ? event.target.closest('[data-portal-retry]') : null;
        if (!retry) return;
        event.preventDefault();
        loadDestination(contentArea.dataset.portalRetryUrl || lastTarget, { label: 'page' });
    }

    function closeNavigationOverlays() {
        var sidebar = document.getElementById('sidebar');
        if (sidebar && sidebar.classList.contains('mobile-open') &&
            typeof window.closeMobileSidebar === 'function') {
            window.closeMobileSidebar();
        }

        var appDrawer = document.getElementById('app-more-drawer');
        if (appDrawer && appDrawer.classList.contains('is-open') &&
            typeof window.toggleAppMoreDrawer === 'function') {
            window.toggleAppMoreDrawer();
        }

        var staffDrawer = document.getElementById('staff-more-drawer');
        if (staffDrawer && staffDrawer.classList.contains('is-open') &&
            typeof window.toggleStaffMoreDrawer === 'function') {
            window.toggleStaffMoreDrawer();
        }
    }

    async function handlePopState(event) {
        var state = event.state;
        if (!state || !state.portalNavigationKey) {
            window.location.assign(window.location.href);
            return;
        }
        closeNavigationOverlays();
        saveCurrentPage(false);
        currentEntryKey = state.portalNavigationKey;
        var url = window.location.href;
        updateActiveNavigation(url);
        if (requestController) {
            requestController.abort();
            requestController = null;
        }
        requestSequence += 1;
        var sequence = requestSequence;
        if (!await restoreCachedPage(currentEntryKey, url, state.portalScroll, sequence) &&
            sequence === requestSequence) {
            loadDestination(url, { label: 'page', scroll: state.portalScroll });
        }
    }

    function initializePage() {
        if (window.flatpickr) {
            document.querySelectorAll('.global-date-picker:not([data-portal-date-ready])').forEach(function (input) {
                if (input._flatpickr) return;
                window.flatpickr(input, { dateFormat: 'Y-m-d', allowInput: true });
                input.dataset.portalDateReady = 'true';
            });
        }
        updateActiveNavigation(window.location.href);
    }

    ensureHistoryEntry();
    document.addEventListener('click', handleClick);
    document.addEventListener('change', handleFilterControlChange);
    document.addEventListener('submit', handleFormSubmit);
    document.addEventListener('click', handleRetry);
    window.addEventListener('popstate', handlePopState);
    window.addEventListener('resize', function () { moveActiveIndicator(mobileNav.querySelector('.standalone-app-tab.is-active')); });
    var nativeFormSubmit = HTMLFormElement.prototype.submit;
    HTMLFormElement.prototype.submit = function () {
        if (handleGetForm(this)) return;
        return nativeFormSubmit.call(this);
    };
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initializePage, { once: true });
    } else {
        initializePage();
    }
})();
