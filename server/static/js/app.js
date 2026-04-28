/**
 * UI Diff Tool - 前端应用
 * 处理用户交互、API 调用和结果展示
 */

const API_BASE = '';

// Natural language similarity label helper
function getSimilarityLabel(similarity) {
    if (similarity >= 99) return { text: '完全一致', cls: 'badge-success' };
    if (similarity >= 95) return { text: '几乎相同', cls: 'badge-success' };
    if (similarity >= 90) return { text: '轻微差异', cls: 'badge-warning' };
    if (similarity >= 80) return { text: '明显变化', cls: 'badge-warning' };
    if (similarity >= 60) return { text: '显著差异', cls: 'badge-danger' };
    return { text: '重大变化', cls: 'badge-danger' };
}

let _currentUser = null;
let _authEnabled = false;

function proxyImageUrl(url) {
    if (!url) return '';
    if (url.startsWith('data:') || url.startsWith('/api/') || url.startsWith('/')) return url;
    if (url.startsWith('http')) {
        const proxied = `/api/oss-proxy?url=${encodeURIComponent(url)}`;
        console.log('[proxyImageUrl]', url, '->', proxied);
        return proxied;
    }
    return url;
}

// 包装 fetch 请求，自动携带 cookies
async function fetchWithCredentials(url, options = {}) {
    return fetch(url, {
        ...options,
        credentials: 'same-origin',
    });
}
let _isAdmin = false;

// ========== Notification Recipient Picker ==========
let _availableUsers = null;
let _availableChats = null;
let _recipientCacheTs = 0;
const _RECIPIENT_CACHE_TTL = 5 * 60 * 1000; // 5 min

function _recipientCacheExpired() {
    return Date.now() - _recipientCacheTs > _RECIPIENT_CACHE_TTL;
}

async function loadAvailableUsers() {
    if (_availableUsers && !_recipientCacheExpired()) return _availableUsers;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/users`);
        if (resp.ok) _availableUsers = await resp.json();
        else _availableUsers = [];
        _recipientCacheTs = Date.now();
    } catch { _availableUsers = []; }
    return _availableUsers;
}

async function loadAvailableChats() {
    if (_availableChats && !_recipientCacheExpired()) return _availableChats;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/feishu/chats`);
        if (resp.ok) {
            const data = await resp.json();
            _availableChats = data.items || data;
            if (data.error) console.warn('[loadAvailableChats] API error:', data.error);
        } else _availableChats = [];
    } catch { _availableChats = []; }
    return _availableChats;
}

// ---- Search-Select multi-pick component ----
const _searchSelectState = {};

function renderSearchSelect(containerId, allOptions, selectedValues, valueKey, labelKey, avatarKey, placeholder, pinnedValues) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.innerHTML = '';

    const pinnedSet = new Set((pinnedValues || []).map(String));
    const state = {
        allOptions: allOptions || [],
        selected: new Map(), // value -> option object
        valueKey, labelKey, avatarKey,
        pinnedSet,
    };
    _searchSelectState[containerId] = state;

    // Pre-populate pinned items first
    allOptions.forEach(opt => {
        if (pinnedSet.has(String(opt[valueKey]))) state.selected.set(opt[valueKey], opt);
    });

    // Pre-populate selected items
    const selSet = new Set(selectedValues || []);
    allOptions.forEach(opt => {
        if (selSet.has(opt[valueKey])) state.selected.set(opt[valueKey], opt);
    });

    // DOM structure
    const chipsDiv = document.createElement('div');
    chipsDiv.className = 'search-select-chips';

    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'search-select-input';
    input.placeholder = placeholder || '搜索...';

    const dropdown = document.createElement('div');
    dropdown.className = 'search-select-dropdown';

    container.appendChild(chipsDiv);
    container.appendChild(input);
    container.appendChild(dropdown);

    function renderChips() {
        chipsDiv.innerHTML = '';
        state.selected.forEach((opt, val) => {
            const chip = document.createElement('span');
            chip.className = 'search-select-chip';
            const isPinned = state.pinnedSet.has(String(val));
            const avatar = avatarKey ? opt[avatarKey] : null;
            if (avatar) {
                const img = document.createElement('img');
                img.className = 'chip-avatar';
                img.src = proxyImageUrl(avatar);
                img.onerror = function() { this.style.display = 'none'; };
                chip.appendChild(img);
            }
            chip.appendChild(document.createTextNode(opt[labelKey] || val));
            if (isPinned) {
                const tag = document.createElement('span');
                tag.style.cssText = 'color:#999;font-size:11px;margin-left:4px';
                tag.textContent = '(创建者)';
                chip.appendChild(tag);
            } else {
                const rm = document.createElement('span');
                rm.className = 'chip-remove';
                rm.textContent = '\u2715';
                rm.onclick = (e) => {
                    e.stopPropagation();
                    state.selected.delete(val);
                    renderChips();
                    renderDropdown(input.value);
                };
                chip.appendChild(rm);
            }
            chipsDiv.appendChild(chip);
        });
    }

    function renderDropdown(query) {
        dropdown.innerHTML = '';
        const q = (query || '').trim().toLowerCase();
        let filtered = state.allOptions.filter(opt => !state.selected.has(opt[valueKey]) && !state.pinnedSet.has(String(opt[valueKey])));
        if (q) {
            filtered = filtered.filter(opt => (opt[labelKey] || '').toLowerCase().includes(q));
        }
        const shown = filtered.slice(0, 50);
        if (shown.length === 0) {
            const empty = document.createElement('div');
            empty.className = 'ss-empty';
            empty.textContent = q ? '无匹配结果' : '无可选项';
            dropdown.appendChild(empty);
        } else {
            // "Select all" button when more than 1 result
            if (filtered.length > 1) {
                const selectAll = document.createElement('div');
                selectAll.className = 'search-select-option ss-select-all';
                selectAll.textContent = `全选当前结果（${filtered.length}项）`;
                selectAll.onmousedown = (e) => {
                    e.preventDefault();
                    filtered.forEach(opt => state.selected.set(opt[valueKey], opt));
                    renderChips();
                    input.value = '';
                    dropdown.classList.remove('open');
                };
                dropdown.appendChild(selectAll);
            }
            shown.forEach(opt => {
                const row = document.createElement('div');
                row.className = 'search-select-option';
                const avatar = avatarKey ? opt[avatarKey] : null;
                if (avatar) {
                    const img = document.createElement('img');
                    img.className = 'opt-avatar';
                    img.src = proxyImageUrl(avatar);
                    img.onerror = function() { this.style.display = 'none'; };
                    row.appendChild(img);
                }
                row.appendChild(document.createTextNode(opt[labelKey] || opt[valueKey]));
                row.onmousedown = (e) => {
                    e.preventDefault(); // prevent input blur
                    state.selected.set(opt[valueKey], opt);
                    renderChips();
                    input.value = '';
                    dropdown.classList.remove('open');
                };
                dropdown.appendChild(row);
            });
        }
    }

    input.addEventListener('focus', () => {
        renderDropdown(input.value);
        dropdown.classList.add('open');
    });
    input.addEventListener('input', () => {
        renderDropdown(input.value);
        dropdown.classList.add('open');
    });
    input.addEventListener('blur', () => {
        // Small delay so onmousedown on option fires first
        setTimeout(() => dropdown.classList.remove('open'), 150);
    });

    renderChips();
}

function getSelectedTagValues(containerId) {
    const st = _searchSelectState[containerId];
    if (st) return Array.from(st.selected.keys()).filter(v => !st.pinnedSet || !st.pinnedSet.has(String(v)));
    return [];
}

function toggleNotifyRecipients(prefix) {
    const f = document.getElementById(`${prefix}-notify-failure`);
    const t = document.getElementById(`${prefix}-notify-threshold`);
    const panel = document.getElementById(`${prefix}-notify-recipients`);
    if (!panel) return;
    const show = (f && f.checked) || (t && t.checked);
    panel.style.display = show ? '' : 'none';
    if (show) loadAndRenderRecipients(prefix);
}

async function loadAndRenderRecipients(prefix) {
    const usersContainer = `${prefix}-notify-users`;
    const chatsContainer = `${prefix}-notify-chats`;
    // Re-render if container has no search-select input (first time or reset)
    if (!document.querySelector(`#${usersContainer} .search-select-input`)) {
        const users = await loadAvailableUsers();
        const selUsers = _notifySelectedCache[prefix]?.users || [];
        renderSearchSelect(usersContainer, users, selUsers, 'open_id', 'name', null, '搜索用户...');
    }
    if (!document.querySelector(`#${chatsContainer} .search-select-input`)) {
        const chats = await loadAvailableChats();
        const selChats = _notifySelectedCache[prefix]?.chats || [];
        renderSearchSelect(chatsContainer, chats, selChats, 'chat_id', 'name', null, '搜索群聊...');
    }
}

const _notifySelectedCache = {};

// Pagination state
const _pagination = {
    tokens: { page: 1, pageSize: 10, total: 0 },
    history: { page: 1, pageSize: 10, total: 0 },
    scheduled: { page: 1, pageSize: 10, total: 0 },
    inspection: { page: 1, pageSize: 10, total: 0 },
};

const _searchKeyword = { tokens: '', history: '', scheduled: '', inspection: '' };
const _filterSimilarity = { history: null, scheduled: null, inspection: null };
const _filterSimilarityMin = { scheduled: null, inspection: null, history: null };
const _filterStatus = { scheduled: null, inspection: null };

// Run pagination state (one run at a time with prev/next)
const _runPagination = {
    scheduled: { runs: [], currentIndex: 0 },
    inspection: { runs: [], currentIndex: 0 },
};

function _readSimilarityFilter(tab) {
    const val = document.getElementById('filter-similarity-max-' + tab)?.value;
    return val !== '' && val != null ? parseFloat(val) : null;
}
function _readSimilarityMinFilter(tab) {
    const val = document.getElementById('filter-similarity-min-' + tab)?.value;
    return val !== '' && val != null ? parseFloat(val) : null;
}
function _readStatusFilter(tab) {
    const val = document.getElementById('filter-status-' + tab)?.value;
    return val === '' ? null : val;
}

function searchTokens() {
    _searchKeyword.tokens = (document.getElementById('search-tokens')?.value || '').trim();
    _pagination.tokens.page = 1;
    loadTokens(1);
}
function searchScheduled() {
    _searchKeyword.scheduled = (document.getElementById('search-scheduled')?.value || '').trim();
    _filterSimilarity.scheduled = _readSimilarityFilter('scheduled');
    _filterSimilarityMin.scheduled = _readSimilarityMinFilter('scheduled');
    _filterStatus.scheduled = _readStatusFilter('scheduled');
    _pagination.scheduled.page = 1;
    loadScheduledTasks(1);
}
function searchInspection() {
    _searchKeyword.inspection = (document.getElementById('search-inspection')?.value || '').trim();
    _filterSimilarity.inspection = _readSimilarityFilter('inspection');
    _filterSimilarityMin.inspection = _readSimilarityMinFilter('inspection');
    _filterStatus.inspection = _readStatusFilter('inspection');
    _pagination.inspection.page = 1;
    loadInspectionTasks(1);
}
function searchHistory() {
    _searchKeyword.history = (document.getElementById('search-history')?.value || '').trim();
    _filterSimilarity.history = _readSimilarityFilter('history');
    _filterSimilarityMin.history = _readSimilarityMinFilter('history');
    _pagination.history.page = 1;
    if (_showingDeletedHistory) {
        _showingDeletedHistory = false;
        const btn = document.getElementById('btn-toggle-deleted-history');
        if (btn) btn.textContent = '🗑️ 已删除';
    }
    loadHistory(1);
}

function renderPagination(containerId, state, loadFn) {
    const totalPages = Math.ceil(state.total / state.pageSize) || 1;
    if (totalPages <= 1) {
        const existing = document.getElementById(containerId + '-pagination');
        if (existing) existing.remove();
        return;
    }
    let el = document.getElementById(containerId + '-pagination');
    if (!el) {
        el = document.createElement('div');
        el.id = containerId + '-pagination';
        el.className = 'pagination';
        const listEl = document.getElementById(containerId);
        if (listEl) listEl.parentNode.insertBefore(el, listEl.nextSibling);
    }

    const fnName = loadFn.name;
    // Find pagination key by matching the loadFn
    const pKey = _paginationFnMap[fnName] || 'tokens';

    let html = '';

    // Page size selector
    html += `<select class="page-size-select" onchange="_changePaginationSize('${pKey}', this.value, ${fnName})">`;
    for (const s of [10, 20, 50]) {
        html += `<option value="${s}" ${state.pageSize === s ? 'selected' : ''}>${s} 条/页</option>`;
    }
    html += '</select>';

    // Prev button
    html += `<button ${state.page <= 1 ? 'disabled' : ''} onclick="(${fnName})(${state.page - 1})">&laquo;</button>`;

    // Page number buttons
    const maxVisible = 5;
    let start = Math.max(1, state.page - Math.floor(maxVisible / 2));
    let end = Math.min(totalPages, start + maxVisible - 1);
    if (end - start < maxVisible - 1) start = Math.max(1, end - maxVisible + 1);

    if (start > 1) {
        html += `<button onclick="(${fnName})(1)">1</button>`;
        if (start > 2) html += '<span style="color:var(--text-muted)">...</span>';
    }
    for (let i = start; i <= end; i++) {
        html += `<button class="${i === state.page ? 'active' : ''}" onclick="(${fnName})(${i})">${i}</button>`;
    }
    if (end < totalPages) {
        if (end < totalPages - 1) html += '<span style="color:var(--text-muted)">...</span>';
        html += `<button onclick="(${fnName})(${totalPages})">${totalPages}</button>`;
    }

    // Next button
    html += `<button ${state.page >= totalPages ? 'disabled' : ''} onclick="(${fnName})(${state.page + 1})">&raquo;</button>`;

    // Total count
    html += `<span class="page-info">${state.total} 条</span>`;

    // Page jump input
    html += `<span class="page-jump">跳至 <input type="number" min="1" max="${totalPages}" value="${state.page}" onkeydown="if(event.key==='Enter') _jumpToPage('${pKey}', this.value, ${totalPages}, ${fnName})"> 页</span>`;

    el.innerHTML = html;
}

// Pagination key map for linking function names to state keys
const _paginationFnMap = {
    loadTokens: 'tokens',
    loadHistory: 'history',
    loadScheduledTasks: 'scheduled',
    loadInspectionTasks: 'inspection',
};

function _changePaginationSize(key, newSize, loadFn) {
    _pagination[key].pageSize = parseInt(newSize);
    _pagination[key].page = 1;
    loadFn(1);
}

function _jumpToPage(key, value, totalPages, loadFn) {
    let page = parseInt(value);
    if (isNaN(page) || page < 1) page = 1;
    if (page > totalPages) page = totalPages;
    loadFn(page);
}

// ==================== 认证 ====================

async function checkAuth() {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/auth/status`);
        const data = await resp.json();
        _authEnabled = data.auth_enabled;

        if (!data.logged_in) {
            document.getElementById('login-overlay').classList.remove('hidden');
            const loginBtn = document.getElementById('btn-feishu-login');
            const setupSection = document.getElementById('login-admin-setup');

            if (_authEnabled) {
                loginBtn.style.display = '';
                if (setupSection) setupSection.style.display = 'none';
            } else {
                loginBtn.style.display = 'none';
                if (setupSection) setupSection.style.display = 'block';
                loadFeishuSetupStatus();
            }
            return;
        }

        document.getElementById('login-overlay').classList.add('hidden');

        if (data.user) {
            _currentUser = data.user;
            _isAdmin = data.is_admin || false;
            showUserInfo(data.user);
        }

        const settingsTab = document.querySelector('[data-tab="settings"]');
        if (settingsTab) {
            settingsTab.style.display = _isAdmin ? '' : 'none';
        }
    } catch (e) {
        console.error('Auth check failed:', e);
    }
}

function showUserInfo(user) {
    const area = document.getElementById('user-info-area');
    area.style.display = 'block';
    document.getElementById('user-name').textContent = user.name;
    document.getElementById('dropdown-user-name').textContent = user.name;
    document.getElementById('dropdown-user-email').textContent = user.email || '';

    const avatar = document.getElementById('user-avatar');
    const placeholder = document.getElementById('user-avatar-placeholder');
    if (user.avatar_url) {
        avatar.src = user.avatar_url;
        avatar.style.display = 'block';
        placeholder.style.display = 'none';
    } else {
        avatar.style.display = 'none';
        placeholder.style.display = 'flex';
        placeholder.textContent = (user.name || '?')[0];
    }
}

function toggleUserDropdown() {
    document.getElementById('user-dropdown').classList.toggle('show');
}

document.addEventListener('click', (e) => {
    const dropdown = document.getElementById('user-dropdown');
    const info = document.getElementById('user-info-area');
    if (dropdown && !info?.contains(e.target) && !dropdown.contains(e.target)) {
        dropdown.classList.remove('show');
    }
});

async function doLogout() {
    await fetchWithCredentials(`${API_BASE}/api/auth/logout`, { method: 'POST' });
    _currentUser = null;
    location.reload();
}

async function saveFeishuSetup() {
    const appId = document.getElementById('setup-app-id').value.trim();
    const appSecret = document.getElementById('setup-app-secret').value.trim();
    const msg = document.getElementById('setup-msg');
    if (!appId || !appSecret) { msg.textContent = '请填写完整'; msg.style.color = '#EF4444'; return; }

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/settings/feishu`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({app_id: appId, app_secret: appSecret}),
        });
        const data = await resp.json();
        if (resp.ok) {
            msg.textContent = '配置已保存，正在刷新...';
            msg.style.color = '#22C55E';
            setTimeout(() => location.reload(), 1000);
        } else {
            msg.textContent = data.detail || '保存失败';
            msg.style.color = '#EF4444';
        }
    } catch (e) {
        msg.textContent = '保存失败: ' + e.message;
        msg.style.color = '#EF4444';
    }
}

