/*
 * Application shell shared by every signed-in page:
 * sidebar navigation, top bar, session store and toasts.
 *
 * The menu is built from the user's roles (FR-PLT-02). Hiding a link is only
 * for convenience: the API enforces every permission on its own (NFR-SEC-02).
 *
 * Usage: <body data-page="users"> with <aside data-sidebar> and <header data-topbar>,
 * then load api.js, shell.js, the page script, and finally Alpine (defer).
 */

const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  bell: '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 20a2 2 0 0 0 4 0"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M21.5 20a6.5 6.5 0 0 0-4-6"/>',
  shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  logout: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 17l5-5-5-5M15 12H4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 8.7-8.7M17 6l2.5 2.5M15 8l2 2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  wallet: '<rect x="3" y="6" width="18" height="14" rx="2.5"/><path d="M3 10h18M16 15h2M6 6l9-3 1.5 3"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
  inbox: '<path d="M4 13h4l2 3h4l2-3h4"/><path d="M5.5 5h13L21 13v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6z"/>',
  team: '<circle cx="12" cy="7.5" r="3"/><circle cx="5" cy="10" r="2.2"/><circle cx="19" cy="10" r="2.2"/><path d="M6.5 20a5.5 5.5 0 0 1 11 0M1.5 19a3.5 3.5 0 0 1 4.5-3.4M22.5 19a3.5 3.5 0 0 0-4.5-3.4"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
  chart: '<path d="M4 20V11M10 20V5M16 20v-6M21 20H3"/>',
  trend: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  pulse: '<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>',
  grid: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>',
  branch: '<circle cx="6" cy="5" r="2.2"/><circle cx="6" cy="19" r="2.2"/><circle cx="18" cy="8" r="2.2"/><path d="M6 7.2v9.6M18 10.2c0 4-6 3.5-11.2 7"/>',
  spark: '<path d="M11 4l1.8 4.7 4.7 1.8-4.7 1.8L11 17l-1.8-4.7-4.7-1.8 4.7-1.8zM18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
  book: '<path d="M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2z"/><path d="M5 18a2 2 0 0 1 2-2h12M9 8h6"/>',
  flow: '<circle cx="5" cy="6" r="2.2"/><circle cx="19" cy="12" r="2.2"/><circle cx="5" cy="18" r="2.2"/><path d="M7.2 6H12a2 2 0 0 1 2 2v2a2 2 0 0 0 2 2h.8M7.2 18H12a2 2 0 0 0 2-2v-2"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13h6M12 10v6"/>',
  scale: '<path d="M12 4v16M7 20h10M5 7h14M5 7l-3 7h6zM19 7l-3 7h6z"/>',
  award: '<circle cx="12" cy="9" r="5.5"/><path d="m8.5 13.5-1.5 7 5-2.5 5 2.5-1.5-7"/>',
  heart: '<path d="M12 20s-8-4.8-8-10.5A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 8 2.5C20 15.2 12 20 12 20z"/>',
  org: '<rect x="9" y="3" width="6" height="5" rx="1.5"/><rect x="3" y="16" width="6" height="5" rx="1.5"/><rect x="15" y="16" width="6" height="5" rx="1.5"/><path d="M12 8v4M6 16v-2a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v2"/>',
};

function roleGuard(roles) {
  return roles ? ` x-show="$store.session.has(${roles.map((r) => `'${r}'`).join(',')})"` : '';
}

function icon(name, extra = '') {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" ${extra}>${ICONS[name] || ''}</svg>`;
}

