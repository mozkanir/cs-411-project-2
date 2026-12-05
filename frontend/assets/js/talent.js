/*
 * Helpers shared by the Module 2 (talent) pages.
 */

const TALENT = {
  stage: {
    applied: 'Applied', screening: 'Screening', interview: 'Interview', offer: 'Offer',
    hired: 'Hired', rejected: 'Rejected',
  },
  stageChip: { applied: '', screening: 'blue', interview: 'blue', offer: 'orange', hired: 'green', rejected: 'red' },
  requisition: { pending: 'Pending approval', approved: 'Approved', rejected: 'Rejected', closed: 'Filled' },
  requisitionChip: { pending: 'orange', approved: 'green', rejected: 'red', closed: 'dark' },
  visibility: { internal: 'Internal only', external: 'External only', both: 'Internal and external' },
  levels: { 1: 'Beginner', 2: 'Basic', 3: 'Competent', 4: 'Advanced', 5: 'Expert' },
  recommendation: { hire: 'Hire', no_hire: 'No hire' },

  stageLabel(stage) {
    return TALENT.stage[stage] || (stage ? stage[0].toUpperCase() + stage.slice(1).replace(/_/g, ' ') : '');
  },
  /** Colour of a match score: green from 75, orange from 50, red below. */
  scoreChip(score) {
    if (score === null || score === undefined) return '';
    return score >= 75 ? 'green' : score >= 50 ? 'orange' : 'red';
  },
  score(score) {
    return score === null || score === undefined ? 'No score' : `${Math.round(score)}% match`;
  },
  /** Width of a level bar (0–5) in percent. */
  bar(level) {
    return `${Math.max(0, Math.min(5, level)) * 20}%`;
  },
  /** A datetime-local input value → ISO string with the browser's time zone. */
  localToIso(value) {
    return value ? new Date(value).toISOString() : null;
  },
};