async function loadFeishuSetupStatus() {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/settings/feishu`);
        const data = await resp.json();
        if (data.app_id) {
            document.getElementById('setup-app-id').value = data.app_id;
        }
    } catch (e) { /* ignore */ }
}

// ==================== Tab 切换 ====================

document.querySelectorAll('.nav-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        const tab = btn.dataset.tab;
        document.querySelectorAll('.nav-btn').forEach(b => {
            b.classList.remove('active');
            b.setAttribute('aria-selected', 'false');
            b.setAttribute('tabindex', '-1');
        });
        document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
        btn.classList.add('active');
        btn.setAttribute('aria-selected', 'true');
        btn.setAttribute('tabindex', '0');
        document.getElementById(`tab-${tab}`).classList.add('active');

        if (tab === 'tokens') { loadGroups('token'); loadTokens(); }
        if (tab === 'scheduled') { loadGroups('scheduled'); loadScheduledTasks(); loadTokensForScheduled(); }
        if (tab === 'inspection') { loadGroups('inspection'); loadInspectionTasks(); loadTokensForInspection(); }
        if (tab === 'history') {
            if (_showingDeletedHistory) {
                _showingDeletedHistory = false;
                const btn = document.getElementById('btn-toggle-deleted-history');
                if (btn) btn.textContent = '🗑️ 已删除';
                const searchBar = document.querySelector('#tab-history .search-bar');
                if (searchBar) searchBar.style.display = '';
            }
            loadGroups('history');
            loadHistory();
        }
        if (tab === 'settings') loadSettingsTab();
    });
});

// Keyboard navigation for tabs (arrow keys)
const tablist = document.querySelector('[role="tablist"]');
if (tablist) {
    tablist.addEventListener('keydown', function(e) {
        const tabs = Array.from(this.querySelectorAll('[role="tab"]'));
        const idx = tabs.indexOf(document.activeElement);
        let newIdx;
        if (e.key === 'ArrowRight' || e.key === 'ArrowDown') newIdx = (idx + 1) % tabs.length;
        else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') newIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (e.key === 'Home') newIdx = 0;
        else if (e.key === 'End') newIdx = tabs.length - 1;
        else return;
        e.preventDefault();
        tabs[newIdx].focus();
        tabs[newIdx].click();
    });
}

// ==================== 展开/折叠 ====================

document.querySelectorAll('.toggle-expand').forEach(btn => {
    btn.addEventListener('click', () => {
        const target = document.getElementById(btn.dataset.target);
        if (target) {
            target.classList.toggle('expanded');
            btn.textContent = target.classList.contains('expanded') ? '▼' : '▶';
        }
    });
});

document.querySelectorAll('.settings-header').forEach(header => {
    header.addEventListener('click', () => {
        const btn = header.querySelector('.toggle-expand');
        if (btn) btn.click();
    });
});

// ==================== 阈值滑块 ====================

const thresholdEl = document.getElementById('threshold');
if (thresholdEl) {
    thresholdEl.addEventListener('input', (e) => {
        document.getElementById('threshold-val').textContent = e.target.value;
    });
}

// ==================== 视图切换 ====================

document.querySelectorAll('.view-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        const view = btn.dataset.view;
        document.querySelectorAll('.view-btn').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.view-container').forEach(v => v.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById(`view-${view}`).classList.add('active');

        if (view === 'slider') initSlider();
    });
});

// ==================== Header 管理 ====================

function addHeader(side) {
    const container = document.getElementById(`headers-${side}`);
    const item = document.createElement('div');
    item.className = 'list-item';
    item.innerHTML = `
        <input type="text" placeholder="Header 名 (如 Authorization)" class="header-key">
        <input type="text" placeholder="值 (如 Bearer xxx)" class="header-value">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function getHeaders(side) {
    const items = document.querySelectorAll(`#headers-${side} .list-item`);
    const headers = [];
    items.forEach(item => {
        const key = item.querySelector('.header-key').value.trim();
        const value = item.querySelector('.header-value').value.trim();
        if (key && value) {
            headers.push({ key, value });
        }
    });
    return headers;
}

// ==================== 页面操作管理 ====================

let actionCounters = { a: 0, b: 0 };
const MAX_ACTIONS = 10;

function addAction(side) {
    const container = document.getElementById(`actions-${side}`);
    const currentCount = container.querySelectorAll('.action-item').length;
    if (currentCount >= MAX_ACTIONS) {
        showToast(`最多支持 ${MAX_ACTIONS} 个操作步骤`, 'error');
        return;
    }
    actionCounters[side]++;
    const num = actionCounters[side];
    const item = document.createElement('div');
    item.className = 'action-item';
    item.innerHTML = `
        <span class="action-number">${num}</span>
        <select class="action-type" onchange="onActionTypeChange(this)">
            <option value="click">🖱️ 点击</option>
            <option value="input">⌨️ 输入</option>
            <option value="hover">👆 悬停</option>
            <option value="scroll">📜 滚动</option>
            <option value="wait">⏱️ 等待</option>
            <option value="select">📋 下拉选择</option>
            <option value="press_key">🔤 按键</option>
        </select>
        <select class="action-selector-type" title="选择器类型">
            <option value="css">CSS</option>
            <option value="xpath">XPath</option>
            <option value="text">文本</option>
            <option value="id">ID</option>
            <option value="test_id">TestID</option>
        </select>
        <input type="text" placeholder="选择器表达式" class="action-selector">
        <input type="text" placeholder="值/内容" class="action-value" style="display:none;">
        <input type="number" placeholder="延迟(ms)" class="action-delay" value="500" style="width:80px;">
        <label class="action-nav-label" title="操作后等待页面跳转到新页面">
            <input type="checkbox" class="action-wait-nav"> 等待跳转
        </label>
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function onActionTypeChange(select) {
    const item = select.closest('.action-item');
    const selectorInput = item.querySelector('.action-selector');
    const selectorTypeSelect = item.querySelector('.action-selector-type');
    const valueInput = item.querySelector('.action-value');
    const navLabel = item.querySelector('.action-nav-label');
    const type = select.value;

    selectorInput.style.display = 'block';
    if (selectorTypeSelect) selectorTypeSelect.style.display = 'inline-block';
    valueInput.style.display = 'none';
    if (navLabel) navLabel.style.display = (type === 'click' || type === 'press_key') ? 'inline-flex' : 'none';

    switch (type) {
        case 'input':
            valueInput.style.display = 'block';
            valueInput.placeholder = '输入内容';
            selectorInput.placeholder = '选择器 (如 #search-input 或 //input[@name])';
            break;
        case 'click':
            selectorInput.placeholder = '选择器 (如 #btn 或 //button[@id="submit"])';
            break;
        case 'hover':
            selectorInput.placeholder = '选择器 (如 .menu-item)';
            break;
        case 'scroll':
            selectorInput.style.display = 'none';
            if (selectorTypeSelect) selectorTypeSelect.style.display = 'none';
            valueInput.style.display = 'block';
            valueInput.placeholder = '滚动距离 (像素, 如 500)';
            break;
        case 'wait':
            selectorInput.style.display = 'none';
            if (selectorTypeSelect) selectorTypeSelect.style.display = 'none';
            break;
        case 'select':
            valueInput.style.display = 'block';
            valueInput.placeholder = '选项值';
            selectorInput.placeholder = '选择器 (如 select#role)';
            break;
        case 'press_key':
            selectorInput.style.display = 'none';
            if (selectorTypeSelect) selectorTypeSelect.style.display = 'none';
            valueInput.style.display = 'block';
            valueInput.placeholder = '按键 (如 Enter, Tab, Escape)';
            break;
    }
}

function getActions(side) {
    const items = document.querySelectorAll(`#actions-${side} .action-item`);
    const actions = [];
    items.forEach(item => {
        const type = item.querySelector('.action-type').value;
        const selectorType = item.querySelector('.action-selector-type')?.value || 'css';
        const selector = item.querySelector('.action-selector').value.trim();
        const value = item.querySelector('.action-value').value.trim();
        const delay = parseInt(item.querySelector('.action-delay').value) || 500;
        const waitNav = item.querySelector('.action-wait-nav')?.checked || false;

        const action = { type, selector_type: selectorType, delay };

        if (selector) action.selector = selector;
        if (waitNav) action.wait_for_navigation = true;
        if (value) {
            if (type === 'scroll') {
                action.y = parseInt(value) || 500;
            } else {
                action.value = value;
            }
        }

        actions.push(action);
    });
    return actions;
}

// ==================== 对比执行 ====================

async function runCompare() {
    const urlA = document.getElementById('url-a').value.trim();
    const urlB = document.getElementById('url-b').value.trim();

    if (!urlA || !urlB) {
        showToast('请输入两个页面的 URL', 'error');
        return;
    }

    const btnCompare = document.getElementById('btn-compare');
    const btnText = btnCompare.querySelector('.btn-text');
    const btnLoading = btnCompare.querySelector('.btn-loading');

    btnCompare.disabled = true;
    btnText.style.display = 'none';
    btnLoading.style.display = 'inline';

    try {
        const request = {
            page_a: {
                url: urlA,
                headers: getHeaders('a'),
                token_id: document.getElementById('token-a').value || null,
                actions: getActions('a'),
                wait_for: document.getElementById('wait-for-a').value.trim() || null,
            },
            page_b: {
                url: urlB,
                headers: getHeaders('b'),
                token_id: document.getElementById('token-b').value || null,
                actions: getActions('b'),
                wait_for: document.getElementById('wait-for-b').value.trim() || null,
            },
            viewport: {
                width: parseInt(document.getElementById('viewport-w').value) || 1920,
                height: parseInt(document.getElementById('viewport-h').value) || 1080,
                device_scale_factor: 1.0,
            },
            full_page: document.getElementById('full-page').checked,
            scroll_before_capture: document.getElementById('scroll-before-capture').checked,
            ignore_images: document.getElementById('ignore-images').checked,
            ignore_image_selectors: (document.getElementById('ignore-image-selectors').value.trim() || '').split(',').map(s => s.trim()).filter(Boolean),
            threshold: (document.getElementById('threshold') ? parseFloat(document.getElementById('threshold').value) : 0) || 0,
            wait_after_load: parseInt(document.getElementById('wait-after-load').value) || 5000,
            task_name: document.getElementById('task-name').value.trim() || null,
        };

        const resp = await fetchWithCredentials(`${API_BASE}/api/compare`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(request),
        });

        if (!resp.ok) {
            const errMsg = await parseResponseError(resp, '对比失败');
            throw new Error(errMsg);
        }

        const result = await resp.json();
        showResult(result);
        const _simLabel = getSimilarityLabel(result.similarity);
        showToast(`对比完成！相似度: ${result.similarity}% (${_simLabel.text})`, 'success');

    } catch (e) {
        handleApiError(e, '对比');
    } finally {
        btnCompare.disabled = false;
        btnText.style.display = 'inline';
        btnLoading.style.display = 'none';
    }
}

// ==================== 结果展示 ====================

function showResult(result) {
    document.getElementById('result-empty').style.display = 'none';
    document.getElementById('result-area').style.display = 'block';

    const simEl = document.getElementById('res-similarity');
    const _resSimLabel = getSimilarityLabel(result.similarity);
    simEl.innerHTML = result.similarity + '% <span class="' + _resSimLabel.cls + '">' + _resSimLabel.text + '</span>';

    // Apply semantic color class to similarity card
    const simClass = result.similarity >= 90 ? 'sim-high' : result.similarity >= 60 ? 'sim-medium' : 'sim-low';
    simEl.className = 'summary-value ' + simClass;
    const simCard = simEl.closest('.summary-card');
    if (simCard) {
        simCard.classList.remove('sim-high', 'sim-medium', 'sim-low');
        simCard.classList.add(simClass);
    }

    document.getElementById('res-diff-pixels').textContent = formatNumber(result.diff_pixel_count);
    document.getElementById('res-total-pixels').textContent = formatNumber(result.total_pixel_count);

    document.getElementById('label-url-a').textContent = truncateUrl(result.page_a_url);
    document.getElementById('label-url-b').textContent = truncateUrl(result.page_b_url);

    const srcA = result.screenshot_a_url || `data:image/jpeg;base64,${result.screenshot_a}`;
    const srcB = result.screenshot_b_url || `data:image/jpeg;base64,${result.screenshot_b}`;
    const srcDiff = result.diff_image_url || `data:image/png;base64,${result.diff_image}`;

    document.getElementById('img-a').src = srcA;
    document.getElementById('img-b').src = srcB;
    document.getElementById('img-diff').src = srcDiff;
    document.getElementById('single-img-a').src = srcA;
    document.getElementById('single-img-b').src = srcB;
    document.getElementById('slider-img-a').src = srcA;
    document.getElementById('slider-img-b').src = srcB;

    // 操作日志
    const logsPanel = document.getElementById('compare-logs');
    const logsContent = document.getElementById('logs-content');
    if (result.logs && result.logs.length > 0) {
        logsPanel.style.display = 'block';
        logsContent.textContent = result.logs.join('\n');
        logsContent.classList.add('expanded');
        logsPanel.querySelector('.logs-toggle').textContent = '▼';
    } else {
        logsPanel.style.display = 'none';
    }

    // 操作步骤截图 — 按步骤并排对比 A/B
    const actionShots = result.metadata?.action_screenshots || [];
    const actionShotsContainer = document.getElementById('action-screenshots');
    if (actionShotsContainer) {
        if (actionShots.length > 0) {
            const shotsA = actionShots.filter(s => s.page === 'A');
            const shotsB = actionShots.filter(s => s.page === 'B');
            const maxSteps = Math.max(
                ...shotsA.map(s => s.step), ...shotsB.map(s => s.step), 0
            );

            let stepsHtml = '';
            for (let step = 1; step <= maxSteps; step++) {
                const a = shotsA.find(s => s.step === step);
                const b = shotsB.find(s => s.step === step);
                const stepDesc = a ? escapeHtml(a.action) + ' — ' + escapeHtml(a.desc)
                                 : b ? escapeHtml(b.action) + ' — ' + escapeHtml(b.desc) : '';

                stepsHtml += `
                <div style="margin-bottom:16px;">
                    <div style="padding:8px 12px;background:var(--primary-light);border-radius:8px 8px 0 0;font-size:13px;font-weight:600;">
                        步骤 ${step}: ${stepDesc}
                    </div>
                    <div style="display:grid;grid-template-columns:1fr 1fr;gap:2px;border:1px solid var(--border);border-top:none;border-radius:0 0 8px 8px;overflow:hidden;">
                        <div>
                            <div style="padding:4px 8px;background:var(--bg-secondary);font-size:11px;color:var(--text-secondary);text-align:center;font-weight:600;">
                                页面A${a && a.desc && a.desc.startsWith('[失败]') ? ' <span style="color:#e74c3c;">✗ 失败</span>' : ''}
                            </div>
                            ${a && a.screenshot
                                ? '<img src="data:image/png;base64,' + a.screenshot + '" style="width:100%;display:block;cursor:pointer;" onclick="window.open(this.src,\'_blank\')">'
                                : '<div style="padding:40px;text-align:center;color:var(--text-secondary);font-size:13px;">无截图</div>'}
                        </div>
                        <div>
                            <div style="padding:4px 8px;background:var(--bg-secondary);font-size:11px;color:var(--text-secondary);text-align:center;font-weight:600;">
                                页面B${b && b.desc && b.desc.startsWith('[失败]') ? ' <span style="color:#e74c3c;">✗ 失败</span>' : ''}
                            </div>
                            ${b && b.screenshot
                                ? '<img src="data:image/png;base64,' + b.screenshot + '" style="width:100%;display:block;cursor:pointer;" onclick="window.open(this.src,\'_blank\')">'
                                : '<div style="padding:40px;text-align:center;color:var(--text-secondary);font-size:13px;">无截图</div>'}
                        </div>
                    </div>
                </div>`;
            }

            actionShotsContainer.style.display = 'block';
            actionShotsContainer.innerHTML = `
                <div class="logs-header" onclick="document.getElementById('action-shots-body').classList.toggle('expanded')">
                    <span>📸 操作步骤截图 — A/B 对比 (${maxSteps} 步)</span>
                    <span class="logs-toggle">▼</span>
                </div>
                <div id="action-shots-body" class="expanded" style="padding:12px;">
                    ${stepsHtml}
                </div>`;
        } else {
            actionShotsContainer.style.display = 'none';
        }
    }

    // 分段对比
    const hasSegments = result.segments && result.segments.length > 0;
    const segBtn = document.getElementById('btn-view-segments');
    segBtn.style.display = hasSegments ? '' : 'none';

    if (hasSegments) {
        renderSegments(result.segments);
    }

    // 有分段时默认显示分段视图，否则并排视图
    document.querySelectorAll('.view-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.view-container').forEach(v => v.classList.remove('active'));

    if (hasSegments) {
        segBtn.classList.add('active');
        document.getElementById('view-segments').classList.add('active');
    } else {
        document.querySelector('[data-view="side-by-side"]').classList.add('active');
        document.getElementById('view-side-by-side').classList.add('active');
    }
}