/* Navigation: a section or link is shown only to users with one of its roles. */
const NAV = [
  {
    items: [
      { key: 'home', label: 'Home', href: '/', icon: 'home' },
      { key: 'notifications', label: 'Notifications', href: '/notifications.html', icon: 'bell', badge: 'unread' },
    ],
  },
  {
    label: 'Company',
    roles: ['employee', 'manager', 'hr', 'recruiter', 'payroll', 'executive', 'admin'],
    items: [
      { key: 'employees', label: 'People', href: '/employees.html', icon: 'users', roles: ['hr', 'payroll', 'manager'] },
      { key: 'profile', label: 'My profile', href: '/employee.html', icon: 'user', roles: ['employee'] },
      { key: 'team', label: 'My team', href: '/team.html', icon: 'team', roles: ['manager'] },
      { key: 'requests', label: 'HR requests', href: '/requests.html', icon: 'inbox', roles: ['employee', 'hr'] },
      { key: 'organization', label: 'Organization', href: '/organization.html', icon: 'org' },
    ],
  },
  {
    label: 'Time',
    roles: ['employee', 'manager', 'hr', 'payroll'],
    items: [
      { key: 'time', label: 'Time & leave', href: '/time.html', icon: 'clock', roles: ['employee'] },
      { key: 'leave', label: 'Leave & attendance', href: '/leave.html', icon: 'calendar', roles: ['manager', 'hr', 'payroll'] },
    ],
  },
  {
    label: 'Pay',
    roles: ['employee', 'payroll'],
    items: [
      { key: 'payslips', label: 'My payslips', href: '/payslips.html', icon: 'receipt', roles: ['employee'] },
      { key: 'payroll', label: 'Payroll', href: '/payroll.html', icon: 'wallet', roles: ['payroll'] },
    ],
  },
  {
    label: 'Talent',
    items: [
      { key: 'jobs', label: 'Open jobs', href: '/jobs.html', icon: 'briefcase', roles: ['employee'] },
      { key: 'careers', label: 'Open jobs', href: '/careers.html', icon: 'briefcase', roles: ['candidate'] },
      { key: 'applications', label: 'My applications', href: '/my-applications.html', icon: 'inbox', roles: ['candidate', 'employee'] },
      { key: 'interviews', label: 'My interviews', href: '/interviews.html', icon: 'chat', roles: ['employee', 'manager', 'hr', 'recruiter'] },
      { key: 'performance', label: 'Performance', href: '/performance.html', icon: 'target', roles: ['employee', 'manager', 'hr'] },
      { key: 'onboarding', label: 'Onboarding', href: '/onboarding.html', icon: 'check', roles: ['employee', 'manager', 'hr', 'recruiter', 'payroll', 'executive', 'admin'] },
      { key: 'learning', label: 'Learning', href: '/learning.html', icon: 'receipt', roles: ['employee', 'manager', 'hr'] },
      { key: 'career', label: 'Career', href: '/career.html', icon: 'org', roles: ['employee', 'manager', 'hr', 'executive'] },
      { key: 'skills', label: 'Skills', href: '/skills.html', icon: 'star', roles: ['employee', 'manager', 'hr'] },
      { key: 'recruitment', label: 'Recruitment', href: '/recruitment.html', icon: 'users', roles: ['recruiter', 'hr', 'manager'] },
      { key: 'competencies', label: 'Competencies', href: '/competencies.html', icon: 'star', roles: ['hr'] },
    ],
  },
  {
    label: 'Analytics',
    roles: ['hr', 'executive', 'manager'],
    items: [
      { key: 'analytics', label: 'HR dashboard', href: '/analytics.html', icon: 'chart' },
      { key: 'planning', label: 'Workforce planning', href: '/planning.html', icon: 'trend', roles: ['hr', 'executive'] },
      { key: 'retention', label: 'Attrition risk', href: '/retention.html', icon: 'pulse' },
      { key: 'skills-intel', label: 'Skills intelligence', href: '/skills-intelligence.html', icon: 'grid' },
      { key: 'scenarios', label: 'Scenario analysis', href: '/scenarios.html', icon: 'branch', roles: ['hr', 'executive'] },
    ],
  },
  {
    label: 'Assistant',
    roles: ['employee', 'manager', 'hr', 'recruiter', 'payroll', 'executive', 'admin'],
    items: [
      { key: 'copilot', label: 'HR Copilot', href: '/copilot.html', icon: 'spark' },
      { key: 'policies', label: 'Company policies', href: '/policies.html', icon: 'book' },
      { key: 'workflows', label: 'Workflows', href: '/workflows.html', icon: 'flow' },
      { key: 'workflow-definitions', label: 'Workflow definitions', href: '/workflow-definitions.html', icon: 'org', roles: ['hr'] },
      { key: 'documents', label: 'Medical reports', href: '/documents.html', icon: 'file', roles: ['employee'] },
      { key: 'decisions', label: 'Decision support', href: '/decisions.html', icon: 'scale', roles: ['hr', 'manager', 'recruiter', 'executive'] },
      { key: 'surveys', label: 'Surveys', href: '/surveys.html', icon: 'chat' },
      { key: 'recognition', label: 'Recognition', href: '/recognition.html', icon: 'award' },
      { key: 'engagement', label: 'Engagement', href: '/engagement.html', icon: 'heart', roles: ['hr', 'executive', 'manager'] },
    ],
  },
  {
    label: 'Administration',
    roles: ['admin'],
    items: [
      { key: 'users', label: 'Users', href: '/admin/users.html', icon: 'users' },
      { key: 'audit', label: 'Audit log', href: '/admin/audit.html', icon: 'shield' },
    ],
  },
];

