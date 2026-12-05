/*
 * Helpers shared by the Core HR pages (employees list and employee profile).
 */

const LABELS = {
  contract: { permanent: 'Permanent', fixed_term: 'Fixed term', part_time: 'Part time', internship: 'Internship' },
  qualification: { education: 'Education', certificate: 'Certificate' },
  document: { contract: 'Contract', identity: 'Identity', diploma: 'Diploma', certificate: 'Certificate', medical: 'Medical', other: 'Other' },
  status: { active: 'Active', terminated: 'Former employee' },
  arrangement: { on_site: 'On-site', remote: 'Remote', hybrid: 'Hybrid', flexible: 'Flexible hours' },
  component: { bonus: 'Bonus', benefit: 'Benefit', deduction: 'Deduction' },
  requestCategory: {
    employment_certificate: 'Employment certificate', salary_certificate: 'Salary certificate',
    document_update: 'Document update', attendance_correction: 'Attendance correction', personal_data: 'Personal data change', other: 'Other',
  },
  requestStatus: { open: 'Open', in_progress: 'In progress', completed: 'Completed', rejected: 'Rejected', cancelled: 'Cancelled' },
  runStatus: { draft: 'Draft', approved: 'Approved' },
  leaveStatus: { pending: 'Pending', approved: 'Approved', rejected: 'Rejected', cancelled: 'Cancelled' },
};

const LEAVE_CHIP = { pending: 'orange', approved: 'green', rejected: 'red', cancelled: '' };
const REQUEST_CHIP = { open: 'orange', in_progress: 'blue', completed: 'green', rejected: 'red', cancelled: '' };
const RUN_CHIP = { draft: 'orange', approved: 'green' };
const COMPONENT_CHIP = { bonus: 'blue', benefit: 'green', deduction: 'red' };

const hr = {
  /** Departments and positions for the "department → position" selects. */
  async orgOptions() {
    const [departments, positions] = await Promise.all([api.get('/api/departments'), api.get('/api/positions')]);
    return { departments, positions };
  },
  positionsOf(positions, departmentId) {
    return positions.filter((p) => String(p.department_id) === String(departmentId));
  },
  positionLabel(p) {
    return `${p.title}${p.grade ? ` · ${p.grade}` : ''} — ${p.vacant ? `${p.vacant} open` : 'full'}`;
  },
  money(value) {
    return Number(value).toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  },
  size(bytes) {
    return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  },
  today() {
    const d = new Date();
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  },
  /** Monday–Friday days between two ISO dates, both included (same rule as the server). */
  workingDays(start, end) {
    if (!start || !end || end < start) return 0;
    let days = 0;
    for (let d = new Date(`${start}T00:00:00`); d <= new Date(`${end}T00:00:00`); d.setDate(d.getDate() + 1)) {
      if (d.getDay() !== 0 && d.getDay() !== 6) days++;
    }
    return days;
  },
  time(iso) {
    return iso ? new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '—';
  },
  hours(h) {
    if (h === null || h === undefined) return '—';
    const whole = Math.floor(h);
    const minutes = Math.round((h - whole) * 60);
    return `${whole}h ${String(minutes).padStart(2, '0')}m`;
  },
  monthName(year, month) {
    return new Date(year, month - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
  },
  dateRange(start, end) {
    return start === end ? fmt.date(start) : `${fmt.date(start)} – ${fmt.date(end)}`;
  },
};

/**
 * Manager picker: a search box that suggests active employees.
 * Use inside a component with x-data="{ ...personPicker(), ... }" and bind `picked`.
 */
function personPicker() {
  return {
    pickerQuery: '', pickerResults: [], pickerMore: 0, pickerOpen: false, picked: null,
    async searchPeople() {
      const q = this.pickerQuery.trim();
      if (!q) { this.pickerResults = []; this.pickerMore = 0; return; }
      const page = await api.get('/api/employees', { q, status: 'active', size: 20 });
      if (q !== this.pickerQuery.trim()) return; // a newer search is on its way
      this.pickerResults = page.items;
      this.pickerMore = page.total - page.items.length;
      this.pickerOpen = true;
    },
    pick(person) {
      this.picked = person ? { id: person.id, full_name: person.full_name } : null;
      this.pickerQuery = '';
      this.pickerResults = [];
      this.pickerMore = 0;
      this.pickerOpen = false;
    },
  };
}