function renderSegments(segments) {
    const container = document.getElementById('segments-list');
    container.innerHTML = segments.map(seg => {
        const simColor = seg.similarity > 95 ? '#22C55E' : seg.similarity > 80 ? '#F59E0B' : '#EF4444';
        const _segLabel = getSimilarityLabel(seg.similarity);
        return `
        <div class="segment-card">
            <div class="segment-header">
                <span class="segment-index">第 ${seg.index + 1} 段</span>
                <span class="segment-scroll">scrollY: ${seg.scroll_y}px</span>
                <span class="segment-sim" style="color:${simColor}">${seg.similarity}% <span class="${_segLabel.cls}">${_segLabel.text}</span></span>
                <span class="segment-diff-count">${formatNumber(seg.diff_pixel_count)} px 差异</span>
            </div>
            <div class="segment-images">
                <div class="segment-col">
                    <div class="segment-label"><span class="badge badge-a">A</span></div>
                    <img src="data:image/png;base64,${seg.screenshot_a}" alt="段${seg.index + 1} A">
                </div>
                <div class="segment-col">
                    <div class="segment-label"><span class="badge badge-b">B</span></div>
                    <img src="data:image/png;base64,${seg.screenshot_b}" alt="段${seg.index + 1} B">
                </div>
                <div class="segment-col">
                    <div class="segment-label">🎯 差异</div>
                    <img src="data:image/png;base64,${seg.diff_image}" alt="段${seg.index + 1} Diff">
                </div>
            </div>
        </div>`;
    }).join('');
}

function toggleLogs() {
    const content = document.getElementById('logs-content');
    const icon = document.getElementById('logs-toggle-icon');
    content.classList.toggle('expanded');
    icon.textContent = content.classList.contains('expanded') ? '▼' : '▶';
}

// ==================== 滑块对比 ====================

function initSlider() {
    const container = document.getElementById('slider-container');
    const handle = document.getElementById('slider-handle');
    const clip = document.getElementById('slider-clip');

    if (!container || !handle) return;

    // 清理旧的事件监听器，避免重复注册
    if (window._sliderCleanup) {
        window._sliderCleanup();
    }

    let isDragging = false;

    function updateSlider(x) {
        const rect = container.getBoundingClientRect();
        let pos = (x - rect.left) / rect.width;
        pos = Math.max(0.01, Math.min(0.99, pos));

        handle.style.left = (pos * 100) + '%';
        clip.style.right = ((1 - pos) * 100) + '%';
    }

    function onMouseMove(e) { if (isDragging) updateSlider(e.clientX); }
    function onMouseUp() { isDragging = false; }
    function onTouchMove(e) { if (isDragging) updateSlider(e.touches[0].clientX); }
    function onTouchEnd() { isDragging = false; }

    function onHandleMouseDown(e) { isDragging = true; e.preventDefault(); }
    function onHandleTouchStart(e) { isDragging = true; e.preventDefault(); }
    function onContainerClick(e) { updateSlider(e.clientX); }

    handle.addEventListener('mousedown', onHandleMouseDown);
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp);

    handle.addEventListener('touchstart', onHandleTouchStart);
    document.addEventListener('touchmove', onTouchMove);
    document.addEventListener('touchend', onTouchEnd);

    container.addEventListener('click', onContainerClick);

    window._sliderCleanup = () => {
        document.removeEventListener('mousemove', onMouseMove);
        document.removeEventListener('mouseup', onMouseUp);
        document.removeEventListener('touchmove', onTouchMove);
        document.removeEventListener('touchend', onTouchEnd);
        handle.removeEventListener('mousedown', onHandleMouseDown);
        handle.removeEventListener('touchstart', onHandleTouchStart);
        container.removeEventListener('click', onContainerClick);
    };
}

// ==================== Token 管理 ====================

async function loadTokens(page) {
    if (page) _pagination.tokens.page = page;
    showListLoading('token-list');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens?page=${_pagination.tokens.page}&page_size=${_pagination.tokens.pageSize}${_searchKeyword.tokens ? '&keyword=' + encodeURIComponent(_searchKeyword.tokens) : ''}${_activeGroup.token ? '&group_id=' + encodeURIComponent(_activeGroup.token) : ''}`);
        const raw = await resp.json();
        const isLegacy = Array.isArray(raw);
        const tokens = isLegacy ? raw : (raw.items || []);
        _pagination.tokens.total = isLegacy ? raw.length : (raw.total || 0);
        _pagination.tokens.page = isLegacy ? 1 : (raw.page || 1);
        if (tokens.length === 0 && _pagination.tokens.page > 1) {
            const lastPage = Math.ceil(_pagination.tokens.total / _pagination.tokens.pageSize) || 1;
            loadTokens(lastPage);
            return;
        }
        console.log('Token 列表数据:', tokens);
        renderTokenList(tokens);
        updateTokenSelects();
        renderPagination('token-list', _pagination.tokens, loadTokens);
    } catch (e) {
        console.error('加载 Token 失败:', e);
    }
}

function renderTokenList(tokens) {
    _selected.token.clear();
    const selAll = document.getElementById('select-all-token');
    if (selAll) selAll.checked = false;
    updateBatchUI('token');
    const container = document.getElementById('token-list');
    if (!tokens.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无保存的 Token 配置</p></div>';
        return;
    }

    container.innerHTML = tokens.map(t => `
        <div class="token-card" data-id="${t.id}">
            <div class="token-info">
                <div class="token-name">${escapeHtml(t.name)}</div>
                ${t.description ? `<div class="token-desc">${escapeHtml(t.description)}</div>` : ''}
                <div class="token-meta">
                    ${t.domain ? `🌐 ${escapeHtml(t.domain)}` : ''}
                    · Headers: ${(t.headers || []).length}
                    · Cookies: ${(t.cookies || []).length}
                    · LS: ${Object.keys(t.local_storage || {}).length}
                </div>
            </div>
            <div class="token-actions">
                <button onclick="viewToken('${t.id}')">👁 查看</button>
                <button onclick="editToken('${t.id}')">✏️ 编辑</button>
                <button class="btn-del" onclick="deleteToken('${t.id}')">🗑️ 删除</button>
            </div>
            <input type="checkbox" class="card-checkbox cb-token" data-id="${t.id}" onchange="toggleSelectItem('token','${t.id}')">
        </div>
    `).join('');
}

async function updateTokenSelects() {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens?page=1&page_size=100`);
        const raw = await resp.json();
        const tokens = Array.isArray(raw) ? raw : (raw.items || []);
        ['token-a', 'token-b'].forEach(id => {
            const select = document.getElementById(id);
            const currentVal = select.value;
            select.innerHTML = '<option value="">不使用 Token</option>' +
                tokens.map(t => `<option value="${t.id}">${escapeHtml(t.name)}</option>`).join('');
            select.value = currentVal;
        });
    } catch (e) { /* ignore */ }
}

function showTokenForm(editData = null) {
    hideTokenDetail();
    document.getElementById('auto-login-panel').style.display = 'none';
    document.getElementById('token-form-panel').style.display = 'block';
    document.getElementById('token-form-title').textContent = editData ? '编辑 Token 配置' : '新建 Token 配置';
    document.getElementById('tf-edit-id').value = editData ? editData.id : '';
    document.getElementById('tf-name').value = editData ? editData.name : '';
    document.getElementById('tf-desc').value = editData ? (editData.description || '') : '';
    document.getElementById('tf-domain').value = editData ? (editData.domain || '') : '';

    // Clear dynamic lists
    document.getElementById('tf-headers').innerHTML = '';
    document.getElementById('tf-cookies').innerHTML = '';
    document.getElementById('tf-localstorage').innerHTML = '';

    if (editData) {
        (editData.headers || []).forEach(h => {
            addTokenHeader(h.key, h.value);
        });
        (editData.cookies || []).forEach(c => {
            addTokenCookie(c.name, c.value, c.domain);
        });
        Object.entries(editData.local_storage || {}).forEach(([k, v]) => {
            addTokenLS(k, v);
        });
    }

    // Shared users
    _sharedSelectedCache['tf'] = editData?.shared_user_ids || [];
    document.getElementById('tf-shared-users').innerHTML = '';
    _loadSharedUsers('tf', editData?.user_id || _currentUser?.id);
}

function hideTokenForm() {
    document.getElementById('token-form-panel').style.display = 'none';
}

// 关闭所有展开的详情面板
function closeAllDetailPanels() {
    hideHistoryDetail();
    hideTokenDetail();
}

function addTokenHeader(key = '', value = '') {
    const container = document.getElementById('tf-headers');
    const item = document.createElement('div');
    item.className = 'list-item';
    item.innerHTML = `
        <input type="text" placeholder="Header 名" class="th-key" value="${escapeHtml(key)}">
        <input type="text" placeholder="值" class="th-value" value="${escapeHtml(value)}">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function addTokenCookie(name = '', value = '', domain = '') {
    const container = document.getElementById('tf-cookies');
    const item = document.createElement('div');
    item.className = 'list-item';
    item.innerHTML = `
        <input type="text" placeholder="Cookie 名" class="tc-name" value="${escapeHtml(name)}">
        <input type="text" placeholder="值" class="tc-value" value="${escapeHtml(value)}">
        <input type="text" placeholder="域名(可选)" class="tc-domain" value="${escapeHtml(domain)}" style="max-width:120px;">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function addTokenLS(key = '', value = '') {
    const container = document.getElementById('tf-localstorage');
    const item = document.createElement('div');
    item.className = 'list-item';
    item.innerHTML = `
        <input type="text" placeholder="Key" class="tls-key" value="${escapeHtml(key)}">
        <input type="text" placeholder="Value" class="tls-value" value="${escapeHtml(value)}">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

async function saveToken() {
    const name = document.getElementById('tf-name').value.trim();
    if (!name) {
        showToast('请输入配置名称', 'error');
        return;
    }

    const headers = [];
    document.querySelectorAll('#tf-headers .list-item').forEach(item => {
        const key = item.querySelector('.th-key').value.trim();
        const value = item.querySelector('.th-value').value.trim();
        if (key && value) headers.push({ key, value });
    });

    const cookies = [];
    document.querySelectorAll('#tf-cookies .list-item').forEach(item => {
        const cName = item.querySelector('.tc-name').value.trim();
        const cValue = item.querySelector('.tc-value').value.trim();
        const cDomain = item.querySelector('.tc-domain').value.trim();
        if (cName && cValue) cookies.push({ name: cName, value: cValue, domain: cDomain || null });
    });

    const local_storage = {};
    document.querySelectorAll('#tf-localstorage .list-item').forEach(item => {
        const k = item.querySelector('.tls-key').value.trim();
        const v = item.querySelector('.tls-value').value.trim();
        if (k) local_storage[k] = v;
    });

    const payload = {
        name,
        description: document.getElementById('tf-desc').value.trim(),
        domain: document.getElementById('tf-domain').value.trim() || null,
        headers,
        cookies,
        local_storage,
        shared_user_ids: getSelectedTagValues('tf-shared-users'),
    };

    const editId = document.getElementById('tf-edit-id').value;
    const url = editId ? `${API_BASE}/api/tokens/${editId}` : `${API_BASE}/api/tokens`;
    const method = editId ? 'PUT' : 'POST';

    try {
        const resp = await fetchWithCredentials(url, {
            method,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });

        if (!resp.ok) throw new Error('保存失败');

        showToast('Token 配置已保存', 'success');
        hideTokenForm();
        loadTokens(1);
    } catch (e) {
        showToast(`保存失败: ${e.message}`, 'error');
    }
}

async function editToken(id) {
    // 先关闭其他详情面板
    closeAllDetailPanels();

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens/${id}`);
        const errMsg = await parseResponseError(resp, '加载Token失败');
        if (errMsg) throw new Error(errMsg);

        const token = await resp.json();
        showTokenForm(token);
    } catch (e) {
        handleApiError(e, '加载Token');
    }
}

// 查看 Token 详情
async function viewToken(id) {
    console.log('viewToken 接收到的 id:', id); // 调试日志
    // 先关闭其他详情面板
    closeAllDetailPanels();

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens/${id}`);
        const errMsg = await parseResponseError(resp, '加载Token失败');
        if (errMsg) throw new Error(errMsg);

        const token = await resp.json();
        console.log('Token 详情数据:', token); // 调试日志
        showTokenDetailPanel(token);
    } catch (e) {
        handleApiError(e, '加载Token');
    }
}

// 显示 Token 详情面板（右侧）
function showTokenDetailPanel(token) {
    const container = document.getElementById('token-detail-container');

    // Hide form panels when showing detail
    document.getElementById('token-form-panel').style.display = 'none';
    document.getElementById('auto-login-panel').style.display = 'none';

    const panel = document.createElement('div');
    panel.id = 'token-detail-panel';
    panel.className = 'detail-panel';
    panel.style.marginTop = '0';
    panel.style.border = 'none';
    panel.style.boxShadow = 'none';
    panel.style.padding = '0';

    panel.innerHTML = `
        <div class="detail-panel-header">
            <h3>🔐 Token 详情</h3>
            <button class="detail-panel-close" onclick="hideTokenDetail()">✕</button>
        </div>

        <!-- 基本信息 -->
        <div class="detail-panel-grid">
            <div class="detail-panel-stat">
                <div class="stat-label">配置名称</div>
                <div class="stat-value">${escapeHtml(token.name || '-')}</div>
            </div>
            <div class="detail-panel-stat">
                <div class="stat-label">适用域名</div>
                <div class="stat-value">${escapeHtml(token.domain || '-')}</div>
            </div>
            <div class="detail-panel-stat">
                <div class="stat-label">描述</div>
                <div class="stat-value">${escapeHtml(token.description || '-')}</div>
            </div>
        </div>

        <!-- Headers -->
        <div class="detail-panel-section">
            <h4>📝 Headers (${(token.headers || []).length}项)</h4>
            ${(token.headers || []).length > 0 ? `
            <table class="detail-panel-table">
                <tr>
                    <th>Key</th>
                    <th>Value</th>
                </tr>
                ${token.headers.map(h => `
                <tr>
                    <td>${escapeHtml(h.key)}</td>
                    <td>${escapeHtml(h.value)}</td>
                </tr>
                `).join('')}
            </table>
            ` : '<div class="stat-label">无</div>'}
        </div>

        <!-- Cookies -->
        <div class="detail-panel-section">
            <h4>🍪 Cookies (${(token.cookies || []).length}项)</h4>
            ${(token.cookies || []).length > 0 ? `
            <table class="detail-panel-table">
                <tr>
                    <th>Name</th>
                    <th>Value</th>
                    <th>Domain</th>
                </tr>
                ${token.cookies.map(c => `
                <tr>
                    <td>${escapeHtml(c.name)}</td>
                    <td>${escapeHtml(c.value)}</td>
                    <td>${escapeHtml(c.domain || '-')}</td>
                </tr>
                `).join('')}
            </table>
            ` : '<div class="stat-label">无</div>'}
        </div>

        <!-- LocalStorage -->
        <div class="detail-panel-section">
            <h4>💾 LocalStorage (${Object.keys(token.local_storage || {}).length}项)</h4>
            ${Object.keys(token.local_storage || {}).length > 0 ? `
            <table class="detail-panel-table">
                <tr>
                    <th>Key</th>
                    <th>Value</th>
                </tr>
                ${Object.entries(token.local_storage || {}).map(([k, v]) => `
                <tr>
                    <td>${escapeHtml(k)}</td>
                    <td>${escapeHtml(v)}</td>
                </tr>
                `).join('')}
            </table>
            ` : '<div class="stat-label">无</div>'}
        </div>

        <!-- 操作按钮 -->
        <div class="detail-panel-footer">
            <button class="btn btn-primary" onclick="editToken('${token.id}'); hideTokenDetail();">
                ✏️ 编辑
            </button>
            <button class="btn" onclick="hideTokenDetail()">
                ✕ 关闭
            </button>
        </div>
    `;

    container.innerHTML = '';
    container.appendChild(panel);
    container.style.display = 'block';
}

function hideTokenDetail() {
    document.getElementById('token-detail-container').style.display = 'none';
}

async function deleteToken(id) {
    if (!confirm('确定要删除此 Token 配置吗？')) return;

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens/${id}`, { method: 'DELETE' });
        const errMsg = await parseResponseError(resp, '删除Token失败');
        if (errMsg) throw new Error(errMsg);
        
        showToast('已删除', 'success');
        loadTokens();
    } catch (e) {
        handleApiError(e, '删除Token');
    }
}

// ==================== 历史记录 ====================