/* The session request starts immediately; pages await `window.session`.
   Pages can require roles with <body data-roles="admin">. Without them, go home; the promise then never
   resolves, so the page makes no requests it is not allowed to make. */
window.session = api.get('/api/auth/me').then((user) => {
  const required = (document.body.dataset.roles || '').split(',').filter(Boolean);
  if (required.length && !user.roles.some((r) => required.includes(r))) {
    location.replace('/');
    return new Promise(() => {});
  }
  return user;
});

document.addEventListener('alpine:init', () => {
  Alpine.store('session', {
    user: null,
    unread: 0,
    has(...roles) { return !!this.user && this.user.roles.some((r) => roles.includes(r)); },
    get primaryRole() {
      const order = ['admin', 'executive', 'hr', 'payroll', 'recruiter', 'manager', 'employee', 'candidate'];
      return this.user ? order.find((r) => this.user.roles.includes(r)) || '' : '';
    },
    async refreshUnread() {
      try { this.unread = (await api.get('/api/notifications', { size: 1 })).unread; } catch { /* not critical */ }
    },
    async logout() {
      await api.post('/api/auth/logout');
      location.href = '/login.html';
    },
  });

  Alpine.store('toast', {
    items: [],
    show(message, type = 'ok') {
      const id = Date.now() + Math.random();
      this.items.push({ id, message, type });
      setTimeout(() => { this.items = this.items.filter((t) => t.id !== id); }, 3800);
    },
    error(err) { this.show(err && err.message ? err.message : String(err), 'error'); },
  });

  window.session.then((user) => {
    Alpine.store('session').user = user;
    Alpine.store('session').refreshUnread();
  });
});

/* Render the sidebar and top bar before Alpine starts, so their directives work. */
(function renderShell() {
  const page = document.body.dataset.page;
  const sidebar = document.querySelector('[data-sidebar]');
  const topbar = document.querySelector('[data-topbar]');

  if (sidebar) {
    const sections = NAV.map((section) => {
      const links = section.items.map((item) => `
        <a href="${item.href}" class="${item.key === page ? 'active' : ''}"${roleGuard(item.roles)}>
          ${icon(item.icon)}${item.label}
          ${item.badge ? `<span class="count" x-show="$store.session.${item.badge} > 0" x-text="$store.session.${item.badge}"></span>` : ''}
        </a>`).join('');
      const label = section.label ? `<div class="nav-label">${section.label}</div>` : '';
      return `<div class="nav"${roleGuard(section.roles)}>${label}${links}</div>`;
    }).join('');

    sidebar.classList.add('sidebar');
    sidebar.setAttribute(':class', "{ open: $store.ui && $store.ui.menuOpen }");
    sidebar.innerHTML = `
      <a class="brand" href="/"><img src="/assets/brand/logo-light.png" alt="HR+"></a>
      ${sections}
      <a class="me-card ${page === 'account' ? 'active' : ''}" href="/account.html" title="Your account">
        <span class="avatar" :style="{ background: fmt.tint($store.session.user?.full_name) }"
              x-text="fmt.initials($store.session.user?.full_name)"></span>
        <span class="grow"><b x-text="$store.session.user?.full_name"></b>
          <small x-text="fmt.role($store.session.primaryRole)"></small></span>
      </a>`;
  }

  if (topbar) {
    topbar.classList.add('topbar');
    topbar.innerHTML = `
      <button class="icon-btn menu-btn" aria-label="Open menu" @click="$store.ui.menuOpen = !$store.ui.menuOpen">${icon('menu')}</button>
      <div class="spacer"></div>
      <a class="icon-btn" href="/notifications.html" aria-label="Notifications">
        ${icon('bell')}<span class="dot" x-show="$store.session.unread > 0"></span>
      </a>
      <button class="icon-btn" aria-label="Sign out" title="Sign out" @click="$store.session.logout()">${icon('logout')}</button>`;
  }

  const toasts = document.createElement('div');
  toasts.className = 'toasts';
  toasts.innerHTML = `
    <template x-for="t in $store.toast.items" :key="t.id">
      <div class="toast fade-in" :class="t.type"><i></i><span x-text="t.message"></span></div>
    </template>`;
  toasts.setAttribute('x-data', '');
  document.body.appendChild(toasts);
})();

document.addEventListener('alpine:init', () => Alpine.store('ui', { menuOpen: false }));
