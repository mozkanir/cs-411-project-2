/*
 * Helpers shared by the Module 4 pages (assistant, workflows, decision support, engagement).
 * Texts from the API, including those written by a language model, are only shown with x-text,
 * never as HTML.
 */

const AI = {
  risk: { low: 'Low risk', medium: 'Medium risk', high: 'High risk' },
  riskChip: { low: 'green', medium: 'orange', high: 'red' },

  workflow: { running: 'In progress', completed: 'Completed', rejected: 'Rejected', cancelled: 'Cancelled', failed: 'Needs attention' },
  workflowChip: { running: 'blue', completed: 'green', rejected: 'red', cancelled: '', failed: 'red' },
  step: {
    waiting: 'Waiting', approved: 'Approved', rejected: 'Rejected', escalated: 'Not decided in time',
    done: 'Done', failed: 'Failed', cancelled: 'Cancelled',
  },
  stepChip: { waiting: 'blue', approved: 'green', rejected: 'red', escalated: 'orange', done: 'green', failed: 'red', cancelled: '' },
  stepType: { approval: 'Approval', notify: 'Notification', action: 'Automatic action', condition: 'Condition', timer: 'Timer' },

  decision: { pending: 'To decide', accepted: 'Accepted', overridden: 'Decided differently', rejected: 'Rejected' },
  decisionChip: { pending: 'orange', accepted: 'green', overridden: 'blue', rejected: 'red' },

  survey: { draft: 'Draft', open: 'Open', closed: 'Ended' },
  surveyChip: { draft: '', open: 'green', closed: 'dark' },
  question: { likert: 'Agreement (1–5)', enps: 'Recommendation (0–10)', text: 'Free text' },
  scale: { 1: 'Strongly disagree', 2: 'Disagree', 3: 'Neutral', 4: 'Agree', 5: 'Strongly agree' },

  campaign: { planned: 'Planned', open: 'Open for nominations', selection: 'Selection', announced: 'Announced' },
  campaignChip: { planned: '', open: 'green', selection: 'orange', announced: 'dark' },

  /** Policy texts are Markdown: bold marks are left out, because texts are never shown as HTML. */
  plain(text) { return (text || '').replace(/\*\*(.+?)\*\*/g, '$1'); },
  percent(v) { return v === null || v === undefined ? '—' : `${Math.round(v)} %`; },
  signed(v) { return v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${v}`; },
  plural(n, one, many = `${one}s`) { return `${n} ${n === 1 ? one : many}`; },
};

/**
 * One action at a time with a toast; errors appear in the open dialog, or as a toast.
 * Use inside a component with { ...aiActions(), ... }; `modal` is the open dialog.
 */
function aiActions() {
  return {
    modal: null, busy: false, error: '',
    open(modal) { this.error = ''; this.modal = modal; },
    async run(action, success) {
      if (this.busy) return undefined;
      this.error = '';
      this.busy = true;
      try {
        const result = await action();
        if (success) Alpine.store('toast').show(success);
        return result ?? true;
      } catch (err) {
        if (this.modal) this.error = err.message; else Alpine.store('toast').error(err);
        return undefined;
      } finally {
        this.busy = false;
      }
    },
  };
}

/**
 * Search box for an active colleague; every internal user may search names.
 * Usage: x-data="colleaguePicker((person) => form.employee_id = person?.employee_id ?? null)"
 */
function colleaguePicker(onPick) {
  return {
    query: '', people: [], chosen: null,
    async find() {
      const q = this.query.trim();
      if (!q) { this.people = []; return; }
      try {
        const people = await api.get('/api/performance/colleagues', { q });
        if (q === this.query.trim()) this.people = people; // not when a newer search is on its way
      } catch (err) { Alpine.store('toast').error(err); }
    },
    choose(person) {
      this.chosen = person;
      this.query = '';
      this.people = [];
      onPick(person);
    },
  };
}