async function loadHistory(page) {
    if (page) _pagination.history.page = page;
    showListLoading('history-list');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history?page=${_pagination.history.page}&page_size=${_pagination.history.pageSize}${_searchKeyword.history ? '&keyword=' + encodeURIComponent(_searchKeyword.history) : ''}${_filterSimilarity.history != null ? '&similarity_max=' + _filterSimilarity.history : ''}${_filterSimilarityMin.history != null ? '&similarity_min=' + _filterSimilarityMin.history : ''}${_activeGroup.history ? '&group_id=' + encodeURIComponent(_activeGroup.history) : ''}`);
        const raw = await resp.json();
        const isLegacy = Array.isArray(raw);
        const history = isLegacy ? raw : (raw.items || []);
        _pagination.history.total = isLegacy ? raw.length : (raw.total || 0);
        _pagination.history.page = isLegacy ? 1 : (raw.page || 1);
        if (history.length === 0 && _pagination.history.page > 1) {
            const lastPage = Math.ceil(_pagination.history.total / _pagination.history.pageSize) || 1;
            loadHistory(lastPage);
            return;
        }
        renderHistory(history);
        renderPagination('history-list', _pagination.history, loadHistory);
    } catch (e) {
        console.error('加载历史失败:', e);
    }
}

function renderHistory(history) {
    _selected.history.clear();
    const selAll = document.getElementById('select-all-history');
    if (selAll) selAll.checked = false;
    updateBatchUI('history');
    const container = document.getElementById('history-list');
    if (!history.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无历史记录</p></div>';
        return;
    }

    console.log('历史记录数据:', history); // 添加调试日志

    container.innerHTML = history.map(h => {
        // 确保 id 有效
        const recordId = h.id || h.history_id || 'unknown';
        const simClass = h.similarity > 95 ? 'high' : h.similarity > 80 ? 'medium' : 'low';
        const _hLabel = getSimilarityLabel(h.similarity);
        const time = new Date(h.created_at * 1000).toLocaleString('zh-CN');
        return `
            <div class="history-item">
                <div class="history-similarity ${simClass}">${h.similarity}% <span class="${_hLabel.cls}">${_hLabel.text}</span></div>
                <div class="history-details">
                    ${h.task_name ? `<div style="font-weight:600;margin-bottom:4px;">${escapeHtml(h.task_name)}</div>` : ''}
                    <div class="history-url-row">
                        <span class="url-badge badge-a">A</span>
                        <span class="url-text">${escapeHtml(h.page_a_url)}</span>
                    </div>
                    <div class="history-url-row">
                        <span class="url-badge badge-b">B</span>
                        <span class="url-text">${escapeHtml(h.page_b_url)}</span>
                    </div>
                </div>
                <div class="history-time">${time}</div>
                <div class="history-actions">
                    <button class="btn-sm" onclick="loadHistoryDetail('${recordId}')" title="查看详情">👁 详情</button>
                    <button class="btn-sm btn-primary" onclick="copyHistoryToForm('${recordId}')" title="复制到表单">📋 复制</button>
                    <button class="btn-sm btn-danger" onclick="deleteHistoryItem('${recordId}')" title="删除">🗑️ 删除</button>
                </div>
                <input type="checkbox" class="card-checkbox cb-history" data-id="${recordId}" onchange="toggleSelectItem('history','${recordId}')">
            </div>
        `;
    }).join('');
}

async function loadHistoryDetail(historyId) {
    if (!historyId || historyId === 'undefined') {
        console.error('无效的历史记录 ID:', historyId);
        showToast('无法加载详情，ID无效', 'error');
        return;
    }
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history/${historyId}`);
        const errMsg = await parseResponseError(resp, '加载详情失败');
        if (errMsg) throw new Error(errMsg);

        const detail = await resp.json();
        showHistoryDetailModal(detail);
    } catch (e) {
        handleApiError(e, '加载历史详情');
    }
}

function showHistoryDetailModal(detail) {
    console.log('[历史详情] screenshot_a_url=', detail.screenshot_a_url);
    console.log('[历史详情] screenshot_b_url=', detail.screenshot_b_url);
    console.log('[历史详情] diff_image_url=', detail.diff_image_url);

    const container = document.getElementById('history-detail-container');

    // 创建详情面板
    const panel = document.createElement('div');
    panel.id = 'history-detail-panel';
    panel.className = 'detail-panel';
    panel.style.marginTop = '0';
    panel.style.border = 'none';
    panel.style.boxShadow = 'none';
    panel.style.padding = '0';

    // 解析配置
    const pageA = detail.page_a_config || {};
    const pageB = detail.page_b_config || {};
    const viewport = detail.viewport_config || {};

    const simColor = detail.similarity > 95 ? '#28a745' : detail.similarity > 80 ? '#ffc107' : '#dc3545';

    panel.innerHTML = `
        <div class="detail-panel-header">
            <h3>📋 历史记录详情</h3>
            <button class="detail-panel-close" onclick="hideHistoryDetail()">✕</button>
        </div>

        <!-- 基本信息 -->
        <div class="detail-panel-grid">
            <div class="detail-panel-stat">
                <div class="stat-label">相似度</div>
                <div class="stat-value" style="color:${simColor}">${detail.similarity}% <span class="${getSimilarityLabel(detail.similarity).cls}">${getSimilarityLabel(detail.similarity).text}</span></div>
            </div>
            <div class="detail-panel-stat">
                <div class="stat-label">差异像素</div>
                <div class="stat-value">${detail.diff_pixel_count || 0}</div>
            </div>
            <div class="detail-panel-stat">
                <div class="stat-label">任务名称</div>
                <div class="stat-value">${escapeHtml(detail.task_name || '-')}</div>
            </div>
            <div class="detail-panel-stat">
                <div class="stat-label">创建时间</div>
                <div class="stat-value">${new Date(detail.created_at * 1000).toLocaleString('zh-CN')}</div>
            </div>
        </div>

        <!-- 页面截图 -->
        <div class="detail-panel-section">
            <h4>🖼️ 对比截图</h4>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
                <div>
                    <div class="stat-label" style="margin-bottom:6px;">页面A: ${escapeHtml(detail.page_a_url || '')}</div>
                    ${detail.screenshot_a_url ? `<img src="${proxyImageUrl(detail.screenshot_a_url)}" style="width:100%;border-radius:6px;border:1px solid var(--border);cursor:pointer;" onclick="openImageModal(this.src)" onerror="console.error('[img onerror] A截图加载失败:', this.src); this.style.border='2px solid red'; this.alt='加载失败'" title="点击查看大图">` : '<div style="background:var(--bg);height:200px;display:flex;align-items:center;justify-content:center;color:var(--text-muted);border-radius:6px;">无截图</div>'}
                </div>
                <div>
                    <div class="stat-label" style="margin-bottom:6px;">页面B: ${escapeHtml(detail.page_b_url || '')}</div>
                    ${detail.screenshot_b_url ? `<img src="${proxyImageUrl(detail.screenshot_b_url)}" style="width:100%;border-radius:6px;border:1px solid var(--border);cursor:pointer;" onclick="openImageModal(this.src)" onerror="console.error('[img onerror] B截图加载失败:', this.src); this.style.border='2px solid red'; this.alt='加载失败'" title="点击查看大图">` : '<div style="background:var(--bg);height:200px;display:flex;align-items:center;justify-content:center;color:var(--text-muted);border-radius:6px;">无截图</div>'}
                </div>
            </div>
            ${detail.diff_image_url ? `
            <div style="margin-top:12px;">
                <div class="stat-label" style="margin-bottom:6px;">差异图:</div>
                <img src="${proxyImageUrl(detail.diff_image_url)}" style="width:50%;border-radius:6px;border:1px solid var(--border);cursor:pointer;" onclick="openImageModal(this.src)" onerror="console.error('[img onerror] 差异图加载失败:', this.src); this.style.border='2px solid red'; this.alt='加载失败'" title="点击查看大图">
            </div>
            ` : ''}
        </div>

        <!-- 页面配置 -->
        <div class="detail-panel-section">
            <h4>⚙️ 页面配置</h4>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
                <div class="detail-panel-stat">
                    <div class="stat-value">🅰️ 页面A</div>
                    <div class="stat-label" style="word-break:break-all;">${escapeHtml(pageA.url || '-')}</div>
                    ${pageA.headers && pageA.headers.length ? `<div class="stat-label" style="margin-top:8px;"><strong>Headers:</strong> ${pageA.headers.length}项</div>` : ''}
                    ${pageA.cookies && pageA.cookies.length ? `<div class="stat-label"><strong>Cookies:</strong> ${pageA.cookies.length}项</div>` : ''}
                    ${pageA.token_id ? `<div class="stat-label"><strong>Token:</strong> ${escapeHtml(pageA.token_id)}</div>` : ''}
                </div>
                <div class="detail-panel-stat">
                    <div class="stat-value">🅱️ 页面B</div>
                    <div class="stat-label" style="word-break:break-all;">${escapeHtml(pageB.url || '-')}</div>
                    ${pageB.headers && pageB.headers.length ? `<div class="stat-label" style="margin-top:8px;"><strong>Headers:</strong> ${pageB.headers.length}项</div>` : ''}
                    ${pageB.cookies && pageB.cookies.length ? `<div class="stat-label"><strong>Cookies:</strong> ${pageB.cookies.length}项</div>` : ''}
                    ${pageB.token_id ? `<div class="stat-label"><strong>Token:</strong> ${escapeHtml(pageB.token_id)}</div>` : ''}
                </div>
            </div>
        </div>

        <!-- 视口配置 -->
        <div class="detail-panel-section">
            <h4>📐 视口配置</h4>
            <div class="detail-panel-stat" style="display:flex;gap:20px;flex-wrap:wrap;">
                <div><span class="stat-label">宽度:</span> ${viewport.width || 1920}px</div>
                <div><span class="stat-label">高度:</span> ${viewport.height || 1080}px</div>
                <div><span class="stat-label">全页截图:</span> ${detail.full_page ? '是' : '否'}</div>
                <div><span class="stat-label">下滑截图:</span> ${detail.scroll_before_capture ? '是' : '否'}</div>
                <div><span class="stat-label">阈值:</span> ${detail.threshold !== undefined ? detail.threshold : 0}</div>
                <div><span class="stat-label">加载等待:</span> ${detail.wait_after_load || 5000}ms</div>
            </div>
        </div>

        <!-- 操作按钮 -->
        <div class="detail-panel-footer">
            <button class="btn btn-primary" onclick="copyHistoryDetailToForm('${detail.id}'); hideHistoryDetail();">
                📋 复制并使用
            </button>
            <button class="btn" onclick="hideHistoryDetail()">
                ✕ 关闭
            </button>
        </div>
    `;

    // 插入到右侧详情容器
    container.innerHTML = '';
    container.appendChild(panel);
    container.style.display = 'block';
}

function hideHistoryDetail() {
    document.getElementById('history-detail-container').style.display = 'none';
}

async function copyHistoryToForm(historyId) {
    await copyHistoryDetailToForm(historyId);
}

async function copyHistoryDetailToForm(historyId) {
    if (!historyId || historyId === 'undefined') {
        console.error('无效的历史记录 ID:', historyId);
        showToast('无法复制，ID无效', 'error');
        return;
    }
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history/${historyId}`);
        if (!resp.ok) throw new Error('加载失败');
        const detail = await resp.json();
        const pageA = detail.page_a_config || {};
        const pageB = detail.page_b_config || {};

        // 任务名称
        const taskNameEl = document.getElementById('task-name');
        if (taskNameEl) {
            taskNameEl.value = detail.task_name || '';
        }

        // 填充表单
        document.getElementById('url-a').value = detail.page_a_url || '';
        document.getElementById('url-b').value = detail.page_b_url || '';

        // 视口配置
        if (detail.viewport_config) {
            document.getElementById('viewport-w').value = detail.viewport_config.width || 1920;
            document.getElementById('viewport-h').value = detail.viewport_config.height || 1080;
        }

        // 其他配置
        document.getElementById('full-page').checked = detail.full_page !== false;
        document.getElementById('scroll-before-capture').checked = detail.scroll_before_capture || false;
        const thresholdEl = document.getElementById('threshold');
        if (thresholdEl) {
            thresholdEl.value = detail.threshold !== undefined ? detail.threshold : 0;
            document.getElementById('threshold-val').textContent = detail.threshold !== undefined ? detail.threshold : 0;
        }
        document.getElementById('wait-after-load').value = detail.wait_after_load || 5000;

        // Token 选择（无 token 时重置为空）
        document.getElementById('token-a').value = pageA.token_id || '';
        document.getElementById('token-b').value = pageB.token_id || '';

        // 等待选择器
        const waitForA = document.getElementById('wait-for-a');
        const waitForB = document.getElementById('wait-for-b');
        if (waitForA) waitForA.value = pageA.wait_for || '';
        if (waitForB) waitForB.value = pageB.wait_for || '';

        // Headers 回填
        _restoreHeaders('a', pageA.headers || []);
        _restoreHeaders('b', pageB.headers || []);

        // Actions（操作步骤）回填
        _restoreActions('a', pageA.actions || []);
        _restoreActions('b', pageB.actions || []);

        // 切换到对比标签
        document.querySelector('[data-tab="compare"]').click();

        showToast('已复制到表单，可修改后点击比较', 'success');
    } catch (e) {
        showToast('复制失败: ' + e.message, 'error');
    }
}

function _restoreHeaders(side, headers) {
    const container = document.getElementById(`headers-${side}`);
    if (!container) return;
    container.innerHTML = '';
    headers.forEach(h => {
        const key = h.key || '';
        const value = h.value || '';
        if (!key && !value) return;
        const item = document.createElement('div');
        item.className = 'list-item';
        item.innerHTML = `
            <input type="text" placeholder="Header 名 (如 Authorization)" class="header-key" value="${escapeAttr(key)}">
            <input type="text" placeholder="值 (如 Bearer xxx)" class="header-value" value="${escapeAttr(value)}">
            <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
        `;
        container.appendChild(item);
    });
}

function _restoreActions(side, actions) {
    const container = document.getElementById(`actions-${side}`);
    if (!container) return;
    container.innerHTML = '';
    actionCounters[side] = 0;
    actions.forEach(act => {
        actionCounters[side]++;
        const num = actionCounters[side];
        const type = act.type || 'click';
        const selectorType = act.selector_type || 'css';
        const selector = act.selector || '';
        const delay = act.delay !== undefined ? act.delay : 500;
        const waitNav = act.wait_for_navigation || false;
        let value = act.value || '';
        if (type === 'scroll' && act.y) value = String(act.y);

        const item = document.createElement('div');
        item.className = 'action-item';
        item.innerHTML = `
            <span class="action-number">${num}</span>
            <select class="action-type" onchange="onActionTypeChange(this)">
                <option value="click"${type === 'click' ? ' selected' : ''}>🖱️ 点击</option>
                <option value="input"${type === 'input' ? ' selected' : ''}>⌨️ 输入</option>
                <option value="hover"${type === 'hover' ? ' selected' : ''}>👆 悬停</option>
                <option value="scroll"${type === 'scroll' ? ' selected' : ''}>📜 滚动</option>
                <option value="wait"${type === 'wait' ? ' selected' : ''}>⏱️ 等待</option>
                <option value="select"${type === 'select' ? ' selected' : ''}>📋 下拉选择</option>
                <option value="press_key"${type === 'press_key' ? ' selected' : ''}>🔤 按键</option>
            </select>
            <select class="action-selector-type" title="选择器类型">
                <option value="css"${selectorType === 'css' ? ' selected' : ''}>CSS</option>
                <option value="xpath"${selectorType === 'xpath' ? ' selected' : ''}>XPath</option>
                <option value="text"${selectorType === 'text' ? ' selected' : ''}>文本</option>
                <option value="id"${selectorType === 'id' ? ' selected' : ''}>ID</option>
                <option value="test_id"${selectorType === 'test_id' ? ' selected' : ''}>TestID</option>
            </select>
            <input type="text" placeholder="选择器表达式" class="action-selector" value="${escapeAttr(selector)}">
            <input type="text" placeholder="值/内容" class="action-value" value="${escapeAttr(value)}">
            <input type="number" placeholder="延迟(ms)" class="action-delay" value="${delay}" style="width:80px;">
            <label class="action-nav-label" title="操作后等待页面跳转到新页面">
                <input type="checkbox" class="action-wait-nav"${waitNav ? ' checked' : ''}> 等待跳转
            </label>
            <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
        `;
        container.appendChild(item);

        // 触发显示/隐藏逻辑
        const typeSelect = item.querySelector('.action-type');
        onActionTypeChange(typeSelect);
    });
}

function escapeAttr(str) {
    if (!str) return '';
    return String(str).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

async function deleteHistoryItem(id) {
    if (!confirm('确定要删除这条历史记录吗？')) return;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history/${id}`, { method: 'DELETE' });
        const errMsg = await parseResponseError(resp, '删除失败');
        if (errMsg) throw new Error(errMsg);
        showToast('已删除', 'success');
        loadHistory();
    } catch (e) {
        handleApiError(e, '删除历史记录');
    }
}

