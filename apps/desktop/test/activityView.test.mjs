import test from 'node:test';
import assert from 'node:assert/strict';
import { fromAudit } from '../src/components/views/ActivityView.tsx';

const row = (kind, outcome, tool = 'control_media') =>
  fromAudit({ seq: 1, at_utc: '2026-10-01T00:00:00Z', kind, outcome, tool, reason: '', args_digest: null });

test('approvals and the actions they run are named as such, never as memory', () => {
  const expected = [
    ['approval', 'requested', 'Approval requested · control_media', 'warn'],
    ['approval', 'approved', 'Approval approved · control_media', 'ok'],
    ['approval', 'denied', 'Approval denied · control_media', 'danger'],
    ['approval', 'failed', 'Approval failed · control_media', 'danger'],
    ['execution', 'succeeded', 'Action succeeded · control_media', 'ok'],
    ['execution', 'dispatched_unverified', 'Action dispatched unverified · control_media', 'warn'],
    ['execution', 'outcome_unknown', 'Action outcome unknown · control_media', 'warn'],
    ['execution', 'failed', 'Action failed · control_media', 'danger'],
  ];
  for (const [kind, outcome, title, tone] of expected) {
    const r = row(kind, outcome);
    assert.deepEqual([r.title, r.tone, r.label], [title, tone, kind]);
    assert.notEqual(r.icon, 'memory');
  }
});

test('decisions, consents and memory entries keep their labels', () => {
  assert.equal(row('decision', 'denied').title, 'Denied · control_media');
  assert.equal(row('consent', 'granted', 'world_read').title, 'Consent granted · world read');
  assert.equal(row('memory', 'stored', 'memory.create').title, 'Memory stored');
});