async function restoreHistoryItem(id) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history/${id}/restore`, { method: 'POST' });
        const errMsg = await parseResponseError(resp, '恢复失败');
        if (errMsg) throw new Error(errMsg);
        showToast('已恢复', 'success');
        loadDeletedHistory();
    } catch (e) {
        handleApiError(e, '恢复历史记录');
    }
}

let _deletedHistoryPagination = { page: 1, pageSize: 10, total: 0 };

async function loadDeletedHistory(page) {
    if (page) _deletedHistoryPagination.page = page;
    const container = document.getElementById('history-list');
    showListLoading('history-list');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history/deleted?page=${_deletedHistoryPagination.page}&page_size=${_deletedHistoryPagination.pageSize}`);
        const raw = await resp.json();
        const items = Array.isArray(raw) ? raw : (raw.items || []);
        _deletedHistoryPagination.total = Array.isArray(raw) ? raw.length : (raw.total || 0);
        _deletedHistoryPagination.page = Array.isArray(raw) ? 1 : (raw.page || 1);
        renderDeletedHistory(items);
        renderPagination('history-list', _deletedHistoryPagination, loadDeletedHistory);
    } catch (e) {
        console.error('加载已删除历史失败:', e);
    }
}

function renderDeletedHistory(items) {
    const container = document.getElementById('history-list');
    if (!items.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无已删除的历史记录</p></div>';
        return;
    }
    container.innerHTML = items.map(h => {
        const recordId = h.id || h.history_id || 'unknown';
        const simClass = h.similarity > 95 ? 'high' : h.similarity > 80 ? 'medium' : 'low';
        const _hLabel = getSimilarityLabel(h.similarity);
        const time = new Date(h.created_at * 1000).toLocaleString('zh-CN');
        return `
            <div class="history-item" style="opacity:0.7;">
                <div class="history-similarity ${simClass}">${h.similarity}% <span class="${_hLabel.cls}">${_hLabel.text}</span></div>
                <div class="history-details">
                    ${h.task_name ? `<div style="font-weight:600;margin-bottom:4px;">${escapeHtml(h.task_name)}</div>` : ''}
                    <div class="history-urls">
                        🅰️ ${escapeHtml(h.page_a_url)}<br>
                        🅱️ ${escapeHtml(h.page_b_url)}
                    </div>
                </div>
                <div class="history-time">${time}</div>
                <div class="history-actions">
                    <button class="btn-sm btn-primary" onclick="restoreHistoryItem('${recordId}')" title="恢复">♻️ 恢复</button>
                </div>
            </div>
        `;
    }).join('');
}

let _showingDeletedHistory = false;
function toggleDeletedHistory() {
    _showingDeletedHistory = !_showingDeletedHistory;
    const btn = document.getElementById('btn-toggle-deleted-history');
    const searchBar = document.querySelector('#tab-history .search-bar');
    if (_showingDeletedHistory) {
        btn.textContent = '📋 返回列表';
        if (searchBar) searchBar.style.display = 'none';
        _searchKeyword.history = '';
        const input = document.getElementById('search-history');
        if (input) input.value = '';
        loadDeletedHistory(1);
    } else {
        btn.textContent = '🗑️ 已删除';
        if (searchBar) searchBar.style.display = '';
        loadHistory(1);
    }
}

async function clearHistory() {
    if (!confirm('确定要清空所有历史记录吗？')) return;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/history`, { method: 'DELETE' });
        const errMsg = await parseResponseError(resp, '清空历史失败');
        if (errMsg) throw new Error(errMsg);
        
        loadHistory(1);
        showToast('历史已清空', 'success');
    } catch (e) {
        handleApiError(e, '清空历史');
    }
}

// ==================== 工具函数 ====================

// 统一的错误处理函数
function handleApiError(e, operationName = '操作') {
    let errorMsg = `${operationName}失败`;
    
    if (e instanceof TypeError && e.message === 'Failed to fetch') {
        errorMsg = '网络连接失败，请检查网络或服务是否正常';
    } else if (e.message) {
        errorMsg = `${operationName}失败: ${e.message}`;
    }
    
    console.error(`[API Error] ${operationName}:`, e);
    showToast(errorMsg, 'error');
    return errorMsg;
}

// 解析响应错误
async function parseResponseError(resp, defaultMsg = '请求失败') {
    if (!resp.ok) {
        try {
            const err = await resp.json();
            return err.detail || err.message || defaultMsg;
        } catch {
            return resp.statusText || defaultMsg;
        }
    }
    return null;
}

function showToast(msg, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = msg;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.animation = 'slideOut 0.3s ease forwards';
        toast.addEventListener('animationend', () => toast.remove());
        setTimeout(() => { if (toast.parentNode) toast.remove(); }, 500);
    }, 3700);
}

function showListLoading(containerId) {
    const el = document.getElementById(containerId);
    if (el) el.innerHTML = '<div class="list-loading"><div class="spinner-sm"></div>加载中...</div>';
}

function escapeHtml(str) {
    if (!str) return '';
    return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
              .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}

function formatNumber(n) {
    if (n == null) return '0';
    if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
    return n.toString();
}

function truncateUrl(url, maxLen = 40) {
    if (!url) return '';
    return url.length > maxLen ? url.substring(0, maxLen) + '...' : url;
}

// ==================== 定时任务管理 ====================

async function loadScheduledTasks(page) {
    if (page) _pagination.scheduled.page = page;
    showListLoading('scheduled-list');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks?page=${_pagination.scheduled.page}&page_size=${_pagination.scheduled.pageSize}${_searchKeyword.scheduled ? '&keyword=' + encodeURIComponent(_searchKeyword.scheduled) : ''}${_filterSimilarityMin.scheduled != null ? '&similarity_min=' + _filterSimilarityMin.scheduled : ''}${_filterSimilarity.scheduled != null ? '&similarity_max=' + _filterSimilarity.scheduled : ''}${_filterStatus.scheduled != null ? '&enabled=' + _filterStatus.scheduled : ''}${_activeGroup.scheduled ? '&group_id=' + encodeURIComponent(_activeGroup.scheduled) : ''}`);
        const raw = await resp.json();
        const isLegacy = Array.isArray(raw);
        const tasks = isLegacy ? raw : (raw.items || []);
        _pagination.scheduled.total = isLegacy ? raw.length : (raw.total || 0);
        _pagination.scheduled.page = isLegacy ? 1 : (raw.page || 1);
        if (tasks.length === 0 && _pagination.scheduled.page > 1) {
            const lastPage = Math.ceil(_pagination.scheduled.total / _pagination.scheduled.pageSize) || 1;
            loadScheduledTasks(lastPage);
            return;
        }
        renderScheduledList(tasks);
        renderPagination('scheduled-list', _pagination.scheduled, loadScheduledTasks);
    } catch (e) {
        console.error('加载定时任务失败:', e);
    }
}

function renderScheduledList(tasks) {
    _selected.scheduled.clear();
    const selAll = document.getElementById('select-all-scheduled');
    if (selAll) selAll.checked = false;
    updateBatchUI('scheduled');
    const container = document.getElementById('scheduled-list');
    if (!tasks.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无定时任务</p></div>';
        return;
    }
    container.innerHTML = tasks.map(t => {
        const statusClass = t.enabled ? 'status-active' : 'status-paused';
        const statusText = t.enabled ? '运行中' : '已暂停';
        const lastRun = t.last_run_at ? new Date(t.last_run_at * 1000).toLocaleString('zh-CN') : '从未执行';
        const simDisplay = t.last_similarity !== null && t.last_similarity !== undefined ? t.last_similarity + '%' : '--';
        const simColor = t.last_similarity == null ? '#888' : t.last_similarity > 95 ? 'var(--success)' : t.last_similarity > 80 ? 'var(--warning)' : 'var(--danger)';
        const _stLabel = t.last_similarity != null ? getSimilarityLabel(t.last_similarity) : null;
        const _isShared = _currentUser?.open_id && t.user_id && t.user_id !== _currentUser.open_id;
        return `
            <div class="scheduled-card">
                <div style="flex:1;min-width:0">
                    <div class="scheduled-name">
                        <span class="scheduled-status ${statusClass}"></span>
                        ${escapeHtml(t.name)}
                        <span class="scheduled-badge">${statusText}</span>
                        ${_isShared ? '<span class="shared-badge">共享</span>' : ''}
                    </div>
                    <div class="scheduled-meta">
                        🅰️ ${escapeHtml(t.page_a.url)}<br>
                        🅱️ ${escapeHtml(t.page_b.url)}
                    </div>
                    <div class="scheduled-meta-row">
                        <span>⏱️ 每 ${t.interval_minutes} 分钟</span>
                        ${t.scroll_before_capture ? '<span>📜 自动下滑</span>' : ''}
                        <span>上次: ${lastRun}</span>
                        <span>相似度: <b style="color:${simColor}">${simDisplay}</b>${_stLabel ? ' <span class="' + _stLabel.cls + '">' + _stLabel.text + '</span>' : ''}</span>
                    </div>
                    <div class="scheduled-actions">
                        <button onclick="toggleScheduledTask('${t.id}', ${!t.enabled})" title="${t.enabled ? '暂停' : '启用'}">
                            ${t.enabled ? '⏸️ 暂停' : '▶️ 启用'}
                        </button>
                        <button onclick="runScheduledTaskNow('${t.id}')" title="立即执行">🚀 执行</button>
                        <button data-action="viewTaskRuns" data-id="${escapeAttr(t.id)}" data-name="${escapeAttr(t.name || '')}" title="查看记录">📋 记录</button>
                        <button onclick="editScheduledTask('${t.id}')">✏️ 编辑</button>
                        <button class="btn-del" onclick="deleteScheduledTask('${t.id}')">🗑️ 删除</button>
                    </div>
                </div>
                <input type="checkbox" class="card-checkbox cb-scheduled" data-id="${t.id}" onchange="toggleSelectItem('scheduled','${t.id}')">
            </div>
        `;
    }).join('');
}

let _sfEditEnabled = true;
let _sfOriginalData = null;  // 编辑时保存原始完整数据，防止保存时丢失表单外字段

function showScheduledForm(editData = null) {
    _sfEditEnabled = editData ? !!editData.enabled : true;
    _sfOriginalData = editData;
    // Hide runs panel when showing form
    document.getElementById('scheduled-runs-panel').style.display = 'none';
    document.getElementById('scheduled-form-panel').style.display = 'block';
    document.getElementById('sf-title').textContent = editData ? '编辑定时任务' : '新建定时任务';
    document.getElementById('sf-edit-id').value = editData ? editData.id : '';
    document.getElementById('sf-name').value = editData ? editData.name : '';
    document.getElementById('sf-url-a').value = editData ? editData.page_a.url : '';
    document.getElementById('sf-url-b').value = editData ? editData.page_b.url : '';
    document.getElementById('sf-interval').value = editData ? editData.interval_minutes : 60;
    document.getElementById('sf-threshold').value = editData ? editData.threshold : 0.1;
    document.getElementById('sf-full-page').checked = editData ? editData.full_page : true;
    document.getElementById('sf-scroll').checked = editData ? editData.scroll_before_capture : false;
    document.getElementById('sf-token-a').value = editData?.page_a?.token_id || '';
    document.getElementById('sf-token-b').value = editData?.page_b?.token_id || '';

    // 飞书通知设置
    document.getElementById('sf-notify-failure').checked = editData ? !!editData.notify_on_failure : false;
    document.getElementById('sf-notify-threshold').checked = editData ? !!editData.notify_on_threshold : false;
    document.getElementById('sf-feishu-webhook').value = editData?.feishu_webhook || '';

    // Notification recipients
    _notifySelectedCache['sf'] = {
        users: editData?.notify_user_open_ids || [],
        chats: editData?.notify_chat_ids || [],
    };
    document.getElementById('sf-notify-users').innerHTML = '';
    document.getElementById('sf-notify-chats').innerHTML = '';
    toggleNotifyRecipients('sf');

    // Shared users
    _sharedSelectedCache['sf'] = editData?.shared_user_ids || [];
    document.getElementById('sf-shared-users').innerHTML = '';
    _loadSharedUsers('sf', editData?.user_id || _currentUser?.id);

    // 忽略图片
    document.getElementById('sf-ignore-images').checked = editData ? !!editData.ignore_images : false;
    document.getElementById('sf-ignore-image-selectors').value = editData?.ignore_image_selectors?.join(', ') || '';
    document.getElementById('sf-ignore-image-selectors-group').style.display = (editData && editData.ignore_images) ? '' : 'none';

    document.getElementById('sf-headers-a').innerHTML = '';
    document.getElementById('sf-headers-b').innerHTML = '';
    if (editData) {
        (editData.page_a.headers || []).forEach(h => addSfHeader('a', h.key, h.value));
        (editData.page_b.headers || []).forEach(h => addSfHeader('b', h.key, h.value));
    }
}

function hideScheduledForm() {
    document.getElementById('scheduled-form-panel').style.display = 'none';
}

function addSfHeader(side, key = '', value = '') {
    const container = document.getElementById(`sf-headers-${side}`);
    const item = document.createElement('div');
    item.className = 'list-item';
    item.innerHTML = `
        <input type="text" placeholder="Header 名" class="sfh-key" value="${escapeHtml(key)}">
        <input type="text" placeholder="值" class="sfh-value" value="${escapeHtml(value)}">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function getSfHeaders(side) {
    const items = document.querySelectorAll(`#sf-headers-${side} .list-item`);
    const headers = [];
    items.forEach(item => {
        const key = item.querySelector('.sfh-key').value.trim();
        const value = item.querySelector('.sfh-value').value.trim();
        if (key && value) headers.push({ key, value });
    });
    return headers;
}

async function saveScheduledTask() {
    const nameInput = document.getElementById('sf-name').value.trim();
    const urlA = document.getElementById('sf-url-a').value.trim();
    const urlB = document.getElementById('sf-url-b').value.trim();
    if (!urlA || !urlB) {
        showToast('请填写两个 URL', 'error');
        return;
    }

    // 如果用户没有输入名称，自动生成：用户飞书名 + 时间戳
    let taskName = nameInput;
    if (!taskName) {
        const userName = _currentUser?.name || '任务';
        const timestamp = new Date().toLocaleString('zh-CN', {
            month: '2-digit',
            day: '2-digit',
            hour: '2-digit',
            minute: '2-digit'
        }).replace(/\s/g, '');
        taskName = `${userName}_${timestamp}`;
    }

    const editId = document.getElementById('sf-edit-id').value;

    // 编辑时合并原始数据中表单未展示的字段（viewport, cookies, actions, wait_for 等）
    const origA = _sfOriginalData?.page_a || {};
    const origB = _sfOriginalData?.page_b || {};
    const payload = {
        name: taskName,
        page_a: {
            ...origA,
            url: urlA,
            headers: getSfHeaders('a'),
            token_id: document.getElementById('sf-token-a').value || null,
        },
        page_b: {
            ...origB,
            url: urlB,
            headers: getSfHeaders('b'),
            token_id: document.getElementById('sf-token-b').value || null,
        },
        viewport: _sfOriginalData?.viewport || undefined,
        interval_minutes: parseInt(document.getElementById('sf-interval').value) || 60,
        threshold: parseFloat(document.getElementById('sf-threshold').value) || 0.1,
        full_page: document.getElementById('sf-full-page').checked,
        scroll_before_capture: document.getElementById('sf-scroll').checked,
        ignore_images: document.getElementById('sf-ignore-images').checked,
        ignore_image_selectors: (document.getElementById('sf-ignore-image-selectors').value.trim() || '').split(',').map(s => s.trim()).filter(Boolean),
        enabled: editId ? _sfEditEnabled : true,
        notify_on_failure: document.getElementById('sf-notify-failure').checked,
        notify_on_threshold: document.getElementById('sf-notify-threshold').checked,
        feishu_webhook: document.getElementById('sf-feishu-webhook').value.trim() || undefined,
        notify_user_open_ids: getSelectedTagValues('sf-notify-users'),
        notify_chat_ids: getSelectedTagValues('sf-notify-chats'),
        shared_user_ids: getSelectedTagValues('sf-shared-users'),
    };
    const url = editId ? `${API_BASE}/api/scheduled-tasks/${editId}` : `${API_BASE}/api/scheduled-tasks`;
    const method = editId ? 'PUT' : 'POST';

    try {
        const resp = await fetchWithCredentials(url, {
            method,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        if (!resp.ok) throw new Error('保存失败');
        showToast('定时任务已保存', 'success');
        hideScheduledForm();
        loadScheduledTasks(1);
    } catch (e) {
        showToast(`保存失败: ${e.message}`, 'error');
    }
}

async function editScheduledTask(id) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks/${id}`);
        const errMsg = await parseResponseError(resp, '加载任务失败');
        if (errMsg) throw new Error(errMsg);
        
        const task = await resp.json();
        showScheduledForm(task);
    } catch (e) {
        handleApiError(e, '加载定时任务');
    }
}

async function deleteScheduledTask(id) {
    if (!confirm('确定要删除此定时任务吗？')) return;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks/${id}`, { method: 'DELETE' });
        const errMsg = await parseResponseError(resp, '删除任务失败');
        if (errMsg) throw new Error(errMsg);
        
        showToast('已删除', 'success');
        loadScheduledTasks();
    } catch (e) {
        handleApiError(e, '删除定时任务');
    }
}

async function toggleScheduledTask(id, enabled) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks/${id}/toggle?enabled=${enabled}`, { method: 'PATCH' });
        const errMsg = await parseResponseError(resp, '操作失败');
        if (errMsg) throw new Error(errMsg);
        
        loadScheduledTasks();
    } catch (e) {
        handleApiError(e, '切换任务状态');
    }
}

async function runScheduledTaskNow(id) {
    showToast('正在执行对比...', 'info');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks/${id}/run`, { method: 'POST' });
        const errMsg = await parseResponseError(resp, '执行失败');
        if (errMsg) throw new Error(errMsg);
        
        const record = await resp.json();
        if (record.error) {
            showToast(`执行出错: ${record.error}`, 'error');
        } else {
            showToast(`执行完成！相似度: ${record.similarity}% (${getSimilarityLabel(record.similarity).text})`, 'success');
        }
        loadScheduledTasks();
    } catch (e) {
        handleApiError(e, '执行定时任务');
    }
}

async function viewTaskRuns(id, taskName) {
    // Hide form when showing runs
    document.getElementById('scheduled-form-panel').style.display = 'none';
    document.getElementById('scheduled-runs-panel').style.display = 'block';
    document.getElementById('runs-panel-title').textContent = `${taskName} - 执行记录`;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/scheduled-tasks/${id}/runs`);
        if (!resp.ok) {
            document.getElementById('scheduled-runs-list').innerHTML = '<div class="empty-state small"><p>任务不存在或已删除</p></div>';
            return;
        }
        const runs = await resp.json();
        if (!Array.isArray(runs)) {
            document.getElementById('scheduled-runs-list').innerHTML = '<div class="empty-state small"><p>数据异常</p></div>';
            return;
        }
        renderScheduledRuns(runs);
    } catch (e) {
        console.error('加载执行记录失败:', e);
    }
}

function hideRunsPanel() {
    document.getElementById('scheduled-runs-panel').style.display = 'none';
}

function renderScheduledRuns(runs) {
    _runPagination.scheduled.runs = runs;
    _runPagination.scheduled.currentIndex = 0;
    _renderRunAtIndex('scheduled-runs-list', runs, 0, 'scheduled');
}

function renderSingleScheduledRun(r) {
    const timeStr = new Date(r.created_at * 1000).toLocaleString('zh-CN');
    const actionShotsBtn = r.has_action_shots
        ? `<button class="btn-sm" data-action="loadActionShots" data-table="scheduled_runs" data-run-id="${escapeAttr(String(r.id))}" style="margin-left:8px;cursor:pointer;">📸 操作截图</button>`
        : '';
    if (r.error) {
        return `<div class="run-card error">
            <div class="run-header"><span>❌ ${timeStr}</span></div>
            <div class="run-error">${escapeHtml(r.error)}</div>
        </div>`;
    }
    const simColor = r.similarity >= 99 ? '#4caf50' : r.similarity >= 90 ? '#ff9800' : '#f44336';
    const _srLabel = getSimilarityLabel(r.similarity);
    return `<div class="run-card">
        <div class="run-header">
            <span>🔍 ${timeStr}</span>
            <span style="color:${simColor};font-weight:bold;">相似度: ${r.similarity}% <span class="${_srLabel.cls}">${_srLabel.text}</span></span>
            ${actionShotsBtn}
        </div>
        <div class="run-images" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
            <div class="run-img-wrap"><p>页面A</p><img src="${_runImgSrc(r, 'scheduled_runs', 'screenshot_a')}" alt="page_a" loading="lazy" onclick="openImageModal(this.src)"></div>
            <div class="run-img-wrap"><p>页面B</p><img src="${_runImgSrc(r, 'scheduled_runs', 'screenshot_b')}" alt="page_b" loading="lazy" onclick="openImageModal(this.src)"></div>
            <div class="run-img-wrap"><p>差异图</p><img src="${_runImgSrc(r, 'scheduled_runs', 'diff_image')}" alt="diff" loading="lazy" onclick="openImageModal(this.src)"></div>
        </div>
        <div class="action-shots-container" id="action-shots-${escapeAttr(String(r.id))}" style="display:none;"></div>
    </div>`;
}

function _renderRunAtIndex(containerId, runs, index, type) {
    const container = document.getElementById(containerId);
    if (!runs.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无执行记录</p></div>';
        return;
    }
    const total = runs.length;
    const navHtml = total > 1 ? `
        <div class="run-pagination">
            <button class="btn-sm" ${index <= 0 ? 'disabled' : ''} onclick="_changeRunPage('${type}', ${index - 1})">« 上一次</button>
            <span class="run-page-info">第 ${index + 1} / ${total} 次执行</span>
            <button class="btn-sm" ${index >= total - 1 ? 'disabled' : ''} onclick="_changeRunPage('${type}', ${index + 1})">下一次 »</button>
        </div>
    ` : '';
    const cardHtml = type === 'scheduled' ? renderSingleScheduledRun(runs[index]) : renderSingleInspRun(runs[index]);
    container.innerHTML = navHtml + cardHtml;
}

function _changeRunPage(type, newIndex) {
    const runs = _runPagination[type].runs;
    newIndex = Math.max(0, Math.min(newIndex, runs.length - 1));
    _runPagination[type].currentIndex = newIndex;
    const containerId = type === 'scheduled' ? 'scheduled-runs-list' : 'inspection-runs-list';
    _renderRunAtIndex(containerId, runs, newIndex, type);
}

async function loadTokensForScheduled() {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens?page=1&page_size=100`);
        const raw = await resp.json();
        const tokens = Array.isArray(raw) ? raw : (raw.items || []);
        ['sf-token-a', 'sf-token-b'].forEach(id => {
            const select = document.getElementById(id);
            const cur = select.value;
            select.innerHTML = '<option value="">不使用</option>' +
                tokens.map(t => `<option value="${t.id}">${escapeHtml(t.name)}</option>`).join('');
            select.value = cur;
        });
    } catch (e) { /* ignore */ }
}

// ==================== 自动登录 ====================

document.getElementById('al-password-toggle').addEventListener('click', function() {
    const input = document.getElementById('al-password');
    const isHidden = input.type === 'password';
    input.type = isHidden ? 'text' : 'password';
    this.textContent = isHidden ? '🙈' : '👁';
    this.title = isHidden ? '隐藏密码' : '显示密码';
});

function showAutoLoginForm() {
    hideTokenDetail();
    hideTokenForm();
    document.getElementById('auto-login-panel').style.display = 'block';
    document.getElementById('al-result').style.display = 'none';
    document.getElementById('al-name').value = '';
    document.getElementById('al-url').value = '';
    document.getElementById('al-username').value = '';
    document.getElementById('al-password').value = '';
    document.getElementById('al-password').type = 'password';
    document.getElementById('al-password-toggle').textContent = '👁';
    document.getElementById('al-user-sel').value = '';
    document.getElementById('al-pass-sel').value = '';
    document.getElementById('al-submit-sel').value = '';
    document.getElementById('al-success').value = '';
    document.getElementById('al-wait').value = '5000';
    document.getElementById('al-domain').value = '';
    document.getElementById('al-pre-actions').innerHTML = '';
}

function addPreLoginAction(type = 'check', selectorType = 'css', selector = '', desc = '') {
    const container = document.getElementById('al-pre-actions');
    const item = document.createElement('div');
    item.className = 'list-item';
    item.style.alignItems = 'center';
    item.innerHTML = `
        <select class="pla-type" style="width:100px;" onchange="onPreLoginTypeChange(this)">
            <option value="check" ${type === 'check' ? 'selected' : ''}>☑️ 勾选</option>
            <option value="click" ${type === 'click' ? 'selected' : ''}>🖱️ 点击</option>
            <option value="input" ${type === 'input' ? 'selected' : ''}>⌨️ 输入</option>
        </select>
        <select class="pla-selector-type" style="width:90px;" title="选择器类型">
            <option value="css" ${selectorType === 'css' ? 'selected' : ''}>CSS</option>
            <option value="xpath" ${selectorType === 'xpath' ? 'selected' : ''}>XPath</option>
            <option value="text" ${selectorType === 'text' ? 'selected' : ''}>文本</option>
            <option value="id" ${selectorType === 'id' ? 'selected' : ''}>ID</option>
            <option value="test_id" ${selectorType === 'test_id' ? 'selected' : ''}>TestID</option>
        </select>
        <input type="text" class="pla-selector" placeholder="选择器表达式" value="${escapeHtml(selector)}">
        <input type="text" class="pla-value" placeholder="输入值" style="display:${type === 'input' ? 'block' : 'none'}; max-width:120px;">
        <input type="text" class="pla-desc" placeholder="描述" value="${escapeHtml(desc)}" style="max-width:120px;">
        <button class="btn-remove" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(item);
}

function onPreLoginTypeChange(select) {
    const item = select.closest('.list-item');
    const valueInput = item.querySelector('.pla-value');
    valueInput.style.display = select.value === 'input' ? 'block' : 'none';
}

function getPreLoginActions() {
    const items = document.querySelectorAll('#al-pre-actions .list-item');
    const actions = [];
    items.forEach(item => {
        const type = item.querySelector('.pla-type').value;
        const selectorType = item.querySelector('.pla-selector-type')?.value || 'css';
        const selector = item.querySelector('.pla-selector').value.trim();
        const value = item.querySelector('.pla-value').value.trim();
        const description = item.querySelector('.pla-desc').value.trim();
        if (selector) {
            const action = { type, selector, selector_type: selectorType };
            if (type === 'input' && value) action.value = value;
            if (description) action.description = description;
            actions.push(action);
        }
    });
    return actions;
}

function hideAutoLoginForm() {
    document.getElementById('auto-login-panel').style.display = 'none';
}

async function runAutoLogin() {
    const name = document.getElementById('al-name').value.trim();
    const loginUrl = document.getElementById('al-url').value.trim();
    const username = document.getElementById('al-username').value.trim();
    const password = document.getElementById('al-password').value;

    if (!name || !loginUrl || !username || !password) {
        showToast('请填写名称、登录 URL、用户名和密码', 'error');
        return;
    }

    const btn = document.getElementById('al-submit-btn');
    btn.disabled = true;
    btn.querySelector('.btn-text').style.display = 'none';
    btn.querySelector('.btn-loading').style.display = 'inline';
    document.getElementById('al-result').style.display = 'none';

    try {
        const payload = {
            name,
            login_url: loginUrl,
            username,
            password,
            username_selector: document.getElementById('al-user-sel').value.trim(),
            username_selector_type: document.getElementById('al-user-sel-type').value,
            password_selector: document.getElementById('al-pass-sel').value.trim(),
            password_selector_type: document.getElementById('al-pass-sel-type').value,
            submit_selector: document.getElementById('al-submit-sel').value.trim(),
            submit_selector_type: document.getElementById('al-submit-sel-type').value,
            pre_login_actions: getPreLoginActions(),
            success_indicator: document.getElementById('al-success').value.trim() || null,
            wait_after_login: parseInt(document.getElementById('al-wait').value) || 5000,
            domain: document.getElementById('al-domain').value.trim() || null,
        };

        const resp = await fetchWithCredentials(`${API_BASE}/api/auto-login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '请求失败');
        }

        const result = await resp.json();
        showAutoLoginResult(result);

        if (result.success) {
            showToast(`登录成功! Token 配置 "${name}" 已保存`, 'success');
            loadTokens(1);
        } else {
            showToast(`登录失败: ${result.message}`, 'error');
        }
    } catch (e) {
        showToast(`自动登录失败: ${e.message}`, 'error');
        console.error(e);
    } finally {
        btn.disabled = false;
        btn.querySelector('.btn-text').style.display = 'inline';
        btn.querySelector('.btn-loading').style.display = 'none';
    }
}

function showAutoLoginResult(result) {
    const panel = document.getElementById('al-result');
    panel.style.display = 'block';

    const msgEl = document.getElementById('al-result-msg');
    msgEl.textContent = result.message;
    msgEl.style.background = result.success ? 'rgba(34,197,94,0.1)' : 'rgba(239,68,68,0.1)';
    msgEl.style.color = result.success ? '#22C55E' : '#EF4444';
    msgEl.style.border = `1px solid ${result.success ? '#22C55E33' : '#EF444433'}`;

    const statsEl = document.getElementById('al-result-stats');
    if (result.success) {
        statsEl.innerHTML = `抓取结果: 🍪 ${result.cookies_count} Cookies · 💾 ${result.local_storage_count} LocalStorage · 🔗 ${result.headers_count} Headers`;
    } else {
        statsEl.textContent = '';
    }

    if (result.logs && result.logs.length) {
        document.getElementById('al-result-logs').style.display = 'block';
        document.getElementById('al-logs-content').textContent = result.logs.join('\n');
    }

    if (result.screenshot) {
        document.getElementById('al-result-screenshot').style.display = 'block';
        document.getElementById('al-screenshot').src = `data:image/png;base64,${result.screenshot}`;
    } else {
        document.getElementById('al-result-screenshot').style.display = 'none';
    }
}

// ==================== 定时巡检 ====================

async function loadInspectionTasks(page) {
    if (page) _pagination.inspection.page = page;
    showListLoading('inspection-list');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections?page=${_pagination.inspection.page}&page_size=${_pagination.inspection.pageSize}${_searchKeyword.inspection ? '&keyword=' + encodeURIComponent(_searchKeyword.inspection) : ''}${_filterSimilarityMin.inspection != null ? '&similarity_min=' + _filterSimilarityMin.inspection : ''}${_filterSimilarity.inspection != null ? '&similarity_max=' + _filterSimilarity.inspection : ''}${_filterStatus.inspection != null ? '&enabled=' + _filterStatus.inspection : ''}${_activeGroup.inspection ? '&group_id=' + encodeURIComponent(_activeGroup.inspection) : ''}`);
        const raw = await resp.json();
        const isLegacy = Array.isArray(raw);
        const tasks = isLegacy ? raw : (raw.items || []);
        _pagination.inspection.total = isLegacy ? raw.length : (raw.total || 0);
        _pagination.inspection.page = isLegacy ? 1 : (raw.page || 1);
        if (tasks.length === 0 && _pagination.inspection.page > 1) {
            const lastPage = Math.ceil(_pagination.inspection.total / _pagination.inspection.pageSize) || 1;
            loadInspectionTasks(lastPage);
            return;
        }
        renderInspectionList(tasks);
        renderPagination('inspection-list', _pagination.inspection, loadInspectionTasks);
    } catch (e) { console.error('加载巡检任务失败', e); }
}

function renderInspectionList(tasks) {
    _selected.inspection.clear();
    const selAll = document.getElementById('select-all-inspection');
    if (selAll) selAll.checked = false;
    updateBatchUI('inspection');
    const container = document.getElementById('inspection-list');
    if (!tasks.length) {
        container.innerHTML = '<div class="empty-state small"><p>暂无巡检任务</p></div>';
        return;
    }
    container.innerHTML = tasks.map(t => {
        const statusCls = t.enabled ? 'status-active' : 'status-paused';
        const statusText = t.enabled ? '运行中' : '已暂停';
        const simText = t.last_similarity != null ? `${t.last_similarity}%` : '未执行';
        const simColor = t.last_similarity == null ? '#888' : (t.last_similarity >= 99 ? '#4caf50' : t.last_similarity >= 90 ? '#ff9800' : '#f44336');
        const _itLabel = t.last_similarity != null ? getSimilarityLabel(t.last_similarity) : null;
        const lastRun = t.last_run_at ? new Date(t.last_run_at * 1000).toLocaleString() : '从未';
        const _isShared = _currentUser?.open_id && t.user_id && t.user_id !== _currentUser.open_id;
        return `<div class="task-card">
            <div style="flex:1">
            <div class="task-header">
                <span class="task-name">${escapeHtml(t.name)}</span>
                <span class="task-status ${statusCls}">${statusText}</span>
                ${_isShared ? '<span class="shared-badge">共享</span>' : ''}
            </div>
            <div class="task-meta">
                <span>🔗 ${escapeHtml(t.page?.url || '?')}</span>
                <span>⏱ 每 ${t.interval_minutes} 分钟</span>
                <span>📊 相似度: <b style="color:${simColor}">${simText}</b>${_itLabel ? ' <span class="' + _itLabel.cls + '">' + _itLabel.text + '</span>' : ''}</span>
                <span>🕐 上次: ${lastRun}</span>
            </div>
            <div class="task-actions">
                <button class="btn-sm btn-primary" onclick="runInspectionNow('${t.id}')">▶ 立即执行</button>
                <button class="btn-sm btn-secondary" data-action="viewInspRuns" data-id="${escapeAttr(t.id)}" data-name="${escapeAttr(t.name || '')}">📋 记录</button>
                <button class="btn-sm btn-secondary" onclick="editInspection('${t.id}')">✏️ 编辑</button>
                <button class="btn-sm btn-secondary" onclick="toggleInspection('${t.id}', ${!t.enabled})">${t.enabled ? '⏸ 暂停' : '▶ 启用'}</button>
                <button class="btn-sm btn-outline-warning" onclick="resetInspectionBaseline('${t.id}')">🔄 重置基线</button>
                <button class="btn-sm btn-danger" onclick="deleteInspection('${t.id}')">🗑️</button>
            </div>
            </div>
            <input type="checkbox" class="card-checkbox cb-inspection" data-id="${t.id}" onchange="toggleSelectItem('inspection','${t.id}')">
        </div>`;
    }).join('');
}

let _inspEditEnabled = true;
let _inspOriginalData = null;  // 编辑时保存原始完整数据，防止保存时丢失表单外字段

function showInspectionForm(data = null) {
    _inspEditEnabled = data ? !!data.enabled : true;
    _inspOriginalData = data;
    hideInspRunsPanel();
    document.getElementById('inspection-form-panel').style.display = 'block';
    document.getElementById('inspection-form-title').textContent = data ? '编辑巡检任务' : '新建巡检任务';
    document.getElementById('insp-name').value = data?.name || '';
    document.getElementById('insp-url').value = data?.page?.url || '';
    document.getElementById('insp-token').value = data?.page?.token_id || '';
    document.getElementById('insp-interval').value = data?.interval_minutes || 60;
    document.getElementById('insp-wait').value = data?.wait_after_load || 5000;
    document.getElementById('insp-threshold').value = data?.threshold || 0.1;
    document.getElementById('insp-full-page').checked = data?.full_page !== false;
    document.getElementById('insp-scroll').checked = data?.scroll_before_capture || false;
    document.getElementById('insp-edit-id').value = data?.id || '';

    // 飞书通知设置
    document.getElementById('insp-notify-failure').checked = data ? !!data.notify_on_failure : false;
    document.getElementById('insp-notify-threshold').checked = data ? !!data.notify_on_threshold : false;
    document.getElementById('insp-feishu-webhook').value = data?.feishu_webhook || '';

    // Notification recipients
    _notifySelectedCache['insp'] = {
        users: data?.notify_user_open_ids || [],
        chats: data?.notify_chat_ids || [],
    };
    document.getElementById('insp-notify-users').innerHTML = '';
    document.getElementById('insp-notify-chats').innerHTML = '';
    toggleNotifyRecipients('insp');

    // Shared users
    _sharedSelectedCache['insp'] = data?.shared_user_ids || [];
    document.getElementById('insp-shared-users').innerHTML = '';
    _loadSharedUsers('insp', data?.user_id || _currentUser?.id);

    // 忽略图片
    document.getElementById('insp-ignore-images').checked = data ? !!data.ignore_images : false;
    document.getElementById('insp-ignore-image-selectors').value = data?.ignore_image_selectors?.join(', ') || '';
    document.getElementById('insp-ignore-image-selectors-group').style.display = (data && data.ignore_images) ? '' : 'none';

    // 渲染 headers
    const hList = document.getElementById('insp-headers-list');
    hList.innerHTML = '';
    if (data?.page?.headers) {
        data.page.headers.forEach(h => addInspHeader(h.key, h.value));
    }

    // 渲染 actions
    const aList = document.getElementById('insp-actions-list');
    aList.innerHTML = '';
    if (data?.page?.actions) {
        data.page.actions.forEach(a => addInspAction(a));
    }
}

function hideInspectionForm() {
    document.getElementById('inspection-form-panel').style.display = 'none';
}

function addInspHeader(key, val) {
    const list = document.getElementById('insp-headers-list');
    const row = document.createElement('div');
    row.className = 'header-row';
    row.style.display = 'flex';
    row.style.gap = '4px';
    row.style.marginBottom = '4px';
    row.innerHTML = `<input type="text" class="insp-h-key" placeholder="Key" value="${escapeAttr(key||'')}" style="flex:1;">
        <input type="text" class="insp-h-val" placeholder="Value" value="${escapeAttr(val||'')}" style="flex:2;">
        <button class="btn-sm btn-danger" onclick="this.parentElement.remove()">✕</button>`;
    list.appendChild(row);
}

function getInspHeaders() {
    const headers = [];
    document.querySelectorAll('#insp-headers-list .header-row').forEach(row => {
        const k = row.querySelector('.insp-h-key').value.trim();
        const v = row.querySelector('.insp-h-val').value.trim();
        if (k && v) headers.push({key: k, value: v});
    });
    return headers;
}

function addInspAction(data) {
    const list = document.getElementById('insp-actions-list');
    if (list.children.length >= 10) { showToast('最多 10 个操作', 'warning'); return; }
    const idx = list.children.length;
    const row = document.createElement('div');
    row.className = 'action-step-row';
    row.style.border = '1px solid var(--border)';
    row.style.borderRadius = '6px';
    row.style.padding = '8px';
    row.style.marginBottom = '6px';
    row.innerHTML = `<div style="display:flex;gap:4px;align-items:center;margin-bottom:4px;">
            <span style="font-weight:600;font-size:13px;">步骤 ${idx+1}</span>
            <select class="insp-a-type" style="width:90px;">
                <option value="click" ${data?.type==='click'?'selected':''}>点击</option>
                <option value="input" ${data?.type==='input'?'selected':''}>输入</option>
                <option value="hover" ${data?.type==='hover'?'selected':''}>悬停</option>
                <option value="wait" ${data?.type==='wait'?'selected':''}>等待</option>
                <option value="scroll" ${data?.type==='scroll'?'selected':''}>滚动</option>
                <option value="select" ${data?.type==='select'?'selected':''}>下拉选</option>
                <option value="press_key" ${data?.type==='press_key'?'selected':''}>按键</option>
            </select>
            <select class="insp-a-seltype" style="width:80px;">
                <option value="css" ${data?.selector_type==='css'?'selected':''}>CSS</option>
                <option value="xpath" ${data?.selector_type==='xpath'?'selected':''}>XPath</option>
                <option value="text" ${data?.selector_type==='text'?'selected':''}>Text</option>
                <option value="id" ${data?.selector_type==='id'?'selected':''}>ID</option>
                <option value="test_id" ${data?.selector_type==='test_id'?'selected':''}>TestID</option>
            </select>
            <button class="btn-sm btn-danger" onclick="this.closest('.action-step-row').remove()">✕</button>
        </div>
        <div style="display:flex;gap:4px;">
            <input type="text" class="insp-a-selector" placeholder="选择器" value="${escapeAttr(data?.selector||'')}" style="flex:2;">
            <input type="text" class="insp-a-value" placeholder="值(输入/按键)" value="${escapeAttr(data?.value||'')}" style="flex:1;">
        </div>
        <div style="display:flex;gap:4px;margin-top:4px;align-items:center;">
            <input type="text" class="insp-a-desc" placeholder="描述(可选)" value="${escapeAttr(data?.description||'')}" style="flex:1;">
            <label style="font-size:13px;white-space:nowrap;"><input type="checkbox" class="insp-a-nav" ${data?.wait_for_navigation?'checked':''}> 等跳转</label>
        </div>`;
    list.appendChild(row);
}

function getInspActions() {
    const actions = [];
    document.querySelectorAll('#insp-actions-list .action-step-row').forEach(row => {
        actions.push({
            type: row.querySelector('.insp-a-type').value,
            selector_type: row.querySelector('.insp-a-seltype').value,
            selector: row.querySelector('.insp-a-selector').value.trim(),
            value: row.querySelector('.insp-a-value').value.trim() || null,
            description: row.querySelector('.insp-a-desc').value.trim() || null,
            wait_for_navigation: row.querySelector('.insp-a-nav').checked,
        });
    });
    return actions;
}

async function saveInspectionTask() {
    console.log('saveInspectionTask 被调用'); // 调试日志
    const nameInput = document.getElementById('insp-name').value.trim();
    const url = document.getElementById('insp-url').value.trim();
    if (!url) { showToast('请填写 URL', 'error'); return; }

    // 如果用户没有输入名称，自动生成：用户飞书名 + 时间戳
    let taskName = nameInput;
    if (!taskName) {
        const userName = _currentUser?.name || '巡检';
        const timestamp = new Date().toLocaleString('zh-CN', {
            month: '2-digit',
            day: '2-digit',
            hour: '2-digit',
            minute: '2-digit'
        }).replace(/\s/g, '');
        taskName = `${userName}_${timestamp}`;
    }

    const editId = document.getElementById('insp-edit-id').value;
    // 编辑时合并原始数据中表单未展示的字段（cookies, wait_for, wait_timeout 等）
    const origPage = _inspOriginalData?.page || {};
    const body = {
        name: taskName,
        page: {
            ...origPage,
            url,
            token_id: document.getElementById('insp-token').value || null,
            headers: getInspHeaders(),
            actions: getInspActions(),
        },
        viewport: _inspOriginalData?.viewport || undefined,
        interval_minutes: parseInt(document.getElementById('insp-interval').value) || 60,
        wait_after_load: parseInt(document.getElementById('insp-wait').value) || 5000,
        threshold: parseFloat(document.getElementById('insp-threshold').value) || 0.1,
        full_page: document.getElementById('insp-full-page').checked,
        scroll_before_capture: document.getElementById('insp-scroll').checked,
        ignore_images: document.getElementById('insp-ignore-images').checked,
        ignore_image_selectors: (document.getElementById('insp-ignore-image-selectors').value.trim() || '').split(',').map(s => s.trim()).filter(Boolean),
        enabled: editId ? _inspEditEnabled : true,
        notify_on_failure: document.getElementById('insp-notify-failure').checked,
        notify_on_threshold: document.getElementById('insp-notify-threshold').checked,
        feishu_webhook: document.getElementById('insp-feishu-webhook').value.trim() || undefined,
        notify_user_open_ids: getSelectedTagValues('insp-notify-users'),
        notify_chat_ids: getSelectedTagValues('insp-notify-chats'),
        shared_user_ids: getSelectedTagValues('insp-shared-users'),
    };

    try {
        const method = editId ? 'PUT' : 'POST';
        const apiUrl = editId ? `${API_BASE}/api/inspections/${editId}` : `${API_BASE}/api/inspections`;
        const resp = await fetchWithCredentials(apiUrl, {method, headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)});
        if (!resp.ok) throw new Error(await resp.text());
        showToast(editId ? '巡检任务已更新' : '巡检任务已创建', 'success');
        hideInspectionForm();
        loadInspectionTasks(1);
    } catch (e) {
        showToast(`保存失败: ${e.message}`, 'error');
    }
}

async function editInspection(id) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}`);
        const errMsg = await parseResponseError(resp, '加载任务失败');
        if (errMsg) throw new Error(errMsg);
        
        const data = await resp.json();
        showInspectionForm(data);
    } catch (e) {
        handleApiError(e, '加载巡检任务');
    }
}

async function deleteInspection(id) {
    if (!confirm('确定删除此巡检任务？')) return;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}`, {method: 'DELETE'});
        const errMsg = await parseResponseError(resp, '删除失败');
        if (errMsg) throw new Error(errMsg);
        
        showToast('已删除', 'success');
        loadInspectionTasks();
    } catch (e) {
        handleApiError(e, '删除巡检任务');
    }
}

async function toggleInspection(id, enabled) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}/toggle?enabled=${enabled}`, {method: 'PATCH'});
        const errMsg = await parseResponseError(resp, '操作失败');
        if (errMsg) throw new Error(errMsg);
        
        loadInspectionTasks();
    } catch (e) {
        handleApiError(e, '切换巡检状态');
    }
}

async function runInspectionNow(id) {
showToast('...', 'info');
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}/run`, {method: 'POST'});
        const errMsg = await parseResponseError(resp, '巡检失败');
        if (errMsg) throw new Error(errMsg);
        
        const record = await resp.json();
        if (record.error) {
            showToast(`巡检失败: ${record.error}`, 'error');
        } else if (record.is_baseline) {
            showToast('首次巡检完成，已建立基线截图', 'success');
        } else {
            showToast(`巡检完成，相似度: ${record.similarity}% (${getSimilarityLabel(record.similarity).text})`, 'success');
        }
        loadInspectionTasks();
    } catch (e) {
        handleApiError(e, '执行巡检');
    }
}

async function resetInspectionBaseline(id) {
    if (!confirm('确定要重置此巡检任务的基线吗？下次执行将重新建立基线截图。')) return;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}/reset-baseline`, { method: 'POST' });
        const errMsg = await parseResponseError(resp, '重置基线失败');
        if (errMsg) throw new Error(errMsg);

        showToast('基线已重置，下次执行将重新建立基线', 'success');
        loadInspectionTasks();
    } catch (e) {
        handleApiError(e, '重置基线');
    }
}

async function viewInspRuns(id, taskName) {
    hideInspectionForm();
    document.getElementById('inspection-runs-panel').style.display = 'block';
    document.getElementById('insp-runs-title').textContent = `执行记录 - ${taskName}`;
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/inspections/${id}/runs`);
        if (!resp.ok) {
            document.getElementById('inspection-runs-list').innerHTML = '<div class="empty-state small"><p>任务不存在或已删除</p></div>';
            return;
        }
        const runs = await resp.json();
        if (!Array.isArray(runs)) {
            document.getElementById('inspection-runs-list').innerHTML = '<div class="empty-state small"><p>数据异常</p></div>';
            return;
        }
        renderInspRuns(runs);
    } catch (e) { console.error(e); }
}

function hideInspRunsPanel() {
    document.getElementById('inspection-runs-panel').style.display = 'none';
}

function _runImgSrc(r, table, field) {
    // Prefer OSS URL field (e.g., screenshot_a_url, screenshot_current_url)
    const urlField = field + '_url';
    if (r[urlField]) {
        return proxyImageUrl(r[urlField]);
    }
    if (r[field]) {
        if (r[field].startsWith('http')) return proxyImageUrl(r[field]);
        return `data:image/png;base64,${r[field]}`;
    }
    const src = `/api/run-image/${table}/${r.id}/${field}`;
    console.log('[_runImgSrc] 走后端取图:', src);
    return src;
}

function renderInspRuns(runs) {
    _runPagination.inspection.runs = runs;
    _runPagination.inspection.currentIndex = 0;
    _renderRunAtIndex('inspection-runs-list', runs, 0, 'inspection');
}

function renderSingleInspRun(r) {
    const time = new Date(r.created_at * 1000).toLocaleString();
    if (r.error) {
        return `<div class="run-card error"><div class="run-header"><span>❌ ${time}</span></div><div class="run-error">${escapeHtml(r.error)}</div></div>`;
    }
    const actionShotsBtn = r.has_action_shots
        ? `<button class="btn-sm" data-action="loadActionShots" data-table="inspection_runs" data-run-id="${escapeAttr(String(r.id))}" style="margin-left:8px;cursor:pointer;">📸 操作截图</button>`
        : '';
    if (r.is_baseline) {
        return `<div class="run-card baseline">
            <div class="run-header"><span>📸 ${time}</span><span class="badge-pill baseline-badge">基线</span>${actionShotsBtn}</div>
            <div class="run-images"><div class="run-img-wrap"><p>基线截图</p><img src="${_runImgSrc(r, 'inspection_runs', 'screenshot_current')}" alt="baseline" loading="lazy" onclick="openImageModal(this.src)"></div></div>
            <div class="action-shots-container" id="action-shots-${escapeAttr(String(r.id))}" style="display:none;"></div>
        </div>`;
    }
    const simColor = r.similarity >= 99 ? '#4caf50' : r.similarity >= 90 ? '#ff9800' : '#f44336';
    const _irLabel = getSimilarityLabel(r.similarity);
    return `<div class="run-card">
        <div class="run-header">
            <span>🔍 ${time}</span>
            <span style="color:${simColor};font-weight:bold;">相似度: ${r.similarity}% <span class="${_irLabel.cls}">${_irLabel.text}</span></span>
            ${actionShotsBtn}
        </div>
        <div class="run-images" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
            <div class="run-img-wrap"><p>上次截图</p><img src="${_runImgSrc(r, 'inspection_runs', 'screenshot_previous')}" alt="previous" loading="lazy" onclick="openImageModal(this.src)"></div>
            <div class="run-img-wrap"><p>本次截图</p><img src="${_runImgSrc(r, 'inspection_runs', 'screenshot_current')}" alt="current" loading="lazy" onclick="openImageModal(this.src)"></div>
            <div class="run-img-wrap"><p>差异图</p><img src="${_runImgSrc(r, 'inspection_runs', 'diff_image')}" alt="diff" loading="lazy" onclick="openImageModal(this.src)"></div>
        </div>
        <div class="action-shots-container" id="action-shots-${escapeAttr(String(r.id))}" style="display:none;"></div>
    </div>`;
}

async function loadTokensForInspection() {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/tokens?page=1&page_size=100`);
        const raw = await resp.json();
        const tokens = Array.isArray(raw) ? raw : (raw.items || []);
        const sel = document.getElementById('insp-token');
        sel.innerHTML = '<option value="">不使用 Token</option>' +
            tokens.map(t => `<option value="${escapeAttr(t.id)}">${escapeHtml(t.name)}</option>`).join('');
    } catch (e) { console.error(e); }
}

// ==================== 设置页面 ====================

async function loadSettingsTab() {
    const redirectUrl = `${location.origin}/api/auth/feishu/callback`;
    document.getElementById('feishu-redirect-url').textContent = redirectUrl;

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/settings/feishu`);
        const data = await resp.json();
        document.getElementById('settings-app-id').value = data.app_id || '';
        document.getElementById('settings-tenant-key').value = data.allowed_tenant_key || '';
        const statusEl = document.getElementById('settings-feishu-status');
        if (data.has_secret) {
            statusEl.innerHTML = '<span style="color:#22C55E;">&#10003; 飞书配置已设置</span>';
        } else {
            statusEl.innerHTML = '<span style="color:#F59E0B;">&#9888; 飞书尚未配置</span>';
        }
    } catch (e) { console.error(e); }
}

async function saveFeishuSettings() {
    const appId = document.getElementById('settings-app-id').value.trim();
    const appSecret = document.getElementById('settings-app-secret').value.trim();
    const tenantKey = document.getElementById('settings-tenant-key').value.trim();
    if (!appId) { showToast('请填写 App ID', 'error'); return; }
    if (!appSecret) { showToast('请填写 App Secret', 'error'); return; }

    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/settings/feishu`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({app_id: appId, app_secret: appSecret, allowed_tenant_key: tenantKey}),
        });
        if (resp.ok) {
            showToast('飞书配置已保存', 'success');
            loadSettingsTab();
        } else {
            const d = await resp.json();
            showToast(d.detail || '保存失败', 'error');
        }
    } catch (e) {
        showToast('保存失败: ' + e.message, 'error');
    }
}

// ==================== URL 参数路由 ====================

async function handleUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const tab = params.get('tab');
    const taskId = params.get('task');
    if (tab) {
        const tabBtn = document.querySelector(`[data-tab="${tab}"]`);
        if (tabBtn) tabBtn.click();
    }
    if (taskId && tab) {
        // 等待 tab 内容加载完成后自动打开任务的执行记录
        try {
            let apiPath = '';
            if (tab === 'scheduled') apiPath = `/api/scheduled-tasks/${taskId}`;
            else if (tab === 'inspection') apiPath = `/api/inspections/${taskId}`;
            if (apiPath) {
                const resp = await fetchWithCredentials(`${API_BASE}${apiPath}`);
                if (resp.ok) {
                    const task = await resp.json();
                    // 等待列表渲染完成
                    await new Promise(r => setTimeout(r, 500));
                    if (tab === 'scheduled') viewTaskRuns(taskId, task.name || '');
                    else if (tab === 'inspection') viewInspRuns(taskId, task.name || '');
                }
            }
        } catch (e) {
            console.error('自动打开任务记录失败:', e);
        }
    }
}

// ==================== 初始化 ====================

document.addEventListener('DOMContentLoaded', () => {
    checkAuth().then(() => {
        loadTokens();
        handleUrlParams();
    });

    // Toggle ignore-image-selectors input visibility
    const ignImgCb = document.getElementById('ignore-images');
    if (ignImgCb) {
        ignImgCb.addEventListener('change', () => {
            const grp = document.getElementById('ignore-image-selectors-group');
            if (grp) grp.style.display = ignImgCb.checked ? '' : 'none';
        });
    }

    // 事件委托：处理动态生成的按钮（避免 inline onclick 中的转义问题）
    document.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-action]');
        if (!btn) return;
        const action = btn.dataset.action;
        const id = btn.dataset.id;
        const name = btn.dataset.name;
        if (action === 'viewTaskRuns') viewTaskRuns(id, name);
        else if (action === 'viewInspRuns') viewInspRuns(id, name);
        else if (action === 'loadActionShots') loadActionShots(btn);
    });
});

async function loadActionShots(btn) {
    const runId = btn.dataset.runId;
    const table = btn.dataset.table;
    const container = document.getElementById(`action-shots-${runId}`);
    if (!container) return;

    // 切换显示/隐藏
    if (container.style.display !== 'none' && container.innerHTML) {
        container.style.display = 'none';
        return;
    }

    btn.disabled = true;
    btn.textContent = '⏳ 加载中...';
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/run-action-shots/${table}/${runId}`);
        const shots = await resp.json();
        if (!shots || !shots.length) {
            container.innerHTML = '<p style="padding:8px;color:#999;">无操作截图</p>';
        } else {
            // 按步骤分组，每步有操作前/操作后截图
            // 定时对比任务的截图带 page 字段（"A"/"B"），巡检任务没有
            const hasPages = shots.some(s => s.page);
            const maxStep = Math.max(...shots.map(s => s.step));
            let html = '<div style="padding:8px 0;">';
            for (let step = 1; step <= maxStep; step++) {
                const stepShots = shots.filter(s => s.step === step);
                const desc = stepShots[0] ? escapeHtml(stepShots[0].action) : '';
                const pageLabel = hasPages ? ` (${[...new Set(stepShots.map(s => s.page))].join('/')})` : '';
                html += `<div style="margin-bottom:12px;">
                    <div style="padding:6px 10px;background:var(--primary-light,#e3f2fd);border-radius:6px 6px 0 0;font-size:13px;font-weight:600;">
                        步骤 ${step}: ${desc}${pageLabel}
                    </div>
                    <div style="display:grid;grid-template-columns:repeat(${Math.min(stepShots.length, 4)}, 1fr);gap:4px;border:1px solid var(--border,#e0e0e0);border-top:none;border-radius:0 0 6px 6px;overflow:hidden;">`;
                for (const s of stepShots) {
                    const label = escapeHtml((s.page ? `[${s.page}] ` : '') + (s.desc || ''));
                    const imgSrc = s.screenshot_url ? s.screenshot_url : (s.screenshot ? `data:image/png;base64,${s.screenshot}` : '');
                    html += `<div style="text-align:center;">
                        <div style="padding:3px 6px;background:var(--bg-secondary,#f5f5f5);font-size:11px;color:#666;">${label}</div>
                        ${imgSrc ? `<img src="${imgSrc}" style="width:100%;cursor:pointer;" onclick="openImageModal(this.src)">` : '<p style="color:#999;padding:12px;">无截图</p>'}
                    </div>`;
                }
                html += '</div></div>';
            }
            html += '</div>';
            container.innerHTML = html;
        }
        container.style.display = 'block';
    } catch (e) {
        container.innerHTML = `<p style="padding:8px;color:#e74c3c;">加载失败: ${escapeHtml(e.message)}</p>`;
        container.style.display = 'block';
    } finally {
        btn.disabled = false;
        btn.textContent = '📸 操作截图';
    }
}

// ==================== Groups & Batch Operations ====================

const _groups = { token: [], scheduled: [], inspection: [], history: [] };
const _activeGroup = { token: '', scheduled: '', inspection: '', history: '' };
const _selected = { token: new Set(), scheduled: new Set(), inspection: new Set(), history: new Set() };

// Tab type to API entity mapping
const _tabApiMap = {
    token: 'tokens', scheduled: 'scheduled-tasks', inspection: 'inspections', history: 'history'
};
const _tabReload = {
    token: loadTokens, scheduled: loadScheduledTasks, inspection: loadInspectionTasks, history: loadHistory
};

// --- Group CRUD ---
async function loadGroups(tab) {
    try {
        const resp = await fetchWithCredentials(`${API_BASE}/api/groups?type=${tab}`);
        _groups[tab] = await resp.json();
    } catch (e) { _groups[tab] = []; }
    renderGroupBar(tab);
}

function renderGroupBar(tab) {
    const bar = document.getElementById(`group-bar-${tab}`);
    if (!bar) return;
    const active = _activeGroup[tab];
    let html = `<span class="group-chip${active === '' ? ' active' : ''}" onclick="selectGroup('${tab}','')">全部</span>`;
    for (const g of _groups[tab]) {
        const isActive = active === g.group_id;
        html += `<span class="group-chip${isActive ? ' active' : ''}" onclick="selectGroup('${tab}','${g.group_id}')" oncontextmenu="event.preventDefault();renameGroup('${tab}','${g.group_id}','${escapeAttr(g.name)}')">${escapeHtml(g.name)}<span class="group-delete" onclick="event.stopPropagation();deleteGroup('${tab}','${g.group_id}')">&times;</span></span>`;
    }
    html += `<button class="group-add" onclick="createGroup('${tab}')">+ 新建分组</button>`;
    bar.innerHTML = html;
}

function selectGroup(tab, groupId) {
    _activeGroup[tab] = groupId;
    _selected[tab].clear();
    updateBatchUI(tab);
    renderGroupBar(tab);
    _tabReload[tab](1);
}

async function createGroup(tab) {
    const name = prompt('输入分组名称:');
    if (!name || !name.trim()) return;
    try {
        await fetchWithCredentials(`${API_BASE}/api/groups`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ name: name.trim(), type: tab })
        });
        loadGroups(tab);
    } catch (e) { showToast('创建分组失败', 'error'); }
}

async function renameGroup(tab, groupId, oldName) {
    const name = prompt('重命名分组:', oldName);
    if (!name || !name.trim() || name.trim() === oldName) return;
    try {
        await fetchWithCredentials(`${API_BASE}/api/groups/${groupId}`, {
            method: 'PUT', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ name: name.trim() })
        });
        loadGroups(tab);
    } catch (e) { showToast('重命名失败', 'error'); }
}

async function deleteGroup(tab, groupId) {
    if (!confirm('删除该分组？组内任务将回归"全部"')) return;
    try {
        await fetchWithCredentials(`${API_BASE}/api/groups/${groupId}`, { method: 'DELETE' });
        if (_activeGroup[tab] === groupId) _activeGroup[tab] = '';
        loadGroups(tab);
        _tabReload[tab](1);
    } catch (e) { showToast('删除分组失败', 'error'); }
}

// --- Checkbox / Selection ---
function toggleSelectAll(tab) {
    const checked = document.getElementById(`select-all-${tab}`).checked;
    document.querySelectorAll(`.cb-${tab}`).forEach(cb => { cb.checked = checked; });
    _selected[tab].clear();
    if (checked) {
        document.querySelectorAll(`.cb-${tab}`).forEach(cb => _selected[tab].add(cb.dataset.id));
    }
    updateBatchUI(tab);
}

function toggleSelectItem(tab, id) {
    if (_selected[tab].has(id)) _selected[tab].delete(id); else _selected[tab].add(id);
    const allCbs = document.querySelectorAll(`.cb-${tab}`);
    document.getElementById(`select-all-${tab}`).checked = allCbs.length > 0 && _selected[tab].size === allCbs.length;
    updateBatchUI(tab);
}

function updateBatchUI(tab) {
    const n = _selected[tab].size;
    const countEl = document.getElementById(`batch-count-${tab}`);
    if (countEl) countEl.textContent = n > 0 ? `已选 ${n} 项` : '';
    ['del', 'move', 'token', 'notify', 'share'].forEach(op => {
        const btn = document.getElementById(`batch-${op}-${tab}`);
        if (btn) btn.disabled = n === 0;
    });
}

// --- Batch Delete ---
async function batchDelete(tab) {
    const ids = [..._selected[tab]];
    if (!ids.length || !confirm(`确定删除选中的 ${ids.length} 项？`)) return;
    try {
        await fetchWithCredentials(`${API_BASE}/api/${_tabApiMap[tab]}/batch-delete`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ ids })
        });
        showToast(`已删除 ${ids.length} 项`, 'success');
        _selected[tab].clear();
        _tabReload[tab]();
    } catch (e) { showToast('批量删除失败', 'error'); }
}

// --- Batch Move ---
let _batchMoveTab = '';
let _batchMoveSelected = '';
function showBatchMoveModal(tab) {
    _batchMoveTab = tab;
    _batchMoveSelected = '';
    const list = document.getElementById('batch-move-list');
    const groups = _groups[tab] || [];
    list.innerHTML = `<div class="batch-move-item active" data-group="">全部 (取消分组)</div>` +
        groups.map(g => `<div class="batch-move-item" data-group="${escapeAttr(g.group_id)}">${escapeHtml(g.name)}</div>`).join('');
    list.querySelectorAll('.batch-move-item').forEach(el => {
        el.addEventListener('click', () => {
            list.querySelectorAll('.batch-move-item').forEach(e => e.classList.remove('active'));
            el.classList.add('active');
            _batchMoveSelected = el.dataset.group;
        });
    });
    document.getElementById('batch-move-modal').style.display = 'flex';
}
function closeBatchMoveModal() { document.getElementById('batch-move-modal').style.display = 'none'; }
async function doBatchMove() {
    const ids = [..._selected[_batchMoveTab]];
    if (!ids.length) return;
    try {
        await fetchWithCredentials(`${API_BASE}/api/${_tabApiMap[_batchMoveTab]}/batch-move`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ ids, group_id: _batchMoveSelected })
        });
        showToast(`已移动 ${ids.length} 项`, 'success');
        _selected[_batchMoveTab].clear();
        closeBatchMoveModal();
        _tabReload[_batchMoveTab]();
    } catch (e) { showToast('批量移动失败', 'error'); }
}

// --- Batch Token ---
let _batchTokenTab = '';
function showBatchTokenModal(tab) {
    _batchTokenTab = tab;
    const sel = document.getElementById('batch-token-select');
    sel.innerHTML = '<option value="">-- 选择 Token --</option>';
    fetchWithCredentials(`${API_BASE}/api/tokens?page=1&page_size=100`).then(r => r.json()).then(data => {
        const tokens = data.items || data || [];
        tokens.forEach(t => { sel.innerHTML += `<option value="${t.id}">${escapeHtml(t.name)}</option>`; });
    });
    document.getElementById('batch-token-target-group').style.display = tab === 'scheduled' ? 'block' : 'none';
    document.getElementById('batch-token-modal').style.display = 'flex';
}
function closeBatchTokenModal() { document.getElementById('batch-token-modal').style.display = 'none'; }
async function doBatchToken() {
    const ids = [..._selected[_batchTokenTab]];
    const tokenId = document.getElementById('batch-token-select').value;
    if (!ids.length || !tokenId) { showToast('请选择 Token', 'warning'); return; }
    const target = _batchTokenTab === 'scheduled' ? document.getElementById('batch-token-target').value : 'both';
    try {
        await fetchWithCredentials(`${API_BASE}/api/${_tabApiMap[_batchTokenTab]}/batch-token`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ ids, token_id: tokenId, target })
        });
        showToast(`已更新 ${ids.length} 项的 Token`, 'success');
        _selected[_batchTokenTab].clear();
        closeBatchTokenModal();
        _tabReload[_batchTokenTab]();
    } catch (e) { showToast('批量修改Token失败', 'error'); }
}

// --- Batch Notify ---
let _batchNotifyTab = '';
async function showBatchNotifyModal(tab) {
    _batchNotifyTab = tab;
    document.getElementById('batch-notify-failure').checked = false;
    document.getElementById('batch-notify-threshold').checked = false;
    document.getElementById('batch-notify-webhook').value = '';
    const users = await loadAvailableUsers();
    const chats = await loadAvailableChats();
    renderSearchSelect('batch-notify-users', users, [], 'open_id', 'name', null, '搜索用户...');
    renderSearchSelect('batch-notify-chats', chats, [], 'chat_id', 'name', null, '搜索群聊...');
    document.getElementById('batch-notify-modal').style.display = 'flex';
}
function closeBatchNotifyModal() { document.getElementById('batch-notify-modal').style.display = 'none'; }
async function doBatchNotify() {
    const ids = [..._selected[_batchNotifyTab]];
    if (!ids.length) { showToast('请先选择任务', 'warning'); return; }
    const payload = {
        ids,
        notify_on_failure: document.getElementById('batch-notify-failure').checked,
        notify_on_threshold: document.getElementById('batch-notify-threshold').checked,
        notify_user_open_ids: getSelectedTagValues('batch-notify-users'),
        notify_chat_ids: getSelectedTagValues('batch-notify-chats'),
        feishu_webhook: document.getElementById('batch-notify-webhook').value.trim() || '',
    };
    try {
        await fetchWithCredentials(`${API_BASE}/api/${_tabApiMap[_batchNotifyTab]}/batch-notify`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify(payload)
        });
        showToast(`已更新 ${ids.length} 项的通知设置`, 'success');
        _selected[_batchNotifyTab].clear();
        closeBatchNotifyModal();
        _tabReload[_batchNotifyTab]();
    } catch (e) { showToast('批量修改通知失败', 'error'); }
}

// --- Shared Users ---
const _sharedSelectedCache = {};

async function _loadSharedUsers(prefix, ownerUserId) {
    const containerId = `${prefix}-shared-users`;
    if (!document.querySelector(`#${containerId} .search-select-input`)) {
        const users = await loadAvailableUsers();
        const sel = _sharedSelectedCache[prefix] || [];
        const pinned = ownerUserId ? [String(ownerUserId)] : [];
        renderSearchSelect(containerId, users, sel, 'id', 'name', null, '搜索用户...', pinned);
    }
}

// --- Batch Share ---
let _batchShareTab = '';
async function showBatchShareModal(tab) {
    _batchShareTab = tab;
    const users = await loadAvailableUsers();
    renderSearchSelect('batch-share-users', users, [], 'id', 'name', null, '搜索用户...');
    document.getElementById('batch-share-modal').style.display = 'flex';
}
function closeBatchShareModal() { document.getElementById('batch-share-modal').style.display = 'none'; }
async function doBatchShare() {
    const ids = [..._selected[_batchShareTab]];
    if (!ids.length) { showToast('请先选择任务', 'warning'); return; }
    const payload = {
        ids,
        shared_user_ids: getSelectedTagValues('batch-share-users'),
    };
    try {
        await fetchWithCredentials(`${API_BASE}/api/${_tabApiMap[_batchShareTab]}/batch-share`, {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify(payload)
        });
        showToast(`已更新 ${ids.length} 项的授权设置`, 'success');
        _selected[_batchShareTab].clear();
        closeBatchShareModal();
        _tabReload[_batchShareTab]();
    } catch (e) { showToast('批量授权失败', 'error'); }
}
